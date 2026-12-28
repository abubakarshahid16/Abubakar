"""The name of a contract part, read from what its pages print (owner's corrective action 4, 2 Dec 2026).

`find(pages)` reads a part's first pages and returns what is PRINTED there, or None:
  - a schedule letter or number ("SCHEDULE B", "Schedule 3"), an attachment, appendix, annex or exhibit number
    ("ATTACHMENT 2 TO SCHEDULE B", "SCHEDULE B - ATTACHMENT V"), the title that follows it (on the same line after a dash or
    colon, else on the next line that reads as a title), and, when printed, a document number and revision;
  - a running header (a line many parts share: `merged_names.running_lines`, `contract_package._running_headers`) is never read;
  - a contents page gives nothing; a label word one letter off ("SCHEDULF") is read as the word (OCR), never a short word;
  - nothing reliable printed: None. It never invents, and the current name stays.
With `deep=True` (the library update, never a new split) a part whose first pages print no label is read from, in this order:
(a) the merged file's own bookmarks or contents page, mapped to the part's page range (`outer`); (b) the first heading-like line on
pages 1 to 5, past a revision table or drawing; (c) a drawing title block (a labelled title, number and revision).
`name` is the shown name ("Schedule B, Attachment 2 - Scope of Work - Rev 2"); `evidence` is (page, words) of what was used.

`propose` / `apply` are the controlled update. A dry-run lists current name against proposed name with the evidence (and, where
nothing is proposed, the reason) and writes nothing. It only ever PROPOSES for a weak name (a part name, a bare file name, a
number alone, a label alone) and never drops what the old name carries (schedule, attachment, revision, query id, title);
a name already shown by another document, or proposed twice in one batch, is flagged and not renamed. `apply` goes through
`document_names.rename` only (history: old name kept, who = the name finder, when). A name an engineer set by hand is never
overwritten; the file name, the id and everything else stay as they are.
"""

from __future__ import annotations

import contextlib
import re
import sqlite3
from dataclasses import dataclass, field

WILL = "will rename"
FOR_REVIEW = "for review: check the proposed name"
FINDER = "name-finder"  # `document_name_history.renamed_by` of a rename made here
TOP_LINES = 10
DEEP_PAGES = 5
MAX_CHARS = 150
_LABELS = {"schedule": "Schedule", "attachment": "Attachment", "appendix": "Appendix", "annex": "Annex", "annexure": "Annexure", "exhibit": "Exhibit",
           "sched": "Schedule", "sch": "Schedule"}
_VALUE = r"(?P<{n}>[A-Z]{{1,2}}|\d{{1,3}}(?:\.\d{{1,2}})?|[IVX]{{1,5}})"
_END = r"(?=$|[\s\-:\u2013\u2014.,])"
_STRIP = " ,.:-\u2013\u2014"
_SMALL = {"of", "and", "the", "for", "to", "in", "on", "a", "an", "or", "at", "by"}
_CONTENTS = re.compile(r"^(?:table\s+of\s+)?contents\b|^index\b|^list\s+of\b", re.I)
_LEADER = re.compile(r"\.{4,}|\s\d{1,3}\s*$")
_WORDS = ("schedule", "attachment", "appendix", "annex", "annexure", "exhibit")
_REV = re.compile(r"^[ \t]*(?:rev(?:ision)?\b\.?[ \t]*(?:no\b\.?)?[ \t]*:?[ \t]*)(?P<v>\d{1,2}|[A-Z])[ \t]*$", re.I)
#: The words of a revision table or a drawing's title block: a line made of them is a table row, never a heading.
_TABLE_WORDS = {"rev", "revision", "date", "description", "by", "checked", "approved", "drawn", "scale", "issue", "issued",
                "status", "chk", "app", "dwn", "dwg"}
_FIELD_TITLE = re.compile(r"^\s*(?:drawing\s+|document\s+|sheet\s+)?title\s*[:\-]\s*(?P<v>\S.*?)\s*$", re.I)
_QUOTES = dict.fromkeys(map(ord, "\"'\u201c\u201d\u2018\u2019`"), None)


@dataclass
class Found:
    name: str
    schedule: str | None = None
    attachment: str | None = None
    title: str | None = None
    number: str | None = None
    revision: str | None = None
    evidence: list[tuple[int, str]] = field(default_factory=list)
    source: str = "printed label"
    review: bool = False  # a mixed-case printed title may carry the page's own typos: a person checks it


