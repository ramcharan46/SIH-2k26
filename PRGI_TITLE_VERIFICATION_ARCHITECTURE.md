# PRGI Intelligent Title Verification System

> Production-oriented architecture for automatically screening proposed publication titles against registered titles and active applications.

**Document status:** Proposed architecture  
**Version:** 1.0  
**Prepared:** 19 August 2026  
**Scale target:** 160,000+ registered titles, concurrent applications, and future growth  
**Primary service-level objective:** p95 response below 2 seconds for interactive verification  
**Decision principle:** automation recommends and explains; PRGI policy and authorized officers remain the final authority.

---

## 1. Executive summary

The proposed system is a multilingual, evidence-driven title conflict detector. It does not compare a submission using one fuzzy-search score. Instead, it creates a **Title DNA fingerprint** and searches the registry through several independent retrieval lanes:

1. exact and canonical equality;
2. character and token similarity;
3. Indic-aware transliteration and phonetic similarity;
4. cross-lingual semantic similarity;
5. periodicity and prefix/suffix manipulation;
6. combinations assembled from one or more existing titles; and
7. registered titles plus pending or reserved applications.

The candidates returned by these lanes are rescored together. A versioned rule engine applies statutory or administrative hard rules, while a calibrated risk model estimates the likelihood of approval from historical decisions. Every result includes an **Evidence Ledger**: the matching title, triggered rule, contributing features, data version, model version, and a plain-language explanation.

### Recommended implementation

For the present scale, the best balance of performance, cost, auditability, and operational simplicity is:

- **PostgreSQL** as the authoritative database;
- **pg_trgm** for indexed fuzzy lexical retrieval;
- **pgvector with HNSW** for multilingual semantic candidates;
- a small **Python/FastAPI verification service**;
- an **Indic NLP model service** using IndicLID, IndicXlit, multilingual embeddings, and optionally IndicTrans2;
- **ONNX Runtime** for optimized local inference;
- a React/Next.js user and reviewer interface;
- Redis only for short-lived caching and rate limiting, never as the source of truth; and
- an outbox worker for indexing, model preprocessing, audit export, and notifications.

This avoids operating Elasticsearch/OpenSearch, a separate vector database, Kafka, and an LLM gateway before the traffic or corpus actually requires them. OpenSearch remains a clean scale-out path if the corpus reaches millions of records or search traffic becomes sustained and high.

---

## 2. Scope, assumptions, and data reality

### 2.1 In scope

- Screen a proposed title against registered titles.
- Screen against active, pending, provisionally accepted, and reserved applications.
- Detect exact, spelling, phonetic, structural, translated, and combined-title conflicts.
- Enforce disallowed words and policy-controlled prefix/suffix rules.
- Detect the addition or removal of periodicity terms.
- Return a probability-like approval estimate, a risk band, candidate evidence, and actionable feedback.
- Support resubmission without losing the decision history.
- Provide a reviewer workflow for ambiguous cases.
- Preserve a reproducible audit trail of every automated decision.

### 2.2 Out of scope

- Replacing the legal or administrative authority of PRGI reviewers.
- Using a public generative-AI API as the final decision maker.
- Treating semantic similarity alone as legal proof.
- Automatically inventing policy rules from data.
- Assuming that historical approvals are always consistent or correct.

### 2.3 Data observations from the current local snapshot

The current scraped PRGI CSV contains **82,339 rows**, while the project statement expects approximately **160,000 titles**. These figures must be reconciled against an authoritative internal export before production. The public snapshot also shows why a plain unique-title constraint is insufficient:

- 82,339 registered instances produce about 67,917 distinct titles after basic Unicode/case/punctuation normalization;
- about 14,422 rows repeat a normalized title;
- several well-known normalized titles occur in multiple registered records;
- language labels contain case and spelling inconsistencies; and
- a typical title is short—the median is two words—which makes generic sentence similarity less reliable.

The data model must therefore distinguish a **canonical title concept** from its individual registrations, editions, languages, locations, owners, and historical records.

---

## 3. Why the primitive architecture needs upgrading

| Primitive choice | Limitation | Better approach |
|---|---|---|
| Remove stop-words at ingestion | “The,” “India,” “Daily,” and similar words can themselves be policy evidence. Destructive removal loses information. | Preserve the full normalized title and derive additional core, periodicity-stripped, and weak-token views. |
| Soundex/Double Metaphone | Designed mainly around Western/English pronunciation and weak for Romanized Indic language variation. | Detect script/language, generate transliteration alternatives, then use an Indic phoneme-confusion graph plus learned spelling evidence. |
| Elasticsearch for 160k records | Technically capable but adds a cluster and duplicate source-of-truth concerns before needed. | PostgreSQL + pg_trgm + pgvector for the initial production system. |
| SBERT/IndicBERT as a single semantic answer | Short titles are ambiguous; cosine scores are model-dependent and not probabilities. | Use embeddings only for candidate recall, followed by pairwise evidence scoring and calibrated decisions. |
| Translate every request synchronously | Adds latency and translation errors, especially for names and short phrases. | Precompute registered representations; use glossary-first semantic concepts and translation only as a bounded secondary lane. |
| Fixed weighted average | Hides hard policy rules, mixes incomparable scores, and cannot be interpreted as an approval probability. | Hard vetoes + interpretable feature model + held-out probability calibration + acceptance-criterion cap. |
| Fixed 40%/75% thresholds | Thresholds are arbitrary until tested on PRGI decisions and different languages. | Tune per-risk thresholds from labeled data and track false-accept/false-reject costs. |
| Sequential deep pipeline | Slow lanes delay obvious rejections and one failure can block all decisions. | Parallel candidate lanes with deadlines, early hard-rule exits, and fail-safe manual review. |
| Only registered titles | Simultaneous applicants can receive conflicting positive results. | Include active applications immediately and reserve conflict buckets transactionally. |
| AI-generated explanation | Can hallucinate a rule or mismatched title. | Generate feedback from structured evidence and approved templates. |

---

## 4. Architectural principles

