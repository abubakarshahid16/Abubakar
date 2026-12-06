"""THE SUBJECT ROUTE OF A CONTRACTOR PAPER'S CONTRACT REQUIREMENTS (owner's correction C.4, 6 Dec 2026: "contractor reviews genuinely
investigate applicable project contracts and specifications alongside standards. Do not depend solely on explicit contractor references,
equipment tags or an arbitrary six-part limit").

Routes 1 to 3 of `contract_reqs` need a citation, a recorded tag or a recorded contract package. On the live copy of 6 Dec 2026 none of
the 91 contract documents had a project recorded and the papers cited no part, so 4 of 5 contractor papers got no part at all. This
route finds the held contract parts and specifications that STATE REQUIREMENTS ABOUT the paper's EQUIPMENT TYPE (the app's taxonomy),
the way the general review picks rule books, never by words the paper and a part happen to share.

HOW (`found`), by code, read only (no model, no search ranking, no write, no socket):
  1. THE TYPE: the REVIEW'S OWN reading only (the stored reading at plan time, `library.candidates`; the AI's "named the paper" at run
     time). Nothing is guessed from a first page or a recorded name (the engineering review of #2145 on live data: both procedures got
     parts of other equipment from a guessed type). No type: nothing is looked for, and the plan and the run say so (`NO_TYPE`).
  2. THE SPELLINGS (`spellings`, from the reference files only): every type's taxonomy name (each part of "X or Y"), its id, the
     mapping's and the vocabulary's spellings, each with its plural; and the PARENT words that also apply to it: its family's name
     ("valves" for any valve type) and a head noun two types of one family share (so "valve" for every valve type), never a head
     shared by three families or more (too general to name a type). A type with no spelling is said (`NO_SPELLING`).
  3. EVERY PAGE of every part given (the parts the person may read; at run time only those on the run's stored list) is looked
     through as the run reads it (`_scan`: the page text, else its recognised text; pages that hold no spelling's stem are skipped;
     only the count is cached, per part, type and a hash of the part's text). A sentence counts ONLY when its SUBJECT, the words
     before its first modal (shall, must, should, will, is to, are to; `subject`), with a leading clause number, leading determiners
     and quantifiers ("the", "all", "each of the", ...), one trailing bracket group and trailing punctuation removed, is EXACTLY one
     spelling that can mean the paper's type (`names_type`). Nothing else is guessed: no head noun, no compound, no list, no "X in Y
     service". Precision first: "booster widgets", "widget nameplates", "the building housing the widgets" and "the Contractor shall
     supply widgets" name no type; a generic type's bare spelling ("widgets") names each of its sub-types; a sibling's spelling never names
     the type, and a sub-type's names the generic type only where the reference files list it among the generic type's spellings. A spelling that alone usually means another thing (`_NOT_ALONE`) is not used.
  4. A part APPLIES when it holds at least MIN_REQUIREMENTS DIFFERENT such sentences (`_key`: the same words, numbers aside, in their
     first KEY_WORDS words are one sentence: table rows that differ in a trailing cell count once), and it is TECHNICAL by its own
     title and headings (`contract_subject`), so a commercial schedule never applies.
The parts are in order: specifications first, then by requirements weighed against their length (count / sqrt(pages)), so a long
register does not come before a short specification. Known misses, said not hidden (the cost of precision): subjects naming the type
with another thing ("X and Y shall"), in a service or place ("X in sour service shall"), narrowed ("booster X"), or after an
introductory phrase ("In outdoor areas, X shall"); tables; sentences whose subject is the Contractor; sections that apply by service
(sour service, materials, painting) without naming the type."""

from __future__ import annotations

import hashlib
import logging
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache

log = logging.getLogger(__name__)