def _one_apart(a: str, b: str) -> bool:
    from .aim_review.contract_package import _one_apart as apart

    return apart(a, b)


def _label_word(token: str) -> str | None:
    """The label a token is (exactly, or one letter off for a word of 7 letters or more), else None."""
    low = re.sub(r"[^a-z]", "", token.lower())
    if low in _LABELS:
        return _LABELS[low]
    if len(low) >= 7:
        for w in _WORDS:
            if len(w) >= 7 and _one_apart(low, w):
                return _LABELS[w]
    return None


def _norm(line: str) -> str:
    from .merged_names import _key

    return _key(line)


def _lines(text: str, running: frozenset[str], limit: int = TOP_LINES) -> list[str]:
    raw = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return [ln for ln in raw if _norm(ln) not in running][:limit]


def _contents_page(lines: list[str]) -> bool:
    if lines and _CONTENTS.search(lines[0]):
        return True
    labels = sum(1 for ln in lines if _label_word(ln.split()[0]) and _LEADER.search(ln))
    leaders = sum(1 for ln in lines if re.search(r"\.{4,}", ln))
    return labels >= 2 or leaders >= 3


def _upper_ok(value: str, rest: str) -> bool:
    """A letter label must be printed as a capital ("Schedule b shall ..." is a sentence, not a heading)."""
    return not value.isalpha() or (rest.startswith(value.upper()) and value == value.upper())


def _one_label(text: str):
    """(label word, value, rest) when the text opens with a label and its value, else None."""
    text = text.translate(_QUOTES)  # SCHEDULE \u201cK\u201d is Schedule K
    parts = text.split(None, 1)
    if len(parts) < 2:
        return None
    word = _label_word(parts[0])
    if not word:
        return None
    rest = parts[1].strip()
    m = re.match(_VALUE.format(n="v") + _END, rest)
    if not m or not _upper_ok(m.group("v"), rest):
        return None
    return word, m.group("v"), rest[m.end():].lstrip(_STRIP).strip()


def _split_label(line: str):
    """(schedule, attachment, rest of line) when the line is a heading that opens with a label, else None.
    A tail that is itself a label is read as one: "SCHEDULE B - ATTACHMENT V" is Schedule B, Attachment V; "ATTACHMENT 2 TO
    SCHEDULE B" the same with the order turned. The rest is never less specific than what the line prints."""
    got = _one_label(line)
    if not got:
        return None
    schedule = attachment = None
    tail = ""
    for _ in range(3):  # at most a schedule, an attachment and a link word between them
        word, value, tail = got
        label = f"{word} {value}"
        if word == "Schedule":
            schedule = schedule or label
        else:
            attachment = attachment or label
        link = re.match(r"(?:to|of|in)\s+(.*)$", tail, re.I)  # "Attachment 2 TO Schedule B"
        nxt = _one_label(link.group(1)) if link else _one_label(tail)
        if not nxt or (nxt[0] == "Schedule") == (word == "Schedule"):
            break
        got = nxt
    return schedule, attachment, tail


def _title_case(text: str) -> str:
    if text != text.upper():
        return text
    words = text.lower().split()
    return " ".join(w if (i and w in _SMALL) else w.capitalize() for i, w in enumerate(words))