1. **Recall first, precision second.** Candidate generation should almost never miss a genuine conflict; the reranker removes noise.
2. **Hard rules are deterministic.** Disallowed terms and explicit policy transformations are not averaged away by a model.
3. **Never destroy evidence.** Derived text views supplement the original title; they do not replace it.
4. **Models retrieve and rank; policy decides.**
5. **Every answer is reproducible.** Store the rule version, model version, corpus version, candidates, features, thresholds, and outcome.
6. **Uncertainty routes to review.** A timeout or unavailable semantic model must never silently become an approval.
7. **Current applications are first-class conflicts.**
8. **Data sovereignty by default.** Models can run within PRGI infrastructure without sending unpublished applications to third parties.
9. **Measure by language and script.** Aggregate accuracy can hide poor performance for low-volume languages.
10. **Start lean, scale by evidence.**

---

## 5. The core innovation: Title DNA

A title is represented as an immutable bundle rather than one cleaned string.

| Representation | Example purpose |
|---|---|
| `original_text` | Legal display, audit, reviewer comparison |
| `unicode_nfkc` | Normalize Unicode presentation variants |
| `canonical_full` | Case-folded, punctuation/spacing-normalized form |
| `skeleton` | Remove spacing and separator tricks such as `D a i n i k` |
| `tokens_ordered` | Detect word order and prefix/suffix modifications |
| `tokens_sorted` | Detect reorderings |
| `content_tokens` | Down-weight common weak terms without deleting them |
| `periodicity_stripped` | Detect `X` versus `Daily X` or `X Weekly` |
| `script_set` and `language_hypotheses` | Select appropriate transliteration and models |
| `transliteration_lattice` | Keep top alternatives, not one possibly incorrect transliteration |
| `phonetic_keys` | Indic-aware consonant/vowel and confusion signatures |
| `concept_ids` | Curated multilingual glossary concepts such as mirror/darpan/kannadi |
| `semantic_embedding` | Cross-lingual candidate retrieval |
| `char_ngrams` and `token_ngrams` | Typo, insertion, and local-overlap retrieval |
| `policy_term_hits` | Exact rule evidence with token offsets |
| `fingerprint_version` | Rebuild safely when normalization logic changes |

### 5.1 Non-destructive normalization

Normalization performs:

- Unicode NFKC normalization and case folding;
- normalization of whitespace, punctuation, zero-width characters, and repeated separators;
- script-aware digit normalization;
- detection of visually confusable characters;
- repeated-character compression as an additional view, not on the original;
- tokenization that preserves token offsets; and
- canonicalization of known language/periodicity labels.

Stop-words are **tagged with lower informational weight**, not removed. For example, “The Hindu” and “Hindu” must remain distinguishable while still allowing the system to recognize that adding “The” is a weak modification.

### 5.2 Indic-aware phonetic representation

Generic phonetic algorithms are retained only as optional English baselines. The main route is:

1. use script detection and IndicLID language hypotheses;
2. transliterate native-script and Romanized variants through IndicXlit;
3. retain the top transliteration alternatives;
4. map alternatives into a language-aware phoneme skeleton; and
5. compare skeletons using weighted edit distance.

The phoneme-confusion graph can encode common Indian variations such as:

- `v` ↔ `w` ↔ `b` where linguistically appropriate;
- `sh` ↔ `s`;
- aspirated ↔ unaspirated consonants;
- long ↔ short vowels;
- doubled ↔ single consonants; and
- region-specific Romanization patterns.

Weights must be language-conditioned. A universal substitution table will create false matches.

### 5.3 Curated semantic bridge

Cross-language meaning should not depend solely on machine translation. Maintain a reviewer-curated **Title Concept Graph** containing:

- approved equivalent words and phrases across languages;
- periodicity concepts;
- geographic and institutional terms;
- disallowed-term equivalents and transliterations;
- common publishing terms; and
- relationships such as synonym, translation, broader, and ambiguous.

The graph provides deterministic evidence for known concepts. Multilingual embeddings and IndicTrans2 expand recall for concepts not yet curated, but those results are marked as model-derived.

---

## 6. System context and component architecture

```mermaid
flowchart LR
    U[Applicant] --> UI[Submission UI]
    R[PRGI Reviewer] --> UI
    UI --> GW[API Gateway / WAF]
    GW --> API[Verification API]

    API --> PG[(PostgreSQL<br/>system of record)]
    API --> RULES[Versioned Policy Engine]
    API --> ORCH[Verification Orchestrator]

    ORCH --> NORM[Title DNA Normalizer]
    NORM --> LEX[Lexical Retriever<br/>B-tree + pg_trgm + GIN]
    NORM --> PHON[Indic Phonetic Retriever]
    NORM --> SEM[Semantic Retriever<br/>pgvector HNSW]
    NORM --> COMBO[Combination Detector]

    LEX --> UNION[Candidate Union]
    PHON --> UNION
    SEM --> UNION
    COMBO --> UNION

    UNION --> SCORE[Pairwise Evidence Scorer]
    RULES --> DECIDE[Decision + Calibration Engine]
    SCORE --> DECIDE
    DECIDE --> LEDGER[Evidence Ledger]
    LEDGER --> API
    API --> UI

    PG --> OUTBOX[Transactional Outbox]
    OUTBOX --> WORKER[Index / Embedding Worker]
    WORKER --> PG
    WORKER --> MODELS[Local Indic Model Service]

    API -. metrics/traces .-> OBS[OpenTelemetry + Monitoring]
    WORKER -. metrics/traces .-> OBS
```

### 6.1 Logical services

| Component | Responsibility | Scaling model |
|---|---|---|
| Web application | Submission, resubmission, candidate explanation, reviewer queues | Stateless horizontal replicas |
| Verification API | Authentication, request validation, idempotency, response assembly | Stateless horizontal replicas |
| Orchestrator | Deadlines, parallel retrieval, candidate union, fail-safe behavior | In API initially; separate only if needed |
| Policy engine | Versioned hard rules and deterministic transformations | In-process cached rules backed by PostgreSQL |
| Title DNA normalizer | Produce all text representations and evidence offsets | CPU service; cache by content hash/version |
| Indic model service | Language ID, transliteration, embedding, optional translation | ONNX CPU initially; GPU replica if benchmarks require |
| PostgreSQL | Titles, applications, rules, audit, trigram/vector indexes | Primary + replica; partition only when justified |
| Outbox worker | Precompute fingerprints, embeddings, reindex, notifications | Independently scalable workers |
| Reviewer console | Resolve ambiguous cases and capture reason-coded labels | Same web application with RBAC |

