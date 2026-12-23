"""WHAT THE FORM CITES, LOOKED UP FIRST (the owner's technical-query faults of 26 Nov 2026, fault 4; one module of builders A and C,
lead-4's decision: A's reader and part choice as the base, C's clause finder and every-part lookup inside it).

A technical query's form names where its subject is set ("REF.1 ... Schedule B - Attachment V, Rev 6, Section 7.2"). The evidence search
used to search every contract on the question box's words only. Now, BEFORE that search, what the form itself cites is looked up:

  1. WHERE THE FORM CITES (A): only the form's REFERENCE lines: a references block (`technical_query_questions._REFERENCES`, the
     form reader's own label, up to the next blank line) and numbered reference entries ("REF.1", "Ref 2"). Measured on the 31 stored
     forms (26 Nov 2026): the reference lines held the real citations; the rest of a form held its procedure text ("in accordance with
     sub clause N of Schedule A ...", 20 citations, none of them about the query's subject) and clause numbers of company standards.
  2. WHAT IS CITED (A): the parts each reference line names (the contract code's own part reading, `contract_checks.parts`; a lower part
     belongs to the higher part named before it on the line, "Schedule B - Attachment V" is Attachment V of Schedule B), and the clause
     numbers on THAT line. A line that names a standard gives no clause (it is the standard's).
  3. WHICH CONTRACT (A): the readable contract whose own page-1 heading says it IS that part (`contract_checks.package_part`); of several,
     the main one as a contract review chooses its reference papers (`references.pick`); still tied, or none: said, never guessed.
  4. THE CLAUSE (C): `find_clause`: from the clause's heading line (the locator's own heading reader) to the next heading on that page,
     verbatim, a contents line or a bare heading never; a long clause is cut at a line and the cut is said. Not found in the named
     part: said. A clause of a named part is never looked up in another part (each part numbers its own clauses).
  5. A CLAUSE WITH NO PART on a reference line (C): looked up in EVERY readable part, and listed only where its heading carries the
     reference's own title (A, measured: on the stored forms the part-less sections were sections of non-contract documents, and the
     contracts' clauses of that number were other clauses); more than CITED_PARTS_LISTED: the best fits by the local reranker listed,
     the rest counted. No title on the line: not looked up. A named part with no clause: that contract is searched first.
Every passage listed first is never held back by the listing's cut (`technical_query_contracts.held_back`); the coverage says what
was looked up and found, in how many parts, and what was not held. Nothing leaves the machine; read access only narrows.
"""

from __future__ import annotations

import logging
import re

from . import contract_checks as CC
from .db import connect

log = logging.getLogger(__name__)

# ------------------------------------------------------------------ 1-2 what the form cites (builder A)

#: A clause on a reference line: "clause 4.2", "Clause No. 7", "section 7.2.1", "article 12", "para 3.1", "sub-clause 2.3".
CLAUSE = re.compile(
    r"\b(?:sub-?clause|clause|section|article|para(?:graph)?)\s*(?:no\.?\s*)?(\d{1,3}(?:\.\d{1,3}){0,4})\b",
    re.IGNORECASE,
)
#: A numbered reference entry of a form: "REF.1 ...", "Ref 2: ...", also inside a table cell ("| REF.1 ...").
_REF_ENTRY = re.compile(r"(?:^|\|)\s*ref\.?\s*\d{1,2}\b", re.IGNORECASE)
#: At most this many citations are looked up for one query (a form lists one or two; a pasted list of many is not a citation).
MAX_CITED = 5

Part = tuple[
    tuple[str, str], tuple[str, str] | None
]  # (label, the higher part it belongs to), as `contract_checks.parts`


def reference_lines(texts: list[str]) -> list[str]:
    """The form's reference lines: a references block (the form reader's label, up to the next blank line) and numbered entries."""
    from .technical_query_questions import _REFERENCES

    out: list[str] = []
    for text in texts:
        block = False
        for line in str(text or "").splitlines():
            if _REFERENCES.match(line):
                block = True
                continue
            if block and not line.strip():
                block = False
                continue
            if (block or _REF_ENTRY.search(line)) and line.strip():
                out.append(line.strip())
    return out


