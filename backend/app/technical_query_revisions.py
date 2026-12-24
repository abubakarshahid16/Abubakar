"""TWO REVISIONS OF ONE CONTRACT PART, BOTH HELD (independent live read of 22 Dec 2026: an older and a newer set of the general
conditions, the job specification and three Schedule B attachments were both live as contract documents; the search did not prefer the
newer one, and a reply quoted a time limit from the OLDER revision that the newer one changed).

Which held contract documents are ONE PART, from STORED facts only (never a guess): the same recorded document number, the same
contract part by its own page-1 heading (`contract_checks.package_part`), or the same recorded title once its revision and date words
are left out. Which of them is NEWER, from stored facts only, in this order: a recorded replacement (`superseded_by`); the recorded
revision when every copy has one of one kind (`aim_review.references._revision`: all numbers or all letters); the recorded document
date (else effective date) when every copy has one. Otherwise the order is NOT KNOWN and said so ("revision not known"), never guessed
from a file name or an upload date. When NO revision is recorded, the one the paper prints itself is read: "Rev nn" at the head or foot of
most of its pages (audit of 23 Dec 2026: no held contract part had a recorded revision, so 40 replies cited an older copy unseen).
Two papers that only share a heading (a schedule and its attachments) are one part only when their text largely agrees.

Used by the query's evidence: the newest is ranked first, an older one is shown only with a plain "older revision" mark (on the evidence
row, in the source line the AI reads, and as a mark beside a reply that cites it). Read only; code only; nothing is sent.
"""

from __future__ import annotations

import logging
import re
import time
import zlib
from collections import Counter
from typing import Any

log = logging.getLogger(__name__)

NEWEST = "newest"
OLDER = "older"
UNKNOWN = "unknown"
OLDER_WORDS = "older revision: a newer revision of this contract part is held"
UNKNOWN_WORDS = "revision not known: another copy of this contract part is held"
#: The start of every mark this module puts beside a reply (read back by its start).
MARK_START = "Revision check: "
#: Revision and date words left out of a title before titles are compared ("Rev 3", "Rev. B", "Revision 04", "Issued for ...", dates).
_TITLE_NOISE = re.compile(
    r"\b(?:rev(?:ision)?\.?[ \t]{0,2}[a-z0-9]{1,3}|issued[ \t]+for[ \t]+[a-z]{1,12}|ifc|ifa|ifr|\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}|"
    r"(?:19|20)\d\d)\b",
    re.IGNORECASE,
)
_WORD = re.compile(r"[a-z0-9]+")


#: "Rev 07", "Revision: 7", "Rev. No. C" at the head or foot of a page.
_PRINTED = re.compile(r"\brev(?:ision)?\.?[ \t]{0,3}(?:no\.?)?[ \t]{0,3}[:.]?[ \t]{0,3}(\d{1,2}|[A-Z])\b(?![.,/-]\d)", re.IGNORECASE)
#: How many lines at the head and at the foot of a page are looked at; the share of the pages that must print one mark; the fewest pages.
EDGE_LINES, PRINTED_SHARE, PRINTED_PAGES = 8, 0.5, 2
#: Two papers are one when this share of the longer one's word groups stands in the other; fewer groups than FEWEST prove nothing.
AGREE, FEWEST = 0.4, 20
_GROUP, _SAMPLE = 6, 8


def _texts(conn, document_id: str) -> list[str]:
    """Each page's text, the recognised text where the page needed it (as `technical_query_cited._page_one`)."""
    return [str((r["ocr_text"] or "") if r["needs_ocr"] else (r["native"] or "")) for r in conn.execute(
        "SELECT p.text AS native, p.needs_ocr, o.text AS ocr_text FROM pages p LEFT JOIN page_ocr o ON o.document_id=p.document_id AND "
        "o.page_no=p.page_no WHERE p.document_id=? ORDER BY p.page_no", (document_id,))]  # fmt: skip


#: What was read from a paper's pages, with how much text they held then (a paper read again is read again here).
_READ: dict[tuple, Any] = {}


#: How long a paper's text is taken as unchanged without looking again (seconds): this is asked at every opening of a query.
FRESH = 300
_HELD: dict[str, tuple[float, tuple]] = {}