This can be deployed as a **modular monolith plus model worker** for the first release. The boundaries are explicit enough to split later, but there is no need to begin with many networked microservices.

---

## 7. Verification request flow

```mermaid
sequenceDiagram
    participant A as Applicant
    participant V as Verification API
    participant P as Policy Engine
    participant C as Candidate Retrieval
    participant S as Evidence Scorer
    participant D as Decision Engine
    participant DB as PostgreSQL

    A->>V: Submit title + declared language
    V->>DB: Create idempotent EVALUATING application
    V->>V: Build Title DNA
    V->>P: Check deterministic hard rules

    alt Unambiguous hard-rule violation
        P-->>V: Reject with rule evidence
    else Candidate search required
        par Exact / trigram / token lanes
            V->>C: Lexical query
        and Transliteration / phonetic lane
            V->>C: Phonetic query
        and Multilingual vector lane
            V->>C: Semantic query
        and Combination lane
            V->>C: Segmentation query
        end
        C-->>S: Deduplicated candidate set
        S-->>D: Feature/evidence vectors
        P-->>D: Rule findings
        D-->>V: Decision, probability, reasons
    end

    V->>DB: Persist evidence and reserve conflict buckets
    V-->>A: Result + actionable feedback
```

### 7.1 Processing steps

1. Validate length, encoding, declared language, and request idempotency key.
2. Insert an application in `EVALUATING` state so concurrent requests can see it.
3. Build Title DNA.
4. Apply disallowed-term rules across original, normalized, and transliterated forms.
5. Run candidate retrieval lanes in parallel.
6. Union results by `canonical_title_id`, retaining which lanes found each candidate.
7. Keep a bounded set—normally 100–300 candidates—for exact pairwise scoring.
8. Apply transformation detectors: prefix/suffix, periodicity, word order, containment, combination, and translation.
9. Compute conflict risk and calibrated approval probability.
10. Persist the complete Evidence Ledger.
11. Transactionally assign the application state and conflict reservations.
12. Return structured feedback.

---

## 8. Candidate generation

Candidate generation is deliberately redundant. Missing a conflict at this stage means the reranker can never recover it.

### 8.1 Lane A: exact and canonical retrieval

- B-tree equality on `canonical_full_hash`;
- equality on `skeleton_hash`;
- equality on `periodicity_stripped_hash`;
- equality on sorted-token hash; and
- equality against active-application fingerprints.

These checks are fast and provide the strongest evidence.

### 8.2 Lane B: lexical fuzzy retrieval

Use PostgreSQL `pg_trgm` GiST indexes for nearest-neighbour title retrieval and GIN indexes for token arrays/full-text containment. Retrieve candidates using:

- full-title trigram similarity;
- strict word similarity;
- character 2–5-gram overlap;
- token Jaccard/containment;
- rare-token overlap; and
- prefix/suffix-aware comparisons.

Unlike a BM25-only search, trigram nearest-neighbour search handles short strings and misspellings well. BM25 can be added later through OpenSearch if scale or search complexity warrants it.

### 8.3 Lane C: transliteration and phonetic retrieval

Index more than one key per title:

- native-to-Roman transliteration alternatives;
- Roman-to-probable-native alternatives when the title is Romanized Indic;
- language-conditioned phonetic skeletons;
- token-level phonetic keys; and
- a joined full-title key.

Candidates are found by exact phonetic buckets plus trigram similarity over transliterations and phonetic strings.

### 8.4 Lane D: semantic and translation retrieval

Store a normalized multilingual embedding for each canonical title and use pgvector HNSW to retrieve the nearest neighbours. Recommended baseline: `multilingual-e5-base`, benchmarked against an Indic-specific or fine-tuned alternative on PRGI data.

Semantic evidence is strengthened when:

- concept graph IDs overlap;
- an IndicTrans2 translation aligns closely;
- both embedding and lexical/phonetic lanes agree; or
- a reviewer previously confirmed the equivalence.

Semantic-only candidates should usually enter manual review rather than trigger automatic rejection until language-specific validation demonstrates adequate precision.

### 8.5 Lane E: existing-title combination detector

The naive approach—comparing every pair of existing titles—is quadratic and unnecessary. Use a token trie and dynamic programming:

1. normalize the proposed title without weak glue words;
2. enumerate spans that match whole or distinctive parts of canonical existing titles;
3. compute the best segmentation covering the proposal;
4. require at least two independently registered source titles or one complete title plus a substantial second title fragment;
5. down-weight spans made only of common tokens; and
6. return the source titles and covered token ranges as evidence.

Example:

```text
HINDU INDIAN EXPRESS
└─ HINDU ─┘└─ INDIAN EXPRESS ─┘
   source A       source B
coverage = 100%, distinctive sources = 2 → combination rule
```

To resist “glue-word” bypasses, permit small uncovered spans such as “and,” “new,” or a locality, based on the policy version.

---

## 9. Pairwise evidence scoring

For each candidate pair, compute an evidence vector rather than a single score:

| Feature group | Example features |
|---|---|
| Equality | full, skeleton, sorted-token, periodicity-stripped equality |
| Character | normalized Levenshtein, Damerau-Levenshtein, trigram cosine/Jaccard |
| Token | Jaccard, containment, rare-token overlap, longest common token span |
| Structure | word order, prefix addition, suffix addition, locality insertion |
| Phonetic | best weighted edit score across transliteration lattice, phonetic-token overlap |
| Semantic | embedding cosine, concept overlap, translation alignment |
| Policy | disallowed term, periodicity manipulation, prohibited prefix/suffix |
| Combination | source count, coverage, distinctive-token coverage |
| Context | candidate status, submission time, language confidence |
| Retrieval agreement | count and identity of lanes that independently found the candidate |

