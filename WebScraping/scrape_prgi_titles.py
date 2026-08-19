#!/usr/bin/env python3
"""Download and combine every PRGI Registered Titles result page.

The PRGI page is server-rendered and its CSV button only exports the current
page. This script fetches all pages, caches each parsed page for safe resumption,
and writes one UTF-8-with-BOM CSV that opens cleanly in Excel.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable
from urllib.parse import urlencode

BASE_URL = "https://prgi.gov.in/registration-title-details"
QUERY = {
    "title_name": "",
    "registration_number": "",
    "owner_name": "",
    "pub_state_name": "",
    "pub_dist_name": "",
    "languages": "",
    "items_per_page": "500",
}
EXPECTED_HEADERS = [
    "SN.",
    "Title",
    "Registration Number",
    "Registration Date",
    "Language",
    "Periodicity",
    "Publisher",
    "Owner",
    "Publication State",
    "Publication District",
]
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/140.0 Safari/537.36 PRGI-research-export/1.0"
)

class RegisteredTitlesParser(HTMLParser):
    """Extract headers and rows from the Registered Titles table only."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_table = False
        self.in_head = False
        self.in_body = False
        self.in_cell = False
        self.cell_tag = ""
        self.cell_parts: list[str] = []
        self.current_row: list[str] | None = None
        self.headers: list[str] = []
        self.rows: list[list[str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "table" and attributes.get("aria-label") == "Registered Titles":
            self.in_table = True
            return
        if not self.in_table:
            return
        if tag == "thead":
            self.in_head = True
        elif tag == "tbody":
            self.in_body = True
        elif tag == "tr" and self.in_body:
            self.current_row = []
        elif tag in {"th", "td"} and (self.in_head or self.in_body):
            self.in_cell = True
            self.cell_tag = tag
            self.cell_parts = []

    def handle_data(self, data: str) -> None:
        if self.in_cell:
            self.cell_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if not self.in_table:
            return
        if self.in_cell and tag == self.cell_tag:
            value = " ".join("".join(self.cell_parts).split())
            if tag == "th" and self.in_head:
                self.headers.append(value)
            elif tag == "td" and self.in_body and self.current_row is not None:
                self.current_row.append(value)
            self.in_cell = False
            self.cell_tag = ""
            self.cell_parts = []
        elif tag == "tr" and self.in_body and self.current_row is not None:
            # Match the website's CSV export: omit the final Action column.
            self.rows.append(self.current_row[: len(EXPECTED_HEADERS)])
            self.current_row = None
        elif tag == "thead":
            self.in_head = False
        elif tag == "tbody":
            self.in_body = False
        elif tag == "table":
            self.in_table = False


def parse_page(html: str) -> tuple[list[str], list[list[str]], int]:
    parser = RegisteredTitlesParser()
    parser.feed(html)
    headers = parser.headers[: len(EXPECTED_HEADERS)]
    if headers != EXPECTED_HEADERS:
        raise ValueError(f"unexpected or missing table headers: {headers!r}")
    if not parser.rows:
        raise ValueError("Registered Titles table contained no rows")

    last_page_matches = re.findall(
        r'href="[^\"]*?[?&amp;]page=(\d+)[^\"]*?"[^>]*title="Go to last page"',
        html,
    )
    last_page = int(last_page_matches[-1]) if last_page_matches else 0
    return headers, parser.rows, last_page


def page_url(page: int) -> str:
    return f"{BASE_URL}?{urlencode({**QUERY, 'page': str(page)})}"


def fetch_html(page: int) -> str:
    """Fetch a page through curl, using the Windows trust/revocation behavior."""
    command = [
        "curl.exe" if sys.platform == "win32" else "curl",
        "--fail",
        "--location",
        "--silent",
        "--show-error",
        "--compressed",
        "--connect-timeout",
        "15",
        "--max-time",
        "90",
        "--user-agent",
        USER_AGENT,
    ]
    # PRGI's certificate revocation endpoint is unavailable to Schannel.
    if sys.platform == "win32":
        command.append("--ssl-no-revoke")
    command.append(page_url(page))
    result = subprocess.run(command, capture_output=True, check=True, timeout=100)
    return result.stdout.decode("utf-8")


def download_page(page: int, cache_dir: Path, retries: int = 6) -> tuple[int, int]:
    cache_path = cache_dir / f"page_{page:03d}.json"
    if cache_path.exists():
        try:
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
            rows = payload["rows"]
            if payload["headers"] == EXPECTED_HEADERS and 0 < len(rows) <= 500:
                return page, len(rows)
        except (OSError, ValueError, KeyError, TypeError):
            pass

    error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            html = fetch_html(page)
            headers, rows, _ = parse_page(html)
            if page > 0 and len(rows) != 500 and "Go to last page" in html:
                raise ValueError(f"non-final page {page} returned {len(rows)} rows")
            temporary_path = cache_path.with_suffix(".tmp")
            temporary_path.write_text(
                json.dumps({"headers": headers, "rows": rows}, ensure_ascii=False),
                encoding="utf-8",
            )
            temporary_path.replace(cache_path)
            return page, len(rows)
        except (subprocess.SubprocessError, UnicodeError, ValueError, OSError) as exc:
            error = exc
            if attempt < retries:
                time.sleep(min(20, (2 ** (attempt - 1)) + random.random()))
    raise RuntimeError(f"page {page} failed after {retries} attempts: {error}")


def read_cached_rows(cache_dir: Path, pages: Iterable[int]) -> list[list[str]]:
    combined: list[list[str]] = []
    for page in pages:
        payload = json.loads((cache_dir / f"page_{page:03d}.json").read_text(encoding="utf-8"))
        if payload["headers"] != EXPECTED_HEADERS:
            raise ValueError(f"cached page {page} has unexpected headers")
        combined.extend(payload["rows"])
    return combined


def validate_rows(rows: list[list[str]]) -> None:
    if not rows:
        raise ValueError("no rows were collected")
    bad_widths = [index for index, row in enumerate(rows, start=1) if len(row) != len(EXPECTED_HEADERS)]
    if bad_widths:
        raise ValueError(f"rows with an incorrect column count: {bad_widths[:10]}")

    serials = [int(row[0]) for row in rows]
    expected = list(range(1, len(rows) + 1))
    if serials != expected:
        for position, (actual, wanted) in enumerate(zip(serials, expected), start=1):
            if actual != wanted:
                raise ValueError(
                    f"serial-number continuity failed at CSV row {position + 1}: "
                    f"found {actual}, expected {wanted}"
                )
        raise ValueError("serial-number continuity failed at the end of the dataset")


def main() -> int:
    argument_parser = argparse.ArgumentParser(description=__doc__)
    argument_parser.add_argument("--output", type=Path, default=Path("prgi_registered_titles_all.csv"))
    argument_parser.add_argument("--cache-dir", type=Path, default=Path(".prgi_pages"))
    argument_parser.add_argument("--workers", type=int, default=4)
    args = argument_parser.parse_args()
    if not 1 <= args.workers <= 8:
        argument_parser.error("--workers must be between 1 and 8")

    args.cache_dir.mkdir(parents=True, exist_ok=True)

    # Page zero establishes the current last page from the site's own pager.
    first_html = fetch_html(0)
    headers, first_rows, last_page = parse_page(first_html)
    (args.cache_dir / "page_000.json").write_text(
        json.dumps({"headers": headers, "rows": first_rows}, ensure_ascii=False),
        encoding="utf-8",
    )
    total_pages = last_page + 1
    print(f"PRGI reports {total_pages} pages; page 1 has {len(first_rows)} rows.", flush=True)

    pages = list(range(1, total_pages))
    completed = 1
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {executor.submit(download_page, page, args.cache_dir): page for page in pages}
        for future in as_completed(futures):
            page, row_count = future.result()
            completed += 1
            if completed % 10 == 0 or completed == total_pages or row_count != 500:
                print(
                    f"Collected {completed}/{total_pages} pages "
                    f"(page {page + 1}: {row_count} rows).",
                    flush=True,
                )

    rows = read_cached_rows(args.cache_dir, range(total_pages))
    validate_rows(rows)

    output_temp = args.output.with_suffix(args.output.suffix + ".tmp")
    with output_temp.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(EXPECTED_HEADERS)
        writer.writerows(rows)
    output_temp.replace(args.output)

    duplicate_registrations = len(rows) - len({row[2] for row in rows})
    print(f"Wrote {len(rows):,} rows to {args.output.resolve()}", flush=True)
    print(f"Repeated registration-number values: {duplicate_registrations:,}", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("Interrupted; cached pages can be reused on the next run.", file=sys.stderr)
        raise SystemExit(130)
