"""THE PAPERS A PAPER CITES THAT THE LIBRARY HOLDS (16 Dec 2026, an owner's live review of a contract schedule's attachment: the
first sheet said four cited papers were "not held" while the library held them, two of them used in the same run; the plan never
offered the held attachments the paper points to, so conflicts with them were not checked).

WHAT IS MATCHED, BY CODE (no model, nothing sent, nothing written):
  * a LABELLED name ("Schedule "W"", "SCHEDULE W, Attachment III", "Attachment IV", "Appendix 3") is read as its ORDERED CHAIN of
    parts (the label words of `contract_checks`, after common short forms are spelt out: "Att", "Atch", "Exh", "Sch", "Sched"),
    a label's own "-1", ".1" or "/1" being part of it ("B-1" is never "B", "2.1" never "2"), higher parts first, parts of one
    depth in the order written. A held document IS that paper only on an EXACT identity of the WHOLE name (review A of #2315: a
    near name was said held and the "cited, not held" gap disappeared): the same ordered chain, and no qualifier word
    ("Amendment", "Part", "Draft", "superseded", a stray number ...) on either side that the other does not carry word for
    word (a descriptive title beside the labels, "Packing Rules", may stand on one side alone; on both sides it must be equal).
    Case, spacing, quotes, punctuation, the sequence number, the extension and a revision tail do not matter. A name that names
    only a lower part ("Attachment IV") belongs to the paper's own higher part when the paper's own title or file name says so;
  * an UNLABELLED name of two or more words ("Work Specification") is held when a held document's title or file name, with its
    sequence number and revision tail taken away, is exactly that name (folded) and carries NO label. Never a partial name,
    never shared words, never a labelled title;
  * NEAR, NOT HELD: the same chain with other words, the same parts in another order or with another "-1"/".1" suffix, or an
    unlabelled name standing whole inside a held title: the paper stays "not held" and its line says that a similar paper is
    held, for the engineer to check (`Held.near`; goals first: a gap is labelled, never hidden).
A name or title is read to its first `CAP` characters only (no pattern here ever runs on a longer text); a longer one is never
exact. Several held copies of one part (a Word and a PDF copy, two revisions) all count as held; the plan offers each, marked, and
never chooses between them.

PRIVACY (CLAUDE.md rules 1 and 5). `Held` reads the WHOLE library and answers yes or no (and ids, for a caller that narrows them
to its readable set): an unreadable held paper is never named by it. `offers` and `similar_titles` name only documents in the
caller's readable set (`allowed`, intersection only); the rest are counted, never named. An offer is unticked: it reaches the run
only when the engineer ticks it, through the same send gate as every contract paper (Automatic never sends a contract; the
explicit choice of Claude does).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app import contract_checks as CC

#: Every name or title is cut to this many characters before any pattern reads it (a longer one is never an exact match).
CAP = 200
#: Short forms of the label words, spelt out before the label reader reads a name (whole words only).
_SHORT = (
    (re.compile(r"\b(?:att|atch|attach)\b\.?", re.I), "Attachment"),
    (re.compile(r"\b(?:exh|exhb)\b\.?", re.I), "Exhibit"),
    (re.compile(r"\b(?:sch|sched)\b\.?", re.I), "Schedule"),
    (re.compile(r"\b(?:apx|appx)\b\.?", re.I), "Appendix"),
)
#: A file name's leading sequence number ("22c - ", "31 - ").
_SEQUENCE = re.compile(r"^\s*+\d++[a-z]?\s*+[-_.]\s*+", re.I)
#: A revision tail ("- Rev 00", "_rev.2", "(Rev B)", "Revision 3"); the separators before it are stripped apart (no run here).
_REVISION = re.compile(r"\brev(?:ision)?\b\.?\s*+[0-9A-Z]{1,3}\)?\s*+$", re.I)
#: A file's extension: a letter first, so a label's ".1" ("Attachment 2.1") is never taken for one.
_EXTENSION = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,4}$")
_QUOTES = re.compile("[\"'\u201c\u201d\u2018\u2019`]")
#: A labelled part: the label word, then its label with any "-1", ".1", "/1" ("B-1", "2.1", "A/1") as part of it.
_LABEL = re.compile(
    r"\b(?P<word>"
    + "|".join(CC.LABEL_WORDS)
    + r")\b\s*+[\"'\u201c\u201d\u2018\u2019]?\s*+"
    r"(?P<label>(?:[IVXL]{1,6}|[A-Z]|\d{1,3})(?:[-./](?:\d{1,3}|[A-Z]{1,2})(?![A-Z0-9])){0,2})(?![A-Z0-9])",
    re.I,
)
_TOKEN = re.compile(r"[a-z0-9]+")
_SUFFIX = re.compile(r"[-./]")
#: Every pattern of this module (the timing test runs each on long texts).
PATTERNS = (
    *(p for p, _w in _SHORT),
    _SEQUENCE,
    _REVISION,
    _EXTENSION,
    _QUOTES,
    _LABEL,
    _TOKEN,
    _SUFFIX,
)
#: Words that join or qualify a label and say nothing of the paper's own name.
_JOINERS = frozenset({"of", "to", "in", "under", "the", "this", "and"})
#: Words that make a name ANOTHER paper than the bare part (an amendment, a part, a draft, an old copy): on one side only, never exact.
_QUALIFIERS = frozenset({
    "amendment", "amendments", "amended", "addendum", "addenda", "supplement", "supplementary", "part", "parts", "section",
    "volume", "vol", "sheet", "draft", "superseded", "obsolete", "void", "cancelled", "canceled", "withdrawn", "old", "previous",
    "proposed", "preliminary", "interim", "tentative", "extract", "excerpt", "partial", "summary", "corrigendum", "errata",
    "erratum", "variation", "change", "markup", "redline", "copy", "replaced", "replacement", "revised", "annexure", "sub",
})  # fmt: skip
#: An unlabelled name must be at least this many words to be matched whole (a single word is never a paper's name).
MIN_WORDS = 2

Key = tuple[str, str]
#: Why a held paper the paper cites is offered on the plan (unticked; ticking it puts it on the list shown).
WHY_OFFER = "cited by this paper; held in the library; tick to compare it"
#: Why a held paper NEAR the cited name is offered (not the one cited, by its whole name; a person decides).
WHY_SIMILAR = "a similar paper is held, not the one cited by its whole name - engineer to check; tick to compare it"
#: The words an offer carries when several held documents are that one cited part.
SEVERAL = "held more than once: choose the copy that governs"
#: The words an offer carries when the held paper is near the cited name only.
SIMILAR = "similar, not the same name - engineer to check"


def _spelt(text: str) -> str:
    out = _QUOTES.sub(" ", str(text or "")[:CAP]).replace("_", " ")
    for pattern, word in _SHORT:
        out = pattern.sub(word, out)
    return " ".join(out.split())


def _stem(text: str) -> str:
    """A title or file name without its extension, sequence number and revision tail."""
    out = _EXTENSION.sub("", str(text or "")[:CAP].strip())
    out = _SEQUENCE.sub("", out)
    for _ in range(2):  # "... - Rev 00" and "... Rev 00 (Rev 1)" alike
        m = _REVISION.search(out)
        if m is not None:
            out = out[: m.start()].rstrip(" \t-_(")
        out = out.strip(" -_")
    return out


def _depth(key: Key) -> int:
    return CC.DEPTH.get(key[0], 0)


def _ordered(spelt: str) -> tuple[Key, ...]:
    """The labelled parts of a spelt text, each once, higher parts first and parts of one depth in the order written."""
    found: list[Key] = []
    for m in _LABEL.finditer(spelt):
        key = (m.group("word").lower(), m.group("label").upper())
        if key not in found:
            found.append(key)
    return tuple(sorted(found, key=_depth))  # stable: one depth keeps its written order


def chain(text: str) -> frozenset[Key]:
    """The set of labelled parts a name or a title names ("SCHEDULE W - Att III" -> {schedule W, attachment III})."""
    return frozenset(_ordered(_spelt(text)))


@dataclass(frozen=True)
class Name:
    """A name or title as matched: its ordered chain, its own words (folded), and whether it was longer than `CAP`."""

    chain: tuple[Key, ...]
    words: tuple[str, ...]
    cut: bool = False


def name_of(text: str) -> Name:
    raw = str(text or "")
    spelt = _spelt(_stem(raw))
    words = _TOKEN.findall(_LABEL.sub(" ", spelt).lower())
    return Name(
        _ordered(spelt), tuple(w for w in words if w not in _JOINERS), len(raw) > CAP
    )


def _words(text: str) -> str:
    """The name's own words: labels, joiners, revision and sequence taken away, folded to letters and digits with single spaces."""
    return " ".join(name_of(text).words)


