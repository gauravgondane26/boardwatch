"""Seniority leveling catalog (D-246).

Structurally mirrors `eligibility/catalog.py` and `extract/taxonomy.py`: a bundled YAML with a
`{config_dir}` override that wins, closed vocabularies that raise rather than bucket, and a
content digest so a run's manifest can name the catalog it ran under.

The catalog is UNCACHED on purpose, for the same reason its two siblings are: an override may
appear between calls. Callers load it ONCE per rank and pass the result into the loop —
`role_verdict` is tuned to 0.30s over 19,262 postings, so a per-row load is a real regression.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal

import yaml

from boardwatch.core.yamlio import load_bundled

LEVELING_VERSION = 1

SeniorityBand = Literal["entry", "mid", "senior", "staff_plus"]

_BANDS: frozenset[str] = frozenset({"entry", "mid", "senior", "staff_plus"})
_GRAMMAR_KINDS: frozenset[str] = frozenset({"self_describing", "ambiguous"})
# Closed vocabulary of grammar NAMES. `seniority_gate` owns the matching regex for each
# and asserts at import that it covers exactly this set, so the catalog can never declare
# a grammar nothing can match -- which would be declared data that silently does nothing.
KNOWN_GRAMMARS: frozenset[str] = frozenset(
    {"level_n", "l_prefix", "e_prefix", "ic_prefix", "t_prefix"}
)
# YAML 1.1 turns these into bools when unquoted, which would silently become a token.
_YAML_BOOLISH = "unquoted no/yes/on/off/true/false are YAML booleans"


class LevelingError(ValueError):
    """A schema or vocabulary error, message naming the offending value."""


@dataclass(frozen=True)
class LevelScheme:
    name: str
    grammar: str
    levels: Mapping[str, SeniorityBand]


@dataclass(frozen=True)
class FieldTier:
    words: Mapping[str, SeniorityBand]
    roman: Mapping[str, SeniorityBand]
    entry_markers: tuple[str, ...] = ()
    # Read only when no word, level or numeral decided the band (`parse_seniority` step 5).
    floor_words: Mapping[str, SeniorityBand] = field(default_factory=dict)
    entry_body_markers: tuple[str, ...] = ()
    entry_body_exclusions: tuple[str, ...] = ()
    entry_marker_vetoes: tuple[str, ...] = ()

    def has_entry_veto(self, title: str) -> bool:
        """Whether `title` names a role no entry marker may lift — an internship is a student
        role, and its "graduate" or "expected graduation date" does not make it a new-grad one."""
        return _has_phrase(_spaced(title), self.entry_marker_vetoes)

    def has_entry_marker(self, title: str) -> bool:
        """Whether `title` states it is entry-level in one of this field's marker phrases."""
        return _has_phrase(_spaced(title), self.entry_markers)

    def has_entry_body_marker(self, body: str) -> bool:
        """Whether a sentence of `body` states the role is entry-level in one of this field's
        body phrases, and that same sentence names none of the exclusions — "0-2 years for
        junior, 5+ for senior" is a posting hiring across levels, not an entry-level one."""
        # Whole-body screen first: most JDs carry no marker at all, and the ranker scans ~20k.
        return _has_phrase(_spaced(body), self.entry_body_markers) and any(
            _has_phrase(spaced, self.entry_body_markers)
            and not _has_phrase(spaced, self.entry_body_exclusions)
            for spaced in map(_spaced, _SENTENCE_BREAK.split(body))
        )


# A sentence ends at a line break (a bullet list is lines), or at `.`, `!` or `?` followed by
# whitespace and a capital — but not after a one- or two-letter word, so "U.S.", "e.g." and
# "Dr." do not cut a sentence from its own exclusion. Not at `;`: "0-2 years for junior; 5+ for
# senior" is one statement, and its exclusion must see both halves.
_SENTENCE_BREAK = re.compile(r"\n+|(?<!\b[^\W\d_])(?<!\b[^\W\d_]{2})[.!?]+(?=\s+[A-Z])")


# Chained `str.replace`, not `str.translate`: translate is ~75x slower over the JD bodies.
_DASHES = "-\u2010\u2011\u2012\u2013\u2014\u2015"
# A markdown escape, `\X` — the job-apps lane ships markdown-escaped bodies ("0\-2 years").
_ESCAPE = re.compile(r"\\(.)")


def _spaced(text: str) -> str:
    """`text` casefolded, markdown-unescaped, with every dash read as a space and whitespace
    collapsed, so "0–2 years", "0\\-2 Years" and "Early-Career" match the phrases "0 2 years"
    and "early career"."""
    if "\\" in text:
        text = _ESCAPE.sub(r"\1", text)
    for dash in _DASHES:
        text = text.replace(dash, " ")
    return " ".join(text.casefold().split())