### 9.1 Similarity percentage

The UI needs one understandable similarity percentage, but the engine should retain its components.

Define pair conflict similarity as:

```text
S_pair = max(
    S_exact_or_policy,
    F_calibrated(pair_features)
)
```

Where:

- `S_exact_or_policy` is 1.0 for exact-equivalent transformations that policy defines as conflicts;
- `F_calibrated` is an interpretable gradient-boosted model or logistic model trained on reviewer-labeled title pairs; and
- monotonic constraints ensure that stronger equality, containment, phonetic, or semantic evidence cannot reduce conflict risk.

Before enough labeled data exists, use a versioned rule-based feature function and label its output **risk score**, not probability.

### 9.2 Why not a cross-encoder or LLM as the only scorer?

A multilingual cross-encoder can be tested as an additional feature or later reranking stage, but:

- titles are short and context-poor;
- exact policy transformations need deterministic handling;
- an opaque score is difficult to defend in an administrative appeal; and
- model upgrades may change outcomes without an obvious explanation.

A compact model over named evidence features is easier to audit, calibrate, and constrain. An LLM may summarize already-structured evidence for reviewers, but its text must never create a new rule or determine the result.

---

## 10. Policy engine

### 10.1 Versioned rule model

Rules are data, not scattered `if` statements. Each rule contains:

- rule ID and human-readable name;
- effective start/end dates;
- policy source/reference;
- action: reject, review, warn, or score adjustment;
- languages and scripts;
- match scope: whole token, phrase, prefix, suffix, transliteration, or concept;
- exceptions;
- priority;
- approved user-facing explanation template; and
- author, approver, and change history.

Example:

```yaml
id: DISALLOWED_INSTITUTIONAL_TERM
version: 7
action: REJECT
match:
  scope: WHOLE_TOKEN_OR_TRANSLITERATION
  concept_ids: [POLICE, CBI, CID, ARMY]
exceptions: []
reason_code: PRGI-RULE-003
```

### 10.2 Disallowed prefixes and suffixes

Do not reject every title containing a common prefix or suffix. The requirement says these terms matter **when they make a title closely resemble an existing title**. Therefore:

1. remove or tag the configured weak prefix/suffix;
2. compare the remaining core with existing titles;
3. reject or review if the core meets the policy threshold; and
4. show the exact removed term and matching core.

### 10.3 Periodicity manipulation

Maintain a multilingual periodicity lexicon covering daily, weekly, monthly, fortnightly, quarterly, annual, morning/evening variants, transliterations, and inflections.

If:

```text
periodicity_stripped(new_title) == canonical_full(existing_title)
```

or the reverse, trigger a strong deterministic conflict. Fuzzy matching of the stripped forms covers spelling changes combined with periodicity insertion.

### 10.4 Disallowed words

Search:

- original tokens;
- normalized tokens;
- skeleton form for spaced-letter bypasses;
- transliteration alternatives;
- concept graph equivalents; and
- controlled fuzzy variants above a high threshold.

Exact evidence can reject automatically. A fuzzy or semantic-only disallowed-word match should route to review to avoid rejecting an unrelated word that merely resembles “CID,” “Army,” or another short term.

---

## 11. Verification probability and decision policy

### 11.1 Separate three outputs

The system must not conflate:

1. **Maximum conflict similarity** — how closely the strongest candidate resembles the submission.
2. **Policy decision** — reject, manual review, or likely acceptable.
3. **Estimated approval probability** — calibrated from historical reviewer outcomes.

### 11.2 Probability calculation

Once sufficient reason-coded decisions exist:

```text
p_model = calibrated probability of approval from decision features
p_similarity_cap = 1 - max_conflict_similarity

if any hard rejection rule:
    approval_probability = 0
else:
    approval_probability = min(p_model, p_similarity_cap)
```

This directly satisfies the acceptance rule: an 80% maximum conflict similarity caps displayed approval probability at 20%.

For clarity:

```text
display_probability = floor(100 × approval_probability)
```

Also display an uncertainty label. For a new or poorly represented language, say “low confidence—manual review recommended” rather than showing false precision.

### 11.3 Calibration

Train the base model on historical, reason-coded reviewer decisions. Fit sigmoid/Platt calibration for smaller datasets or isotonic calibration once there are enough independent calibration examples. Use chronological holdout data and plot reliability curves.

A displayed 70% should mean that approximately 70% of comparable, non-hard-veto cases were actually approved. Until this is demonstrated, label the value **estimated eligibility score**, not “probability of approval.”

### 11.4 Provisional decision bands

These are safe starting points, not permanent policy:

| Outcome | Condition |
|---|---|
| Reject | Deterministic hard rule or policy-defined equivalent transformation |
| Manual review — high risk | Maximum calibrated conflict similarity ≥ 0.80 |
| Manual review — uncertain | 0.55–0.80, semantic-only conflict, low language confidence, or degraded subsystem |
| Likely acceptable | < 0.55, no hard rule, candidate recall checks healthy |

Thresholds must be selected from PRGI validation data with a higher cost assigned to false acceptance than to manual review.

---

## 12. Concurrent applications and race-free reservation

Every non-terminal application participates in search as soon as it is submitted. Relevant states:

```text
DRAFT → EVALUATING → NEEDS_MODIFICATION
                  ↘ UNDER_REVIEW → RESERVED → APPROVED
                                  ↘ REJECTED / WITHDRAWN / EXPIRED
```

### 12.1 Transactional reservation

Fuzzy uniqueness cannot be protected by one ordinary unique constraint. Use deterministic conflict buckets:

- canonical full hash;
- skeleton hash;
- periodicity-stripped hash;
- sorted distinctive-token hash;
- leading distinctive-token bucket; and
- language-conditioned phonetic prefix buckets.

During finalization:

1. sort the bucket keys;
2. acquire PostgreSQL advisory transaction locks in sorted order;
3. rerun the candidate check against registered and active applications;
4. write the Evidence Ledger and state transition; and
5. commit the reservation atomically.

This prevents two simultaneous near-identical applications from both receiving a positive result. Broad semantic-only collisions remain reviewer-managed because locking a fuzzy vector neighbourhood is neither stable nor practical.