def _qualified(words: tuple[str, ...]) -> bool:
    return any(w in _QUALIFIERS or any(ch.isdigit() for ch in w) for w in words)


def _inside(short: tuple[str, ...], long: tuple[str, ...]) -> bool:
    n = len(short)
    return n >= MIN_WORDS and any(
        long[i : i + n] == short for i in range(len(long) - n + 1)
    )


def _base(key: Key) -> Key:
    return key[0], _SUFFIX.split(key[1], maxsplit=1)[0]


def exact(cited: Name, held: Name) -> bool:
    """The held name IS the cited one (see the module): the same ordered chain, and no qualifier on one side only."""
    if cited.cut or held.cut or cited.chain != held.chain:
        return False
    if cited.words == held.words:
        return bool(cited.words) or bool(cited.chain)
    if not cited.chain or _qualified(cited.words) or _qualified(held.words):
        return False
    return not cited.words or not held.words


def near(cited: Name, held: Name) -> bool:
    """The held name is close to the cited one without being it: said "a similar paper is held", never held."""
    if exact(cited, held):
        return False
    if cited.chain and held.chain:
        if cited.chain == held.chain:
            return True
        return len(cited.chain) == len(held.chain) and sorted(
            map(_base, cited.chain)
        ) == sorted(map(_base, held.chain))
    return _inside(cited.words, held.words) or _inside(held.words, cited.words)


