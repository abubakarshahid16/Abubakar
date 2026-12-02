"""The name of each document split off a merged PDF (WP008; owner, 2 Dec 2026).

A bookmark that is a file name wins (the combine tool's own record). Otherwise the part is named from its OWN FIRST
PAGE, read with the app's general readers, never a pattern for one client's numbering:
  - the document number and revision: the same labelled title-block readers classification uses
    (`classification._document_number_hits`, `_revision_hits`: "Doc. No.: ...", "Rev. ...");
  - the title: a labelled "Title: ..." line, else the first of the page's top lines that reads as a title
    (`pdf_headings._reads_as_title`: a short line, mostly letters, not a value, not a requirement), never a footer
    such as "Page 1 of 3".
A line that heads the first page of many parts of the same merged file (a project's or a company's name printed on every
document: `running_lines`) is a running header, never one document's title, and a stamp or index line ("Issued for
construction", "Table of contents") is never a title either: the next line that reads as a title is taken; a running
line is used only when the page offers nothing else. Composed as "<number> Rev <rev> - <title>", or as much of it as was read. A revision alone names nothing. Where
nothing can be read (a blank or scanned page with no recognised text): "Part N - merged pages X-Y".

Names are short (at most `MAX_CHARS`) and keep only the characters every upload's file name keeps
(`upload.sanitise_filename`: letters, digits, space, dot, underscore, dash), so the name a person sees is the name
written here: a comma or a bracket would arrive as "_". The same name twice in one merged file: the repeat gets
" - 2", " - 3".
"""

from __future__ import annotations

import math
import re

from . import classification, merged_detect, pdf_headings

MAX_CHARS = 150
#: How many non-empty lines at the top of the first page are looked at for running headers, and how many may hold the
#: title (a line further down a page that opens with a table is a cell, never the document's title).
TOP_LINES, TITLE_LINES = 12, 6
_TITLE_LABEL = re.compile(
    r"^\s*(?:document\s+)?title\s*[:\-]\s*(?P<value>\S.*?)\s*$",
    re.IGNORECASE | re.MULTILINE,
)
_UNSAFE = re.compile(r"[^A-Za-z0-9._ -]+")
_SPACES = re.compile(r"\s+")
_FALLBACK = re.compile(r"^Part \d+ - merged pages \d+-\d+(?: - \d+)?\.pdf$")
#: A line that stamps or indexes a page, never its title.
_STAMP = re.compile(
    r"^\s*(?:issued?\s+for\b|for\s+(?:approval|information|construction|review|comments?)\b|(?:table\s+of\s+)?contents?\b"
    r"|index\b|cover\s+(?:page|sheet)\b|continued\b)",
    re.IGNORECASE,
)
#: A contents line (dot leaders), a line holding an amount or a decimal value, or a numbered row or section line: never a title.
_NOT_TITLE = re.compile(r"\.{4,}|\d[.,]\d{2}\b|^\s*\d+(?:\.\d+)*\s+\S")
#: A line heading the first page of at least this many parts, and at least this share of them, is a running header.
RUNNING_PARTS, RUNNING_SHARE = 3, 0.05


def fallback(part_no: int, first_page: int, last_page: int) -> str:
    return f"Part {part_no} - merged pages {first_page}-{last_page}.pdf"


def is_fallback(name: str) -> bool:
    return bool(_FALLBACK.match(name or ""))


def _safe(text: str) -> str:
    return _SPACES.sub(" ", _UNSAFE.sub(" ", text)).strip(" .-")


def _key(line: str) -> str:
    return _safe(line).casefold()


def _top(text: str | None) -> list[str]:
    return [line.strip() for line in (text or "").splitlines() if line.strip()][:TOP_LINES]


def running_lines(texts) -> frozenset[str]:
    """The lines that head the first pages of many parts of one merged file: running headers, never a title."""
    texts = list(texts)
    counts: dict[str, int] = {}
    for text in texts:
        for key in {_key(line) for line in _top(text)} - {""}:
            counts[key] = counts.get(key, 0) + 1
    need = max(RUNNING_PARTS, math.ceil(RUNNING_SHARE * len(texts)))
    return frozenset(key for key, n in counts.items() if n >= need)


def _candidates(text: str) -> list[str]:
    out = []
    for line in _top(text)[:TITLE_LINES]:
        if merged_detect.footer_marks(line) or classification._document_number_hits(
            1, line
        ):
            continue
        if classification._revision_hits(1, line) or _STAMP.match(line) or _NOT_TITLE.search(line):
            continue
        if len(line.split()) >= 2 and pdf_headings._reads_as_title(line):
            out.append(line)
    return out


def _title(text: str, running: frozenset[str] = frozenset()) -> str | None:
    labelled = _TITLE_LABEL.search(text)
    if labelled and len(labelled.group("value")) > 2:
        return labelled.group("value")
    lines = _candidates(text)
    own = [line for line in lines if _key(line) not in running]
    return (own or lines or [None])[0]  # a running header only when the page offers nothing else


def from_page(text: str | None, running: frozenset[str] = frozenset()) -> str | None:
    """The name a page gives itself, or None when it gives none. `running`: the merged file's running headers."""
    text = text or ""
    numbers = classification._document_number_hits(1, text)
    revisions = classification._revision_hits(1, text)
    title = _title(text, running)
    number = numbers[0][0] if numbers else None
    if not number and not title:
        return None
    head = number or ""
    if number and revisions:
        head += f" Rev {revisions[0][0]}"
    name = " - ".join(part for part in (head, title) if part)
    name = _safe(name)
    if len(name) > MAX_CHARS - 4:
        name = name[: MAX_CHARS - 4].rsplit(" ", 1)[0].strip(" .-")
    return f"{name}.pdf" if name else None


def unique(names: list[str]) -> list[str]:
    """The same name twice in one merged file: the second gets " - 2", the third " - 3"."""
    seen: dict[str, int] = {}
    out = []
    for name in names:
        key = name.casefold()
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            stem = name[:-4] if name.lower().endswith(".pdf") else name
            name = f"{stem} - {seen[key]}.pdf"
        out.append(name)
    return out