def _line_parts(line: str) -> list[Part]:
    """The deepest parts a line names; a lower part with no higher part of its own belongs to the nearest higher part named BEFORE it."""
    found = CC.parts(line)
    out: list[Part] = []
    for i, ((key, parent), _at) in enumerate(found):
        depth = CC.DEPTH.get(key[0], 9)
        if parent is None:
            higher = [k for (k, _p), _a in found[:i] if CC.DEPTH.get(k[0], 9) < depth]
            parent = higher[-1] if higher else None
        out.append((key, parent))
    parents = {p for _k, p in out if p}
    return [(k, p) for k, p in out if k not in parents]


def cited(texts: list[str]) -> list[tuple[Part | None, str | None]]:
    """(part or None, clause or None) for each citation of the form's REFERENCE lines, in order, each once, at most MAX_CITED. A clause
    belongs to a part on the same line; a line naming a standard gives no clause; a clause on a line naming no part has no part."""
    from .standard_ids import cited_standards

    pairs: list[tuple[Part | None, str | None]] = []
    for line in reference_lines(texts):
        clauses = [] if cited_standards(line) else CLAUSE.findall(line)
        parts = _line_parts(line)
        for part in parts:
            pairs += [(part, c) for c in clauses] or [(part, None)]
        if not parts:
            pairs += [(None, c) for c in clauses]
    out: list[tuple[Part | None, str | None]] = []
    for pair in pairs:
        if pair not in out:
            out.append(pair)
    named = {p for p, c in out if c and p}
    return [(p, c) for p, c in out if c or p not in named][
        :MAX_CITED
    ]  # a part named with a clause needs no clause-less entry


_WORD = re.compile(r"[^\W\d_]{3,}")


def title_words(line: str, clause: str) -> set[str]:
    """The title a reference line gives after a clause number ("Section 7.2 Process Design" -> {process, design}), folded, at most six
    words; none when the number ends the line."""
    m = re.search(rf"(?<![\d.]){re.escape(clause)}(?![\d])", line)
    after = line[m.end() :] if m else ""
    return {w.lower() for w in _WORD.findall(after)[:6]}


def titles(texts: list[str]) -> dict[str, set[str]]:
    """{clause with no part: the title words its reference line gives} (`title_words`)."""
    from .standard_ids import cited_standards

    out: dict[str, set[str]] = {}
    for line in reference_lines(texts):
        if cited_standards(line) or _line_parts(line):
            continue
        for clause in CLAUSE.findall(line):
            out.setdefault(clause, title_words(line, clause))
    return out


def cited_standard_refs(texts: list[str], named: list[str] | None = None, *, body: bool = False,
                        families: frozenset[str] = frozenset()) -> list[tuple[str, str | None]]:  # fmt: skip
    """(standard as the form names it, clause or None) for each standard the form's reference lines cite AND, from 2 Dec 2026, each one
    the request's own sentences name (`named`: the question; a held standard named in the question was never looked up by name, the
    blind CFC benchmark's held-but-missed case). One standard on a line: a clause on that line is its own. Several on one line: each is
    searched first with no clause guessed (such a line used to be skipped). The owner, 26 Nov 2026: query evidence includes the
    standards we hold. `body` (22 Dec 2026): every other line of the form too, after the reference lines and the question (at most
    MAX_NAMED_STANDARDS in all); `families`: the company-standard families of the readable held books, so a company standard named in
    the form is read only for a family the library holds."""
    lines = reference_lines(texts) + [ln.strip() for t in (named or []) for ln in str(t or "").splitlines() if ln.strip()]
    if body:  # then every other line of the form: a rule book named in its body (live read of 22 Dec 2026: 5 of 12 missed so)
        lines += [ln.strip() for t in texts for ln in str(t or "").splitlines() if ln.strip()]
    out: list[tuple[str, str | None]] = []
    named_at = len(reference_lines(texts)) + sum(1 for t in (named or []) for ln in str(t or "").splitlines() if ln.strip())
    for n, line in enumerate(lines):
        names = _names_on(line, families)
        if len(names) == 1:
            refs = [(names[0], c) for c in CLAUSE.findall(line)] or [(names[0], None)]
        else:
            refs = [(name, None) for name in names]
        for ref in refs:
            # a body line adds a book not named yet (or a clause of one); a bare repeat of a book already listed adds nothing
            if ref in out or (n >= named_at and ref[1] is None and any(_same_name(ref[0], o[0]) for o in out)):
                continue
            out.append(ref)
    return out[: MAX_NAMED_STANDARDS if body else MAX_CITED]


#: With the form's body read too, at most this many named rule books (and clauses of them) are looked up first.
MAX_NAMED_STANDARDS = 8