WHY_SUBJECT = "contract requirement: found by subject (it states requirements about this paper's equipment type)"
#: A part applies when at least this many different requirement sentences about the type were found in it (one is a passing word).
MIN_REQUIREMENTS = 2
#: A subject longer than this many characters is a run-on or unreadable text, never read.
SUBJECT_MAX = 300
#: Two sentences whose first KEY_WORDS words agree (numbers aside) are one requirement.
KEY_WORDS = 8
#: A spelling ending in s is taken as a plural only when its singular's last word has at least this many letters.
SINGULAR_MIN = 4
#: A head noun shared by types of this many families or more is too general to name a type.
GENERAL_HEAD_FAMILIES = 3
NO_TYPE = "no contract part was looked for by subject: the review read no equipment type for this paper"
NO_SPELLING = "no contract part was looked for by subject: the paper's equipment type has no spelling the app can look for"
SCAN_FAILED = "the look-through of contract parts by subject could not be run: only the parts found by citation, tag or package are listed"
#: The first modal of a sentence ends its subject.
_MODAL = re.compile(r"\b(?:shall|must|should|will|is\s+to|are\s+to)\b", re.IGNORECASE)
#: A clause number or list mark that starts a sentence ("6.1", "(b)", "iv)").
_NUMBER = re.compile(
    r"^\s*(?:\(?\d+(?:\.\d+)*\)?\.?|\(?[a-z]\)|\(?[ivx]+\))\s+", re.IGNORECASE
)
#: One trailing bracket group of a subject ("X (code 12)").
_TRAILING_BRACKET = re.compile(r"\s*[(\[][^()\[\]]*[)\]]\s*$")
#: The only words stripped from the front of a subject (longest first).
_LEAD = (
    "every one of the",
    "each of the",
    "all of the",
    "any of the",
    "the",
    "a",
    "an",
    "all",
    "each",
    "every",
    "any",
    "such",
    "these",
    "those",
    "both",
)
#: Spellings that, standing alone, usually mean another thing (a spool, a barrel): never used to name a type.
_NOT_ALONE = frozenset(["drum", "drums"])


@dataclass
class Subject:
    parts: list[str] = field(default_factory=list)
    note: str = ""  # said in the plan and the run: no type, no spelling, or the look-through failed


def _fold(text) -> str:
    from app import subject_scope

    return subject_scope._fold(text)


def _plural(phrase: str) -> str:
    if re.search(r"(s|x|ch|sh)$", phrase):
        return phrase + "es"
    if re.search(r"[^aeiou]y$", phrase):
        return phrase[:-1] + "ies"
    return phrase + "s"


def _forms(phrase: str) -> set[str]:
    """A spelling and its plural; a spelling already in the plural and its singular, only when that singular's last word has at least
    SINGULAR_MIN letters ("valves" -> "valve"; never "abcs" -> "abc" or "ups" -> "up": a short word or an abbreviation ending in s is
    no plural; a singular that is itself a spelling is added by its own entry)."""
    p = _fold(phrase)
    if not p:
        return set()
    if p.endswith("s") and not p.endswith("ss"):
        return {p, p[:-1]} if len(p[:-1].split(" ")[-1]) >= SINGULAR_MIN else {p}
    return {p, _plural(p)}


def _names(name: str) -> list[str]:
    """A taxonomy name's spellings: without its bracket, each part of "X or Y" / "X and Y"."""
    bare = re.sub(r"\s*\([^)]*\)", "", str(name or "")).strip()
    return [p for p in re.split(r"\s+(?:or|and)\s+", bare) if p.strip()]