def completed(cited: frozenset[Key], own: frozenset[Key]) -> frozenset[Key]:
    """A cited chain that names only lower parts ("Attachment IV") takes the paper's own higher parts ("Schedule W") above them."""
    return frozenset(
        _completed(tuple(sorted(cited, key=_depth)), tuple(sorted(own, key=_depth)))
    )


def _completed(cited: tuple[Key, ...], own: tuple[Key, ...]) -> tuple[Key, ...]:
    if not cited or not own:
        return cited
    top = min(_depth(k) for k in cited)
    return tuple(k for k in own if _depth(k) < top and k not in cited) + cited


@dataclass(frozen=True)
class Doc:
    doc_id: str
    names: tuple[Name, ...]
    shown: str = ""


def _docs(conn, paper_id: str) -> list[Doc]:
    """Every held document but the paper itself and contractor submittals, with the names of its title and file name."""
    from . import library as L

    rows = conn.execute(
        "SELECT d.id AS id, d.filename AS filename, c.title AS title, c.document_role AS role FROM documents d"
        " LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id <> ?",
        (str(paper_id),),
    ).fetchall()
    out = []
    for r in rows:
        if (r["role"] or "") == L.SUBMITTAL_ROLE:
            continue
        names = [str(n) for n in (r["title"], r["filename"]) if str(n or "").strip()]
        out.append(
            Doc(
                str(r["id"]),
                tuple(name_of(n) for n in names),
                " ".join((names or [""])[0].split()),
            )
        )
    return out


def _own(conn, paper_id: str) -> tuple[Key, ...]:
    row = conn.execute(
        "SELECT d.filename, c.title FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id = ?",
        (str(paper_id),),
    ).fetchone()
    found = [name_of(str(x or "")).chain for x in (row or ())]
    return max(found, key=len, default=())


def own_chain(conn, paper_id: str) -> frozenset[Key]:
    """The paper's own parts, by its recorded title, else its file name (the longest chain either gives)."""
    return frozenset(_own(conn, paper_id))