def _names_on(line: str, families: frozenset[str] = frozenset()) -> list[str]:
    """The standards a line names: the public families (`standard_ids.cited_standards`) and the company standards whose FAMILY a
    readable held book has (`standard_ids.company_citations`; never by a name's shape alone), each once."""
    from .standard_ids import cited_standards, company_citations, flat_key

    names = cited_standards(line)
    seen = {flat_key(n) for n in names}
    for name, _start, _end in company_citations(line, families) if families else []:
        if flat_key(name) not in seen:
            seen.add(flat_key(name))
            names.append(name)
    return names


def _same_name(a: str, b: str) -> bool:
    from .standard_ids import flat_key

    return flat_key(a) == flat_key(b)


# ------------------------------------------------------------------ 3 which contract (builder A)


def _page_one(conn, document_id: str) -> str:
    """Page 1's text as every other page is read (`_part_pages`): the recognised text when the page needs it (a scanned page 1 whose
    stored text layer is junk would hide the part's heading; review of builder C, 26 Nov 2026). Page 1 only."""
    row = conn.execute(
        "SELECT p.text AS native,p.needs_ocr,o.text AS ocr_text FROM pages p LEFT JOIN page_ocr o "
        "ON o.document_id=p.document_id AND o.page_no=p.page_no WHERE p.document_id=? AND p.page_no=1",
        (document_id,),
    ).fetchone()
    if row is None:
        return ""
    return str((row["ocr_text"] or "") if row["needs_ocr"] else (row["native"] or ""))


def which(contracts: list[str], part: Part) -> list[str]:
    """The readable contract that IS this part by its own page-1 heading (a part cited with no higher part matches it under any); of
    several, the main one (`references.pick`: the main schedule over its attachments, then the highest recorded revision), else all."""
    from .aim_review import references

    key, parent = part
    with connect() as conn:
        out = [d for d in contracts
               if any(k == key and (parent is None or p == parent) for k, p in CC.package_part([(1, _page_one(conn, d))]))]  # fmt: skip
        return references.pick(conn, out) if len(out) > 1 else out


# ------------------------------------------------------------------ 4 the clause in a part (builder C)

#: A heading's leading number: "4.2.1 Title", "Clause 7 Title", "Article 9.3 Title".
_HEADING_NUMBER = re.compile(r"^(?:[A-Za-z]+\s+)?(\d+(?:\.\d+)*)\b")
#: A contents line: a title running into leader dots or ending in a page number ("4.2.1 Painting ........ 12").
_CONTENTS = re.compile(r"(?:\.{3,}|\s{2,})\s*\d+\s*$|\s\d{1,3}\s*$")
#: The longest clause text kept as one passage; a longer clause is cut at a line, and the cut is said (`shortened`), never silent.
MAX_CLAUSE_CHARS = 3000
#: A clause with no part, held by more parts than this: the best-fitting ones are listed, the rest counted.
CITED_PARTS_LISTED = 3


def _number_of(heading: str) -> str | None:
    if heading.startswith("Item "):
        return None  # a list item, not the clause itself
    m = _HEADING_NUMBER.match(heading)
    return m.group(1) if m else None


def find_clause(pages: list[tuple[int, str]], number: str, max_chars: int = MAX_CLAUSE_CHARS) -> dict | None:
    """The clause `number` in one part's pages: `{"page", "heading", "text", "shortened"}` from its heading line to the next heading on
    that page, verbatim lines. A contents line, or a heading with no text under it, is not the clause; of several, the one with the most
    text. None when the part does not hold it. `max_chars`: the longest text kept (the investigation reads a clause whole, up to more)."""
    from .technical_query_match import _headings

    best: dict | None = None
    for page_no, text in pages:
        lines = (text or "").splitlines()
        heads = _headings(lines)
        for n, (i, heading) in enumerate(heads):
            if _number_of(heading) != number or _CONTENTS.search(lines[i].rstrip()):
                continue
            end = heads[n + 1][0] if n + 1 < len(heads) else len(lines)
            body = [line for line in lines[i:end] if line.strip()]
            if len(body) < 2:
                continue  # a heading alone (or a heading with its title on the next line and nothing more)
            kept, size = [], 0
            for line in body:
                if kept and size + len(line) > max_chars:
                    break
                kept.append(line)
                size += len(line) + 1
            found = {"page": page_no, "heading": heading, "text": "\n".join(kept), "shortened": len(kept) < len(body), "size": len("\n".join(body)), "line": i}  # fmt: skip
            if best is None or found["size"] > best["size"]:
                best = found
    return best or _clause_by_number(pages, number, max_chars)