def _has_phrase(spaced: str, phrases: tuple[str, ...]) -> bool:
    # A plain substring test first halves the body screen: it rejects most JDs in C, and the
    # regex then only confirms that a phrase found stands on whole-word boundaries.
    return any(p in spaced for p in phrases) and _alternation(phrases).search(spaced) is not None


@lru_cache(maxsize=16)
def _alternation(phrases: tuple[str, ...]) -> re.Pattern[str]:
    # One compiled pattern per phrase list, case-sensitive over casefolded text (more than
    # twice as fast as IGNORECASE): the ranker screens up to ~20k JD bodies, ~125 MB, per rank.
    return re.compile(rf"\b(?:{'|'.join(map(re.escape, phrases))})\b")


@dataclass(frozen=True)
class LevelingCatalog:
    # No `version` field: it could only ever hold `LEVELING_VERSION`, since `load_leveling`
    # refuses any document that disagrees with the constant. A field nothing but its own test
    # can read is a check that cannot fire, and the version that does travel is already inside
    # `digest`, which is what the run identity consumes.
    ambiguous_grammars: frozenset[str]
    self_describing_grammars: frozenset[str]
    schemes: Mapping[str, LevelScheme]
    fields: Mapping[str, FieldTier]
    digest: str


def _document(config_dir: Path) -> Any:
    override = config_dir / "leveling.yaml"
    if override.is_file():
        return yaml.safe_load(override.read_text(encoding="utf-8"))
    return load_bundled((files("boardwatch.rank") / "leveling.yaml").read_text(encoding="utf-8"))


def _band(value: object, where: str) -> SeniorityBand:
    if not isinstance(value, str):
        raise LevelingError(f"{where}: band {value!r} is {type(value).__name__}, not a string. "
                            f"QUOTE it: {_YAML_BOOLISH}")
    if value not in _BANDS:
        raise LevelingError(f"{where}: unknown band {value!r}; known: {', '.join(sorted(_BANDS))}")
    return value  # type: ignore[return-value]


