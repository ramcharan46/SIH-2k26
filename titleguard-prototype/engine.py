from __future__ import annotations

import csv
import heapq
import re
import threading
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable, Sequence


ZERO_WIDTH_AND_BIDI = {
    "\u200b",
    "\u200c",
    "\u200d",
    "\u200e",
    "\u200f",
    "\u202a",
    "\u202b",
    "\u202c",
    "\u202d",
    "\u202e",
    "\u2066",
    "\u2067",
    "\u2068",
    "\u2069",
    "\ufeff",
}

PERIODICITY_TERMS = {
    "annual",
    "annually",
    "biannual",
    "bimonthly",
    "daily",
    "dainik",
    "din",
    "evening",
    "fortnightly",
    "halfyearly",
    "masik",
    "monthly",
    "pakshik",
    "quarterly",
    "sandhya",
    "saptahik",
    "trisaptahik",
    "weekly",
    "yearly",
}

DISALLOWED_PREFIXES = PERIODICITY_TERMS | {
    "a",
    "an",
    "aaj",
    "city",
    "india",
    "indian",
    "national",
    "rashtriya",
    "samachar",
    "state",
    "the",
    "today",
}

DISALLOWED_SUFFIXES = PERIODICITY_TERMS | {
    "bulletin",
    "city",
    "diary",
    "express",
    "india",
    "khabar",
    "news",
    "samachar",
    "state",
    "times",
    "today",
    "varta",
    "warta",
}

WEAK_EDGE_TERMS = DISALLOWED_PREFIXES | DISALLOWED_SUFFIXES | {
    "and",
    "language",
    "of",
}

GENERIC_SINGLE_WORDS = {
    "batkahi",
    "chronology",
    "crossroads",
    "darpan",
    "herald",
    "inspire",
    "katha",
    "khulasa",
    "malar",
    "manthan",
    "mukhi",
    "nukkad",
    "rahasya",
    "success",
}

DISALLOWED_TERMS = {
    "army": "Names of defence or enforcement establishments are restricted.",
    "bureau": "Names suggesting an enforcement or government agency are restricted.",
    "cbi": "Names of regulatory or enforcement agencies are restricted.",
    "cid": "Names of regulatory or enforcement agencies are restricted.",
    "commission": "Names suggesting a regulatory authority require specific authorization.",
    "corruption": "Titles with negative or potentially misleading connotations are restricted.",
    "crime": "Titles with negative or potentially misleading connotations are restricted.",
    "defence": "Names of defence establishments are restricted.",
    "government": "Titles suggesting an association with government are restricted.",
    "investigation department": "Names of regulatory or enforcement agencies are restricted.",
    "parliament": "Titles suggesting an association with a constitutional body are restricted.",
    "police": "Names of regulatory or enforcement agencies are restricted.",
    "rebel": "This term is restricted under the title-admissibility guidelines.",
    "rebellion": "This term is restricted under the title-admissibility guidelines.",
    "sarkar": "Titles suggesting an association with government are restricted.",
    "vigilance": "Names of regulatory or enforcement agencies are restricted.",
}

# Deterministic bridge for high-value concepts. Production should use a
# reviewer-managed multilingual concept graph and Indic models.
CONCEPT_GROUPS = {
    "daily": {"daily", "dainik", "pratidin", "rozana", "dinamalar"},
    "evening": {"evening", "sandhya", "saanjh", "sayankal"},
    "india": {"india", "bharat", "bharatham", "hindustan"},
    "mirror": {"mirror", "darpan", "kannadi", "adarsa", "aina"},
    "news": {"news", "samachar", "khabar", "varta", "warta", "seithi", "varthe"},
    "today": {"today", "aaj", "innu", "indru"},
    "voice": {"voice", "awaz", "awaaz", "vani", "dhwani"},
    "people": {"people", "jan", "janta", "praja", "makkal"},
    "light": {"light", "jyoti", "deep", "prakash", "velicham"},
}

CONCEPT_LOOKUP = {
    term: concept for concept, terms in CONCEPT_GROUPS.items() for term in terms
}