def _tablish(line: str) -> bool:
    words = [w.lower() for w in re.findall(r"[A-Za-z]+", line)]
    return bool(words) and sum(w in _TABLE_WORDS for w in words) >= max(2, -(-len(words) * 3 // 5))


#: Words of a form or a column heading ("Option Description"): a line made only of them names no document.
_GENERIC = frozenset({"option", "options", "description", "item", "items", "no", "number", "qty", "quantity", "unit", "units", "remarks",
                      "remark", "comments", "comment", "details", "detail", "type", "name", "value", "values", "date", "sr", "sl",
                      "serial", "ref", "reference", "page", "sheet", "table", "form", "tag", "status", "yes", "na", "sno", "particulars",
                      "sl.", "and", "of", "the", "for", "to", "or", "by", "in", "on", "a", "an"})


def _generic(text: str) -> bool:
    words = [w.lower() for w in re.findall(r"[A-Za-z]+", text)]
    return bool(words) and all(w in _GENERIC for w in words)


def _title_ok(line: str) -> bool:
    from . import classification, merged_detect, pdf_headings
    from .merged_names import _NOT_TITLE, _STAMP

    if merged_detect.footer_marks(line) or classification._document_number_hits(1, line):
        return False
    if classification._revision_hits(1, line) or _STAMP.match(line) or _NOT_TITLE.search(line) or _REV.match(line):
        return False
    return (len(line.split()) >= 2 and pdf_headings._reads_as_title(line) and not _split_label(line) and not _tablish(line)
            and not _generic(line))


#: Words that make a line a TITLE of a document. A heading that is only a company or project name has none of them.
_TITLE_WORDS = ("specification", "procedure", "plan", "report", "drawing", "datasheet", "data", "sheet", "agreement", "contract",
                "terms", "condition", "scope", "work", "supply", "requirement", "schedule", "list", "register", "manual", "method",
                "statement", "study", "calculation", "design", "basis", "layout", "diagram", "arrangement", "test", "inspection",
                "quality", "safety", "price", "pricing", "payment", "standard", "guideline", "philosophy", "summary", "matrix",
                "form", "certificate", "minutes", "description", "technical", "commercial", "programme", "program", "estimate",
                "rule", "instruction", "criteria", "template", "proposal", "bill", "quantity", "quantities", "insurance",
                "warranty", "guarantee", "training", "spare", "handover", "commissioning", "maintenance", "organisation",
                "organization", "chart", "notes", "format", "checklist")


_TITLE_SET = frozenset(_TITLE_WORDS)


def _has_title_words(text: str) -> bool:
    low = [w.lower() for w in re.findall(r"[A-Za-z]+", text)]
    return any(w in _TITLE_SET or w.rstrip("s") in _TITLE_SET or w.removesuffix("es") in _TITLE_SET for w in low)


_NOT_A_WORD_TITLE = frozenset({"revision", "approved", "confidential", "restricted", "contents", "drawing", "document", "internal",
                               "proprietary", "continued", "attachment", "appendix", "schedule", "annexure", "exhibit"})


def _single_word_title(line: str) -> bool:
    """One all-caps word of 6 letters or more right after a label ("INSURANCES") is a title. Used only in the label's follow-up."""
    word = line.strip()
    return bool(re.fullmatch(r"[A-Z]{6,}", word)) and word.lower() not in _NOT_A_WORD_TITLE and not _generic(word) and not _label_word(word)


def _is_plain(tail: str) -> bool:
    return bool(tail) and len(tail.split()) <= 12 and not tail.endswith((".", ";", ","))


def find(pages, running: frozenset[str] = frozenset(), outer=None, deep: bool = False) -> Found | None:
    """`pages`: the texts of the part's first pages (page 1 first); a list of strings or of (page_no, text).
    `deep` adds the sources for a part that prints no label: `outer()` (the merged file's bookmarks or contents), a heading
    line on pages 1 to 5, a drawing title block."""
    all_items = [(p if isinstance(p, tuple) else (i, p)) for i, p in enumerate(pages, start=1)]
    items = [(n, t) for n, t in all_items if (t or "").strip()][:2]
    if items:
        first_no, first_text = items[0]
        first_lines = _lines(first_text, running)
        if _contents_page(first_lines):
            return None
        found = _printed_label(items, running) or _number_and_title(first_no, first_lines)
        if found:
            return found
    if not deep:
        return None
    found = outer() if outer else None
    if found:
        return found
    deeper = [(n, t) for n, t in all_items if (t or "").strip()][:DEEP_PAGES]
    return _heading_line(deeper, running) or _title_block(deeper, running)


def _printed_label(items, running):
    first_no = items[0][0]
    for page_no, text in items:
        lines = _lines(text, running)
        if page_no != first_no and _contents_page(lines):
            break
        for i, line in enumerate(lines[:8]):
            got = _split_label(line)
            if not got:
                continue
            schedule, attachment, tail = got
            evidence = [(page_no, line)]
            title = None
            if tail and _is_plain(tail) and not _generic(tail) and not _label_word(tail.split()[0]) and not re.match(r"(?:to|of|in)\b", tail, re.I):
                title = tail
            elif not tail:
                for nxt in lines[i + 1:i + 6]:  # past a repeated label, a revision line or a date
                    if _title_ok(nxt) or _single_word_title(nxt):
                        title = nxt
                        evidence.append((page_no, nxt))
                        break
            return _compose(schedule, attachment, title, "\n".join(lines), page_no, evidence)
    return None


def _number_and_title(first_no, first_lines):
    """No label printed: a printed document number with a title is still a reliable name."""
    from . import classification

    top = "\n".join(first_lines)
    if any(_FIELD_TITLE.match(ln) for ln in first_lines):
        return None  # a labelled title block is read as one (source c)
    titles = [ln for ln in first_lines if _title_ok(ln) and _has_title_words(ln)]
    if classification._document_number_hits(1, top) and titles:
        return _compose(None, None, titles[0], top, first_no, [(first_no, titles[0])], "document number and title")
    return None


def _heading_line(items, running):
    """(b) The first heading-like line on pages 1 to 5, past a revision table or a drawing (their rows are not headings).
    Always a label of its own first: a page whose heading line is a label is read as one."""
    for page_no, text in items:
        lines = _lines(text, running, limit=12)
        if _contents_page(lines):
            return None
        if any(_FIELD_TITLE.match(ln) for ln in _lines(text, running, limit=40)):
            continue  # a title block says what the page is (source c)
        for line in lines:
            got = _split_label(line)
            if got:
                return _printed_label([(page_no, text)], running)
            if _title_ok(line) and _has_title_words(line) and len(re.findall(r"[A-Za-z]{3,}", line)) >= 2:
                return _compose(None, None, line, "", page_no, [(page_no, line)], f"heading line on page {page_no}")
    return None


def _title_block(items, running):
    """(c) A drawing's title block: a labelled "Title: ..." line, with the document number and revision printed beside it."""
    for page_no, text in items:
        lines = _lines(text, running, limit=40)
        for line in lines:
            m = _FIELD_TITLE.match(line)
            if m and len(m.group("v")) > 2 and not _tablish(m.group("v")) and not _generic(m.group("v")):
                return _compose(None, None, m.group("v"), "\n".join(lines), page_no, [(page_no, line)],
                                f"title block on page {page_no}")
    return None


# ---------------------------------------------------------------- is this paper a contract PART? (its name or first page)

#: A contract-part label is read only as a HEADING at the START of a name or a line (second reviewer of #2115): a schedule ("SCHEDULE
#: B", "Schedule 3 - Payment Terms"); any other label (an annexure, an attachment, an appendix, an annex, an exhibit) only when it is
#: joined to a schedule ("Schedule B - Attachment 4", "ATTACHMENT 2 TO SCHEDULE B") or says whose part it is ("Annexure 3 to the
#: Contract"): a contractor's submittal is often sent as "Annexure 2 - Pump data sheet". Never from inside a sentence ("Annexure 2
#: applies to this data sheet in full", "Pump datasheet - see Schedule B").
_LINK = re.compile(r"(?:to|of)\s+(?:the\s+)?(?:contract|agreement|subcontract)\b", re.I)
_SEPARATORS = ("-", "\u2013", "\u2014", ":")
#: In a FILE NAME only the whole label words count: "SCH" or "SCHED" there is as often a document number's type code. A leading
#: sequence number ("03 - ", "12_") is not part of the name.
_NAME_WORDS = frozenset(_WORDS)
_SEQUENCE = re.compile(r"^\s*\d{1,4}[a-z]?\s*(?:[-.)]\s*|\s+)")


def _heading(text: str) -> str | None:
    """The contract-part label `text` OPENS with, in a heading's shape, or None. After the label (and a joined label) comes nothing,
    a separator and a title, the words of a contract, or (a line printed in capitals) a short title; never a sentence."""
    got = _split_label(text)
    if not got:
        return None
    schedule, attachment, tail = got
    if tail:
        head = text[: text.rfind(tail)].rstrip()
        shaped = head.endswith(_SEPARATORS) or _LINK.match(tail) or (text == text.upper() and _is_plain(tail))
        if not shaped:
            return None
    if schedule:
        return ", ".join(x for x in (schedule, attachment) if x)
    return attachment if attachment and _LINK.match(tail or "") else None


def _name_label(name: str) -> str | None:
    """The contract-part label a file or document NAME opens with (`_heading`; underscores read as spaces), or None."""
    stem = _SEQUENCE.sub("", re.sub(r"\.[A-Za-z0-9]{1,5}$", "", name or "").replace("_", " ")).strip()
    first = stem.split(None, 1)[0].lower().strip(".,:") if stem else ""
    return _heading(stem) if first in _NAME_WORDS else None


def contract_label(names, pages) -> str | None:
    """The CONTRACT-PART label ("Schedule B, Attachment 4", "Annexure 3") a paper carries in one of its `names` (file name, shown
    name) or printed at the top of its first page (`pages`: the texts of its first pages, page 1 first), else None. The same reading
    as the part names (`_split_label`, `_printed_label`); a contents page names nothing. Pure: no database, no model."""
    for name in names or ():
        found = _name_label(str(name or ""))
        if found:
            return found
    items = [(n, t) for n, t in [(p if isinstance(p, tuple) else (i, p)) for i, p in enumerate(pages or (), start=1)]
             if (t or "").strip()][:2]  # fmt: skip
    if not items or _contents_page(_lines(items[0][1], frozenset())):
        return None
    printed = _printed_label(items, frozenset())
    if printed is None or not (printed.schedule or printed.attachment) or not printed.evidence:
        return None
    return _heading(printed.evidence[0][1])  # the label's own line, as printed: a heading, never a sentence


def why_none(pages, running: frozenset[str] = frozenset()) -> str:
    """The plain reason a part named nothing (for the dry-run)."""
    texts = [(n, t) for n, t in [(p if isinstance(p, tuple) else (i, p)) for i, p in enumerate(pages, start=1)] if (t or "").strip()]
    if not texts:
        return "no page text was read for this document (pictures or unread pages)"
    if _contents_page(_lines(texts[0][1], running)):
        return "its first page is a contents page"
    return f"no schedule or attachment label, heading line or title block is printed in its first {DEEP_PAGES} pages, and the merged file's bookmarks and contents name nothing for its pages"


def _clean(text: str, slash: str = " ") -> str:
    """A title the name rules accept: quotes dropped, brackets and slashes turned into a space (or dash), the rest kept."""
    text = text.translate(_QUOTES).replace("&", " and ").replace("/", slash).replace("\\", slash)
    text = re.sub(r"[()\[\]{}<>]", " ", text)
    text = re.sub(r"[^A-Za-z0-9._ ,-]", " ", text)
    return re.sub(r"\s+", " ", text).strip(" .-")


def _compose(schedule, attachment, title, top: str, page_no: int, evidence, source: str = "printed label") -> Found:
    from . import classification

    numbers = classification._document_number_hits(1, top) if top else []
    rev_lines = [ln for ln in top.splitlines() if _REV.match(ln)]
    number = _clean(numbers[0][0], "-") if numbers else None
    revision = _REV.match(rev_lines[0]).group("v").upper() if rev_lines else None
    if number:
        evidence.append((page_no, numbers[0][1]))
    if revision:
        evidence.append((page_no, rev_lines[0]))
    head = ", ".join(x for x in (schedule, attachment) if x)
    tail = f" - Rev {revision}" if revision else ""
    review = bool(title) and title != title.upper()
    clean_title = _clean(_title_case(title)) if title else None
    middle = clean_title
    if number and not head:
        middle = f"{middle} - {number}" if middle else number
    budget = MAX_CHARS - len(head) - len(tail) - (3 if head and middle else 0)
    if middle and len(middle) > budget:
        middle = middle[:max(budget, 0)].rsplit(" ", 1)[0].strip(" .-") if budget > 0 else ""
    name = " - ".join(b for b in (head, middle) if b) + tail
    return Found(name=name, schedule=schedule, attachment=attachment, title=clean_title, number=number,
                 revision=revision, evidence=evidence, source=source, review=review)


# ---------------------------------------------------------------- (a) the merged file's own bookmarks and contents

_LEADER_LINE = re.compile(r"^(?P<t>.+?)(?:\s*\.{2,}\s*|\s{2,}|\s+)(?P<p>\d{1,4})\s*$")


def _parent_index(path: str, cache: dict):
    """The bookmarks and the contents-page entries of a merged file, read once (page numbers are the merged file's own)."""
    if path in cache:
        return cache[path]
    toc: list = []
    entries: list[tuple[str, int]] = []
    try:
        from . import pdf_guard

        with pdf_guard.opened(path) as pdf:
            with pdf_guard.held():
                toc = pdf.get_toc(simple=True)
                count = pdf.page_count
            for n in range(min(count, 20)):
                with pdf_guard.held():
                    text = pdf.load_page(n).get_text("text") or ""
                lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
                if lines and _CONTENTS.search(lines[0]):
                    for ln in lines[1:]:
                        m = _LEADER_LINE.match(ln)
                        if m:
                            entries.append((m.group("t").strip(" ."), int(m.group("p"))))
    except (OSError, RuntimeError, ValueError):  # a missing or unreadable stored file: nothing to read from it
        toc, entries = [], []
    cache[path] = (toc, entries)
    return cache[path]


def from_merged_file(conn, document_id: str, cache: dict) -> Found | None:
    """(a) What the merged file itself calls this part: a bookmark that opens on the part's first page, or a contents entry that
    gives that page (and no other entry does). Never a guess from a nearby page."""
    row = conn.execute(
        "SELECT p.first_page, p.last_page, d.stored_path FROM merged_pdf_parts p JOIN documents d ON d.id = p.parent_id"
        " WHERE p.child_id = ? LIMIT 1", (document_id,)).fetchone()
    if row is None or not row["stored_path"]:
        return None
    first = int(row["first_page"])
    from . import stored_paths

    toc, entries = _parent_index(stored_paths.local(row["stored_path"]), cache)  # stored relative to the data folder
    at = sorted((lvl, str(title)) for lvl, title, page in toc if int(page) == first and str(title).strip())
    if at:
        got = _from_titles([t for _l, t in at], first, "bookmark")
        if got:
            return got
    hits = [t for t, p in entries if p == first]
    if len(hits) == 1:
        return _from_titles(hits, first, "contents entry")
    return None


def _from_titles(titles: list[str], page: int, what: str) -> Found | None:
    text = "\n".join(titles)
    found = _printed_label([(1, text)], frozenset())
    if found:
        found.evidence = [(page, f"{what} of the merged file: {t}") for t in titles]
        found.source = f"{what} of the merged file"
        return found
    for t in titles:
        if (_title_ok(t) or (len(t.split()) >= 2 and not _tablish(t))) and _has_title_words(t):
            return _compose(None, None, t, "", page, [(page, f"{what} of the merged file: {t}")],
                            f"{what} of the merged file")
    return None


# ---------------------------------------------------------------- the controlled update

def _compare(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"\.pdf$", "", name or "", flags=re.I).lower()).strip()


_FALLBACK = re.compile(r"^part\s+\d+\s+merged\s+pages\s+\d+\s+\d+(?:\s+\d+)?$")
_NOISE = {"schedule", "attachment", "appendix", "annex", "exhibit", "rev", "revision", "part", "merged", "pages", "page", "pdf", "doc", "no"}


def is_weak(name: str) -> bool:
    """A name that says little: a part-of-a-merged-file name, a bare file name or number, a label alone. (Fewer than two words of
    three letters or more are left once labels, values, revisions and numbers are taken out.)"""
    from . import merged_names

    if merged_names.is_fallback(name) or _FALLBACK.match(_compare(name)):
        return True
    words = [w for w in re.findall(r"[A-Za-z]{3,}", re.sub(r"\.pdf$", "", name or "", flags=re.I)) if w.lower() not in _NOISE]
    return len(words) < 2


_REF = re.compile(r"[A-Za-z0-9]+(?:[-/.][A-Za-z0-9]+)+|[A-Za-z]{2,}\d{3,}[A-Za-z0-9]*")


def _alnum(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def _refs(name: str) -> list[str]:
    """Document, letter and reference numbers an old name carries ("IQ-L-0001", "AB12-CD3-0042"): a run with a letter and a digit.
    A page range ("662-1096") or a date has no letter and is not one."""
    s = re.sub(r"\.pdf$", "", name or "", flags=re.I)
    out = []
    for tok in _REF.findall(s):
        if re.search(r"[A-Za-z]", tok) and re.search(r"\d", tok) and not re.match(r"(?i)rev", tok):
            out.append(_alnum(tok))
    return list(dict.fromkeys(out))


def _facts(name: str) -> dict:
    """What a name carries that a new name must not lose."""
    s = re.sub(r"\.pdf$", "", name or "", flags=re.I)
    out: dict = {}
    m = re.search(r"\b(?:schedule|sched|sch)\.?[\s_-]+([A-Za-z]{1,2}|\d{1,3})\b", s, re.I)
    if m:
        out["schedule"] = m.group(1).upper()
    pairs = [(m.group(1).lower(), m.group(2).upper())
             for m in re.finditer(r"\b(attachment|appendix|annexure|annex|exhibit)[\s_-]+(\d{1,3}|[IVXivx]{1,5}|[A-Za-z])\b", s, re.I)]
    pairs = list(dict.fromkeys(pairs))
    if pairs:
        out["attachment"] = pairs[0]
        out["attachments"] = pairs
    m = re.search(r"\brev(?:ision)?[\s._-]*(\d{1,2}|[A-Za-z])\b", s, re.I)
    if m:
        out["revision"] = m.group(1).upper()
    m = re.search(r"\bTQ[-_ ]?\d+\b", s, re.I)
    if m:
        out["query"] = re.sub(r"[^A-Z0-9]", "", m.group(0).upper())
    refs = _refs(s)
    if refs:
        out["refs"] = refs
    return out


def reconcile(current: str, found: Found):
    """(name, None) when the finder's name can stand for the old one, carrying over what the old name said that the page did
    not print; (None, reason) when the new name would lose or contradict something the old name carries (a schedule, an
    attachment, a revision, a document or reference number, a query id)."""
    old = _facts(current)
    schedule, attachment, revision = found.schedule, found.attachment, found.revision
    if "schedule" in old:
        if schedule and schedule.split()[-1].upper() != old["schedule"]:
            return None, f"the page prints Schedule {schedule.split()[-1]}, the old name says Schedule {old['schedule']}"
        schedule = schedule or f"Schedule {old['schedule']}"
    atts = [f"{w.title()} {v}" for w, v in old.get("attachments", [])]
    if atts:
        if attachment:
            fword, fval = attachment.split()[0].lower(), attachment.split()[-1].upper()
            if (fword, fval) not in old["attachments"]:
                return None, f"the page prints {attachment}, the old name says {', '.join(atts)}"
        elif schedule and "schedule" not in old:
            return None, f"the old name's {atts[0]} would be put under a schedule only the page prints"
    all_atts = atts or ([attachment] if attachment else [])
    if "revision" in old:
        if revision and revision != old["revision"]:
            return None, f"the page prints Rev {revision}, the old name says Rev {old['revision']}"
        revision = revision or old["revision"]
    if "query" in old:
        return None, f"the old name carries the query id {old['query']}"
    if (schedule, all_atts, revision) == (found.schedule, [found.attachment] if found.attachment else [], found.revision):
        name = found.name
    else:
        head = ", ".join(x for x in (schedule, *all_atts) if x)
        middle = found.title
        if found.number and not head and middle:
            middle = f"{middle} - {found.number}"
        name = " - ".join(b for b in (head, middle) if b) + (f" - Rev {revision}" if revision else "")
    for ref in old.get("refs", []):
        if ref not in _alnum(name):
            return None, f"the old name carries the number {ref}, which the new name would drop"
    return name, None


def set_by_hand(conn, document_id: str) -> bool:
    """The shown name is one an engineer chose: its latest rename was not the finder's, or a name is set with no history."""
    row = conn.execute("SELECT display_name FROM documents WHERE id = ?", (document_id,)).fetchone()
    last = conn.execute(
        "SELECT renamed_by FROM document_name_history WHERE document_id = ? ORDER BY id DESC LIMIT 1",
        (document_id,)).fetchone()
    if last is not None:
        return last["renamed_by"] != FINDER
    return bool(row and row["display_name"])


def _page_texts(conn, document_id: str) -> list[tuple[int, str]]:
    out = []
    for r in conn.execute("SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no LIMIT ?",
                          (document_id, DEEP_PAGES)):
        text = r["text"] or ""
        if not text.strip():
            try:
                o = conn.execute("SELECT text FROM page_ocr WHERE document_id = ? AND page_no = ?",
                                 (document_id, r["page_no"])).fetchone()
            except sqlite3.OperationalError:  # a copy made before the recognised-text table existed
                o = None
            text = (o["text"] if o else "") or ""
        out.append((int(r["page_no"]), text))
    return out


def candidate_ids(conn) -> list[str]:
    """Documents cut from a package (a split child) or held as a contract: where a weak part name can be."""
    ids = []
    with contextlib.suppress(sqlite3.OperationalError):
        ids += [r[0] for r in conn.execute("SELECT DISTINCT child_id FROM merged_pdf_parts WHERE child_id IS NOT NULL")]
    with contextlib.suppress(sqlite3.OperationalError):  # a database without the kinds table
        ids += [r[0] for r in conn.execute("SELECT document_id FROM document_kinds WHERE kind = 'contract'")]
    return list(dict.fromkeys(ids))


def _shown_names(conn) -> dict[str, list[str]]:
    from . import document_names

    out: dict[str, list[str]] = {}
    for r in conn.execute(f"SELECT d.id, {document_names.shown_sql('d')} AS name FROM documents d"):
        out.setdefault(_compare(r["name"]), []).append(r["id"])
    return out


def propose(conn, ids=None) -> list[dict]:
    """Current name against proposed name, with the evidence. Writes nothing (the connection may be read-only)."""
    from . import document_names, merged_names
    from .aim_review import contract_package

    ids = list(ids) if ids is not None else candidate_ids(conn)
    firsts = {i: _page_texts(conn, i) for i in ids}
    running = set(merged_names.running_lines(next((t for _n, t in p[:1]), "") for p in firsts.values()))
    with contextlib.suppress(sqlite3.OperationalError):
        running |= set(contract_package._running_headers(conn, ids))
    running = frozenset(running)
    cache: dict = {}
    rows = []
    for i in ids:
        doc = conn.execute("SELECT filename, display_name FROM documents WHERE id = ?", (i,)).fetchone()
        if doc is None:
            rows.append({"id": i, "status": "not found", "current": None, "proposed": None, "evidence": [], "reason": "no such document"})
            continue
        current = document_names.shown(doc)
        row = {"id": i, "current": current, "proposed": None, "evidence": [], "status": "no reliable name found", "reason": None}
        rows.append(row)
        if set_by_hand(conn, i):
            row["status"] = "kept: set by hand"
            continue
        found = find(firsts[i], running, outer=lambda i=i: from_merged_file(conn, i, cache), deep=True)
        if found is None:
            row["reason"] = why_none(firsts[i], running)
            continue
        row["evidence"] = [{"page": p, "words": w} for p, w in found.evidence]
        row["source"] = found.source
        if not is_weak(current):
            same = _compare(found.name) == _compare(current)
            row["status"] = "already named" if same else "kept: the current name already says enough"
            continue
        name, lost = reconcile(current, found)
        if name is None:
            row["status"] = "kept: the new name would lose or contradict the old one"
            row["reason"] = lost
            continue
        try:
            row["proposed"] = document_names.validate(name)
        except document_names.InvalidName as exc:
            row["status"] = "proposed name not acceptable"
            row["reason"] = str(exc)
            continue
        if _compare(row["proposed"]) == _compare(current):
            row["status"] = "already named"
        elif found.source.startswith("heading line") or found.review:
            row["status"] = FOR_REVIEW  # a bare heading may carry the page's own typos: a person checks it, then applies by id
        else:
            row["status"] = WILL
    _flag_duplicates(conn, rows)
    return rows


def _flag_duplicates(conn, rows) -> None:
    """A name already shown by another document, or proposed twice in this batch, is flagged and not renamed."""
    shown = _shown_names(conn)
    counts: dict[str, int] = {}
    for r in rows:
        if r["status"] in (WILL, FOR_REVIEW):
            counts[_compare(r["proposed"])] = counts.get(_compare(r["proposed"]), 0) + 1
    for r in rows:
        if r["status"] not in (WILL, FOR_REVIEW):
            continue
        key = _compare(r["proposed"])
        if counts[key] > 1:
            r["status"], r["reason"] = "not renamed: proposed twice in this batch", "two documents would show the same name"
        elif any(d != r["id"] for d in shown.get(key, [])):
            r["status"], r["reason"] = "not renamed: another document already shows this name", None


def apply(conn, ids, approve_review=()) -> list[dict]:
    """Rename the listed documents whose proposal says "will rename", through `document_names.rename` only. A row "for review"
    (a heading line, a mixed-case title that may carry the page's own typos) is renamed only when its id is in `approve_review`."""
    from . import document_names

    out = []
    for row in propose(conn, list(ids)):
        if row["status"] == FOR_REVIEW and row["id"] not in set(approve_review):
            row["reason"] = "listed for review: a person checks the proposed name, then names its id in --approve-review-ids"
        elif row["status"] in (WILL, FOR_REVIEW):
            taken = _shown_names(conn).get(_compare(row["proposed"]), [])
            if any(d != row["id"] for d in taken):
                row["status"] = "not renamed: another document already shows this name"
            else:
                res = document_names.rename(row["id"], row["proposed"], FINDER)
                row["status"] = "renamed" if res["changed"] else "already named"
        out.append(row)
    return out