#: A line that opens with a clause number of two levels or more, whatever follows it.
_OPENS = re.compile(r"^\s*(?:clause|article|section|paragraph|sub-?clause)?\s*(\d{1,3}(?:\.\d{1,3}){1,5})\.?(?=\s|$)[ \t]*(.*)$", re.IGNORECASE)
_WORDS = re.compile(r"[A-Za-z]{2,}")
#: The line before ends as a reference to what follows it.
_REFERS = re.compile(r"(?:\b(?:clauses?|sub-?clauses?|sections?|articles?|para(?:graph)?s?|items?|tables?|figures?|and|or|to|of|in|with|see|per|by|under|the)|,|\w-)\s*$", re.IGNORECASE)
#: A neighbour clause stands within this many numbered lines of a real clause.
NEAR = 40


def _opening_lines(lines: list[str]) -> list[tuple[int, str]]:
    """(line, number) of each line that opens a clause with a sentence."""
    out = []
    for i, line in enumerate(lines):
        m = _OPENS.match(line)
        if m is None:
            continue
        before = next((x for x in reversed(lines[max(0, i - 3) : i]) if x.strip()), "")
        after = next((x for x in lines[i + 1 : i + 3] if x.strip()), "")
        said = m.group(2).strip() or after
        # a contents line ("10.2 Below grade 26"); a long line that only ends with a number ("... of Table 4") is a sentence
        # and the second half of "in line with clauses / 10.2 and 10.3 of ..." is a reference: no clause opens with a small letter
        first = next((c for c in said if c.isalpha()), "")
        if not first.isupper() or _REFERS.search(before) or len(_WORDS.findall(said)) < 2 or (_CONTENTS.search(said.rstrip()) and (len(said.split()) <= 9 or "..." in said)):
            continue
        out.append((i, m.group(1)))
    return out


#: The pages after its own on which the rest of a clause is looked for.
PAGES_ON = 3


def _openings(lines: list[str]) -> dict[int, str]:
    """{line: number} of every line that opens a clause; "subject to Sub-" / "Article 2.2 of ..." goes on with a sentence and opens none."""
    from .technical_query_match import _headings

    def refers(i: int) -> bool:
        return bool(_REFERS.search(next((x for x in reversed(lines[max(0, i - 3) : i]) if x.strip()), "")))

    heads = {i: n for i, h in _headings(lines) if (n := _number_of(h)) and "..." not in lines[i] and not refers(i)}
    return heads | dict(_opening_lines(lines))


#: The title line of the next part of a contract ("APPENDIX A PUMPS", "Attachment 2"), and the lines at a page's edge where its own number stands.
_NEXT_PART = re.compile(r"^\s*(?:(?:APPENDIX|ATTACHMENT|ANNEX|EXHIBIT|SCHEDULE)\s+[\"'\u201c]?[A-Z0-9]{1,4}\b|(?:Appendix|Attachment|Annex|Exhibit|Schedule)\s+[A-Z0-9]{1,4}\s*$)")
EDGE = 3


def _leaves(lines: list[str], number: str | None, *, inside: bool, printed: frozenset[str] = frozenset()) -> int | None:
    """The first line that opens anything else than the clause `number`. `inside`: its own sub-clauses belong to it. `printed`: the lines every page
    prints (a running "SCHEDULE A"). A number of one level at the page's edge is the page's own. None when the page holds no other."""
    opens = _openings(lines)
    own = tuple(map(int, number.split("."))) if number else ()
    said = [i for i, line in enumerate(lines) if line.strip()]
    edge = {*said[:EDGE], *said[-EDGE:]}
    for i in said:
        if _NEXT_PART.match(lines[i]) and lines[i].strip() not in printed and not (i and _REFERS.search(lines[i - 1])):
            return i
        if i not in opens:
            continue
        n = tuple(map(int, opens[i].split(".")))
        its_own = n == own or (inside and bool(own) and n[: len(own)] == own)
        page_number = len(n) == 1 and i in edge and not (own and n[0] == own[0] + 1)
        if not its_own and not page_number:
            return i
    return None