ROMAN_REPLACEMENTS = (
    ("tch", "c"),
    ("sch", "s"),
    ("sh", "s"),
    ("ch", "c"),
    ("kh", "k"),
    ("gh", "g"),
    ("ph", "f"),
    ("bh", "b"),
    ("th", "t"),
    ("dh", "d"),
    ("zh", "j"),
    ("aa", "a"),
    ("ee", "i"),
    ("ii", "i"),
    ("oo", "u"),
    ("ou", "u"),
    ("au", "o"),
    ("ck", "k"),
    ("qu", "k"),
)


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "").casefold()
    value = "".join(ch for ch in value if ch not in ZERO_WIDTH_AND_BIDI)
    value = value.replace("&", " and ")
    chars: list[str] = []
    for ch in value:
        if ch.isalnum():
            chars.append(ch)
        else:
            chars.append(" ")
    return " ".join("".join(chars).split())


def skeleton_text(value: str) -> str:
    return "".join(ch for ch in normalize_text(value) if ch.isalnum())


def strip_periodicity(value: str) -> str:
    tokens = normalize_text(value).split()
    return " ".join(token for token in tokens if token not in PERIODICITY_TERMS)


def strip_weak_edges(value: str) -> str:
    tokens = normalize_text(value).split()
    start = 0
    end = len(tokens)
    while start < end and tokens[start] in WEAK_EDGE_TERMS:
        start += 1
    while end > start and tokens[end - 1] in WEAK_EDGE_TERMS:
        end -= 1
    return " ".join(tokens[start:end])