def _held(conn, document_id: str) -> tuple:
    seen = _HELD.get(document_id)
    if seen is not None and time.monotonic() - seen[0] < FRESH:
        return seen[1]
    held = conn.execute("SELECT COUNT(*), COALESCE(SUM(LENGTH(p.text)),0), COALESCE(SUM(LENGTH(o.text)),0) FROM pages p LEFT JOIN page_ocr o ON "
                        "o.document_id=p.document_id AND o.page_no=p.page_no WHERE p.document_id=?", (document_id,)).fetchone()  # fmt: skip
    _HELD[document_id] = (time.monotonic(), tuple(held))
    return tuple(held)


def _once(conn, what: str, document_id: str, read):
    held, seen = _held(conn, document_id), _READ.get((what, document_id))
    if seen is None or seen[0] != held:
        seen = _READ[(what, document_id)] = (held, read(_texts(conn, document_id)))
    return seen[1]


def _printed_in(texts: list[str]) -> int | tuple[int, str] | None:
    pages = [t for t in texts if t.strip()]
    count: Counter[str] = Counter()
    for text in pages:
        lines = [line for line in text.splitlines() if line.strip()]
        edges = lines[:EDGE_LINES] + lines[max(EDGE_LINES, len(lines) - EDGE_LINES):]
        count.update({m.upper().lstrip("0") or "0" for line in edges for m in _PRINTED.findall(line)})
    if not count:
        return None
    (mark, on), *others = count.most_common(2)
    if on < max(PRINTED_PAGES, PRINTED_SHARE * len(pages)) or (others and others[0][1] == on):
        return None
    return int(mark) if mark.isdigit() else (1, mark)


def printed_revision(conn, document_id: str) -> int | tuple[int, str] | None:
    """The revision the paper prints on most of its pages, in the form of a recorded one (`references._revision`), or None."""
    return _once(conn, "revision", document_id, _printed_in)


def _groups_of_words(texts: list[str]) -> frozenset[int]:
    said = _WORD.findall(" ".join(texts).lower())
    every = (zlib.crc32(" ".join(said[i : i + _GROUP]).encode()) for i in range(len(said) - _GROUP + 1))
    return frozenset(h for h in every if h % _SAMPLE == 0)


def _one_paper(conn, a: str, b: str) -> bool:
    """The two texts largely agree, or too little of one was read to say."""
    x, y = (_once(conn, "words", d, _groups_of_words) for d in (a, b))
    return min(len(x), len(y)) < FEWEST or len(x & y) >= AGREE * max(len(x), len(y))


def _title_key(title: str | None) -> str | None:
    words = _WORD.findall(_TITLE_NOISE.sub(" ", str(title or "")).lower())
    return " ".join(words) if len(words) >= 2 else None


def _number_key(number: str | None) -> str | None:
    key = re.sub(r"[^A-Z0-9]", "", str(number or "").upper())
    return key if len(key) >= 4 else None