def _rest(pages: list[tuple[int, str]], page: int, line: int, number: str | None, *, inside: bool, max_chars: int) -> tuple[list[str], int, bool]:
    """(the lines of the clause from `line` of `page` on, over the page's end to where another clause opens; the page of the last one; cut short)."""
    kept: list[str] = []
    size, last = 0, page
    near = [(no, text) for no, text in pages if page <= no <= page + PAGES_ON]
    lines_of = [{x.strip() for x in (text or "").splitlines()} for _no, text in near]
    printed = frozenset(x for x in set().union(*lines_of) if sum(x in one for one in lines_of) > 1)
    for no, text in near:
        lines = (text or "").splitlines()
        first = line if no == page else 0
        end = _leaves(lines[first + 1 :] if no == page else lines, number, inside=inside, printed=printed)
        stop = len(lines) if end is None else end + (first + 1 if no == page else 0)
        for said in (x for x in lines[first:stop] if x.strip()):
            if kept and size + len(said) > max_chars:
                return kept, last, True
            kept.append(said)
            size, last = size + len(said) + 1, no
        if end is not None:
            return kept, last, False
    return kept, last, False


def whole_clause(pages: list[tuple[int, str]], number: str, max_chars: int = MAX_CLAUSE_CHARS, *, inside: bool = True) -> dict | None:
    """`find_clause`, with what stands on the next pages (23 Dec 2026: the contract's order of precedence runs over a page; only its first half, which
    stops inside a sentence, was ever given, and which paper controls stands in the second). `inside`: with its sub-clauses. Verbatim lines, `page_end`
    the page of the last one."""
    found = find_clause(pages, number, max_chars)
    if found is None:
        return None
    kept, last, cut = _rest(pages, found["page"], found["line"], number, inside=inside, max_chars=max_chars)
    return {**found, "text": "\n".join(kept), "page_end": last, "shortened": cut}


#: The longest passage that is given its rest (what one source hands to the reply's writer), and the lines a page may print under its last sentence.
MOST_PASSAGE, FOOT_LINES = 3000, 4
_ENDED = re.compile(r"[.;:?!][\"'\u201d\u2019)\]]*$")


def run_on(conn, passage: dict) -> dict:
    """A found passage that stops inside a sentence at the foot of its page, with the rest of its clause from the next pages; else unchanged."""
    text, doc = str(passage.get("text") or "").strip(), passage.get("document_id")
    start = passage.get("page_start")
    end = passage.get("page_end") or start
    words = " ".join(text.split())
    if not doc or start is None or passage.get("evidence_kind") or passage.get("whole_entry") or passage.get("cited") or "|" in text or not words or _ENDED.search(words) or len(text) >= MOST_PASSAGE:
        return passage
    pages = [(no, said) for no, said in _part_pages(conn, doc) if start <= no <= end + PAGES_ON]
    lines = next(((said or "").splitlines() for no, said in pages if no == end), [])
    tail = words[-60:]
    at = next((i for i in range(len(lines) - 1, -1, -1) if tail in " ".join(" ".join(lines[max(0, i - 8) : i + 1]).split())), None)
    while at and tail in " ".join(" ".join(lines[max(0, at - 9) : at]).split()):
        at -= 1  # the line on which it ends, not one below it
    if at is None or len([x for x in lines[at + 1 :] if x.strip()]) > FOOT_LINES or not any(no > end for no, _t in pages):
        return passage
    opens = _openings(lines[: at + 1])
    kept, last, _cut = _rest(pages, end, at, opens[max(opens)] if opens else None, inside=True, max_chars=MOST_PASSAGE - len(text))
    if last == end:
        return passage
    joined = " ".join(" ".join(kept).split())
    rest = joined[joined.index(tail[-20:]) + len(tail[-20:]) :] if tail[-20:] in joined else ""
    return {**passage, "text": f"{text}{rest}", "page_end": last} if rest else passage


