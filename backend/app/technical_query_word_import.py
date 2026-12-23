"""A CORRECTED WORD REPLY PUT INTO ITS QUERY'S RECORD, AND ITS E-MAIL FOR INTERNAL ENGINEERING REVIEW (owner, 23 Dec 2026: "Import the
corrected Word responses into their corresponding live application records"; "Distinguish between sending a draft for internal engineering
review and issuing a final approved response to the contractor").

THE FILE IS THE REPLY. The Word file a person loads is matched to its query by the number printed in the file itself, never by a guess.
Its two COMPANY boxes are read and stored as a NEW version of the reply; the file's own bytes are kept with that version, in the database,
and are what the page opens, what is downloaded and what an e-mail carries. Earlier versions stay in the history.
  * ITS SOURCES are linked by code, never made up (`sources_for`): the clause the letter names, looked up in the held paper it names and taken
    only when its text is about the same thing; a quotation found word for word on a page; the passages the corrected reply was written from. How many is said. Approval still needs one that is verified and current.
  * REFUSED, with the reason in words: the contractor's form as it came; tracked changes or comments left in; a picture, table, tick box or
    formula in a COMPANY box, which the page could not show; a file without a query number, or with several; a query the person may not see; a reply that is
    approved, sent or closed; a reply an engineer typed; an empty COMPANY box; a check mark or an AI program's name left in the boxes; a
    file the safety check does not pass. The same file loaded twice changes nothing.
  * HONEST: the version keeps the model of the reply it corrects (or says the model was not recorded), so it stays an AI draft to check
    until an engineer approves it. Lines outside the COMPANY boxes that differ from the contractor's form are counted and said.
  * NOT WRITTEN OVER: `KEPT` keeps the automatic runs (a new search rule, a new question reader) from putting such a reply back to drafting.
  * THE INTERNAL REVIEW is its own step with its own record (`query_internal_reviews`), apart from the approval and from anything sent to a
    contractor. The e-mail file has no recipient: the person writes the engineer's address in their own mail program. The app sends nothing.
No network, no AI, no text in a log.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
import zipfile
from collections import Counter
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate
from pathlib import Path
from typing import Any

from . import technical_query_clean as C
from . import technical_query_return as R
from . import tq_form_boxes as B
from .word_fold import fold_compat

log = logging.getLogger(__name__)

PROMPT_VERSION = "word-import-1"
#: Never taken for the old local model's work, which cannot be approved: the person who loads the file stands for its words.
NO_MODEL = "loaded from Word, first written by Claude or an engineer (not recorded)"
EDIT_IN_WORD = "this reply is a Word file, and the page, the file and the e-mail must say the same: download it, correct it in Word and load it again"
LOADED_EVENT, REVIEW_EVENT = "word_reply_loaded", "internal_review"
HEADER = "Corrected in Word. An engineer checks and approves it before it is sent."
OPEN_STATES = ("received", "triage", "drafting", "awaiting_review", "changes_requested")
MAX_BYTES = 40 * 1024 * 1024
#: The condition every automatic step adds before it puts a waiting reply back to drafting: never one loaded from a Word file.
KEPT = (" AND NOT EXISTS (SELECT 1 FROM query_drafts wd WHERE wd.query_id=technical_queries.id AND wd.prompt_version LIKE 'word-import-%'"
        " AND wd.version=(SELECT MAX(we.version) FROM query_drafts we WHERE we.query_id=wd.query_id))")  # fmt: skip
#: A check mark of the app, or a source mark, that has no place in a finished letter.
_MARKS = re.compile(r"to be checked|no source given|the source says|cited words|needs confirmation|\[S\d{1,3}", re.IGNORECASE)
#: The draft line at the top of a draft file, the app's or an engineer's own words of it; it leaves the file when the reply is approved.
_DRAFT_LINE = re.compile(r"DRAFT\b.{0,80}\bnot for sending until (?:an|the) engineer approves it\.?(?: Delete this line(?: then)?\.?)?", re.IGNORECASE)
_DRAFT_LEFT = re.compile(r"not for sending until", re.IGNORECASE)
#: What a COMPANY box can hold that its text does not say: the page, the check and the e-mail's words would miss it.
_UNREAD = {
    "a table": r"<w:tbl[\s>]", "a field or tick box": r"<w:sdt[\s>]", "a formula": r"<m:oMath[\s>]", "a symbol": r"<w:sym[\s>/]",
    "a picture": r"<w:(?:drawing|pict|object)[\s>]", "hidden text": r"<w:vanish(?![^<>]{0,60}w:val=\"(?:0|false|off)\")[^<>]{0,80}>",
    "struck-out text": r"<w:d?strike(?![^<>]{0,60}w:val=\"(?:0|false|off)\")[^<>]{0,80}>",
}  # fmt: skip
_RAISED = str.maketrans("0123456789+-\u2212", "\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207a\u207b\u207b")
_LOWERED = str.maketrans("0123456789", "\u2080\u2081\u2082\u2083\u2084\u2085\u2086\u2087\u2088\u2089")
_ALIGN = re.compile(r'<w:vertAlign\s[^<>]{0,60}w:val="(superscript|subscript)"')
_CHANGES = re.compile(r"<w:(?:ins|del|moveFrom|moveTo)[\s>]")
_COMMENTS = re.compile(r"<w:commentReference[\s>/]")
_CLAUSE = re.compile(r"(?<![\w.])\d{1,3}(?:\.\d{1,3}){1,6}(?![\w]|\.\d)")
#: A document or equipment number of any family: what stands after it is never taken for a clause of the paper named before it.
_LIKE_A_NUMBER = re.compile(r"\b[A-Z0-9]{1,8}(?:-[A-Z0-9]{1,8}){1,6}\b")
#: "clause 4.1 and 4.2 of ...", "4.2 in the ...".
_OF = re.compile(r"(?:\s{0,2}(?:,|and|or|&|to)\s{0,2}\d{1,3}(?:\.\d{1,3}){1,6}){0,6}\s{1,2}(?:of|in)\s{1,2}(?:the\s{1,2})?")
_BELONGS_TO = re.compile(r"\s{0,2},?\s{0,2}(?:of|to|in|under)\b", re.IGNORECASE)
#: A quantity ("3.2 mm", "4.5 bar") is no clause number, in the letter or at the start of a line of the paper.
_UNIT = re.compile(r"\s?(?:[mckµ]?m[23\u00b2\u00b3]?|inch(?:es)?|in\.|ft|feet|bar[ag]?|psi[ag]?|[kmMG]?Pa|k?g|tons?|tonnes?|[kMG]?[WVAJN]|[kMG]?Hz|k?VA|dB[A]?|ppm|l|lit(?:er|re)s?|h|hrs?|hours?|min(?:utes)?|days?|years?|times|x)(?![\w.])|\s?[%\u00b0\u00ba\"\u2033]")
_QUOTE = re.compile(r"[\u201c\"]([^\u201c\u201d\"\n]{12,600})[\u201d\"]")
MAX_SOURCES = 40
_BULLET = re.compile(r"[\u2022\u00b7\u25aa\uf0b7][ \t\u00a0]*")
_BOLD_ON = re.compile(r"<w:b(?:\s[^<>]{0,100}w:val=\"(?:1|true|on)\"[^<>]{0,60})?\s{0,3}/>")
_RUN = re.compile(r"<w:r(?:\s[^<>]{0,300})?>((?:[^<]|<(?!/?w:r[\s>])){0,40000}?)</w:r>")
_WORDS = re.compile(r"<w:t(?:\s[^<>]{0,200})?>([^<]*)</w:t>|<w:(?:tab|br)(?:\s[^<>]{0,200})?/>")


class Refused(ValueError):
    """Nothing was stored; the message is the plain reason shown on screen."""


def create_tables(conn) -> None:
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS query_reply_files (
        draft_id TEXT PRIMARY KEY REFERENCES query_drafts(id) ON DELETE CASCADE,
        query_id TEXT NOT NULL REFERENCES technical_queries(id) ON DELETE CASCADE,
        attachment_id TEXT, filename TEXT NOT NULL, sha256 TEXT NOT NULL, answer_sha256 TEXT NOT NULL, data BLOB NOT NULL,
        loaded_by TEXT REFERENCES users(id) ON DELETE SET NULL, loaded_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS query_internal_reviews (
        draft_id TEXT PRIMARY KEY REFERENCES query_drafts(id) ON DELETE CASCADE,
        query_id TEXT NOT NULL REFERENCES technical_queries(id) ON DELETE CASCADE,
        prepared_by TEXT REFERENCES users(id) ON DELETE SET NULL, prepared_at TEXT NOT NULL,
        sent_by TEXT REFERENCES users(id) ON DELETE SET NULL, sent_at TEXT
    );
    """)