def _facts(conn, ids: list[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        marks = ",".join("?" for _ in chunk)
        for r in conn.execute(
            "SELECT document_id, document_number, title, revision, document_date, effective_date, superseded_by FROM "
            f"document_classification WHERE document_role = 'CONTRACT_DOCUMENT' AND document_id IN ({marks})",
            tuple(chunk),
        ):
            out[str(r["document_id"])] = dict(r)
    return out


def _part_keys(conn, document_id: str, facts: dict[str, Any]) -> set[tuple]:
    from . import contract_checks as CC

    keys: set[tuple] = set()
    number = _number_key(facts.get("document_number"))
    if number:
        keys.add(("number", number))
    title = _title_key(facts.get("title"))
    if title:
        keys.add(("title", title))
    try:
        parts = _once(conn, "part", document_id, lambda texts: tuple(CC.package_part([(1, texts[0] if texts else "")])))
    except Exception as exc:  # noqa: BLE001 - a page that cannot be read gives no part key; the other keys stand
        log.info("revision check: page 1 not read for its part (%s)", type(exc).__name__)
        parts = ()
    if parts:
        keys.add(("part", tuple(sorted(str(p) for p in parts))))
    return keys


def _groups(conn, ids: list[str]) -> tuple[list[list[str]], dict[str, dict[str, Any]]]:
    """The held contract documents among `ids` that are one part, in groups of two or more (union of shared keys)."""
    facts = _facts(conn, ids)
    parent = {d: d for d in facts}

    def root(d: str) -> str:
        while parent[d] != d:
            parent[d] = parent[parent[d]]
            d = parent[d]
        return d

    owners: dict[tuple, list[str]] = {}
    for d in sorted(facts):
        for key in sorted(_part_keys(conn, d, facts[d]), key=str):
            for other in owners.setdefault(key, []):
                # one recorded document number is one paper; a shared heading or title is one only when the texts agree
                if root(d) != root(other) and (key[0] == "number" or _one_paper(conn, d, other)):
                    parent[root(d)] = root(other)
            owners[key].append(d)
    groups: dict[str, list[str]] = {}
    for d in facts:
        groups.setdefault(root(d), []).append(d)
    return [sorted(g) for g in groups.values() if len(g) > 1], facts


#: A merged file is the contract book when it has a contents list of its own ("Contract Index") and at least this many parts.
BOOK_PARTS = 5
_BOOK_INDEX = re.compile(r"\bcontract\b.{0,40}\bindex\b|\bindex\b.{0,40}\bcontract\b", re.IGNORECASE)


def in_the_book(conn, ids) -> frozenset[str]:
    """Those of `ids` that are a part of a held contract book (audit of 23 Dec 2026: the newer copies are parts of the one bound contract with its
    index, the older ones are loose tender files). Read from the split's own record of the parts, never from a name or a revision number."""
    ids = {str(d) for d in ids if d}
    if not ids:
        return frozenset()
    books: dict[str, list] = {}
    for r in conn.execute("SELECT parent_id, title, COALESCE(child_id, duplicate_of) AS doc FROM merged_pdf_parts"):
        books.setdefault(str(r["parent_id"]), []).append(r)
    return frozenset(str(r["doc"]) for parts in books.values() if len(parts) >= BOOK_PARTS and any(_BOOK_INDEX.search(str(p["title"] or "")) for p in parts)
                     for r in parts if r["doc"] and str(r["doc"]) in ids)  # fmt: skip


def _order(group: list[str], facts: dict[str, dict[str, Any]], conn) -> dict[str, str]:
    """{id: NEWEST | OLDER | UNKNOWN} for one group, from stored facts only."""
    from .aim_review.references import _revision

    replaced = {d for d in group if facts[d].get("superseded_by")}
    live = [d for d in group if d not in replaced]
    out = {d: OLDER for d in replaced}
    if len(live) == 1:
        out[live[0]] = NEWEST
        return out
    revs = {d: _revision(conn, d) for d in live}
    printed = any(r is None for r in revs.values())
    if printed:
        revs = {d: printed_revision(conn, d) if r is None else r for d, r in revs.items()}
    if all(r is not None for r in revs.values()) and len({type(r) for r in revs.values()}) == 1:
        top = max(revs.values())
        if len(set(revs.values())) == 1 and len({str(facts[d].get("document_date") or "")[:10] for d in live}) == 1:
            return out  # the same revision held twice: neither is older, and there is nothing to warn of
        newest = [d for d in live if revs[d] == top]
        dates = {d: str(facts[d].get("document_date") or "").strip()[:10] for d in live}
        against = printed and any(dates[o] > dates[n] > "" for n in newest for o in live if o not in newest)  # a recorded date says otherwise
        bound = in_the_book(conn, live)
        against = against or bool(bound and not bound & set(newest))  # the contract book holds the lower number: a number alone does not decide
        if len(newest) < len(live) and not against:  # two copies of the newest revision are both the newest
            out.update({d: (NEWEST if d in newest else OLDER) for d in live})
            return out
        if against:
            out.update({d: UNKNOWN for d in live})
            return out
    for column in ("document_date", "effective_date"):
        dates = {d: str(facts[d].get(column) or "").strip()[:10] for d in live}
        if all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) for v in dates.values()):
            top = max(dates.values())
            newest = [d for d in live if dates[d] == top]
            if len(newest) == 1:
                out.update({d: (NEWEST if d in newest else OLDER) for d in live})
                return out
    out.update({d: UNKNOWN for d in live})
    return out


def standings(conn, among) -> dict[str, str]:
    """{document id: NEWEST | OLDER | UNKNOWN} for each held contract document among `among` (ids the caller may read) that shares its
    part with another one among them; a document alone in its part is not listed."""
    ids = sorted({str(d) for d in among or () if d})
    if not ids:
        return {}
    groups, facts = _groups(conn, ids)
    out: dict[str, str] = {}
    for group in groups:
        out.update(_order(group, facts, conn))
    return out