def _clause_by_number(pages: list[tuple[int, str]], number: str, max_chars: int) -> dict | None:
    """The clause whose first line is a sentence, not a title ("10.2 All below grade ..."), which the heading reader does not take (23 Dec
    2026: about one clause in four of the held books). Taken only when the clause before it, the one after it or its first sub-clause
    stands near it, so a value in a table is never read as a clause."""
    if "." not in number:
        return None
    by = {no: (text or "").splitlines() for no, text in pages}
    starts = [(no, i, n) for no, lines in by.items() for i, n in _opening_lines(lines)]
    places: dict[str, list[int]] = {}
    for k, (_no, _i, n) in enumerate(starts):
        places.setdefault(n, []).append(k)
    *front, last = number.split(".")
    near = [*(".".join([*front, str(int(last) + step)]) for step in (-1, 1)), f"{number}.1"]
    best: dict | None = None
    for k in places.get(number, []):
        if not any(abs(k - j) <= NEAR for n in near for j in places.get(n, [])):
            continue
        no, i, _n = starts[k]
        end = starts[k + 1][1] if k + 1 < len(starts) and starts[k + 1][0] == no else len(by[no])
        body = [line for line in by[no][i:end] if line.strip()]
        kept = body[:1]
        for line in body[1:]:
            if len("\n".join(kept)) + len(line) + 1 > max_chars:
                break
            kept.append(line)
        opening = " ".join(" ".join(body[:2]).split()[:9])
        found = {"page": no, "heading": opening, "text": "\n".join(kept), "shortened": len(kept) < len(body), "size": len("\n".join(body)), "line": i}
        if best is None or found["size"] > best["size"]:
            best = found
    return best


def _part_pages(conn, document_id: str) -> list[tuple[int, str]]:
    rows = conn.execute(
        "SELECT p.page_no,p.text AS native,p.needs_ocr,o.text AS ocr_text FROM pages p LEFT JOIN page_ocr o "
        "ON o.document_id=p.document_id AND o.page_no=p.page_no WHERE p.document_id=? ORDER BY p.page_no",
        (document_id,),
    ).fetchall()
    return [
        (r["page_no"], (r["ocr_text"] or "") if r["needs_ocr"] else (r["native"] or ""))
        for r in rows
    ]


def _scored(question: str, hits: list[dict]) -> None:
    """Each hit's own reranker score against the question, in place (None when the reranker is not available)."""
    from . import reranker

    if not hits:
        return
    try:
        scores = dict(
            reranker.rerank(question, [(str(n), h["text"]) for n, h in enumerate(hits)])
        )
    except Exception as exc:  # noqa: BLE001 - the passages stay listed, unscored; the type is logged
        log.warning(
            "technical query: cited clauses could not be scored (%s)",
            type(exc).__name__,
        )
        scores = {}
    for n, hit in enumerate(hits):
        hit["rerank_score"] = scores.get(str(n))
        hit["score"] = hit["rerank_score"]


# ------------------------------------------------------------------ 5 a clause with no part: every part (builder C)


def same_title(heading: str, words: set[str]) -> bool:
    """The heading names the reference's own title: at least two of its title words (all of them when it gives fewer than two)."""
    have = {w.lower() for w in _WORD.findall(heading)}
    return bool(words) and len(have & words) >= min(2, len(words))


def in_every_part(
    clause: str, contracts: list[str], question: str, words: set[str] | None = None
) -> tuple[list[dict], dict]:
    """(passages of the parts holding `clause` under the reference's own title, its counts). Every readable part is looked in; a part
    whose clause of that number has ANOTHER title is not the cited clause (measured on the stored forms, 26 Nov 2026: a part-less
    "Section 13" or "Section 7.2" named a section of a non-contract document, and the contracts' clauses of that number were other
    clauses), so it is counted apart and never listed. No title (`words` empty): nothing is looked up. More than CITED_PARTS_LISTED
    holding it: the best fits by the reranker listed, the rest counted. A part that cannot be read is counted as not read."""
    c = {
        "clause": clause,
        "found_in": 0,
        "of": len(contracts),
        "failed": 0,
        "shortened": 0,
        "not_listed": 0,
        "other_title": 0,
    }
    if not words:
        return [], c
    found_here: list[dict] = []
    with connect() as conn:
        for document_id in contracts:
            try:
                pages = _part_pages(conn, document_id)
            except Exception as exc:  # noqa: BLE001 - counted as not read in the coverage line
                log.warning(
                    "technical query: a contract part could not be read for a cited clause (%s)",
                    type(exc).__name__,
                )
                c["failed"] += 1
                continue
            found = whole_clause(pages, clause)
            if not found:
                continue
            if not same_title(found["heading"], words):
                c["other_title"] += 1
                continue
            c["found_in"] += 1
            c["shortened"] += 1 if found["shortened"] else 0
            found_here.append({"document_id": document_id, "page_start": found["page"], "page_end": found["page_end"], "text": found["text"],
                               "locator": found["heading"], "cited": clause})  # fmt: skip
    _scored(question, found_here)
    if len(found_here) > CITED_PARTS_LISTED:
        found_here.sort(
            key=lambda h: (
                h.get("rerank_score") is None,
                -(h.get("rerank_score") or 0.0),
            )
        )
        c["not_listed"] = len(found_here) - CITED_PARTS_LISTED
        found_here = found_here[:CITED_PARTS_LISTED]
    return found_here, c