def is_import(draft: dict[str, Any] | None) -> bool:
    return str((draft or {}).get("prompt_version") or "").startswith("word-import-")


# ------------------------------------------------------------------------------------------------------------ reading the file


def _document(data: bytes) -> str:
    try:
        with R.open_word(data) as book:
            return book.read("word/document.xml").decode("utf-8")
    except (R.FormError, KeyError, UnicodeDecodeError, OSError, RuntimeError, ValueError) as exc:
        raise Refused(str(exc) if isinstance(exc, R.FormError) else "the Word file could not be opened (it may be damaged or locked)") from exc


def _filled(xml: str) -> dict[str, list[Any]]:
    """{box: its paragraphs} (`_boxes`)."""
    return {kind: paras for kind, (paras, _cell) in _boxes(xml).items()}


def _boxes(xml: str) -> dict[str, tuple[list[Any], Any]]:
    """{box: (its paragraphs, the cell they stand in)} for the two titled COMPANY boxes: the box beside or directly under its title, or the lines under the title in
    the same box. Two boxes with one title, or none, gives nothing for it: never a guess."""
    found: dict[str, list[tuple[list[Any], Any]]] = {B.EVALUATION: [], B.RESOLUTION: []}

    def walk(nodes: list[Any]) -> None:
        for node in nodes:
            if node.kind != "tbl":
                walk(node.children)
                continue
            grid = [R._kids(row, "tc") for row in R._kids(node, "tr")]
            for i, cells in enumerate(grid):
                for k, cell in enumerate(cells):
                    paras = R._kids(cell, "p")
                    kind = B.label_kind(paras[0].text()) if paras else None
                    if kind in found:
                        rest, where = [p for p in paras[1:] if p.text().strip()], cell
                        if not rest and k + 1 < len(cells):
                            rest, where = R._kids(cells[k + 1], "p"), cells[k + 1]
                        elif not rest and len(cells) == 1 and i + 1 < len(grid) and len(grid[i + 1]) == 1:
                            rest, where = R._kids(grid[i + 1][0], "p"), grid[i + 1][0]
                        found[kind].append((rest, where))
                    walk([c for c in cell.children if c.kind == "tbl"])

    walk(R._tree(xml))
    return {kind: boxes[0] if len(boxes) == 1 else ([], None) for kind, boxes in found.items()}