### 12.2 Idempotency

The client supplies an idempotency key. Repeated network requests return the original evaluation rather than creating duplicate applications. A title modification creates a new immutable revision linked to its predecessor.

---

## 13. Data model

```mermaid
erDiagram
    CANONICAL_TITLE ||--o{ TITLE_REGISTRATION : has
    CANONICAL_TITLE ||--o{ TITLE_FINGERPRINT : represented_by
    APPLICATION ||--o{ APPLICATION_REVISION : contains
    APPLICATION_REVISION ||--|| TITLE_FINGERPRINT : evaluated_as
    APPLICATION_REVISION ||--o{ VERIFICATION_RUN : evaluated_by
    VERIFICATION_RUN ||--o{ CANDIDATE_EVIDENCE : produces
    VERIFICATION_RUN ||--o{ RULE_HIT : triggers
    POLICY_RULE ||--o{ RULE_HIT : explains
    MODEL_VERSION ||--o{ VERIFICATION_RUN : scores
    RULESET_VERSION ||--o{ VERIFICATION_RUN : governs

    CANONICAL_TITLE {
        uuid id PK
        text display_title
        text canonical_full
        bytea canonical_hash
        text status
    }
    TITLE_REGISTRATION {
        uuid id PK
        uuid canonical_title_id FK
        text registration_number
        text language
        text periodicity
        text state
        text district
        text source_version
    }
    TITLE_FINGERPRINT {
        uuid id PK
        uuid canonical_title_id FK
        int fingerprint_version
        text skeleton
        text periodicity_stripped
        text[] tokens
        text[] transliterations
        text[] phonetic_keys
        vector embedding
    }
    APPLICATION {
        uuid id PK
        text applicant_id
        text state
        timestamptz created_at
    }
    APPLICATION_REVISION {
        uuid id PK
        uuid application_id FK
        int revision_no
        text submitted_title
        text declared_language
    }
    VERIFICATION_RUN {
        uuid id PK
        uuid revision_id FK
        text decision
        float max_similarity
        float approval_probability
        text model_version
        text ruleset_version
        jsonb timing
    }
    CANDIDATE_EVIDENCE {
        uuid run_id FK
        uuid candidate_id
        float conflict_similarity
        jsonb features
        text[] retrieval_lanes
    }
```

### 13.1 Important indexes

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS vector;

CREATE UNIQUE INDEX canonical_title_hash_idx
    ON canonical_title (canonical_hash);

CREATE INDEX fingerprint_title_trgm_idx
    ON title_fingerprint
    USING gist (canonical_full gist_trgm_ops(siglen=32));

CREATE INDEX fingerprint_periodicity_trgm_idx
    ON title_fingerprint
    USING gist (periodicity_stripped gist_trgm_ops(siglen=32));

CREATE INDEX fingerprint_tokens_gin_idx
    ON title_fingerprint USING gin (tokens);

CREATE INDEX fingerprint_embedding_hnsw_idx
    ON title_fingerprint
    USING hnsw (embedding vector_cosine_ops);

CREATE INDEX active_application_state_idx
    ON application (state)
    WHERE state IN ('EVALUATING', 'UNDER_REVIEW', 'RESERVED');
