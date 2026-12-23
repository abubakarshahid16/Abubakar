"""DOES A BASIS LINE NAME THE PAPER ITS WORDS COME FROM? (mark of 23 Dec 2026: a letter named one standard while its words stood in another; a
wrong clause number beside a right paper carried no label.)

Each line of a reply's Basis names a source and cites it. Code compares the two: a line that names a standard, while the cited document is
another standard; and a clause number that is printed nowhere on the cited page nor on the pages before it that its clause may open on. The
engineer is told beside the reply (`MARK`); the reply itself is never changed. What cannot be read is not judged. Nothing is logged but counts.
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

MARK = "Check this line of the Basis: "
#: A clause may open this many pages before the cited one.
PAGES_BEFORE = 6
_LINE = re.compile(r"^(?:[-*\u2022]|\d{1,2}[.)])?[ \t]*(\S.*\[S\d{1,3}.*)$")


def _basis_lines(answer: str) -> list[str]:
    from .answer import _BASIS_LINE

    out: list[str] = []
    inside = False
    for line in (answer or "").splitlines():
        if _BASIS_LINE.match(line):
            inside = True
        elif inside and line.lstrip().startswith("**"):
            inside = False
        elif inside and (m := _LINE.match(line.strip())):
            out.append(m.group(1))
    return out


def _paper(conn, document_id: str) -> str:
    """The document's own file name, title and number."""
    row = conn.execute("SELECT d.filename, c.title, c.document_number FROM documents d LEFT JOIN document_classification c ON c.document_id=d.id "
                       "WHERE d.id=?", (document_id,)).fetchone()  # fmt: skip
    return " | ".join(re.sub(r"[_]+", " ", str(x)) for x in (row or ()) if x)


def _pages(conn, passage: dict) -> str:
    first = passage.get("page_start")
    if first is None:
        return ""
    last = min(int(passage.get("page_end") or first), int(first) + 3)
    rows = conn.execute("SELECT p.text AS native, p.needs_ocr, o.text AS ocr FROM pages p LEFT JOIN page_ocr o ON o.document_id=p.document_id AND "
                        "o.page_no=p.page_no WHERE p.document_id=? AND p.page_no BETWEEN ? AND ?",
                        (passage.get("document_id"), int(first) - PAGES_BEFORE, last)).fetchall()  # fmt: skip
    return "\n".join(str((r["ocr"] or "") if r["needs_ocr"] else (r["native"] or "")) for r in rows)


#: The line OPENS with the standard it names as its source: nothing but a clause, a page or the end follows ("SAES-X-000, clause 4.3"), never "ABC A1
#: pipe per ...", where it is what the source speaks of.
_NEXT = re.compile(r"[ \t]{0,2}(?:[,:;(\u2013\u2014-][ \t]{0,2})?(?:$|\.?$|(?:sub-?)?clauses?\b|sections?\b|para|table\b|page\b|item\b|annex\b|appendix\b|rev)", re.IGNORECASE)


def _opens_with(words: str, names: list[str]) -> str | None:
    lead = re.sub(r"^(?:the[ ]|company[ ]|standard[ ]){0,3}", "", words.strip(" *"), flags=re.IGNORECASE)
    return next((n for n in names if lead.startswith(n) and _NEXT.match(lead[len(n) :])), None)


def _wrong(conn, line: str, cited: list[dict]) -> str | None:
    from .answer import _QUOTED_CITATION
    from .answer_sections import clause_numbers
    from .standard_ids import cited_standards, parse, same_standard

    words = _QUOTED_CITATION.sub(" ", line)
    named = cited_standards(words)
    papers = [cited_standards(_paper(conn, str(p.get("document_id") or ""))) for p in cited]
    source = _opens_with(" ".join(words.split()), named)
    if source and papers and all(papers) and parse(source) and not any(same_standard(source, own) for paper in papers for own in paper):
        families = {i.literal_key().split()[0] for i in (parse(own) for paper in papers for own in paper) if i}
        if parse(source).literal_key().split()[0] in families:  # two standards of one family with different numbers; else the names cannot be compared
            return "the standard it names is not the document its words come from"
    if named and len(cited) > 1 or len(named) > 1:
        return None  # several papers in one line: which clause belongs to which is not known
    numbers = [n for n in clause_numbers(words) if "." in n]
    if not numbers:
        return None
    printed = "\n".join(t for p in cited for t in (str(p.get("text") or ""), str(p.get("locator") or ""), str(p.get("section") or ""), _pages(conn, p)))
    if len(printed) < 200:
        return None  # not read
    printed = re.sub(r"(?<=\d)[ \t]?\.[ \t]?(?=\d)", ".", printed)
    missing = [n for n in numbers if not re.search(r"(?<![\d.])" + re.escape(n) + r"(?!\d)", printed)]
    return f"clause {', '.join(missing)} is not printed on the page its words come from" if missing else None


def marks(answer: str, passages: list[dict]) -> list[str]:
    """One mark for each Basis line whose named standard or clause is not where its words stand; none when nothing can be compared."""
    from .answer import _QUOTED_CITATION
    from .db import connect

    lines = _basis_lines(answer)
    if not lines:
        return []
    out: list[str] = []
    try:
        with connect() as conn:
            for line in lines:
                cited = [passages[n - 1] for n in dict.fromkeys(int(m.group(1)) for m in _QUOTED_CITATION.finditer(line))
                         if 1 <= n <= len(passages) and isinstance(passages[n - 1], dict)]  # fmt: skip
                why = _wrong(conn, line, cited) if cited else None
                if why:
                    out.append(f"{MARK}{' '.join(_QUOTED_CITATION.sub(' ', line).split())[:200]} ({why}).")
    except Exception as exc:  # noqa: BLE001 - a help for the engineer, never a reason to lose a written reply
        log.warning("technical query: the Basis was not compared with its sources (%s)", type(exc).__name__)
        return []
    if out:
        log.info("technical query: %d Basis line(s) name another paper or clause than their source", len(out))
    return out