def _line(xml: str, para: Any) -> str:
    """One paragraph as a line of the stored reply: bold kept when the whole line is bold, a list mark as the reply writes it."""
    import html

    raw = xml[para.start : para.end]
    words, bold = "", True
    for run in _RUN.finditer(raw):
        said = "".join(html.unescape(m.group(1)) if m.group(1) is not None else " " for m in _WORDS.finditer(run.group(1)))
        if align := _ALIGN.search(run.group(1)):  # ten to the sixth is never read as 106
            said = said.translate(_RAISED if align.group(1) == "superscript" else _LOWERED)
        words += said
        bold = bold and (not said.strip() or bool(_BOLD_ON.search(run.group(1))))
    def bare(text: str) -> str:
        return "".join(fold_compat(text).replace("\u2212", "-").split())

    if bare(words) != bare(para.text()):  # words outside plain runs (a link, a field): the paragraph's own text
        words, bold = para.text(), False
    words = " ".join(words.split())
    if not words:
        return ""
    if m := _BULLET.match(words):
        return f"- {words[m.end():]}"
    if R._NUMPR.search(raw):
        return f"- {words}"
    return f"**{words}**" if bold and "*" not in words else words


def read_reply(data: bytes) -> str:
    """The reply's text from the two COMPANY boxes, in the form every stored reply has."""
    from .technical_query_reply_format import HEADINGS

    xml = re.sub(r"<w:softHyphen\s?/>", "", re.sub(r"<w:noBreakHyphen\s?/>", "<w:t>-</w:t>", _document(data)))
    try:
        boxes = _filled(xml)
    except R.FormError as exc:
        raise Refused(str(exc)) from exc
    parts = {kind: [_line(xml, p) for p in paras] for kind, paras in boxes.items()}
    for kind, lines in parts.items():
        if not any(lines):
            raise Refused(f"the {R._part_name(kind)} box of this file is empty or was not found")
    said = "\n".join(line for lines in parts.values() for line in lines)
    if left := _MARKS.search(said):
        raise Refused(f"the reply in this file still holds a check mark (\u201c{left.group(0)}\u201d): take it out and load the file again")
    if names := C.names_left(said):
        raise Refused(f"the reply in this file names an AI program (\u201c{names[0]}\u201d): take it out and load the file again")
    first, second, _basis = HEADINGS["contractor"]
    body = [first, *parts[B.EVALUATION], "", second, *parts[B.RESOLUTION]]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(body)).strip()


def _is_draft_line(words: str) -> bool:
    return bool(_DRAFT_LINE.fullmatch(words)) or words in (R.DRAFT_TOP, R.draft_top())


def _around(data: bytes) -> list[str]:
    """The headers, footers and notes of a Word file."""
    with R.open_word(data) as book:
        return [book.read(n).decode("utf-8", "replace") for n in book.namelist() if re.fullmatch(r"word/(?:header|footer|footnotes|endnotes)\d{0,3}\.xml", n)]


def _outside(data: bytes) -> Counter:
    """The words of every paragraph outside the two COMPANY boxes, headers and footers too, the draft line left out."""
    xml = _document(data)
    boxes = [p for paras in _filled(xml).values() for p in paras]
    out: Counter = Counter()

    def walk(nodes: list[Any]) -> None:
        for node in nodes:
            if node.kind == "p":
                words = " ".join(node.text().split())
                if words and not any(node.start == b.start for b in boxes) and not _is_draft_line(words):
                    out[words] += 1
            else:
                walk(node.children)

    walk(R._tree(xml))
    boxes = []
    for part in _around(data):
        walk(R._tree(part))
    return out


