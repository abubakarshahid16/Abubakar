"""THE PAPERS A PAPER CITES THAT THE LIBRARY HOLDS (16 Dec 2026, an owner's live review of a contract schedule's attachment: the
first sheet said four cited papers were "not held" while the library held them, two of them used in the same run; the plan never
offered the held attachments the paper points to, so conflicts with them were not checked).

WHAT IS MATCHED, BY CODE (no model, nothing sent, nothing written):
  * a LABELLED name ("Schedule "W"", "SCHEDULE W, Attachment III", "Attachment IV", "Appendix 3") is read as its CHAIN of parts by
    the contract code's own label reader (`contract_checks.labels`), after common short forms are spelt out ("Att", "Atch",
    "Exh", "Sch", "Sched"). A held document IS that chain when its recorded title, or its file name without its sequence number,
    extension and revision tail, reads as exactly that chain (case, spacing, quotes, punctuation and a revision suffix do not
    matter; "Schedule W Attachment III" is never "Schedule W"). A name that names only a lower part ("Attachment IV") belongs to
    the paper's own higher part when the paper's own title or file name says it is a part of one;
  * an UNLABELLED name of two or more words ("Work Specification") is held when a held document's title or file name, with its
    labels, sequence number and revision tail taken away, is exactly that name (folded). Never a partial name, never shared words.
Several held copies of one part (a Word and a PDF copy, two revisions) all count as held; the plan offers each, marked, and never
chooses between them.

PRIVACY (CLAUDE.md rules 1 and 5). `held` answers only "held or not" (a held name is never said "not held"; nothing of the held
document is named). `offers` names only documents in the caller's readable set (`allowed`, intersection only); the rest are
counted, never named. An offer is unticked: it reaches the run only when the engineer ticks it, through the same send gate as every
contract paper (Automatic never sends a contract; the explicit choice of Claude does).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app import contract_checks as CC

#: Short forms of the label words, spelt out before the label reader reads a name (whole words only).
_SHORT = (
    (re.compile(r"\b(?:att|atch|attach)\b\.?", re.I), "Attachment"),
    (re.compile(r"\b(?:exh|exhb)\b\.?", re.I), "Exhibit"),
    (re.compile(r"\b(?:sch|sched)\b\.?", re.I), "Schedule"),
    (re.compile(r"\b(?:apx|appx)\b\.?", re.I), "Appendix"),
)
#: A file name's leading sequence number ("22c - ", "31 - ").
_SEQUENCE = re.compile(r"^\s*\d+[a-z]?\s*[-_.]\s*", re.I)
#: A revision tail ("- Rev 00", "_rev.2", "(Rev B)", "Revision 3").
_REVISION = re.compile(r"[\s\-_(]*\brev(?:ision)?\b\.?\s*[0-9A-Z]{1,3}\)?\s*$", re.I)
_EXTENSION = re.compile(r"\.[A-Za-z0-9]{1,5}$")
_QUOTES = re.compile("[\"'\u201c\u201d\u2018\u2019`]")
#: Words that join or qualify a label and say nothing of the paper's own name.
_JOINERS = frozenset({"of", "to", "in", "under", "the", "this", "and"})
#: An unlabelled name must be at least this many words to be matched whole (a single word is never a paper's name).
MIN_WORDS = 2

Key = tuple[str, str]
#: Why a held paper the paper cites is offered on the plan (unticked; ticking it puts it on the list shown).
WHY_OFFER = "cited by this paper; held in the library; tick to compare it"
#: The words an offer carries when several held documents are that one cited part.
SEVERAL = "held more than once: choose the copy that governs"


def _spelt(text: str) -> str:
    out = _QUOTES.sub(" ", str(text or "")).replace("_", " ")
    for pattern, word in _SHORT:
        out = pattern.sub(word, out)
    return " ".join(out.split())


def _stem(text: str) -> str:
    """A title or file name without its extension, sequence number and revision tail."""
    out = _EXTENSION.sub("", str(text or "").strip())
    out = _SEQUENCE.sub("", out)
    for _ in range(2):  # "... - Rev 00" and "... Rev 00 (Rev 1)" alike
        out = _REVISION.sub("", out).strip(" -_")
    return out


def _labels_of(text: str) -> list[tuple[str, str]]:
    """The labelled parts of a text as (word, LABEL), label upper-cased (so "schedule w" reads as Schedule W)."""
    spelt = _spelt(text)
    # the label reader takes capital labels only: upper-case the labels after a label word, never the label word itself
    spelt = re.sub(
        r"(?i)\b(" + "|".join(CC.LABEL_WORDS) + r")s?\b(\s*)([a-z0-9]{1,6})\b",
        lambda m: f"{m.group(1)}{m.group(2)}{m.group(3).upper()}",
        spelt,
    )
    return [(w, lab.upper()) for w, lab, _i in CC.labels(spelt)]


def chain(text: str) -> frozenset[Key]:
    """The set of labelled parts a name or a title names ("SCHEDULE W - Att III" -> {schedule W, attachment III})."""
    return frozenset(_labels_of(text))


def _words(text: str) -> str:
    """The name's own words: labels, joiners, revision and sequence taken away, folded to letters and digits with single spaces."""
    spelt = _spelt(_stem(text))
    spelt = re.sub(
        r"(?i)\b("
        + "|".join(CC.LABEL_WORDS)
        + r")s?\b\s*[\"'“”]?\s*[A-Za-z0-9]{1,6}\b",
        " ",
        spelt,
    )
    words = [w for w in re.findall(r"[a-z0-9]+", spelt.lower()) if w not in _JOINERS]
    return " ".join(words)