def _every_part_line(c: dict, titled: bool = True) -> str:
    if not titled:
        return f"clause {c['clause']} (no part named, no title): not looked up; it names no contract part"
    line = f"clause {c['clause']} (no part named): found under its title in {c['found_in']} of {c['of']} contract parts"
    if c.get("other_title"):
        line += f"; {c['other_title']} hold a clause of that number with another title (not listed)"
    if c.get("not_listed"):
        line += f", the {c['found_in'] - c['not_listed']} that best fit the question listed, {c['not_listed']} more not listed"
    if c["failed"]:
        line += f", {c['failed']} could not be read"
    return line


# ------------------------------------------------------------------ the step (builders A and C)


#: Said for a rule book the query names that no held book the caller may read answers (a book the caller may not read is never named
#: or told apart: the same words).
NOT_HELD = "named in the query, not held among the standards you may read"


def _standards_first(
    texts: list[str], standards: list[dict], question: str, search_one, named: str | None = None
) -> tuple[list[dict], list[str], list[list[str]]]:
    """The standards the form's reference lines cite, looked up in the held standards the caller may read (`standards`: library
    entries; `applicability.find_standard`, the app's one lookup): the cited clause by its heading, else that standard searched first."""
    from . import applicability, standard_ids
    from .aim_review import library as L

    hits: list[dict] = []
    said: list[str] = []
    docs_of: list[list[str]] = []  # the documents each line rests on (ids): a viewer who may not open one is not shown the line
    # the company families of the books the caller may read (never a family held only in a book the caller may not open)
    families = frozenset(f for e in standards if (f := standard_ids.company_family(L.identifier_of(e))))
    # every rule book NAMED in the query (its reference lines, its question, and the body of its form), resolved against the held
    # books the caller may read by the app's one lookup (`applicability.find_standard`): held, it is looked up first; not held, said
    for name, clause in cited_standard_refs(texts, [named] if named else None, body=True, families=families):
        where = f"{name} clause {clause}" if clause else name
        entry = applicability.find_standard(standards, name)
        if entry is None:
            said.append(f"{where}: {NOT_HELD}")
            docs_of.append([])
            continue
        doc = entry["id"]
        docs_of.append([str(doc)])
        if not clause:
            own = [
                dict(h, cited=True)
                for h in (search_one(doc) or [])[:CITED_PARTS_LISTED]
                if (h.get("text") or "").strip()
            ]
            hits += own
            said.append(
                f"{where}: searched first ({len(own)} passage{'s' if len(own) != 1 else ''})"
            )
            continue
        try:
            with connect() as conn:
                found = whole_clause(_part_pages(conn, doc), clause)
        except Exception as exc:  # noqa: BLE001 - one unreadable document is said; the form's other citations go on (review of builder C)
            log.warning(
                "technical query: a cited document could not be read (%s)",
                type(exc).__name__,
            )
            said.append(f"{where}: that document could not be read")
            continue
        if found is None:
            said.append(f"{where}: the clause was not found in that standard")
            continue
        hit = {"document_id": doc, "page_start": found["page"], "page_end": found["page_end"], "text": found["text"],
               "locator": f"{name}, {found['heading']}", "cited": clause}  # fmt: skip
        _scored(question, [hit])
        hits.append(hit)
        said.append(f"{where}: found on page {found['page']}")
    return hits, said, docs_of


#: The start of the looked-up part of a query's coverage line (`technical_query_contracts.search_all`).
LOOKED_UP = " Looked up first, as the form cites them: "
#: A stored line that rests on a held document (found, searched, not read, not found in it, held twice): an older row that stored no ids
#: is shown such a line only in the development mode (rule 5: who ran the search may read more than who looks).
_RESTS_ON_A_DOCUMENT = re.compile(r": (?:found on page|searched first|that document could not be read|the clause was not found in that|"
                                  r"held more than once)|clause [^:]{1,40} (?:found|not found) in ", re.IGNORECASE)  # fmt: skip