def refuse_unfinished(data: bytes, form: bytes) -> None:
    """Refused when the page could not show all that stands in the file, or the file is not finished: compared with the contractor's own form."""
    ours, theirs = _document(data), _document(form)
    for pattern, what in ((_CHANGES, "tracked changes: accept or reject them all"), (_COMMENTS, "comments: delete them")):
        if len(pattern.findall(ours)) > len(pattern.findall(theirs)):
            raise Refused(f"this file still holds {what}, save it and load it again")
    mine, before = _boxes(ours), _boxes(theirs)
    for kind, (_paras, cell) in mine.items():
        had = before[kind][1]
        here, there = ours[cell.start : cell.end] if cell else "", theirs[had.start : had.end] if had else ""
        for what, pattern in _UNREAD.items():
            if len(re.findall(pattern, here)) > len(re.findall(pattern, there)):
                raise Refused(f"the {R._part_name(kind)} box of this file holds {what}, which the page cannot show: write it as plain text and load the file again")
    if any(_DRAFT_LEFT.search(" ".join(C.part_text(part).split())) for part in (_document(without_draft_line(data)), *_around(data))):
        raise Refused("the draft line of this file stands where it cannot be taken off after the approval: put it on a line of its own at the top, or delete it")


def without_draft_line(data: bytes) -> bytes:
    """The file as it goes out once an engineer approved it: every draft line of its own is taken off, nothing else."""
    import zipfile

    xml = _document(data)
    lines = [n for n in R._tree(xml) if n.kind == "p" and _is_draft_line(" ".join(n.text().split()))]
    if not lines:
        return data
    new = xml
    for line in reversed(lines):
        new = new[: line.start] + new[line.end :]
    R._well_formed(new.encode("utf-8"))
    out = io.BytesIO()
    with R.open_word(data) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            dst.writestr(info, new.encode("utf-8") if info.filename == "word/document.xml" else src.read(info.filename))
    return out.getvalue()


# ------------------------------------------------------------------------------------------------------------ loading it


def _safe(data: bytes) -> None:
    """The library's own safety check, before the file is opened by anything else."""
    from . import attachment_safety

    if len(data) > MAX_BYTES:
        raise Refused("the Word file is too large")
    if attachment_safety.check_before_library(io.BytesIO(data))["status"] != attachment_safety.CLEAN:
        raise Refused("the file was not accepted: the safety check found active content in it or could not read it as a Word file")


def number_in(filename: str, data: bytes) -> str:
    """The one query number of the file, as a key: printed in it, else in its name."""
    import tempfile

    from . import technical_query_files

    _safe(data)
    with tempfile.NamedTemporaryFile(suffix=".docx") as kept:
        kept.write(data)
        kept.flush()
        try:
            pages = technical_query_files.word_pages(kept.name)
        except R.FormError as exc:
            raise Refused(str(exc)) from exc
        except (zipfile.BadZipFile, KeyError, OSError, RuntimeError, NotImplementedError, UnicodeDecodeError) as exc:
            raise Refused("the Word file could not be opened (it may be damaged or locked)") from exc
    key, _printed, several = technical_query_files.number_of(filename, pages)
    if several:
        raise Refused("this file prints several query numbers, so it is not clear which query it answers")
    if not key:
        raise Refused("no TQ or CFC number was found in this file or in its name")
    return key


def query_for(key: str, visible: tuple[Any, ...]) -> str:
    """The one query with this number that the person may see."""
    from . import technical_queries as tq
    from .db import connect
    from .technical_query_files import same_number

    where, args = tq._visible_where(*visible)
    with connect() as conn:
        rows = [r for r in conn.execute(f"SELECT id, ref_key, status FROM technical_queries{where}", args) if r["ref_key"]]
    for found in ([r for r in rows if r["ref_key"] == key], [r for r in rows if same_number(key, r["ref_key"])]):
        live = [r for r in found if r["status"] not in ("duplicate", "cancelled")] or found
        if len(live) == 1:
            return live[0]["id"]
        if live:
            raise Refused("more than one query has this number: open the query and settle that first")
    raise Refused("no query with this number is in your list")


def _own_form(item: dict[str, Any], data: bytes, may_read) -> tuple[dict[str, Any] | None, int]:
    """(the contractor's Word form this file was made from, how many lines outside the COMPANY boxes differ from it): the form with the
    fewest differences, the newest e-mail's first."""
    from . import technical_query_files

    offered = R.choices(item, may_read)
    others = technical_query_files.other_forms(item, offered)
    order = {a["id"]: n for n, m in enumerate(item.get("messages") or []) for a in m.get("attachments") or []}
    ours, answer = _outside(data), read_reply(data)
    best, kept = None, b""
    for one in sorted((c for c in offered if c["kind"] == "word" and c["attachment_id"] not in others), key=lambda c: -order.get(c["attachment_id"], 0)):
        stored = R._stored_bytes(one["document_id"])
        if stored is None:
            continue
        try:
            theirs = _outside(stored)
        except (Refused, R.FormError):
            continue
        try:
            as_it_came = stored == data or read_reply(stored) == answer
        except (Refused, R.FormError):
            as_it_came = False
        if as_it_came:
            raise Refused("this is the form as the contractor sent it, not a corrected reply")
        apart = sum(((ours - theirs) + (theirs - ours)).values())
        if best is None or apart < best[1]:
            best, kept = (one, apart), stored
    if best is None:
        return None, 0
    refuse_unfinished(data, kept)
    return best


# ------------------------------------------------------------------------------------------------------------ its sources