def _depth(key: Key) -> int:
    return CC.DEPTH.get(key[0], 0)


def completed(cited: frozenset[Key], own: frozenset[Key]) -> frozenset[Key]:
    """A cited chain that names only lower parts ("Attachment IV") takes the paper's own higher parts ("Schedule W") above them."""
    if not cited or not own:
        return cited
    top = min(_depth(k) for k in cited)
    above = frozenset(k for k in own if _depth(k) < top)
    return cited | above


@dataclass(frozen=True)
class Doc:
    doc_id: str
    chains: tuple[frozenset[Key], ...]
    words: tuple[str, ...]


def _docs(conn, paper_id: str) -> list[Doc]:
    """Every held document but the paper itself and contractor submittals, with the chains and own words of its title and file name."""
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
        names = [n for n in (r["title"], r["filename"]) if str(n or "").strip()]
        out.append(
            Doc(
                str(r["id"]),
                tuple(chain(_stem(n)) for n in names),
                tuple(w for n in names if (w := _words(n))),
            )
        )
    return out


def own_chain(conn, paper_id: str) -> frozenset[Key]:
    """The paper's own parts, by its recorded title, else its file name (the longest chain either gives)."""
    row = conn.execute(
        "SELECT d.filename, c.title FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id = ?",
        (str(paper_id),),
    ).fetchone()
    found = [chain(_stem(str(x or ""))) for x in (row or ())]
    return max(found, key=len, default=frozenset())


def _matches(docs: list[Doc], name: str, own: frozenset[Key]) -> list[str]:
    cited = completed(chain(name), own)
    if cited:
        if cited == own:
            return []  # the paper names itself
        return [d.doc_id for d in docs if cited in d.chains]
    words = _words(name)
    if len(words.split()) < MIN_WORDS:
        return []
    return [d.doc_id for d in docs if words in d.words]


class Held:
    """Answers "does the library hold the paper this name cites?" for one paper (the library read once)."""

    def __init__(self, conn, paper_id: str) -> None:
        self._docs = _docs(conn, paper_id)
        self._own = own_chain(conn, paper_id)

    def ids(self, name: str) -> list[str]:
        return _matches(self._docs, str(name or ""), self._own)

    def __call__(self, name: str) -> bool:
        return bool(self.ids(name))


@dataclass(frozen=True)
class Offer:
    doc_id: str
    name: str


def offers(conn, paper_id: str, names: list[str], allowed) -> tuple[list[Offer], int]:
    """(the held documents the paper cites by `names` that the caller may read, each once, with the cited name (marked when
    several copies answer it); how many held ones the caller may not read: counted, never named)."""
    held = Held(conn, paper_id)
    mine = {str(a) for a in allowed or ()}
    out: list[Offer] = []
    hidden: set[str] = set()
    seen: set[str] = set()
    for name in names:
        ids = held.ids(name)
        shown = [i for i in ids if i in mine]
        hidden |= {i for i in ids if i not in mine}
        label = " ".join(str(name).split())
        if len(ids) > 1:
            label = f"{label} ({SEVERAL})"
        for i in shown:
            if i not in seen:
                seen.add(i)
                out.append(Offer(i, label))
    return out, len(hidden - seen)


def cited_names(conn, paper_id: str) -> list[str]:
    """The labelled parts the paper names in its text (each chain once, completed by the paper's own higher parts), as names."""
    from app import agent_review_standards

    pages = agent_review_standards.read_book(conn, str(paper_id)).pages
    own = own_chain(conn, paper_id)
    out: list[str] = []
    seen: set[frozenset[Key]] = set()
    for _page, line in CC.lines_of(sorted(pages.items())):
        for (key, parent), _at in CC.parts(line):
            keys = frozenset({key, *([parent] if parent else [])})
            full = completed(keys, own)
            if full == own or full in seen:
                continue
            seen.add(full)
            out.append(
                " ".join(
                    f"{w.capitalize()} {lab}" for w, lab in sorted(full, key=_depth)
                )
            )
    return out