@lru_cache(maxsize=4)
def _table(_vocab_id: int) -> dict[str, frozenset[str]]:
    """{folded spelling: the taxonomy types it can mean}: each type's own spellings and the parent words (a family's whole name, a
    head noun two types of one family share), each in the singular and the plural. A `_NOT_ALONE` spelling is left out."""
    from app import subject_scope

    from . import library as L

    tax = L.taxonomy()
    meant: dict[str, set[str]] = {}

    def add(spelling: str, types) -> None:
        for f in _forms(spelling):
            if f not in _NOT_ALONE:
                meant.setdefault(f, set()).update(types)

    for t in tax:
        for n in [*_names(t["name"]), t["id"].replace("_", " ")]:
            add(n, {t["id"]})
    for key, tid in (L._json("equipment_mapping.json").get("map") or {}).items():
        if tid in L.type_ids():
            add(key, {tid})
    vocab = subject_scope.vocabulary()
    for phrase, canon in vocab.phrases.items():
        if any(phrase.startswith(c + " ") for c in canon):
            continue  # the type's own name narrowed by a word after it names another thing (its driver, its parts)
        types = {
            L.type_id_of(c)
            for c in canon
            if vocab.kind.get(c) == subject_scope.EQUIPMENT
        } - {None, ""}
        if types:
            add(phrase, types)
    # PARENT WORDS: a family's name means each of its types; a head noun two types of one family share means every type it heads
    families = {t["family"] for t in tax}
    for fam in L._json("equipment_taxonomy.json")["families"]:
        # the WHOLE name ("instrumentation and control"), never a part of it: "control" alone names no equipment
        bare = re.sub(r"\s*\([^)]*\)", "", str(fam.get("name") or "")).strip()
        add(bare, {t["id"] for t in tax if t["family"] == fam["id"]})
    heads: dict[str, list[dict]] = {}
    for t in tax:
        for n in _names(t["name"]):
            heads.setdefault(_fold(n).split(" ")[-1], []).append(t)
    for h, ts in heads.items():
        fams = [x["family"] for x in ts]
        shared = any(fams.count(f) >= 2 for f in families)
        if h and shared and len(set(fams)) < GENERAL_HEAD_FAMILIES:
            add(h, {x["id"] for x in ts})
    return {k: frozenset(v) for k, v in meant.items()}


def table():
    from app import subject_scope

    return _table(id(subject_scope.vocabulary()))


def spellings(types: set[str]) -> list[str]:
    """The folded spellings that can mean one of `types` (the type, a parent of it, a family word)."""
    meant = table()
    return sorted(s for s, ts in meant.items() if ts & set(types))


def subject(sentence: str | None) -> str | None:
    """The subject of a requirement sentence, folded: the words before its first modal (None: no modal, no requirement), from its
    last line when that line starts with a clause number (a heading run into the sentence), with the clause number, one trailing
    bracket group, trailing punctuation and the leading determiners and quantifiers removed ("6.1 All of the widgets (code 12) shall"
    -> "widgets"). "" for a subject longer than SUBJECT_MAX characters."""
    m = _MODAL.search(str(sentence or ""))
    if not m:
        return None
    raw = str(sentence)[: m.start()]
    lines = [x for x in raw.splitlines() if x.strip()]
    if len(lines) > 1 and _NUMBER.match(lines[-1]):
        raw = lines[-1]
    raw = raw.strip()
    if len(raw) > SUBJECT_MAX:
        return ""
    raw = _TRAILING_BRACKET.sub("", _NUMBER.sub("", raw, count=1)).rstrip(" .,;:-")
    folded = _fold(raw)
    previous = None
    while folded != previous:
        previous = folded
        for lead in _LEAD:
            if folded.startswith(lead + " "):
                folded = folded[len(lead) + 1 :]
                break
    return folded


def names_type(text: str | None, types: set[str]) -> bool:
    """Is the subject (`text`: a sentence, or the words of a subject without its modal) EXACTLY one spelling that can mean one of
    `types` (the paper's type and the types it also applies as). Nothing more: "booster widgets", "widget nameplates", "the
    Contractor shall supply widgets" never; "widgets", "all widgets", "each of the widgets" yes."""
    said = str(text or "")
    found = subject(said if _MODAL.search(said) else said + " shall")
    return bool(found) and bool(table().get(found, frozenset()) & set(types))


def _key(sentence: str) -> str:
    return " ".join(re.sub(r"\d+", " ", _fold(sentence)).split()[:KEY_WORDS])


def about(text: str, types: set[str]) -> dict[str, str]:
    """{key: sentence} of the sentences of `text` that hold a modal and whose subject is exactly a spelling of the type."""
    from app import claims

    out: dict[str, str] = {}
    sieve = _sieve(frozenset(types))
    for sentence in claims.split_sentences(str(text or "")):
        # a sentence that holds no spelling of the type cannot name it in its subject: its subject is not read (speed only)
        if sieve is None or not sieve.search(sentence):
            continue
        if _MODAL.search(sentence) and names_type(sentence, types):
            out.setdefault(_key(sentence), " ".join(sentence.split()))
    return out