def edge_modifiers(value: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return weak terms added to the beginning and end of a title."""
    tokens = normalize_text(value).split()
    prefix: list[str] = []
    suffix: list[str] = []
    start = 0
    end = len(tokens)
    while start < end and tokens[start] in DISALLOWED_PREFIXES:
        prefix.append(tokens[start])
        start += 1
    while end > start and tokens[end - 1] in DISALLOWED_SUFFIXES:
        end -= 1
        suffix.append(tokens[end])
    suffix.reverse()
    return tuple(prefix), tuple(suffix)


def phonetic_key(value: str) -> str:
    text = normalize_text(value)
    if not text:
        return ""
    text = f" {text} "
    for source, target in ROMAN_REPLACEMENTS:
        text = text.replace(source, target)
    text = text.replace("v", "b").replace("w", "b")
    text = text.replace("q", "k").replace("x", "ks").replace("z", "j")
    compact = "".join(ch for ch in text if "a" <= ch <= "z" or ch == " ")
    encoded_words: list[str] = []
    for word in compact.split():
        if not word:
            continue
        first = word[0]
        tail = "".join(ch for ch in word[1:] if ch not in "aeiouy")
        candidate = first + tail
        candidate = re.sub(r"(.)\1+", r"\1", candidate)
        encoded_words.append(candidate)
    return " ".join(encoded_words)


def concept_tokens(value: str) -> tuple[str, ...]:
    return tuple(
        CONCEPT_LOOKUP[token]
        for token in normalize_text(value).split()
        if token in CONCEPT_LOOKUP
    )


def trigrams(value: str) -> frozenset[str]:
    compact = f"  {normalize_text(value)}  "
    if len(compact) < 3:
        return frozenset({compact})
    return frozenset(compact[index : index + 3] for index in range(len(compact) - 2))


def ratio(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right, autojunk=False).ratio()


def set_similarity(left: set[str] | frozenset[str], right: set[str] | frozenset[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def containment(left: set[str] | frozenset[str], right: set[str] | frozenset[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / min(len(left), len(right))


@dataclass(slots=True)
class TitleRecord:
    id: int
    title: str
    registration_number: str = ""
    language: str = ""
    periodicity: str = ""
    owner: str = ""
    state: str = ""
    district: str = ""
    source: str = "registered"
    status: str = "REGISTERED"
    normalized: str = field(init=False)
    skeleton: str = field(init=False)
    periodicity_stripped: str = field(init=False)
    weak_edge_stripped: str = field(init=False)
    tokens: tuple[str, ...] = field(init=False)
    token_set: frozenset[str] = field(init=False)
    phonetic: str = field(init=False)
    concepts: tuple[str, ...] = field(init=False)
    concept_set: frozenset[str] = field(init=False)
    grams: frozenset[str] = field(init=False)

    def __post_init__(self) -> None:
        self.normalized = normalize_text(self.title)
        self.skeleton = skeleton_text(self.title)
        self.periodicity_stripped = strip_periodicity(self.title)
        self.weak_edge_stripped = strip_weak_edges(self.title)
        self.tokens = tuple(self.normalized.split())
        self.token_set = frozenset(self.tokens)
        self.phonetic = phonetic_key(self.title)
        self.concepts = concept_tokens(self.title)
        self.concept_set = frozenset(self.concepts)
        self.grams = trigrams(self.title)


@dataclass(slots=True)
class MatchEvidence:
    record: TitleRecord
    raw_similarity: float
    lexical: float
    phonetic: float
    semantic: float
    token_overlap: float
    evidence: list[str]

    def as_dict(self) -> dict:
        return {
            "title": self.record.title,
            "registration_number": self.record.registration_number,
            "language": self.record.language,
            "periodicity": self.record.periodicity,
            "state": self.record.state,
            "district": self.record.district,
            "source": self.record.source,
            "status": self.record.status,
            "similarity": round(self.raw_similarity * 100, 1),
            "scores": {
                "lexical": round(self.lexical * 100, 1),
                "phonetic": round(self.phonetic * 100, 1),
                "semantic": round(self.semantic * 100, 1),
                "token_overlap": round(self.token_overlap * 100, 1),
            },
            "evidence": self.evidence,
        }


class VerificationEngine:
    def __init__(self, records: Sequence[TitleRecord]) -> None:
        self.records = list(records)
        self._lock = threading.RLock()
        self.exact_index: dict[str, list[int]] = defaultdict(list)
        self.skeleton_index: dict[str, list[int]] = defaultdict(list)
        self.periodicity_index: dict[str, list[int]] = defaultdict(list)
        self.core_index: dict[str, list[int]] = defaultdict(list)
        self.phonetic_index: dict[str, list[int]] = defaultdict(list)
        self.token_index: dict[str, list[int]] = defaultdict(list)
        self.concept_index: dict[str, list[int]] = defaultdict(list)
        self.trigram_index: dict[str, list[int]] = defaultdict(list)
        self._build_indexes()

    @classmethod
    def from_csv(cls, csv_path: Path) -> "VerificationEngine":
        records: list[TitleRecord] = []
        with csv_path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                title = (row.get("Title") or "").strip()
                if not title:
                    continue
                records.append(
                    TitleRecord(
                        id=len(records),
                        title=title,
                        registration_number=(row.get("Registration Number") or "").strip(),
                        language=(row.get("Language") or "").strip(),
                        periodicity=(row.get("Periodicity") or "").strip(),
                        owner=(row.get("Owner") or "").strip(),
                        state=(row.get("Publication State") or "").strip(),
                        district=(row.get("Publication District") or "").strip(),
                    )
                )
        return cls(records)

    def _build_indexes(self) -> None:
        for record in self.records:
            record_id = record.id
            self.exact_index[record.normalized].append(record_id)
            self.skeleton_index[record.skeleton].append(record_id)
            if record.periodicity_stripped:
                self.periodicity_index[record.periodicity_stripped].append(record_id)
            if record.weak_edge_stripped:
                self.core_index[record.weak_edge_stripped].append(record_id)
            if record.phonetic:
                self.phonetic_index[record.phonetic].append(record_id)
            for token in record.token_set:
                self.token_index[token].append(record_id)
            for concept in record.concept_set:
                self.concept_index[concept].append(record_id)
            for gram in record.grams:
                self.trigram_index[gram].append(record_id)

    @property
    def title_count(self) -> int:
        return len(self.records)

    def _check_rules(self, original: str, normalized: str) -> list[dict]:
        hits: list[dict] = []
        tokens = set(normalized.split())
        compact_single_letters = "".join(token for token in normalized.split() if len(token) == 1)

        for term, explanation in DISALLOWED_TERMS.items():
            normalized_term = normalize_text(term)
            term_hit = (
                normalized_term in tokens
                if " " not in normalized_term
                else f" {normalized_term} " in f" {normalized} "
            )
            if normalized_term in {"cbi", "cid"} and compact_single_letters == normalized_term:
                term_hit = True
            if term_hit:
                hits.append(
                    {
                        "code": "DISALLOWED_TERM",
                        "label": f"Restricted term: {term.upper() if len(term) <= 3 else term.title()}",
                        "detail": explanation,
                        "severity": "reject",
                    }
                )

        if len(normalized.split()) == 1 and normalized in GENERIC_SINGLE_WORDS:
            hits.append(
                {
                    "code": "GENERIC_SINGLE_WORD",
                    "label": "Generic single-word title",
                    "detail": "The current guidelines prefer distinct, meaningful multi-word titles.",
                    "severity": "reject",
                }
            )

        symbol_names = []
        for character in original:
            category = unicodedata.category(character)
            if category.startswith("S") or character in {"+", "*", "=", "<", ">"}:
                symbol_names.append(unicodedata.name(character, character))
        if symbol_names:
            hits.append(
                {
                    "code": "NON_TEXT_SYMBOL",
                    "label": "Non-text symbol detected",
                    "detail": f"Remove symbols such as {', '.join(symbol_names[:3]).lower()}.",
                    "severity": "reject",
                }
            )
        return hits

    def _candidate_ids(self, query: TitleRecord, limit: int = 650) -> list[int]:
        candidates: set[int] = set()
        candidates.update(self.exact_index.get(query.normalized, ()))
        candidates.update(self.skeleton_index.get(query.skeleton, ()))
        candidates.update(self.periodicity_index.get(query.periodicity_stripped, ()))
        candidates.update(self.core_index.get(query.weak_edge_stripped, ()))
        candidates.update(self.phonetic_index.get(query.phonetic, ()))

        token_votes: Counter[int] = Counter()
        for token in query.token_set:
            postings = self.token_index.get(token, ())
            for record_id in postings:
                token_votes[record_id] += 3
        candidates.update(record_id for record_id, _ in token_votes.most_common(240))

        concept_votes: Counter[int] = Counter()
        for concept in query.concept_set:
            postings = self.concept_index.get(concept, ())
            # Very broad concepts stay useful but cannot monopolize retrieval.
            if len(postings) > 9_000:
                continue
            for record_id in postings:
                concept_votes[record_id] += 2
        candidates.update(record_id for record_id, _ in concept_votes.most_common(160))

        trigram_votes: Counter[int] = Counter()
        for gram in query.grams:
            postings = self.trigram_index.get(gram, ())
            if len(postings) > 5_000:
                continue
            for record_id in postings:
                trigram_votes[record_id] += 1
        candidates.update(record_id for record_id, _ in trigram_votes.most_common(420))

        if len(candidates) > limit:
            ranked = heapq.nlargest(
                limit,
                candidates,
                key=lambda record_id: (
                    trigram_votes[record_id]
                    + token_votes[record_id]
                    + concept_votes[record_id]
                ),
            )
            return ranked
        return list(candidates)

    def _score_pair(self, query: TitleRecord, candidate: TitleRecord) -> MatchEvidence:
        evidence: list[str] = []
        char_score = ratio(query.normalized, candidate.normalized)
        trigram_score = set_similarity(query.grams, candidate.grams)
        lexical = max(char_score, trigram_score)

        token_jaccard = set_similarity(query.token_set, candidate.token_set)
        token_containment = containment(query.token_set, candidate.token_set)
        token_score = max(token_jaccard, token_containment)
        order_score = SequenceMatcher(
            None, query.tokens, candidate.tokens, autojunk=False
        ).ratio()
        phonetic_score = ratio(query.phonetic, candidate.phonetic)
        shared_concepts = len(query.concept_set & candidate.concept_set)
        concept_score = (
            shared_concepts / max(len(query.tokens), len(candidate.tokens))
            if shared_concepts
            else 0.0
        )

        structure_score = (
            (0.50 * lexical)
            + (0.30 * token_score)
            + (0.20 * order_score)
        )
        phonetic_combined = (0.68 * phonetic_score) + (0.32 * lexical)
        semantic_combined = (0.72 * concept_score) + (0.28 * lexical)
        final_score = max(structure_score, phonetic_combined, semantic_combined)

        if query.normalized == candidate.normalized:
            final_score = 1.0
            evidence.append("Exact canonical title match")
        elif query.skeleton and query.skeleton == candidate.skeleton:
            final_score = max(final_score, 0.985)
            evidence.append("Only spacing or punctuation is different")

        if (
            query.periodicity_stripped
            and query.periodicity_stripped == candidate.normalized
            and query.normalized != candidate.normalized
        ) or (
            candidate.periodicity_stripped
            and candidate.periodicity_stripped == query.normalized
            and query.normalized != candidate.normalized
        ):
            final_score = max(final_score, 0.97)
            evidence.append("Existing title with periodicity added or removed")

        if (
            query.weak_edge_stripped
            and query.weak_edge_stripped == candidate.weak_edge_stripped
            and query.normalized != candidate.normalized
        ):
            final_score = max(final_score, 0.94)
            evidence.append("Core title matches after weak prefix/suffix removal")

        if char_score >= 0.82 and query.normalized != candidate.normalized:
            evidence.append("Strong spelling similarity")
        if phonetic_score >= 0.84 and query.phonetic != candidate.phonetic:
            evidence.append("Strong phonetic similarity")
        elif phonetic_score >= 0.92:
            evidence.append("Matching phonetic fingerprint")
        if token_containment >= 0.8 and query.normalized != candidate.normalized:
            evidence.append("Most significant words overlap")
        if concept_score >= 0.8 and query.normalized != candidate.normalized:
            evidence.append("Equivalent multilingual concepts detected")
            if (
                len(query.concept_set) >= 2
                and query.concept_set == candidate.concept_set
            ):
                final_score = max(final_score, 0.93)
        if candidate.source == "application":
            evidence.append("Conflicts with an active application")

        if not evidence:
            strongest = max(
                (
                    ("Spelling pattern overlap", lexical),
                    ("Phonetic pattern overlap", phonetic_score),
                    ("Word/concept overlap", max(token_score, concept_score)),
                ),
                key=lambda item: item[1],
            )
            evidence.append(strongest[0])

        return MatchEvidence(
            record=candidate,
            raw_similarity=min(1.0, final_score),
            lexical=lexical,
            phonetic=phonetic_score,
            semantic=concept_score,
            token_overlap=token_score,
            evidence=evidence,
        )

    def _combination_sources(self, query: TitleRecord) -> list[TitleRecord]:
        tokens = list(query.tokens)
        if len(tokens) < 3:
            return []
        best: list[TitleRecord] = []
        for split_at in range(1, len(tokens)):
            left = " ".join(tokens[:split_at])
            right = " ".join(tokens[split_at:])
            left_ids = self.exact_index.get(left) or self.core_index.get(left) or []
            right_ids = self.exact_index.get(right) or self.core_index.get(right) or []
            if left_ids and right_ids:
                left_record = self.records[left_ids[0]]
                right_record = self.records[right_ids[0]]
                if left_record.normalized != right_record.normalized:
                    best = [left_record, right_record]
                    break
        return best

    def verify(
        self,
        title: str,
        *,
        language: str = "Auto-detect",
        state: str = "",
        periodicity: str = "",
        active_applications: Iterable[dict] = (),
        match_limit: int = 6,
    ) -> dict:
        started = time.perf_counter()
        title = (title or "").strip()
        if not title:
            raise ValueError("Enter a title to verify.")
        if len(title) > 180:
            raise ValueError("Keep the proposed title within 180 characters.")

        query = TitleRecord(
            id=-1,
            title=title,
            language=language,
            state=state,
            periodicity=periodicity,
            source="submission",
            status="EVALUATING",
        )
        if not query.normalized:
            raise ValueError("The title must contain letters or numbers.")

        rule_hits = self._check_rules(title, query.normalized)
        candidate_ids = self._candidate_ids(query)
        scored = [self._score_pair(query, self.records[record_id]) for record_id in candidate_ids]

        next_pending_id = -2
        for application in active_applications:
            pending_title = str(application.get("title") or "").strip()
            if not pending_title:
                continue
            pending_record = TitleRecord(
                id=next_pending_id,
                title=pending_title,
                registration_number=str(application.get("application_id") or ""),
                language=str(application.get("language") or ""),
                periodicity=str(application.get("periodicity") or ""),
                state=str(application.get("state") or ""),
                source="application",
                status=str(application.get("status") or "PENDING"),
            )
            next_pending_id -= 1
            evidence = self._score_pair(query, pending_record)
            if evidence.raw_similarity >= 0.48:
                scored.append(evidence)

        scored.sort(key=lambda item: item.raw_similarity, reverse=True)
        deduplicated: list[MatchEvidence] = []
        seen: set[tuple[str, str]] = set()
        for item in scored:
            key = (
                item.record.normalized,
                item.record.source,
            )
            if key in seen:
                continue
            seen.add(key)
            deduplicated.append(item)
            if len(deduplicated) >= match_limit:
                break

        combination_sources = self._combination_sources(query)
        if combination_sources:
            rule_hits.append(
                {
                    "code": "COMBINED_EXISTING_TITLES",
                    "label": "Combination of existing titles",
                    "detail": "The proposal can be segmented into "
                    + " + ".join(f"“{record.title}”" for record in combination_sources)
                    + ".",
                    "severity": "reject",
                }
            )

        periodicity_match = next(
            (
                item
                for item in deduplicated
                if "Existing title with periodicity added or removed" in item.evidence
            ),
            None,
        )
        if periodicity_match:
            rule_hits.append(
                {
                    "code": "PERIODICITY_MODIFICATION",
                    "label": "Periodicity-only modification",
                    "detail": (
                        f"Adding or removing daily, weekly, monthly or another frequency "
                        f"does not make this distinct from “{periodicity_match.record.title}”."
                    ),
                    "severity": "reject",
                }
            )

        weak_edge_match = next(
            (
                item
                for item in deduplicated
                if "Core title matches after weak prefix/suffix removal" in item.evidence
            ),
            None,
        )
        if weak_edge_match and not periodicity_match:
            prefixes, suffixes = edge_modifiers(title)
            modifiers = list(prefixes + suffixes)
            modifier_text = ", ".join(f"“{term}”" for term in modifiers)
            detail = (
                f"Removing {modifier_text} leaves the existing core title "
                f"“{weak_edge_match.record.title}”."
                if modifiers
                else (
                    f"The distinctive core remains the same as "
                    f"“{weak_edge_match.record.title}” after weak edge words are ignored."
                )
            )
            rule_hits.append(
                {
                    "code": "WEAK_PREFIX_SUFFIX",
                    "label": "Prefix or suffix does not create uniqueness",
                    "detail": detail,
                    "severity": "reject",
                }
            )

        multilingual_match = next(
            (
                item
                for item in deduplicated
                if "Equivalent multilingual concepts detected" in item.evidence
                and item.raw_similarity >= 0.88
            ),
            None,
        )
        if multilingual_match:
            rule_hits.append(
                {
                    "code": "MULTILINGUAL_EQUIVALENCE",
                    "label": "Equivalent meaning in another language",
                    "detail": (
                        f"The translated concepts closely match "
                        f"“{multilingual_match.record.title}”."
                    ),
                    "severity": "reject",
                }
            )

        maximum_similarity = deduplicated[0].raw_similarity if deduplicated else 0.0
        active_conflict = any(
            item.record.source == "application" and item.raw_similarity >= 0.80
            for item in deduplicated
        )
        if active_conflict:
            rule_hits.append(
                {
                    "code": "ACTIVE_APPLICATION_CONFLICT",
                    "label": "Earlier active application found",
                    "detail": "A sufficiently similar pending application was submitted earlier.",
                    "severity": "reject",
                }
            )

        hard_reject = any(hit["severity"] == "reject" for hit in rule_hits)

        if hard_reject or maximum_similarity >= 0.88:
            decision = "REJECT"
        elif maximum_similarity >= 0.70 or active_conflict:
            decision = "MANUAL_REVIEW"
        else:
            decision = "LIKELY_ACCEPTABLE"

        if hard_reject:
            probability = 0
        else:
            probability = max(0, min(95, int((1.0 - maximum_similarity) * 100)))

        primary_reason = self._primary_reason(
            decision, rule_hits, deduplicated, maximum_similarity
        )
        suggestions = self._suggestions(decision, rule_hits, deduplicated)
        elapsed_ms = (time.perf_counter() - started) * 1000

        return {
            "title": title,
            "normalized_title": query.normalized,
            "decision": decision,
            "approval_probability": probability,
            "maximum_similarity": round(maximum_similarity * 100, 1),
            "confidence": self._confidence(rule_hits, deduplicated),
            "primary_reason": primary_reason,
            "rule_hits": rule_hits,
            "matches": [item.as_dict() for item in deduplicated],
            "suggestions": suggestions,
            "combination_sources": [
                {
                    "title": record.title,
                    "registration_number": record.registration_number,
                }
                for record in combination_sources
            ],
            "processing_ms": round(elapsed_ms, 1),
            "corpus_size": self.title_count,
            "method_note": (
                "Prototype score from deterministic lexical, phonetic, structural "
                "and curated multilingual evidence. It is not a final PRGI decision."
            ),
        }

    @staticmethod
    def _confidence(
        rule_hits: Sequence[dict], matches: Sequence[MatchEvidence]
    ) -> str:
        if any(hit["severity"] == "reject" for hit in rule_hits):
            return "HIGH"
        if matches and matches[0].raw_similarity >= 0.86:
            return "HIGH"
        if matches and matches[0].raw_similarity >= 0.60:
            return "MEDIUM"
        return "MEDIUM"

    @staticmethod
    def _primary_reason(
        decision: str,
        rule_hits: Sequence[dict],
        matches: Sequence[MatchEvidence],
        maximum_similarity: float,
    ) -> dict:
        if rule_hits:
            first = next(
                (hit for hit in rule_hits if hit["severity"] == "reject"),
                rule_hits[0],
            )
            return {
                "code": first["code"],
                "title": first["label"],
                "detail": first["detail"],
            }
        if matches and decision == "REJECT":
            return {
                "code": "HIGH_SIMILARITY",
                "title": "Too close to an existing title",
                "detail": (
                    f"“{matches[0].record.title}” has "
                    f"{maximum_similarity * 100:.1f}% conflict similarity."
                ),
            }
        if matches and decision == "MANUAL_REVIEW":
            return {
                "code": "REVIEW_SIMILARITY",
                "title": "A reviewer should inspect this title",
                "detail": (
                    f"The closest result is “{matches[0].record.title}” at "
                    f"{maximum_similarity * 100:.1f}% similarity."
                ),
            }
        return {
            "code": "NO_STRONG_CONFLICT",
            "title": "No strong conflict found",
            "detail": "No hard rule or high-similarity registered title was detected.",
        }

    @staticmethod
    def _suggestions(
        decision: str,
        rule_hits: Sequence[dict],
        matches: Sequence[MatchEvidence],
    ) -> list[str]:
        suggestions: list[str] = []
        if any(hit["code"] == "DISALLOWED_TERM" for hit in rule_hits):
            suggestions.append("Remove the restricted term and use a neutral, descriptive phrase.")
        if any(hit["code"] == "GENERIC_SINGLE_WORD" for hit in rule_hits):
            suggestions.append("Combine two distinctive and meaningful words.")
        if any(hit["code"] == "COMBINED_EXISTING_TITLES" for hit in rule_hits):
            suggestions.append("Create a new title rather than joining parts of existing titles.")
        if any(hit["code"] == "PERIODICITY_MODIFICATION" for hit in rule_hits):
            suggestions.append("Change the core title; changing only its publication frequency is insufficient.")
        if any(hit["code"] == "WEAK_PREFIX_SUFFIX" for hit in rule_hits):
            suggestions.append("Replace the distinctive core words instead of adding a common edge word.")
        if any(hit["code"] == "MULTILINGUAL_EQUIVALENCE" for hit in rule_hits):
            suggestions.append("Choose concepts with a different meaning, not only a different language.")
        if any(hit["code"] == "ACTIVE_APPLICATION_CONFLICT" for hit in rule_hits):
            suggestions.append("Use a different core title because an earlier application has priority.")
        if matches and matches[0].raw_similarity >= 0.60:
            suggestions.append(
                "Change the distinctive core words—not only the city, language or periodicity."
            )
        if decision == "LIKELY_ACCEPTABLE":
            suggestions.append("Submit for official verification; this pre-check is advisory.")
        if not suggestions:
            suggestions.append("Try a more distinctive combination of meaningful words.")
        return suggestions