```

Keep `canonical_title` separate from `title_registration` because the current data contains multiple registration rows for the same normalized title.

---

## 14. API design

### 14.1 Verify a title

```http
POST /api/v1/title-verifications
Idempotency-Key: 7e356e5b-...
```

```json
{
  "title": "Dainik The Hindu Weekly",
  "declaredLanguage": "hi-Latn",
  "applicationId": "optional-existing-application-id"
}
```

### 14.2 Example response

```json
{
  "verificationId": "vrf_01...",
  "decision": "REJECT",
  "approvalProbability": 0,
  "confidence": "HIGH",
  "maximumConflictSimilarity": 0.96,
  "primaryReason": {
    "code": "PERIODICITY_MODIFICATION",
    "message": "Removing the periodicity terms “Dainik” and “Weekly” leaves a title that closely matches an existing registered title."
  },
  "conflicts": [
    {
      "title": "The Hindu",
      "registrationNumber": "redacted-or-authorized-value",
      "similarity": 0.96,
      "evidence": [
        {"type": "PERIODICITY_STRIPPED_MATCH", "score": 1.0},
        {"type": "LEXICAL_SIMILARITY", "score": 0.91},
        {"type": "PHONETIC_SIMILARITY", "score": 0.89}
      ]
    }
  ],
  "modifiableFields": ["title"],
  "rulesetVersion": "2026.08.1",
  "modelVersion": "pair-risk-3.2.0"
}
```

User feedback is generated only from `reason.code`, evidence spans, and approved templates. The interface should highlight conflicting words and allow the user to edit and resubmit as a new revision.

---

## 15. Recommended technology stack and alternatives

### 15.1 Recommended stack

| Layer | Recommended | Reason |
|---|---|---|
| Web UI | Next.js/React + accessible government design system | Fast interactive revision and shared applicant/reviewer components |
| API | Python 3.12+ with FastAPI | Strong NLP ecosystem, typed API, async retrieval |
| Database | PostgreSQL 17/18 | Transactions, audit data, relational truth, mature indexing |
| Lexical search | `pg_trgm`, array/full-text GIN, B-tree hashes | Sufficient and simple at 160k–low millions |
| Vector search | pgvector HNSW | Keeps vector and application state transactionally close |
| Language ID | AI4Bharat IndicLID | Handles native and Romanized forms across Indian languages |
| Transliteration | AI4Bharat IndicXlit | Transformer transliteration across 21 Indic languages |
| Translation | IndicTrans2, secondary/on-demand | Supports all 22 scheduled Indian languages |
| Embeddings | multilingual-e5-base baseline, then PRGI benchmark/fine-tune | Open multilingual retrieval model with manageable serving cost |
| Model inference | ONNX Runtime, INT8 benchmarked per model | Local, optimized CPU/GPU inference |
| Cache/rate limit | Redis, optional | Short-lived derived results only |
| Background work | PostgreSQL outbox + worker | Durable without adding Kafka initially |
| Observability | OpenTelemetry, Prometheus, Grafana, structured logs | End-to-end latency and model-quality monitoring |
| Deployment | Containers; Kubernetes only when operationally justified | Portable across government cloud/on-premises |

### 15.2 Architecture alternatives

| Option | When to choose | Advantages | Trade-offs |
|---|---|---|---|
| **PostgreSQL + pg_trgm + pgvector** — recommended | 160k to a few million titles, moderate QPS | One source of truth, simple backup, transactions, low cost | Less specialized search tuning than OpenSearch |
| OpenSearch hybrid index + PostgreSQL | Sustained high QPS, millions of titles, complex analyzers | BM25, vector, phonetic plugin, hybrid pipelines, horizontal search scaling | Eventual consistency, more infrastructure, reindex operations |
| Qdrant/Milvus + PostgreSQL | Vector workload dominates and grows very large | Specialized ANN operations and scaling | Another datastore; lexical and transactional rules still need separate systems |
| FAISS in-process + PostgreSQL | Hackathon/demo or offline evaluation | Very fast prototype and no service overhead | Updates, filtering, replication, and multi-instance consistency are manual |
| Managed cloud search/embedding APIs | Policy permits external processing and speed-to-market dominates | Low initial operations work | Data sovereignty, recurring cost, vendor dependence, audit/change control |

### 15.3 Explicit replacements for the attached proposal

- Replace mandatory Elasticsearch with PostgreSQL hybrid retrieval initially.
- Replace “modified Double Metaphone” as the primary phonetic solution with IndicLID + IndicXlit + a tested language-conditioned phoneme graph.
- Replace generic SBERT/IndicBERT selection by an empirical bake-off using PRGI title-pair data; start with multilingual E5.
- Replace the fixed weighted matrix by monotonic evidence scoring plus probability calibration.
- Replace synchronous translation-first matching with a curated concept graph and bounded translation lane.
- Replace a purely chronological pipeline with parallel retrieval and strict per-lane deadlines.
- Add transactional pending-application reservations, which the primitive design omits.
- Add model/rule/data versioning and an Evidence Ledger for administrative defensibility.

---

## 16. Performance design

### 16.1 Target latency budget

| Stage | p95 budget |
|---|---:|
| API validation and application insert | 40 ms |
| Title DNA normalization and cached language ID | 120 ms |
| Hard policy rules | 30 ms |
| Parallel lexical/phonetic/vector retrieval | 300 ms |
| Pairwise scoring of bounded candidates | 350 ms |
| Optional short translation/concept expansion | 500 ms |
| Decision, audit persistence, response | 160 ms |
| **Target total with overlap** | **≤ 1,500 ms** |
| Safety margin to SLO | 500 ms |

The lanes overlap, so stage values do not sum directly. Precompute every registered-title fingerprint and embedding. Only the submitted title is processed online.

### 16.2 Performance safeguards

- Keep candidate count bounded per lane and globally.
- Cache Title DNA by `(content_hash, fingerprint_version)`.
- Cache model results, not final decisions across rule versions.
- Use connection pooling and prepared statements.
- Batch embedding during registry ingestion.
- Export and quantize models only after measuring accuracy loss.
- Set a deadline per optional model lane.
- On semantic/translation timeout, return `MANUAL_REVIEW_SYSTEM_DEGRADED`; never automatically pass.
- Maintain a warm model instance and readiness checks.

### 16.3 Scale-out triggers

Move lexical/vector retrieval to OpenSearch or a dedicated vector system only when measured evidence shows one or more of:

- p95 retrieval exceeds its budget after query/index tuning;
- corpus grows beyond a few million fingerprint variants;
- sustained search traffic exceeds PostgreSQL capacity;
- independent search scaling is operationally necessary; or
- analyzer requirements cannot be met safely in PostgreSQL.

---

## 17. Ingestion and index lifecycle

### 17.1 Registry ingestion

1. Load authoritative PRGI export into a staging table.
2. Validate required columns and source checksums.
3. Normalize language, periodicity, state, and district labels through reference tables.
4. Resolve rows into canonical titles without deleting individual registrations.
5. Build Title DNA with a named fingerprint version.
6. Generate embeddings and transliteration alternatives in batches.
7. Run quality checks and publish through a database transaction or blue/green fingerprint version.
8. Record `source_version`, ingestion timestamp, counts, rejects, and checksum.

### 17.2 Reprocessing

When a model or normalizer changes, build new fingerprints side-by-side. Verification runs select a complete, activated version. Do not partially overwrite fingerprints in place.

### 17.3 Data quality queue

Route malformed registrations, missing languages, unexpected scripts, and suspicious duplicates to a stewardship queue. Model scores must not silently “repair” authoritative source data.

---

## 18. Security, privacy, and auditability

- Use government identity/SSO for reviewers and scoped applicant authentication.
- Enforce RBAC: applicant, reviewer, senior reviewer, rule administrator, model auditor, and system administrator.
- Encrypt transport and storage; keep unpublished application data inside approved infrastructure.
- Rate-limit public verification to prevent corpus enumeration.
- Return only fields that the caller is authorized to view.
- Use parameterized SQL and strict request schemas.
- Store append-only decision events and application revisions.
- Sign or checksum periodic audit exports.
- Separate rule authoring from rule approval.
- Record reviewer overrides with a mandatory reason code.
- Never log full applicant PII in model or application logs.
- Maintain model cards, training-data lineage, known limitations, and rollback artifacts.
- Test Unicode confusables, bidirectional controls, zero-width characters, oversized input, and adversarial spacing.

### 18.1 Evidence Ledger

Each verification records:

- exact submitted text;
- Title DNA/fingerprint version;
- corpus snapshot/version;
- policy rule set and thresholds;
- model and embedding versions;
- language hypotheses and confidence;
- all top candidates and retrieval lanes;
- feature values and triggered rules;
- subsystem timeouts or degraded operation;
- generated decision and displayed probability; and
- reviewer action and reason, if overridden.

This makes a decision replayable even after models or rules change.

---

## 19. Evaluation and acceptance testing

### 19.1 Gold dataset

Create a reason-coded pair dataset from:

- historical accepted/rejected applications;
- reviewer-confirmed conflicting and non-conflicting pairs;
- known translation equivalents;
- known permitted similar titles;
- active application collisions; and
- synthetic adversarial variants reviewed by language experts.

Synthetic cases should include spacing, punctuation, homoglyphs, Romanization, edit noise, word reordering, periodicity insertion, weak prefix/suffix insertion, disallowed-term obfuscation, and two-title combinations.

Split data **chronologically and by canonical title family**. A random row split leaks nearly identical titles into training and test sets and overstates accuracy.

### 19.2 Metrics

| Layer | Required metric |
|---|---|
| Candidate generation | Recall@100/300; target ≥ 99.5% on confirmed conflicts |
| Pair classification | Recall and precision by conflict reason |
| Hard rules | 100% on approved deterministic golden cases |
| Probability | Reliability curve, Brier score, expected calibration error |
| Decision | False-accept rate, false-reject rate, manual-review rate |
| Language quality | All metrics by language, script, and Romanized/native form |
| Combination detector | Source-title recall and token-span accuracy |
| Performance | p50/p95/p99 latency and throughput under concurrent load |
| Robustness | Accuracy under generated spelling/format perturbations |

### 19.3 Release gates

- No production auto-rejection until deterministic rule tests and reviewer sign-off pass.
- No semantic-only auto-rejection until language-specific precision meets an approved threshold.
- No “approval probability” label until calibration is validated on a held-out chronological set.
- A new model must shadow the current model before activation.
- Threshold or ruleset changes require replay against the golden dataset.

### 19.4 Test examples

| Submission | Expected primary evidence |
|---|---|
| `Namascar Bharat` vs `Namaskar Bharat` | transliteration/phonetic + edit similarity |
| `Dainik The Hindu` vs `The Hindu` | periodicity-stripped exact match |
| `Hindu Indian Express` | two-source combination coverage |
| `Daily Mirror` vs `Dainik Darpan` | concept graph + semantic/translation evidence |
| `C R I M E Bulletin` | skeleton plus disallowed whole concept |
| `The New City Voice` vs `City Voice` | weak prefix addition + core containment |
| a genuinely unrelated semantic neighbour | no auto-reject; review or pass based on combined evidence |

---

## 20. Monitoring and continuous improvement

### 20.1 Operational monitoring

- request rate, errors, and latency by stage;
- database query latency and index hit rate;
- model queue depth, inference latency, memory, and timeouts;
- candidate counts by lane;
- cache hit rates;
- degraded-mode decisions; and
- reservation lock contention.

### 20.2 Quality monitoring

- reviewer override rate and reason;
- false-positive clusters by rule/language;
- candidate misses discovered in review;
- probability calibration drift;
- language-identification confidence drift;
- percentage of semantic-only flags;
- unknown tokens/concepts requested often; and
- difference between production and shadow-model outcomes.

Reviewer decisions feed a controlled labeling table, not directly into online model weights. Retraining is offline, evaluated, approved, versioned, and reversible.

---

## 21. Delivery roadmap

### Phase 0 — policy and data contract

- Obtain the authoritative full title and historical decision datasets.
- Reconcile 82,339 public rows with the expected 160,000-title corpus.
- Convert guidelines into approved, reason-coded test cases.
- Define what is an automatic rejection versus manual review.

### Phase 1 — deterministic high-value MVP

- PostgreSQL schema and ingestion.
- Title DNA v1.
- Exact, skeleton, trigram, token, prefix/suffix, periodicity, and disallowed-term checks.
- Pending-application indexing and reservation.
- Applicant feedback and reviewer Evidence Ledger.

This phase can already solve many bypasses without deep learning.

### Phase 2 — Indic phonetics and combinations

- IndicLID and IndicXlit integration.
- Language-conditioned phoneme confusion graph.
- Combination trie/dynamic-programming detector.
- Language-specific evaluation with PRGI reviewers.

### Phase 3 — multilingual semantics

- Curated Title Concept Graph.
- Benchmark multilingual E5 and alternatives.
- pgvector HNSW retrieval.
- Bounded IndicTrans2 lane for difficult cases.
- Semantic evidence initially routed to manual review.

### Phase 4 — calibrated probability

- Accumulate reason-coded outcomes.
- Train interpretable pair-risk model.
- Calibrate on independent chronological data.
- Introduce probability label only after reliability approval.

### Phase 5 — scale and optimization

- ONNX optimization/quantization after accuracy tests.
- Load tests and index tuning.
- Shadow OpenSearch bake-off if scale triggers are reached.
- Disaster recovery, security testing, and production readiness review.

---

## 22. Key risks and mitigations

| Risk | Mitigation |
|---|---|
| Historical decisions contain inconsistent policy | Reason-code cleanup, expert adjudication, confidence-weighted training |
| Translation changes a proper name | Use translation as evidence only; preserve transliteration and original text |
| Romanized title language is ambiguous | Keep multiple language hypotheses and route low confidence to review |
| Embedding model misses an Indic language nuance | Curated concept graph, language-specific evaluation, fine-tuning |
| Common words create many false positives | Rare-token weighting, candidate reranking, canonical families |
| Simultaneous submissions race | Early visibility + advisory-lock conflict buckets + transactional recheck |
| Rule changes invalidate old answers | Effective-dated rules and replayable Evidence Ledger |
| Model service outage | Deadline, deterministic lanes, safe manual-review fallback |
| Public endpoint allows registry mining | Authentication, rate limits, minimal conflict disclosure |
| “Probability” is misunderstood as a guarantee | Calibration, uncertainty label, legal disclaimer, decision separation |

---

## 23. Final recommendation

Build the first production release as a **modular verification service backed by PostgreSQL**, not as a collection of loosely coupled AI/search products. Its differentiator should be the **Title DNA + Evidence Ledger** design:

- multiple non-destructive representations make bypasses difficult;
- redundant retrieval lanes protect recall;
- Indic-aware transliteration and phonetics replace English-centric Soundex assumptions;
- the curated semantic bridge makes common cross-language equivalents deterministic;
- model-derived semantics expand recall without silently becoming law;
- hard policy rules remain explicit and versioned;
- pending applications participate immediately and are reserved safely;
- calibrated probability is separated from similarity; and
- every outcome is explainable, replayable, and reviewable.

At 160,000 titles this design is comfortably practical. It also provides a measured path to OpenSearch or a dedicated vector system later without forcing that complexity into the first deployment.

---

## 24. Primary technical references

- PostgreSQL, [`pg_trgm` — trigram similarity and GiST/GIN index support](https://www.postgresql.org/docs/current/pgtrgm.html)
- pgvector, [exact search, HNSW/IVFFlat, filtering, and iterative scans](https://github.com/pgvector/pgvector)
- AI4Bharat, [IndicLID for native-script and Romanized Indian language identification](https://github.com/AI4Bharat/IndicLID)
- AI4Bharat, [IndicXlit transformer transliteration for 21 Indic languages](https://github.com/AI4Bharat/IndicXlit)
- AI4Bharat, [IndicTrans2 translation across all 22 scheduled Indian languages](https://github.com/AI4Bharat/IndicTrans2)
- Microsoft Research, [Multilingual E5 Text Embeddings technical report](https://arxiv.org/abs/2402.05672)
- scikit-learn, [probability calibration, reliability curves, sigmoid and isotonic calibration](https://scikit-learn.org/stable/modules/calibration.html)
- ONNX Runtime, [model quantization guidance](https://onnxruntime.ai/docs/performance/model-optimizations/quantization.html)
- OpenSearch, [hybrid search and score normalization](https://docs.opensearch.org/latest/search-plugins/search-pipelines/search-processors/)
- OpenSearch, [phonetic analysis plugin](https://docs.opensearch.org/latest/analyzers/token-filters/phonetic/)

---

## Appendix A — Reviewer-facing reason codes

| Code | Meaning |
|---|---|
| `EXACT_CANONICAL_MATCH` | Canonical forms are equal |
| `SPACING_OR_PUNCTUATION_BYPASS` | Only separators/formatting distinguish the title |
| `SPELLING_VARIANT` | High character similarity |
| `PHONETIC_VARIANT` | Indic-aware pronunciation match |
| `TRANSLITERATION_EQUIVALENT` | Native/Romanized representations align |
| `TRANSLATION_EQUIVALENT` | Curated or model-assisted cross-language meaning match |
| `WEAK_PREFIX_SUFFIX_ADDITION` | Existing title core with weak added term |
| `PERIODICITY_MODIFICATION` | Existing title plus/minus periodicity |
| `DISALLOWED_TERM` | Prohibited term or approved equivalent detected |
| `COMBINED_EXISTING_TITLES` | Proposal assembled from multiple existing titles |
| `ACTIVE_APPLICATION_CONFLICT` | Conflicts with an earlier non-terminal application |
| `LOW_MODEL_CONFIDENCE` | Language/model uncertainty requires review |
| `SYSTEM_DEGRADED` | Required evidence lane timed out or was unavailable |

## Appendix B — Requirement traceability

| Requirement / acceptance criterion | Architecture mechanism | Verification evidence |
|---|---|---|
| Similar-sounding titles | IndicLID + IndicXlit lattice + language-conditioned phoneme graph | Phonetic golden pairs and Recall@K by language |
| Common prefixes/suffixes | Weak-term tagging and core-title comparison | Prefix/suffix transformation suite |
| Spelling variations | Skeleton, pg_trgm, weighted edit and character n-grams | Adversarial typo test set |
| Similarity percentage | Calibrated pair conflict score with component evidence | Pair classification and score stability tests |
| Disallowed prefixes/suffixes | Effective-dated policy rules with core resemblance condition | 100% deterministic rule tests |
| Disallowed words | Whole-token, skeleton, transliteration, and concept matching | Obfuscation and cross-script golden tests |
| Combined existing titles | Token trie + dynamic-programming coverage detector | Source-title and span accuracy |
| Similar meanings across languages | Curated concept graph + multilingual vectors + optional IndicTrans2 | Expert-labeled cross-language pairs |
| Periodicity modification | Multilingual periodicity lexicon and stripped-title indexes | Exact and fuzzy periodicity transformation tests |
| Approval probability | Held-out calibrated model capped by `1 - max_similarity` | Reliability curve, Brier score, cap invariant |
| Efficient 160k+ search | B-tree/hash, GiST trigram, GIN token, HNSW vector indexes | p95 load test below two seconds |
| Track current applications | Active states indexed immediately and included in all lanes | Concurrent submission integration tests |
| Reject later similar submissions | Conflict buckets, advisory locks, and transactional recheck | Race test with simultaneous near-duplicates |
| Clear user feedback | Structured Evidence Ledger and approved reason templates | UX and accessibility acceptance tests |
| Modify and resubmit | Immutable linked application revisions | Revision-history integration tests |
| Multiple concurrent requests | Stateless API replicas, bounded candidates, pooled database access | Throughput and soak tests |
| Robust edge-case handling | Non-destructive Unicode normalization and degraded-mode review | Unicode/adversarial/failure-injection suite |
| Increasing scale | Measured OpenSearch/vector-store migration triggers | Capacity tests and quarterly growth review |

## Appendix C — Definition of done

- [ ] Authoritative 160,000+ record source reconciled and versioned.
- [ ] Approved policy glossary and reason codes loaded.
- [ ] All registered and active-application fingerprints indexed.
- [ ] Candidate Recall@300 ≥ 99.5% on confirmed conflict pairs.
- [ ] Deterministic golden-rule suite passes 100%.
- [ ] p95 interactive verification is below 2 seconds at target concurrency.
- [ ] Concurrent near-duplicate submissions cannot both reserve.
- [ ] Every result provides candidate-level structured evidence.
- [ ] Reviewer overrides are audited and reason-coded.
- [ ] Probability is calibrated or explicitly labeled as an eligibility score.
- [ ] Language-specific quality dashboard is operational.
- [ ] Model, rule, and corpus rollback procedures are tested.
- [ ] Security, accessibility, backup, recovery, and load tests are complete.