def coverage_for(coverage: dict | None, may_read, unrestricted: bool = False) -> dict | None:
    """The query's coverage as THIS VIEWER is shown it (review A of #2329, rule 5): the lines of what was looked up first are worked
    out in the scope of whoever ran the search; each line whose documents (stored ids) the viewer may not open is left out, unnamed,
    and counted. `may_read(document_id) -> bool`."""
    if not isinstance(coverage, dict) or "cited_first" not in coverage:
        return coverage
    lines = list(coverage.get("cited_first") or [])
    docs = coverage.get("cited_first_docs")
    shown: list[str] = []
    withheld = 0
    for n, line in enumerate(lines):
        rests = docs[n] if isinstance(docs, list) and n < len(docs) and isinstance(docs[n], list) else None
        if rests is None:  # stored before the ids were kept
            ok = unrestricted or not _RESTS_ON_A_DOCUMENT.search(str(line))
        else:
            ok = unrestricted or all(may_read(str(d)) for d in rests)
        if ok:
            shown.append(str(line))
        else:
            withheld += 1
    stored = str(coverage.get("line") or "")
    base, tail = stored.split(LOOKED_UP, 1)[0], ""
    if LOOKED_UP in stored:  # what follows the looked-up lines (a note added after the search) is kept
        rest, joined = stored.split(LOOKED_UP, 1)[1], "; ".join(str(x) for x in lines) + "."
        tail = rest[len(joined):] if rest.startswith(joined) else ""
    line = base + (LOOKED_UP + "; ".join(shown) + "." if shown else "") + tail
    if withheld:
        line += (f" {withheld} more looked-up line{'s' if withheld != 1 else ''} rest{'s' if withheld == 1 else ''} on a document you "
                 "may not open.")  # fmt: skip
    out = {k: v for k, v in coverage.items() if k not in ("cited_first_docs", "line_base")}
    return {**out, "cited_first": shown, "cited_first_withheld": withheld, "line": line}


def cited_first(
    texts: list[str],
    contracts: list[str],
    question: str,
    search_one,
    standards: list[dict] | None = None,
    named: str | None = None,
) -> dict:
    """`{"hits": [...passages listed first...], "said": [...one plain line per citation...], "cited": [...counts...]}`.
    `search_one(document_id)` is the general search of ONE document, for a cited part or standard with no clause. `standards`: the
    held standards the caller may read (library entries), for the standards the form cites."""
    hits: list[dict] = []
    said: list[str] = []
    docs_of: list[list[str]] = []
    counts: list[dict] = []
    if standards:
        hits, said, docs_of = _standards_first(texts, standards, question, search_one, named)
    named_titles = titles(texts)
    for part, clause in cited(texts):
        if part is None:
            words = named_titles.get(str(clause)) or set()
            found, c = in_every_part(str(clause), contracts, question, words)
            hits += found
            counts.append(c)
            said.append(_every_part_line(c, bool(words)))
            docs_of.append(sorted({str(h.get("document_id")) for h in found if h.get("document_id")}))
            continue
        name = CC._name(part)
        where = f"{name} clause {clause}" if clause else name
        docs = which(contracts, part)
        if not docs:
            said.append(f"{where}: not held among the contracts you may read")
            docs_of.append([])
            continue
        if len(docs) > 1:
            said.append(f"{where}: held more than once, not chosen")
            docs_of.append(sorted(str(d) for d in docs))
            continue
        doc = docs[0]
        docs_of.append([str(doc)])
        if not clause:
            own = [
                dict(h, cited=True)
                for h in (search_one(doc) or [])[:CITED_PARTS_LISTED]
                if (h.get("text") or "").strip()
            ]
            hits += own
            said.append(
                f"{where}: searched first ({len(own)} passage{'s' if len(own) != 1 else ''})"
            )
            continue
        try:
            with connect() as conn:
                found = whole_clause(_part_pages(conn, doc), clause)
        except Exception as exc:  # noqa: BLE001 - one unreadable document is said; the form's other citations go on (review of builder C)
            log.warning(
                "technical query: a cited document could not be read (%s)",
                type(exc).__name__,
            )
            said.append(f"{where}: that document could not be read")
            continue
        if found is None:
            said.append(f"{where}: the clause was not found in that contract")
            continue
        hit = {"document_id": doc, "page_start": found["page"], "page_end": found["page_end"], "text": found["text"],
               "locator": f"{name}, {found['heading']}", "cited": clause}  # fmt: skip
        _scored(question, [hit])
        hits.append(hit)
        said.append(f"{where}: found on page {found['page']}" + (" (shown in part; the page holds the rest)" if found["shortened"] else ""))  # fmt: skip
    return {"hits": hits, "said": said, "said_docs": docs_of, "cited": counts}