def older_copies(conn, among, question: str | None = None, *, by_text: bool = False) -> frozenset[str]:
    """The older revisions among `among` whose newer one is there too: a new reply never reads them. One the question itself names by its
    revision ("... of Rev 07") stays, so that a query about the change can be answered. `by_text`: one recorded number is no proof by itself
    when both texts were read and do not agree (two annexes filed under one contract number)."""
    standing = standings(conn, among)
    facts = _facts(conn, sorted(standing))
    newest = [d for d, s in standing.items() if s == NEWEST]

    def proven(d: str, n: str) -> bool:  # a paper is left out only for one with its own number, or whose text was compared and largely agrees both ways
        number = _number_key(facts[d].get("document_number"))
        same = bool(number) and number == _number_key(facts[n].get("document_number"))
        if same and not by_text:
            return True
        x, y = (_once(conn, "words", doc, _groups_of_words) for doc in (d, n))
        if same and min(len(x), len(y)) < FEWEST:
            return True
        return min(len(x), len(y)) >= FEWEST and len(x & y) >= AGREE * max(len(x), len(y))

    old = {d for d, s in standing.items() if s == OLDER and any(proven(d, n) for n in newest)}
    named = {m.upper().lstrip("0") or "0" for m in _PRINTED.findall(question or "")}
    if not named or not old:
        return frozenset(old)
    from .aim_review.references import _revision

    def mark(d: str) -> str:
        r = _revision(conn, d)
        r = printed_revision(conn, d) if r is None else r
        return str(r[1] if isinstance(r, tuple) else "" if r is None else r)

    return frozenset(d for d in old if mark(d) not in named)


#: Said in Chat beside an answer that rests on an older copy.
OLDER_CITED = "This answer uses an older revision: {names}. A newer revision of it is held, so check there before you rely on it."


#: The older copies among one set of readable papers, kept this long (seconds): Chat asks several times in one turn.
_OLD: dict[frozenset[str], tuple[float, frozenset[str]]] = {}
OLD_FOR = 60


def _older(conn, allowed) -> frozenset[str]:
    key = frozenset(str(d) for d in allowed or ())
    seen = _OLD.get(key)
    if seen is None or time.monotonic() - seen[0] > OLD_FOR:
        if len(_OLD) > 50:
            _OLD.clear()
        seen = _OLD[key] = (time.monotonic(), older_copies(conn, key, by_text=True))
    return seen[1]


def told_older(conn, rows: list[dict[str, Any]], allowed) -> list[dict[str, Any]]:
    """The passages, in their order, those of an older copy each saying that a newer revision is held (24 Dec 2026: Chat mixed an older revision with the one that
    replaced it). None is left out or moved: the question may ask for that very copy. Copies that cannot be compared are given as before."""
    try:
        old = _older(conn, allowed) if rows else frozenset()
    except Exception as exc:  # noqa: BLE001 - logged by its kind
        log.warning("revision check: the older copies could not be told (%s)", type(exc).__name__)
        return rows
    return [{**r, "revision_note": OLDER_WORDS} if str(r.get("document_id")) in old else r for r in rows] if old else rows


def older_cited(conn, result: dict[str, Any], passages: list[dict[str, Any]], allowed) -> str | None:
    """The line under a Chat answer that rests on an older copy, naming it, or None. `passages`: what the answer was given, numbered from 1; it rests on those it
    cites, and an answer that is a quotation on all of them."""
    cited = {int(n) for n in re.findall(r"\[S(\d{1,3})\b", str(result.get("answer") or ""))} | {n for n in result.get("cited") or [] if isinstance(n, int)}
    used = passages if result.get("answer_type") == "extract" else [p for n, p in enumerate(passages, start=1) if n in cited]
    names = sorted({str(r.get("filename") or "") for r in told_older(conn, used, allowed) if r.get("revision_note")} - {""})
    return OLDER_CITED.format(names=", ".join(names)) if names else None


def words(standing: str | None) -> str | None:
    return OLDER_WORDS if standing == OLDER else UNKNOWN_WORDS if standing == UNKNOWN else None


