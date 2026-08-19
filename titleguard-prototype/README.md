# TitleGuard PRGI prototype

A working SIH1782 prototype that checks a proposed publication title against
the locally compiled PRGI title registry and active prototype applications.

## What works

- Loads and indexes all 82,339 rows in `../prgi_registered_titles_all.csv`.
- Exact, punctuation/spacing, spelling and character-trigram matching.
- Token overlap and weak prefix/suffix checks.
- Romanized Indic phonetic fingerprints.
- Periodicity-addition/removal detection.
- Curated cross-language concept matching for high-value demonstrations.
- Combination detection such as `Hindu` + `Indian Express`.
- Restricted-term and symbol rules.
- Approval probability capped by `100% - maximum similarity`.
- SQLite-backed current applications for first-come conflict demonstrations.
- Responsive applicant interface with evidence and resubmission guidance.

## Requirement coverage

| Requirement | Prototype implementation |
|---|---|
| Similar spelling | Canonical text, compact skeleton, character ratio and trigram index |
| Similar sound | Romanized Indic phonetic fingerprint and phonetic index |
| Prefixes and suffixes | Maintained prefix/suffix sets; matching core titles are explicitly rejected |
| Restricted words | Maintained policy dictionary with a separate reason for every detected term |
| Combined titles | Tests possible title splits against registered title and core indexes |
| Meaning across languages | Curated multilingual concept graph with explicit semantic evidence |
| Periodicity modification | Removes frequency terms and rejects matches to an existing core title |
| Verification probability | Never exceeds `100 - strongest similarity`; hard-rule failures receive 0% |
| Current applications | SQLite queue is searched with registered titles; earlier similar applications win |
| Fast lookup | Exact, skeleton, core, phonetic, token, concept and trigram indexes retrieve a small candidate set |
| User feedback | Decision, rule reasons, matching records, component scores and editing guidance |
| Robustness | Input validation, Unicode normalization, zero-width removal and meaningful API errors |

The current public CSV snapshot contains 82,339 records. The retrieval design
does not depend on scanning every row and is intended to remain responsive as
the corpus grows toward the approximately 160,000-title target. A production
deployment should move these indexes to persistent search infrastructure and
measure them against reviewed PRGI decisions.

## Run locally

From PowerShell:

```powershell
cd C:\Users\ramch\OneDrive\Desktop\SIH\titleguard-prototype
.\run.ps1
```

Then open <http://127.0.0.1:8000>.

The first startup normally takes several seconds while it builds in-memory
indexes. Verification requests use those indexes and do not scan all rows.

If dependencies are missing:

```powershell
python -m pip install -r requirements.txt
```

## Run tests

```powershell
python -m unittest discover -s tests -v
```

## API

- `POST /api/verify` — verify a proposed title.
- `POST /api/applications` — evaluate and add a prototype application.
- `GET /api/applications` — list recent applications.
- `GET /api/config` — form options and registry statistics.
- `GET /api/health` — readiness and corpus size.

Example:

```json
{
  "title": "Namascar Bharat",
  "language": "Hindi",
  "state": "Delhi",
  "periodicity": "Weekly"
}
```

## Prototype boundary

This is an evidence-driven prototype, not an official PRGI decision system.
The production architecture should replace the small curated semantic bridge
and heuristic phonetic key with reviewed concept dictionaries, IndicLID,
IndicXlit, multilingual embeddings and probability calibration using historic
PRGI decisions.

The application deliberately keeps these limitations visible instead of
presenting a heuristic score as a legal approval guarantee.