def _cited(name: str, own: tuple[Key, ...]) -> Name | None:
    """The cited name completed by the paper's own higher parts; None when it names the paper itself or is too short to match."""
    n = name_of(name)
    if n.chain:
        full = _completed(n.chain, own)
        return None if full == own else Name(full, n.words, n.cut)
    return n if len(n.words) >= MIN_WORDS else None


class Held:
    """Answers "does the library hold the paper this name cites?" for one paper (the library read once). It reads the WHOLE
    library and answers yes or no only (`__call__`); the ids it gives are narrowed by the caller to its readable set before any
    is named (`similar_titles`, `offers`), so an unreadable held paper is never named (rule 5)."""

    def __init__(self, conn, paper_id: str) -> None:
        self._docs = _docs(conn, paper_id)
        self._own = _own(conn, paper_id)

    def _where(self, name: str, test) -> list[str]:
        cited = _cited(str(name or ""), self._own)
        if cited is None:
            return []
        return [d.doc_id for d in self._docs if any(test(cited, h) for h in d.names)]

    def ids(self, name: str) -> list[str]:
        """The held documents that ARE the cited paper (exact, see the module)."""
        return self._where(name, exact)

    def near(self, name: str) -> list[str]:
        """The held documents close to the cited name that are not it (none when one is exact): "a similar paper is held"."""
        if self.ids(name):
            return []
        return self._where(name, near)

    def similar_titles(self, name: str, allowed) -> tuple[list[str], int]:
        """(the titles of the near papers the caller may read; how many near ones it may not read: counted, never named)."""
        mine = {str(a) for a in allowed or ()}
        ids = set(self.near(name))
        titles = [
            d.shown
            for d in self._docs
            if d.doc_id in ids and d.doc_id in mine and d.shown
        ]
        return titles, len(ids - mine)

    def __call__(self, name: str) -> bool:
        return bool(self.ids(name))


@dataclass(frozen=True)
class Offer:
    doc_id: str
    name: str
    why: str = WHY_OFFER


def offers(conn, paper_id: str, names: list[str], allowed) -> tuple[list[Offer], int]:
    """(the held documents the paper cites by `names` that the caller may read, each once, with the cited name (marked when
    several copies answer it), then the near ones marked similar; how many held ones the caller may not read: counted, never
    named)."""
    held = Held(conn, paper_id)
    mine = {str(a) for a in allowed or ()}
    out: list[Offer] = []
    hidden: set[str] = set()
    seen: set[str] = set()
    for name in names:
        label = " ".join(str(name).split())
        ids = held.ids(name)
        found = [(ids, f"{label} ({SEVERAL})" if len(ids) > 1 else label, WHY_OFFER)]
        found.append((held.near(name), f"{label} ({SIMILAR})", WHY_SIMILAR))
        for some, said, why in found:
            hidden |= {i for i in some if i not in mine}
            for i in some:
                if i in mine and i not in seen:
                    seen.add(i)
                    out.append(Offer(i, said, why))
    return out, len(hidden - seen)


def _full_key(line: str, key: Key, at: int) -> Key:
    """The part as written at `at`, its "-1" / ".1" suffix kept ("Schedule B-1" is never "Schedule B")."""
    m = _LABEL.match(line, at, min(len(line), at + CAP))
    if m is None or m.group("word").lower() != key[0]:
        return key
    label = m.group("label").upper()
    return (
        (key[0], label) if _base((key[0], label)) == (key[0], key[1].upper()) else key
    )


def cited_names(conn, paper_id: str) -> list[str]:
    """The labelled parts the paper names in its text (each chain once, completed by the paper's own higher parts), as names."""
    from app import agent_review_standards

    pages = agent_review_standards.read_book(conn, str(paper_id)).pages
    own = _own(conn, paper_id)
    out: list[str] = []
    seen: set[tuple[Key, ...]] = set()
    for _page, line in CC.lines_of(sorted(pages.items())):
        for (key, parent), at in CC.parts(line):
            keys = tuple(
                sorted(
                    {_full_key(line, key, at), *([parent] if parent else [])},
                    key=_depth,
                )
            )
            full = _completed(keys, own)
            if full == own or full in seen:
                continue
            seen.add(full)
            out.append(" ".join(f"{w.capitalize()} {lab}" for w, lab in full))
    return out