#: Words of every contract sentence: two texts that share only these are not about the same thing.
_COMMON = frozenset(re.findall(r"[a-z]+", "shall contractor company clause clauses schedule contract section required requirement requirements which their these those under other where "
                    "there within accordance document documents standard standards design including provided following project works stated reply confirmed "
                    "with that this from have been only also when such must than they were will what each into does more most over upon them"))  # fmt: skip
#: A clause the letter names is linked only when its text shares this many telling words with the paragraph that names it, or with the whole
#: letter when that paragraph is only a line of references.
_SHARED, _SHARED_WITH_ALL, _REFERENCES_ONLY = 3, 5, 3


def _telling(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[a-z]{4,}", (text or "").casefold()) if w not in _COMMON}


class _Papers:
    """The contract papers and standards the person may read, looked up as the app's own citation reader does (`technical_query_cited`)."""

    def __init__(self, may_read) -> None:
        from . import standard_ids
        from . import technical_query_contracts as TC
        from .aim_review import library as L
        from .db import connect

        with connect() as conn:
            ids = frozenset(r["id"] for r in conn.execute("SELECT id FROM documents WHERE status='ready'") if may_read(r["id"]))
        self.contracts, self.standards = TC.contract_ids(ids), TC.standard_entries(ids)
        self.families = frozenset(f for e in self.standards if (f := standard_ids.company_family(L.identifier_of(e))))
        self._pages: dict[str, list[tuple[int, str]]] = {}
        self._part: dict[Any, list[str]] = {}

    def pages(self, document: str) -> list[tuple[int, str]]:
        from . import technical_query_cited as TQC
        from .db import connect

        if document not in self._pages:
            with connect() as conn:
                self._pages[document] = TQC._part_pages(conn, document)
        return self._pages[document]

    def _held(self, part: Any) -> tuple[str, ...]:
        """The held documents that are this part, more than one when copies of it are held; none: not held or not readable."""
        from . import technical_query_cited as TQC

        if part not in self._part:
            self._part[part] = TQC.which(self.contracts, part)
        return tuple(self._part[part])

    def _last_named(self, words: str) -> tuple[int, tuple[str, ...]] | None:
        """(where the last paper named in these words stands, its held copies): a paper that is not held is still that paper, so its
        clause is never looked up in another one."""
        from . import applicability
        from . import contract_checks as CC
        from . import technical_query_cited as TQC

        found: list[tuple[int, int, tuple[str, ...]]] = [(m.start(), 0, ()) for m in _LIKE_A_NUMBER.finditer(words) if re.search(r"\d", m.group(0))]
        at = {key: place for (key, _parent), place in CC.parts(words)}
        found += [(at[part[0]], 1, self._held(part)) for part in TQC._line_parts(words) if part[0] in at]
        for name in TQC._names_on(words, self.families):
            entry = applicability.find_standard(self.standards, name)
            found.append((words.rfind(name), 1, (entry["id"],) if entry else ()))
        return (last[0], last[2]) if found and (last := max(found, key=lambda f: f[:2])) else None

    def clauses_in(self, sentence: str) -> list[tuple[tuple[str, ...], str]]:
        """(the held copies, clause number) of each clause the sentence names with its paper: the paper right after it ("clause 4.2 of Schedule X"), else the
        last one named before it."""
        from . import technical_query_cited as TQC

        out = []
        for m in _CLAUSE.finditer(sentence):
            paper = None
            if _UNIT.match(sentence, m.end()):
                continue
            if of := _OF.match(sentence, m.end()):
                after = re.split(r"[,;:()]|\d\.\d", sentence[of.end() :], maxsplit=1)[0]
                paper = self._first_named(after)
            paper = paper or self._last_named(sentence[: m.start()])
            inside = any((n := sentence.find(name)) >= 0 and n <= m.start() < n + len(name) for name in TQC._names_on(sentence, self.families))
            if paper and paper[1] and not inside:
                out.append((paper[1], m.group(0)))
        return list(dict.fromkeys(out))

    def _first_named(self, words: str) -> tuple[int, tuple[str, ...]] | None:
        """The paper these words open with ("Attachment 3 of Schedule X ...")."""
        for n in range(1, min(len(words.split()), 10) + 1):
            opening = " ".join(words.split()[:n])
            if self._last_named(opening):
                more = " ".join(words.split()[: n + 4])  # its higher part or its whole number may follow
                return self._last_named(more) if _BELONGS_TO.match(more[len(opening) :]) else self._last_named(opening)
        return None

    def clause(self, document: str, number: str, about: set[str], need: int) -> dict[str, Any] | None:
        """The clause of this number whose text is about the same thing (one file can number its clauses from 1 more than once); None: not there."""
        from . import technical_query_cited as TQC

        pages, best = [(n, t) for n, t in self.pages(document) if number in t], None
        for _again in range(6):
            if (hit := TQC.find_clause(pages, number)) is None:
                break
            opened = re.search(rf"(?<![\d.]){re.escape(number)}(?![\d])", hit["text"])
            shared = 0 if opened and _UNIT.match(hit["text"], opened.end()) else len(about & _telling(hit["text"]))
            if shared >= need and (best is None or shared > best[0]):
                best = (shared, hit)
            pages = [(n, t) for n, t in pages if n != hit["page"]]
        return best[1] if best else None

    def same_in_all(self, documents: tuple[str, ...], number: str, about: set[str], need: int) -> tuple[str, dict[str, Any]] | None:
        """(a held copy, its clause). Of several copies the clause is taken only when each says the same: which revision governs is a person's to say."""
        from . import technical_queries as tq
        from .db import connect

        hits = [(d, self.clause(d, number, about, need)) for d in documents]
        if not hits or any(h is None for _d, h in hits) or len({tq._squash(h["text"]).casefold() for _d, h in hits}) != 1:
            return None
        with connect() as conn:  # the copy a person confirmed first
            return min(hits, key=lambda one: tq._source_supersession(conn, one[0]) != "current")


def sources_for(item: dict[str, Any], answer: str, *, user_id: str | None, visible: tuple[Any, ...], may_read) -> list[dict[str, Any]]:
    """The passages this letter rests on, found by code: each quotation where it stands word for word, each clause the letter names with its paper
    when that clause's own text is about the same thing, and the passages the corrected reply was written from. What is not among the query's
    passages yet is added as proposed: the engineer's approval keeps it, as every passage the app finds."""
    import json

    from . import evidence_authority as EA
    from . import technical_queries as tq
    from .technical_query_auto import _found_in, key, working
    from .technical_query_clause_exists import _SENTENCE

    papers, wording = _Papers(may_read), key(working(item)[0]) or "word-import"
    rows = [r for r in item.get("evidence") or [] if r["evidence_state"] in ("proposed", "verified") and may_read(r["document_id"])]
    solid = [r for r in rows if r.get("authority") in (EA.CONTRACT, EA.STANDARD, EA.COMPANY_APPROVED) and r["supersession_state"] != "superseded"]
    chosen: list[str] = []

    def add(document: str, page: int, quote: str, locator: str | None) -> bool:
        said = tq._squash(quote)
        there = [r for r in item["evidence"] if r["document_id"] == document and (r["page_start"] or 0) <= page <= (r["page_end"] or 0)
                 and said[:120] in tq._squash(r["exact_quote"])]  # fmt: skip
        held = next((r["id"] for r in there if r["evidence_state"] in ("proposed", "verified")), None)
        if held is None and there:  # a person set this passage aside: it stays so
            return False
        if held is None:
            before = {r["id"] for r in item["evidence"]}
            try:
                now = tq.add_evidence(item["id"], document, quote, page, page, locator, frozenset({document}), *visible, user_id, found_for=wording)
            except ValueError:  # its words do not stand on that page as they were read: no source
                return False
            item["evidence"] = (now or item)["evidence"]
            held = next((r["id"] for r in item["evidence"] if r["id"] not in before), None)
        if held:
            chosen.append(held)
        return bool(held)

    named: list[str] = []
    for line in answer.split("\n"):
        about, need = _telling(line), _SHARED
        if len(about) <= _REFERENCES_ONLY:
            about, need = _telling(answer), _SHARED_WITH_ALL
        for sentence in _SENTENCE.split(line):
            for documents, number in papers.clauses_in(sentence):
                named += documents
                if found := papers.same_in_all(documents, number, about, need):
                    document, hit = found
                    add(document, hit["page"], hit["text"], hit["heading"][:200])
    for quote in dict.fromkeys(" ".join(m.group(1).split()) for m in _QUOTE.finditer(answer)):
        if len(quote.split()) < 3:
            continue
        held = next((r["id"] for r in solid if _found_in(quote, r["exact_quote"])), None)
        if held:
            chosen.append(held)
        elif len(quote.split()) >= 4:
            for document in dict.fromkeys([*named, *(r["document_id"] for r in solid)]):
                on = next((n for n, words in papers.pages(document) if quote in tq._squash(words)), None)
                if on is not None and add(document, on, quote, None):
                    break
    latest = (item.get("drafts") or [{}])[-1]
    try:
        carried = json.loads(latest.get("citations_json") or "[]")
    except ValueError:
        carried = []
    chosen += [c["evidence_id"] for c in carried if isinstance(c, dict) and c.get("evidence_id")]
    by_id = {r["id"]: r for r in item["evidence"]}
    out = []
    for n, r in enumerate([by_id[i] for i in dict.fromkeys(chosen) if i in by_id and may_read(by_id[i]["document_id"])][:MAX_SOURCES], start=1):
        first = r.get("quote_page_start") or r["page_start"]
        last = r.get("quote_page_end") or r.get("page_end") or first
        out.append({"label": f"S{n}", "evidence_id": r["id"], "document_id": r["document_id"], "page": first, "page_end": last,
                    "pages": tq.pages_words(first, last), "exact_quote": r["exact_quote"],
                    **({"evidence_kind": r["evidence_kind"], "ai_reading": True} if r.get("evidence_kind") else {})})  # fmt: skip
    return out


def _sources_words(count: int) -> str:
    if not count:
        return "No source passage of this query was found in this reply: add its source before it can be approved, then load the file again."
    return f"{count} source passage{'s are' if count != 1 else ' is'} linked to it: check {'them' if count != 1 else 'it'} before you approve."


def load(query_id: str, filename: str, data: bytes, *, user_id: str | None, visible: tuple[Any, ...], may_read) -> dict[str, Any]:
    """Store the file as the query's newest reply version. Returns {query_id, reference, state: loaded | same, words}."""
    from . import technical_queries as tq
    from .db import connect
    from .technical_query_auto import key, working

    _safe(data)
    answer = read_reply(data)
    item = tq.get(query_id, *visible)
    if item is None:
        raise Refused("no query with this number is in your list")
    reference = item.get("ref_display") or item.get("ref_key")
    latest = (item.get("drafts") or [None])[-1]
    digest = hashlib.sha256(data).hexdigest()
    already = {"query_id": query_id, "reference": reference, "state": "same", "words": "This file is the reply already."}
    with connect() as conn:
        same = conn.execute("SELECT 1 FROM query_reply_files WHERE draft_id=? AND sha256=?", ((latest or {}).get("id"), digest)).fetchone()
    unlinked = (latest or {}).get("citations_json") in (None, "", "[]")
    if same and item["status"] != "changes_requested" and not unlinked:
        return already
    if item["status"] not in OPEN_STATES:
        raise Refused("the reply of this query is approved, sent or closed already: it is not changed")
    if latest and not latest.get("model"):
        raise Refused("an engineer wrote the reply of this query: it is not replaced")
    form, apart = _own_form(item, data, may_read)
    if form is None:
        raise Refused("this query has no Word form of the contractor to compare the file with")
    wording = key(working(item)[0])
    linked = sources_for(item, answer, user_id=user_id, visible=visible, may_read=may_read)
    if same and item["status"] != "changes_requested" and not linked:  # loaded again after a source was added: a new version only when one is found
        return already
    told = ["This reply was corrected in Word and loaded from that file. Its clauses are named in the text; read them before you approve.", _sources_words(len(linked))]
    if apart:
        told.append(f"{apart} line{'s' if apart != 1 else ''} outside the COMPANY boxes differ from the contractor's form: compare the two files.")

    def keep(conn, draft_id: str) -> None:
        conn.execute(f"INSERT INTO query_reply_files(draft_id,query_id,{_KEPT_WITH}) VALUES (?,?,?,?,?,?,?,?,?)",
                     (draft_id, query_id, form["attachment_id"], form["filename"] or Path(filename).name, digest,
                      hashlib.sha256(answer.encode()).hexdigest(), data, user_id, tq.now()))  # fmt: skip
        # looked at for the wording answered now, so the approval keeps them with the rest
        conn.executemany("UPDATE query_evidence SET found_for=? WHERE id=? AND evidence_state='proposed'", [(wording, c["evidence_id"]) for c in linked if wording])
        tq._event(conn, query_id, LOADED_EVENT, user_id, f"draft={draft_id};file={digest[:16]};lines_apart={apart}")

    tq.add_draft(query_id, answer, [], told, user_id, *visible, citations=linked, model=(latest or {}).get("model") or NO_MODEL,
                 prompt_version=PROMPT_VERSION, from_word=keep)  # fmt: skip
    log.info("technical query: a corrected Word reply was loaded")
    return {"query_id": query_id, "reference": reference, "state": "loaded",
            "words": " ".join(["Loaded. It waits for an engineer's approval.", *told[1:]])}  # fmt: skip


_KEPT_WITH = "attachment_id,filename,sha256,answer_sha256,data,loaded_by,loaded_at"


def carry(draft: dict[str, Any], answer: str):
    """For a new version of an import that only records a check (`technical_query_checked`): it keeps the same file. None for any other reply."""
    if not is_import(draft):
        return None
    if answer != draft.get("answer"):
        raise Refused("this reply is a Word file: correct the sentence in the file and load it again")

    def keep(conn, draft_id: str) -> None:
        conn.execute(f"INSERT INTO query_reply_files(draft_id,query_id,{_KEPT_WITH}) SELECT ?,query_id,{_KEPT_WITH} FROM query_reply_files WHERE draft_id=?",
                     (draft_id, draft["id"]))  # fmt: skip

    return keep


def stored(draft: dict[str, Any] | None) -> dict[str, Any] | None:
    """The Word file of this version, checked against its own digest and the version's text; None for every other reply."""
    from .db import connect

    if not is_import(draft):
        return None
    with connect() as conn:
        row = conn.execute("SELECT attachment_id,filename,sha256,answer_sha256,data FROM query_reply_files WHERE draft_id=?", (draft["id"],)).fetchone()
    if row is None:
        raise ValueError("the Word file of this reply is not stored: load the file again")
    if hashlib.sha256(row["data"]).hexdigest() != row["sha256"] or hashlib.sha256(str(draft.get("answer") or "").encode()).hexdigest() != row["answer_sha256"]:
        raise ValueError("the stored Word file does not match the reply: load the file again")
    return dict(row)


# ------------------------------------------------------------------------------------------------------------ the internal review

REVIEW_BODY = (
    "Dear Sir,\n\nPlease find attached the COMPANY response to {name} for internal engineering review.\n\n"
    "{stand} It has not been issued to the contractor. Please confirm the response, or mark your "
    "corrections in the attached {file}.\n\nRegards\n"
)
NO_ADDRESS = "No address is set. Write the reviewing engineer's address in your mail program."
LOCKED = "The app does not send this e-mail: sending is switched off until the owner approves it. Download it, write the address, check it and send it from your mail program."


def _message_of(item: dict[str, Any], attachment_id: str | None) -> dict[str, Any]:
    """The received e-mail that brought the form the reply is written in (a query can hold an older e-mail too), else the newest one."""
    inbound = [m for m in item.get("messages") or [] if m.get("is_inbound", 1)]
    for message in reversed(inbound):
        if any(a.get("id") == attachment_id for a in message.get("attachments") or []):
            return message
    return inbound[-1] if inbound else {}


def _parts(item: dict[str, Any], made: dict[str, Any]) -> dict[str, Any]:
    from . import technical_query_eml as E

    source = _message_of(item, made.get("attachment_id"))
    subject = E._MARK_PREFIX.sub("", R._header(source.get("subject") or item.get("subject"), 250).replace("=?", " "))
    thread = R._header(source.get("internet_message_id") or E._stored_message_id(source), 260)
    name = R._header(item.get("ref_display") or item.get("ref_key") or "this query", 120)
    return {"subject": f"Re: {subject}" if subject else f"Re: {name}", "thread": thread if R._MESSAGE_ID.fullmatch(thread) else None,
            "body": REVIEW_BODY.format(name=name, stand="COMPANY's engineer has approved it in the app." if made["approved"] else "This is a draft. It has not been approved.", file="PDF" if made["kind"] == "pdf" else "Word file"), "attachment": R._header(made["filename"], 120)}  # fmt: skip


def review_state(item: dict[str, Any], made: dict[str, Any], *, permitted: bool) -> dict[str, Any]:
    """What the page shows of the internal-review e-mail before anything leaves: no recipient, subject, body, file, thread and its record."""
    from .db import connect

    parts = _parts(item, made)
    with connect() as conn:
        row = conn.execute("SELECT prepared_at, sent_at FROM query_internal_reviews WHERE draft_id=?", (made["draft_id"],)).fetchone()
    sent = row["sent_at"] if row else None
    return {"to": None, "to_words": NO_ADDRESS, "subject": parts["subject"], "body": parts["body"], "attachment": parts["attachment"],
            "in_thread": parts["thread"] is not None, "permitted": permitted, "locked": LOCKED, "draft_id": made["draft_id"],
            "status": "Sent for internal review" if sent else "Prepared, not sent" if row else "Not prepared", "sent_at": sent}  # fmt: skip


def review_email(item: dict[str, Any], made: dict[str, Any]) -> bytes:
    """The e-mail file for the internal review: no To, no Cc, no Bcc and no From; the reply's own file attached, read back before it is given."""
    parts = _parts(item, made)
    message = EmailMessage()
    message["Subject"] = parts["subject"]
    message["Date"] = formatdate(localtime=True)
    message["X-Unsent"] = "1"
    message["X-Not-Sent-By-App"] = "yes"
    if parts["thread"]:
        message["In-Reply-To"] = parts["thread"]
        message["References"] = parts["thread"]
    message.set_content(parts["body"])
    data = Path(made["path"]).read_bytes()
    message.add_attachment(data, maintype="application", subtype="pdf" if made["kind"] == "pdf" else R.WORD_MEDIA.split("/", 1)[1], filename=parts["attachment"])
    raw = message.as_bytes(policy=policy.EmailPolicy(max_line_length=998))
    back = BytesParser(policy=policy.default).parsebytes(raw)
    files = list(back.iter_attachments())
    if any(back.get_all(h) for h in ("To", "Cc", "Bcc", "From", "Reply-To")) or len(files) != 1 or files[0].get_payload(decode=True) != data:
        raise Refused("the e-mail file was not made: what was read back differs from the reply")
    return raw


def record_review(query_id: str, draft_id: str, user_id: str | None, *, sent: bool) -> bool:
    """One record per reply version. `sent`: the person says they sent it from their own mail program; True only the first time."""
    from . import technical_queries as tq
    from .db import connect

    with connect() as conn:
        latest = conn.execute("SELECT id FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (query_id,)).fetchone()
        if latest is None or latest["id"] != draft_id:
            raise Refused("the reply has changed since this page was opened: load the page again")
        conn.execute("INSERT INTO query_internal_reviews(draft_id,query_id,prepared_by,prepared_at) VALUES (?,?,?,?) ON CONFLICT(draft_id) DO NOTHING",
                     (draft_id, query_id, user_id, tq.now()))  # fmt: skip
        if not sent:
            tq._event(conn, query_id, REVIEW_EVENT, user_id, f"draft={draft_id};prepared;not sent by the app")
            return True
        first = conn.execute("UPDATE query_internal_reviews SET sent_by=?,sent_at=? WHERE draft_id=? AND sent_at IS NULL", (user_id, tq.now(), draft_id)).rowcount
        if first:
            tq._event(conn, query_id, REVIEW_EVENT, user_id, f"draft={draft_id};sent by the person from their own mail program")
        return bool(first)