def ranked(rows: list[dict[str, Any]], standing: dict[str, str]) -> list[dict[str, Any]]:
    """`rows` (evidence rows or passages, each with a `document_id`) with every OLDER revision's row moved after the others, order
    otherwise kept, each row carrying `revision_standing` and `revision_words`."""
    marked = [{**r, "revision_standing": standing.get(str(r.get("document_id"))),
               "revision_words": words(standing.get(str(r.get("document_id"))))} for r in rows]  # fmt: skip
    return [r for r in marked if r["revision_standing"] != OLDER] + [r for r in marked if r["revision_standing"] == OLDER]


def reply_marks(passages: list[dict[str, Any]], cited: list[int]) -> list[str]:
    """The marks beside a reply that cites an older revision, or a copy whose revision is not known (`passages`: what the reply was
    given, numbered from 1; `cited`: the numbers it cites). Flagged for the engineer, never moved or rewritten."""
    older = [n for n in cited if isinstance(n, int) and 1 <= n <= len(passages) and passages[n - 1].get("revision_standing") == OLDER]
    unknown = [n for n in cited if isinstance(n, int) and 1 <= n <= len(passages)
               and passages[n - 1].get("revision_standing") == UNKNOWN]  # fmt: skip
    out = []
    if older:
        out.append(f"{MARK_START}the reply cites an OLDER revision of a contract part ({_sources(older)}); a newer revision is held. "
                   "Check that the newer revision says the same (a limit or a date may have changed) before approval.")
    if unknown:
        out.append(f"{MARK_START}the revision of {_sources(unknown)} is not known: another copy of that contract part is held. "
                   "Check which revision applies before approval.")
    return out


def doubts(conn, passages: list[dict[str, Any]], cited: list[int], allowed) -> list[str]:
    """The mark on each cited source that comes from the newer copy of a contract part while the older copy, also held, reads otherwise there. The higher
    number was USED; that it is the contractual one is for the engineer to confirm (owner, 23 Dec 2026: never assume that the highest revision governs).
    The copy that stands in the contract book needs no such question. Where both copies say the same words there is nothing to decide, and nothing is said."""
    standing = standings(conn, allowed or ())
    old = [d for d, s in standing.items() if s == OLDER]
    if not old:
        return []
    keys: dict[str, set[tuple]] = {}
    facts = _facts(conn, sorted(standing))

    def part(d: str) -> set[tuple]:
        if d not in keys:
            keys[d] = _part_keys(conn, d, facts[d])
        return keys[d]

    bound = in_the_book(conn, standing)
    out = []
    for n in dict.fromkeys(c for c in cited if isinstance(c, int) and 1 <= c <= len(passages)):
        doc = str(passages[n - 1].get("document_id") or "")
        if standing.get(doc) != NEWEST:
            continue
        others = [d for d in old if part(d) & part(doc) and _one_paper(conn, d, doc)]
        if doc in bound and not bound & set(others):
            continue  # the copy used is the one in the contract book, the other one is a loose file: that is the ground, not a doubt
        if others and any(_reads_otherwise(str(passages[n - 1].get("text") or ""), _once(conn, "said", d, _said)) for d in others):
            out.append(n)
    if not out:
        return []
    one = len(out) == 1
    return [f"{MARK_START}{_sources(out)} {'is' if one else 'are'} from the newer copy of a contract part; the older copy held reads differently there. The newer "
            "one was used. Confirm which revision is the contractual one before approval."]


def _said(texts: list[str]) -> str:
    return f" {' '.join(_WORD.findall(' '.join(texts).lower()))} "


def _reads_otherwise(passage: str, other: str) -> bool:
    """A number of the passage stands in other words there, or a tenth of the passage does (page heads aside)."""
    said = _WORD.findall(passage.lower())
    groups = [said[i : i + _GROUP] for i in range(max(1, len(said) - _GROUP + 1))]
    groups = [g for g in groups if g and not {"rev", "revision", "page"} & set(g)]
    missing = [g for g in groups if f" {' '.join(g)} " not in other]
    return any(w.isdigit() for g in missing for w in g) or len(missing) * 10 > len(groups)


def _sources(numbers: list[int]) -> str:
    unique = list(dict.fromkeys(numbers))
    return ("source " if len(unique) == 1 else "sources ") + " and ".join(str(n) for n in unique)