@lru_cache(maxsize=256)
def _sieve(types: frozenset[str]) -> re.Pattern | None:
    """Any spelling of `types` in a raw sentence (any case, any punctuation between its words)."""
    words = [s.split(" ") for s in spellings(set(types))]
    if not words:
        return None
    alts = sorted(
        {r"[\W_]+".join(re.escape(w) for w in ws) for ws in words},
        key=len,
        reverse=True,
    )
    return re.compile(
        r"(?<![A-Za-z0-9])(?:" + "|".join(alts) + r")(?![A-Za-z0-9])", re.IGNORECASE
    )


def _stems(types: set[str]) -> list[str]:
    """The page sieve: a page that holds none of these letters can hold no spelling of the type (a stem of each spelling's longest
    word)."""
    stems = sorted(
        {
            w[: max(3, len(w) - 3)]
            for s in spellings(types)
            for w in [max(s.split(" "), key=len)]
        },
        key=len,
    )
    out: list[str] = []
    for s in stems:
        if not any(s.startswith(o) for o in out):
            out.append(s)
    return out


_CACHE: dict[tuple, int] = {}
_CACHE_MOST = 4096


def _scan(conn, doc_id: str, types: frozenset[str], stems: list[str]) -> int:
    """How many different requirement sentences about the type the part holds, on every page as the run reads it
    (`agent_review_standards.read_book`: the page text, else its recognised text, so a scanned page is looked through too). Cached
    per part, type and a hash of the part's text: the cache holds the COUNT only, never a sentence."""
    from app import agent_review_standards

    pages = agent_review_standards.read_book(conn, doc_id).pages
    digest = hashlib.blake2b(digest_size=16)
    for n in sorted(pages):
        digest.update(f"{n}\x00{pages[n] or ''}\x00".encode("utf-8", "replace"))
    key = (doc_id, types, digest.hexdigest())
    if key in _CACHE:
        return _CACHE[key]
    keys: set[str] = set()
    for text in pages.values():
        low = str(text or "").lower()
        if any(
            st in low for st in stems
        ):  # a page that holds no spelling's stem cannot name the type (speed only)
            keys.update(about(text, set(types)))
    if len(_CACHE) >= _CACHE_MOST:
        _CACHE.clear()
    _CACHE[key] = len(keys)
    return _CACHE[key]


def technical(conn, doc_id: str) -> bool:
    """A part is TECHNICAL by its own title, headings and body (`contract_subject.decide`), as route 3 reads it."""
    from . import contract_package as CP
    from . import contract_subject as CS

    return (
        CS.decide(conn, doc_id, CP._titles(conn, doc_id), True, False) == CS.TECHNICAL
    )


def _rank(conn, doc_id: str, n: int) -> tuple:
    row = conn.execute(
        "SELECT c.document_role, d.page_count FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id"
        " WHERE d.id = ?",
        (doc_id,),
    ).fetchone()
    role, pages = (row[0], row[1]) if row else (None, None)
    return (
        role != "SPECIFICATION",
        -n / math.sqrt(max(1, int(pages or 1))),
        -n,
        doc_id,
    )


def found(conn, ids, type_id: str | None) -> Subject:
    """Of `ids` (contract parts and specifications the person may read), those that state requirements about the REVIEW'S equipment
    type (`type_id`; none: nothing, said), best first. Raises what reading the pages raises (the caller says it, other routes stand)."""
    from . import library as L

    ids = sorted({str(d) for d in ids or ()})
    types, _family = L.type_set(type_id)
    if not types:
        return Subject(note=NO_TYPE if ids else "")
    stems = _stems(types)
    if not stems:
        return Subject(note=NO_SPELLING)
    count = {d: _scan(conn, d, frozenset(types), stems) for d in ids}
    hit = [d for d, n in count.items() if n >= MIN_REQUIREMENTS and technical(conn, d)]
    return Subject(parts=sorted(hit, key=lambda d: _rank(conn, d, count[d])))
