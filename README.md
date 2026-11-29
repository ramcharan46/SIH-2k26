# TitleGuard — SIH 2026

TitleGuard is a prototype for screening proposed publication titles against a local snapshot of the PRGI title registry and pending applications. It combines exact and fuzzy matching, phonetic checks, language and periodicity heuristics, and policy rules to return comparable titles and supporting evidence. Its output is a prototype assessment. Authorized PRGI officers make registration decisions.

## Run the prototype

With Python 3 installed, start the FastAPI application from its directory. Keep the registry CSV at the repository root.

```sh
cd titleguard-prototype
python -m pip install -r requirements.txt
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>. Startup builds in-memory search indexes. Submit a title with its language, state and periodicity to inspect matching records and the reasons for the result. The prototype uses SQLite to track applications.

## Repository guide

| Path | Contents |
| --- | --- |
| [titleguard-prototype](titleguard-prototype) | Web UI, FastAPI service, matching engine and tests |
| [Architecture proposal](PRGI_TITLE_VERIFICATION_ARCHITECTURE.md) | Proposed production architecture, rules, evidence and deployment design |
| [Registry snapshot](prgi_registered_titles_all.csv) | Local input data for the matching engine |
| [WebScraping](WebScraping) | Registry collection script and notebook |

Run `python -m unittest discover -s tests -v` from the prototype directory. See the [prototype guide](titleguard-prototype/README.md) for API routes, the PowerShell launcher and known limitations.