def _key(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise LevelingError(f"{where}: key {value!r} is {type(value).__name__}, not a string. "
                            f"QUOTE it: {_YAML_BOOLISH}")
    return value


def _phrases(value: object, where: str) -> tuple[str, ...]:
    """A phrase list, normalised the way `_spaced` normalises the text it is matched against."""
    if not isinstance(value, list | None):
        raise LevelingError(f"{where}: must be a list of phrases")
    return tuple(_spaced(_key(m, where)) for m in value or [])


def field_tier(catalog: LevelingCatalog, field: str | None) -> FieldTier | None:
    """The word tier for the user's field (their role taxonomy's), or `None` when the catalog
    has none for it — the seniority gate then abstains rather than read another field's words
    (DESIGN-T183 S1)."""
    return None if field is None else catalog.fields.get(field)


def load_leveling(config_dir: Path) -> LevelingCatalog:
    raw = _document(config_dir) or {}
    if not isinstance(raw, dict):
        raise LevelingError("leveling.yaml: top level must be a mapping")

    version = raw.get("leveling_version")
    if version != LEVELING_VERSION:
        raise LevelingError(
            f"leveling.yaml: leveling_version {version!r} disagrees with the builtin "
            f"{LEVELING_VERSION}"
        )

    ambiguous: set[str] = set()
    self_describing: set[str] = set()
    for name, body in (raw.get("grammars") or {}).items():
        gname = _key(name, "grammars")
        if gname not in KNOWN_GRAMMARS:
            raise LevelingError(
                f"grammar {gname!r} is not a known grammar; known: "
                f"{', '.join(sorted(KNOWN_GRAMMARS))}"
            )
        kind = (body or {}).get("kind")
        if kind not in _GRAMMAR_KINDS:
            raise LevelingError(f"grammar {gname!r}: unknown kind {kind!r}")
        (ambiguous if kind == "ambiguous" else self_describing).add(gname)

    schemes: dict[str, LevelScheme] = {}
    for name, body in (raw.get("schemes") or {}).items():
        sname = _key(name, "schemes")
        grammar = (body or {}).get("grammar")
        if grammar not in self_describing:
            raise LevelingError(
                f"scheme {sname!r}: grammar {grammar!r} is not a self-describing grammar; "
                f"known: {', '.join(sorted(self_describing))}"
            )
        levels = {
            _key(k, f"scheme {sname!r}"): _band(v, f"scheme {sname!r} level {k!r}")
            for k, v in ((body or {}).get("levels") or {}).items()
        }
        schemes[sname] = LevelScheme(name=sname, grammar=grammar, levels=levels)

    fields: dict[str, FieldTier] = {}
    for name, body in (raw.get("fields") or {}).items():
        fname = _key(name, "fields")
        words = {
            _key(k, f"field {fname!r} words").casefold(): _band(v, f"field {fname!r} word {k!r}")
            for k, v in ((body or {}).get("words") or {}).items()
        }
        roman = {
            _key(k, f"field {fname!r} roman").upper(): _band(v, f"field {fname!r} roman {k!r}")
            for k, v in ((body or {}).get("roman") or {}).items()
        }
        floor_words = {
            _key(k, f"field {fname!r} floor_words").casefold():
                _band(v, f"field {fname!r} floor word {k!r}")
            for k, v in ((body or {}).get("floor_words") or {}).items()
        }
        phrases = {
            key: _phrases((body or {}).get(key), f"field {fname!r} {key}")
            for key in (
                "entry_markers", "entry_body_markers", "entry_body_exclusions",
                "entry_marker_vetoes",
            )
        }
        fields[fname] = FieldTier(
            words=words, roman=roman, floor_words=floor_words,
            entry_markers=phrases["entry_markers"],
            entry_body_markers=phrases["entry_body_markers"],
            entry_body_exclusions=phrases["entry_body_exclusions"],
            entry_marker_vetoes=phrases["entry_marker_vetoes"],
        )

    # Hash the PARSED document, not the file: the consumer reads the parsed object, so a
    # digest over raw bytes would move on a comment edit and miss a semantic one via override.
    canonical = json.dumps(raw, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(
        f"{canonical}|leveling_version={LEVELING_VERSION}".encode()
    ).hexdigest()

    return LevelingCatalog(
        ambiguous_grammars=frozenset(ambiguous),
        self_describing_grammars=frozenset(self_describing),
        schemes=schemes,
        fields=fields,
        digest=digest,
    )


def _binding_field(row: Mapping[str, object], label: str) -> str:
    value = row.get(label)
    if not isinstance(value, str) or not value:
        raise LevelingError(
            f"leveling-bindings.yaml: {label} must be a non-empty string, got {value!r}"
        )
    return value


def load_bindings(config_dir: Path) -> dict[tuple[str, str], str]:
    """Company -> scheme, keyed on (provider, slug) — the pair the store and registry agree on.

    User config, never shipped: which companies you watch is yours. Absent file => no bindings
    => every level token abstains and is reported, which is the honest default.
    """
    path = config_dir / "leveling-bindings.yaml"
    if not path.is_file():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise LevelingError("leveling-bindings.yaml: top level must be a mapping")
    rows = raw.get("bindings") or []
    if not isinstance(rows, list):
        raise LevelingError(
            f"leveling-bindings.yaml: `bindings` must be a list, got {type(rows).__name__}"
        )
    out: dict[tuple[str, str], str] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise LevelingError(
                f"leveling-bindings.yaml: each binding must be a mapping, got {row!r}"
            )
        # Checked one at a time rather than in a loop so the type narrows for the key below.
        provider = _binding_field(row, "provider")
        slug = _binding_field(row, "slug")
        scheme = _binding_field(row, "scheme")
        out[(provider, slug)] = scheme
    return out


def resolve_schemes(
    catalog: LevelingCatalog, config_dir: Path
) -> tuple[dict[tuple[str, str], LevelScheme], str | None]:
    """Bindings resolved to schemes, plus a warning to print if the file was unusable.

    The fail direction differs from `load_leveling`'s ON PURPOSE, chosen per gate:

    * A broken catalog OVERRIDE raises. The operator deliberately customised it, and silently
      falling back to the bundled catalog would run their machine on data they did not choose.
    * A broken BINDINGS file degrades to no bindings, loudly. Bindings only ever turn an
      abstain into a drop, so losing them can never hide a job — it only shows more. A typo in
      a hand-edited file must not take down the unattended 8 AM run.

    Returns the warning rather than printing it, so the four call sites keep their own console.
    """
    try:
        bindings = load_bindings(config_dir)
    except LevelingError as exc:
        return {}, (
            f"leveling-bindings.yaml is unusable ({exc}); continuing with no company bindings, "
            "so every level token abstains and nothing is dropped for seniority."
        )
    unknown = sorted({name for name in bindings.values() if name not in catalog.schemes})
    schemes = {
        key: catalog.schemes[name] for key, name in bindings.items() if name in catalog.schemes
    }
    warning = (
        f"leveling-bindings.yaml names unknown scheme(s) {', '.join(unknown)}; "
        f"known: {', '.join(sorted(catalog.schemes))}. Those bindings were ignored."
        if unknown
        else None
    )
    return schemes, warning
