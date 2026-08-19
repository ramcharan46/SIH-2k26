from __future__ import annotations

import os
import sqlite3
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from engine import VerificationEngine, normalize_text


BASE_DIR = Path(__file__).resolve().parent
WORKSPACE_DIR = BASE_DIR.parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR / "data"
CSV_PATH = Path(
    os.environ.get("PRGI_CSV_PATH", WORKSPACE_DIR / "prgi_registered_titles_all.csv")
)
DB_PATH = Path(os.environ.get("TITLEGUARD_DB_PATH", DATA_DIR / "titleguard.db"))


class VerifyRequest(BaseModel):
    title: str = Field(min_length=1, max_length=180)
    language: str = Field(default="Auto-detect", max_length=80)
    state: str = Field(default="", max_length=80)
    periodicity: str = Field(default="", max_length=80)


class ApplicationRequest(VerifyRequest):
    applicant_reference: str = Field(default="Prototype user", max_length=120)


class ApplicationStore:
    def __init__(self, database_path: Path) -> None:
        database_path.parent.mkdir(parents=True, exist_ok=True)
        self.database_path = database_path
        self._lock = threading.RLock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS applications (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    normalized_title TEXT NOT NULL,
                    applicant_reference TEXT NOT NULL,
                    language TEXT NOT NULL,
                    state TEXT NOT NULL,
                    periodicity TEXT NOT NULL,
                    status TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    approval_probability INTEGER NOT NULL,
                    maximum_similarity REAL NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS applications_status_idx
                    ON applications(status, created_at DESC);
                CREATE INDEX IF NOT EXISTS applications_normalized_idx
                    ON applications(normalized_title);
                """
            )

    def active(self) -> list[dict]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id AS application_id, title, language, state, periodicity, status
                FROM applications
                WHERE status IN ('PENDING', 'UNDER_REVIEW', 'RESERVED')
                ORDER BY created_at ASC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def recent(self, limit: int = 10) -> list[dict]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, title, applicant_reference, language, state, periodicity,
                       status, decision, approval_probability, maximum_similarity,
                       created_at
                FROM applications
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def count_active(self) -> int:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) AS count
                FROM applications
                WHERE status IN ('PENDING', 'UNDER_REVIEW', 'RESERVED')
                """
            ).fetchone()
        return int(row["count"])

    def create(self, payload: ApplicationRequest, result: dict) -> dict:
        application_id = f"APP-{uuid.uuid4().hex[:8].upper()}"
        if result["decision"] == "REJECT":
            status = "REJECTED"
        elif result["decision"] == "MANUAL_REVIEW":
            status = "UNDER_REVIEW"
        else:
            status = "PENDING"
        created_at = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as connection:
            duplicate = connection.execute(
                """
                SELECT id FROM applications
                WHERE normalized_title = ?
                  AND status IN ('PENDING', 'UNDER_REVIEW', 'RESERVED')
                LIMIT 1
                """,
                (normalize_text(payload.title),),
            ).fetchone()
            if duplicate:
                raise ValueError(
                    f"An active application already exists for this title ({duplicate['id']})."
                )
            connection.execute(
                """
                INSERT INTO applications (
                    id, title, normalized_title, applicant_reference, language,
                    state, periodicity, status, decision, approval_probability,
                    maximum_similarity, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    application_id,
                    payload.title.strip(),
                    normalize_text(payload.title),
                    payload.applicant_reference.strip() or "Prototype user",
                    payload.language,
                    payload.state,
                    payload.periodicity,
                    status,
                    result["decision"],
                    result["approval_probability"],
                    result["maximum_similarity"],
                    created_at,
                ),
            )
        return {
            "id": application_id,
            "status": status,
            "created_at": created_at,
            "message": (
                "Application added to the active queue."
                if status != "REJECTED"
                else "Rejected result recorded for demonstration."
            ),
        }


engine: VerificationEngine | None = None
store: ApplicationStore | None = None
startup_seconds = 0.0


@asynccontextmanager
async def lifespan(_: FastAPI):
    global engine, store, startup_seconds
    started = time.perf_counter()
    if not CSV_PATH.exists():
        raise RuntimeError(f"PRGI CSV not found: {CSV_PATH}")
    engine = VerificationEngine.from_csv(CSV_PATH)
    store = ApplicationStore(DB_PATH)
    startup_seconds = time.perf_counter() - started
    yield


app = FastAPI(
    title="TitleGuard PRGI Prototype",
    version="0.1.0",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def services() -> tuple[VerificationEngine, ApplicationStore]:
    if engine is None or store is None:
        raise HTTPException(status_code=503, detail="Verification index is still loading.")
    return engine, store


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict:
    current_engine, current_store = services()
    return {
        "status": "ready",
        "registered_titles": current_engine.title_count,
        "active_applications": current_store.count_active(),
        "startup_seconds": round(startup_seconds, 2),
        "dataset": CSV_PATH.name,
    }


@app.post("/api/verify")
def verify(payload: VerifyRequest) -> dict:
    current_engine, current_store = services()
    try:
        return current_engine.verify(
            payload.title,
            language=payload.language,
            state=payload.state,
            periodicity=payload.periodicity,
            active_applications=current_store.active(),
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/api/applications")
def applications(limit: int = Query(default=8, ge=1, le=30)) -> dict:
    _, current_store = services()
    return {
        "items": current_store.recent(limit),
        "active_count": current_store.count_active(),
    }


@app.post("/api/applications", status_code=201)
def create_application(payload: ApplicationRequest) -> dict:
    current_engine, current_store = services()
    try:
        result = current_engine.verify(
            payload.title,
            language=payload.language,
            state=payload.state,
            periodicity=payload.periodicity,
            active_applications=current_store.active(),
        )
        application = current_store.create(payload, result)
        return {"application": application, "verification": result}
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@app.get("/api/config")
def config(_: Request) -> dict:
    current_engine, current_store = services()
    return {
        "registered_titles": current_engine.title_count,
        "active_applications": current_store.count_active(),
        "languages": [
            "Auto-detect",
            "Hindi",
            "English",
            "Marathi",
            "Telugu",
            "Gujarati",
            "Kannada",
            "Urdu",
            "Tamil",
            "Bengali",
            "Odia",
            "Malayalam",
            "Punjabi",
            "Assamese",
            "Multilingual",
        ],
        "periodicities": [
            "",
            "Daily",
            "Weekly",
            "Fortnightly",
            "Monthly",
            "Bimonthly",
            "Quarterly",
            "Half Yearly",
            "Annual",
        ],
        "states": [
            "",
            "Andhra Pradesh",
            "Assam",
            "Bihar",
            "Delhi",
            "Gujarat",
            "Haryana",
            "Karnataka",
            "Kerala",
            "Madhya Pradesh",
            "Maharashtra",
            "Odisha",
            "Punjab",
            "Rajasthan",
            "Tamil Nadu",
            "Telangana",
            "Uttar Pradesh",
            "Uttarakhand",
            "West Bengal",
        ],
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=False)

