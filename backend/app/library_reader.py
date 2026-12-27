"""THE READING TOOLS A CLAUDE SESSION WORKS WITH (24 Dec 2026): find a document, list its contents, read whole pages, look at a page,
search by meaning, find exact words. General on purpose: nothing here knows of a query, a review or one document, so every feature
that lets Claude read the library uses these.

Why: a writer given 150 to 200 loose passages lost the deciding clause as the library grew. One that opens the pages itself does not
depend on how many papers are held.

Rights: a `Reader` sees only the documents it is made with (`allowed`: the asking person's own), read at the moment it is made.
Before words or a picture of a document go out, `hand_over` is asked for that document; one it refuses is left out and counted, never
named. Nothing is written and nothing is sent here."""

from __future__ import annotations

import base64
import io
import json
import re
import threading
from collections.abc import Callable, Iterable
from typing import Any

from .db import connect, rows_at_once

#: Pages of one `read_pages` call, and the characters of one answer: a longer one is cut with a visible word. Kept small: in the test 23 of 25
#: sessions filled their memory and went on from their own summary.
PAGES_AT_ONCE = 10
MAX_CHARS = 36_000
TABLE_CHARS = 5_000
MAX_HEADINGS = 600
#: The longest answer of any tool, everything joined. The Claude program keeps an answer of about 50,000 characters or more back in a file and
#: hands on its first lines only (seen 24 Dec 2026: 64 of 2,435 answers of the test, whole contract pages among them).
ANSWER_CHARS = 45_000
#: Shapes of one sign, as they stand in papers: hyphens, dashes and the minus; apostrophes and quotation marks.
_DASHES = "\\-\u2010\u2011\u2012\u2013\u2014\u2212"
_QUOTES = "'\"\u2018\u2019\u201c\u201d\u2032"
#: The longest edge of a page picture, and its largest size as PNG before it goes as JPEG.
PICTURE_EDGE = 2000
PICTURE_BYTES = 3_500_000
#: Fewer characters than this: the page is read from its picture (a scan, a drawing).
THIN_PAGE = 60
NO_TEXT = "(no text on this page: look at it as a picture)"
RECOGNISED = "(recognised from the picture of the page by this computer: check it on the picture)"
#: On a page that has words of its own: the lines only the recognition read (a drawing whose text layer holds the stamps and little else).
ALSO_SEEN = "(more on this page, recognised from its picture by this computer: check it on the picture)"
#: A word or a figure with its decimals, or a sign that changes what a figure says.
_MARK = re.compile(r"\d+(?:[.,]\d+)+|\w+|[<>\u2264\u2265\u00b1+=/%\u00b0-]")
NOT_OPEN = "No document with this id is open to you. Use find_documents or search_library to get an id."

_INT, _NUM, _STR = {"type": "integer"}, {"type": "number"}, {"type": "string"}


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"name": name, "description": description, "annotations": {"readOnlyHint": True}, "_meta": {"anthropic/maxResultSizeChars": ANSWER_CHARS},
            "inputSchema": {"type": "object", "properties": properties, "required": required}}


TOOLS = (
    _tool("search_library", "Search the whole project library by meaning and by words (contract, schedules, scope of work, bid answers, design papers, "
          "data sheets, drawings, company standards, letters). Give document_id to search inside one document. Returns passages with document id "
          "and page. Then open the page itself.", {"query": _STR, "document_id": _STR, "limit": _INT}, ["query"]),
    _tool("find_documents", "Find documents by number, title, file name or role. Returns ids, revisions and page counts.",
          {"words": _STR, "limit": _INT}, ["words"]),
    _tool("find_words", "Find every page that has exactly these words, in the whole library or in one document. 'skip' goes on after the first pages of a long list.",
          {"words": _STR, "document_id": _STR, "limit": _INT, "skip": _INT}, ["words"]),
    _tool("list_contents", "List a document's headings and clauses with their pages.", {"document_id": _STR}, ["document_id"]),
    _tool("read_pages", f"Read full pages as text with their tables, up to {PAGES_AT_ONCE} pages at a time.",
          {"document_id": _STR, "first_page": _INT, "last_page": _INT}, ["document_id", "first_page"]),
    _tool("look_at_page", "See a page as a picture: drawings, scans, figures, tables. To enlarge a part give left, top, right, bottom as parts of the "
          "page from 0 to 1.", {"document_id": _STR, "page": _INT, "left": _NUM, "top": _NUM, "right": _NUM, "bottom": _NUM}, ["document_id", "page"]),
)  # fmt: skip
NAMES = tuple(t["name"] for t in TOOLS)


#: What the reader knows of each paper, in the order it is asked for.
COLUMNS = ("id", "filename", "display_name", "page_count", "sha256", "stored_path", "title", "document_number", "revision", "document_role", "superseded_by")
#: Texts of pages `find_words` holds at one time.
PAGES_A_TIME = 200


class Refused(Exception):
    """Said to the session as the tool's answer, in plain words."""


def _one_line(text: Any) -> str:
    return " ".join(str(text or "").split())


def _limit(value: Any, usual: int, most: int) -> int:
    try:
        return max(1, min(int(value), most))
    except (TypeError, ValueError):
        return usual


def _skipped(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError, OverflowError):
        return 0


#: Beside a search that could not see every held paper.
OTHER_WORDS = "Try other words or another spelling before you write that the papers do not say it."
#: One plain form of a page, for the second look of `find_words`: dashes, quotation marks and small figures of one shape, joined letters apart.
_ONE_SHAPE = str.maketrans({**dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2212", "-"), **dict.fromkeys("\u2032\u2018\u2019", "'"), **dict.fromkeys("\u2033\u201c\u201d", '"'), **{chr(0x2080 + n): str(n) for n in range(10)},
                            "\u00a0": " ", "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl", "\u2265": ">=", "\u2264": "<=", "\u00ba": "\u00b0", "\u00d7": "x"})  # fmt: skip

#: How a page breaks a word: a hyphen at the line's end, or a soft one. Only such pages are looked through for halves of a word (8 of 100 pages, counted on 28 Dec 2026).
_BREAKS = ("-\n", "- \n", "-\r\n", "\u00ad")


def _plain_form(text: str) -> str:
    if not text.isascii():
        text = text.replace("\u00ad\n", "").replace("\u00ad", "").translate(_ONE_SHAPE)
    text = re.sub(r"(?<=[^\W\d_]{2})-[ \r]?\n\s*(?=[^\W\d_]{2})", "", text) if "\n" in text else text
    return re.sub(r"(?<![\d.,])(\d{1,3}),(\d{3})(?![\d,])", r"\1\2", text) if "," in text else text  # "2,500" and "2500"


NOT_ALL_SEARCHED = "{n} held paper(s) could not be searched or shown here{names}: when what you look for could stand there, never write as a fact that it is not in the papers held."


class Reader:
    """The tools over the documents of `allowed`. `hand_over(ids)` returns those of `ids` whose words may go out now (all of them when
    it is not given); `note(conn, id)` adds words to a document's line (its authority, its edition). `opened` holds the pages handed
    over as text or picture: {(document id, page)}. `bare`: papers read without the recognised lines beside their own words (a query's own
    form, where such a line may be COMPANY's answer and nobody can tell)."""

    def __init__(self, allowed: Iterable[str], *, hand_over: Callable[[frozenset[str]], frozenset[str]] | None = None,
                 note: Callable[[Any, str], str] | None = None, more: Iterable[tuple[dict, Callable[..., str]]] = (), bare: Iterable[str] = ()) -> None:  # fmt: skip
        self._hand_over, self._note = hand_over or (lambda ids: ids), note
        self._bare = frozenset(bare)
        more = tuple(more)
        self.more = {tool["name"]: call for tool, call in more}  # tools of one kind of task, with what answers them
        self.tools = (*TOOLS, *(tool for tool, _call in more))
        self.opened: set[tuple[str, int]] = set()
        self.pictured: set[tuple[str, int]] = set()  # the ones seen as a picture
        self.withheld: set[str] = set()
        self.given: set[str] = set()  # papers whose words the task itself holds: for the usage line
        self.handed: set[str] = set()  # papers any tool named or quoted, opened or not: what the session saw rests on them
        self.calls = 0
        self._lock = threading.Lock()  # the counts above
        self._heavy = threading.Lock()  # one search or page picture at a time: the models and the PDF reader are shared
        wanted = sorted({str(d) for d in allowed if d})
        self._documents: dict[str, dict] = {}
        with connect() as conn:
            for row in rows_at_once(conn,
                "SELECT d.id, d.filename, d.display_name, d.page_count, d.sha256, d.stored_path, k.title, k.document_number, k.revision, k.document_role, "
                "k.superseded_by FROM documents d LEFT JOIN document_classification k ON k.document_id = d.id "
                "WHERE d.status = 'ready' AND d.id IN (SELECT value FROM json_each(?))", (json.dumps(wanted),)):  # fmt: skip
                self._documents[row[0]] = dict(zip(COLUMNS, row, strict=True))
            #: contract papers and standards that are held but not read in (a file split into parts is read through its parts): no search here sees them
            #: (id: name). Named, for three blank forms made every "not found" in live look doubtful (count of 28 Dec 2026)
            self.unread_names = {r[0]: _one_line(r[1]) for r in rows_at_once(conn, "SELECT d.id, COALESCE(d.display_name, d.filename) FROM documents d JOIN document_classification k ON k.document_id = d.id WHERE d.status <> 'ready' "
                "AND k.document_role IN ('CONTRACT_DOCUMENT', 'COMPANY_STANDARD') AND NOT EXISTS (SELECT 1 FROM merged_pdf_parts m WHERE m.parent_id = d.id) "
                "AND d.id IN (SELECT value FROM json_each(?))", (json.dumps(wanted),))}  # fmt: skip
            self.unread = frozenset(self.unread_names)
        self.ids = frozenset(self._documents)

    # ------------------------------------------------------------ one document

    def _document(self, document_id: Any) -> dict:
        found = self._documents.get(str(document_id or ""))
        if found is None:
            raise Refused(NOT_OPEN)
        return found

    def _may_go(self, ids: Iterable[str]) -> frozenset[str]:
        wanted = frozenset(ids) & self.ids
        given = frozenset(self._hand_over(wanted)) & wanted if wanted else frozenset()
        with self._lock:
            self.withheld |= wanted - given
            self.handed |= given
        return given

    def _open(self, document_id: Any) -> dict:
        """The document, when its words may go out; refused in the words of an unknown id, so nothing says that it exists."""
        found = self._document(document_id)
        if not self._may_go([found["id"]]):
            raise Refused(NOT_OPEN)
        return found

    def line(self, document_id: str, note: str = "") -> str:
        """One document in one line: id, name, title, number, revision, role, pages, and what its register entry says of it."""
        d = self._documents[document_id]
        name = d["display_name"] or d["filename"]
        parts = [document_id, name, d["title"] if d["title"] and d["title"] not in (d["filename"], name) else "",
                 f"number {d['document_number']}" if d["document_number"] else "", f"revision {d['revision']}" if d["revision"] else "",
                 (d["document_role"] or "role not set").lower().replace("_", " "), f"{d['page_count']} pages",
                 "the register says a newer revision replaces this one" if d["superseded_by"] else "", note]  # fmt: skip
        return " | ".join(_one_line(p) for p in parts if p)

    def _head(self, conn, document_id: str) -> str:
        return self.line(document_id, self._note(conn, document_id) if self._note else "")

    # ------------------------------------------------------------ the tools

    def call(self, name: str, arguments: dict | None) -> tuple[list[dict], bool]:
        """(the content of the answer, whether it is a refusal). Never raises: what failed is said by its kind."""
        from . import errors

        with self._lock:
            self.calls += 1
        tool = next((t for t in self.tools if t["name"] == name), None)
        if tool is None:
            return [{"type": "text", "text": "This tool is not offered."}], True
        properties = tool["inputSchema"]["properties"]
        given = {k: v for k, v in (arguments or {}).items() if k in properties and v is not None}
        if missing := [k for k in tool["inputSchema"]["required"] if k not in given]:
            return [{"type": "text", "text": f"Give {' and '.join(missing)}."}], True
        try:
            said = (self.more.get(name) or getattr(self, name))(**given)
        except Refused as exc:
            return [{"type": "text", "text": str(exc)}], True
        except Exception as exc:  # noqa: BLE001 - said to the session and logged by its kind, never with a document's words
            return [{"type": "text", "text": errors.fell_back(f"library_reader: {name}", exc, f"This could not be opened ({type(exc).__name__}).")}], True
        return (said if isinstance(said, list) else [{"type": "text", "text": _whole(said)}]), False

    def search_library(self, query: str, document_id: str | None = None, limit: int | None = None) -> str:
        from . import search

        within = frozenset([self._open(document_id)["id"]]) if document_id else self.ids
        with self._heavy:
            found = search.search(str(query), limit=_limit(limit, 8, 20), document_id=document_id or None, allowed_document_ids=within)
        hits = [h for h in found.get("hits") or [] if h.get("document_id") in within]
        given = self._may_go(h["document_id"] for h in hits)
        out = []
        with connect() as conn:
            for h in hits:
                if h["document_id"] not in given:
                    continue
                first, last = h.get("page_start"), h.get("page_end")
                where = f"page {first}" + (f" to {last}" if last not in (None, first) else "") + (f" | {_one_line(h['section'])}" if h.get("section") else "")
                out.append(f"{self._head(conn, h['document_id'])}\n  {where}\n  {_one_line(h.get('text'))[:600]}")
        if not out:
            return "No passage was found. Try other words, or find_documents."
        return "\n\n".join([*out, "(only the best passages, each cut short: open the page; other words or a higher limit show more)"])

    def find_documents(self, words: str, limit: int | None = None) -> str:
        asked = {w.lower() for w in re.findall(r"[\w.&/-]+", str(words))}
        lines = {d: self.line(d) for d in self.ids}
        # a word with a number in it ("ABC-A-100") says more than any other word, so a paper asked for by number comes first
        weight = {w: 10 if re.search(r"\d", w) else 1 for w in asked}
        ranked = sorted(((sum(weight[w] for w in asked if w in line.lower()), d) for d, line in lines.items()), key=lambda t: (-t[0], lines[t[1]]))
        ranked = [d for n, d in ranked if n]
        most = _limit(limit, 25, 100)
        given = self._may_go(ranked[:most])
        with connect() as conn:
            out = [self._head(conn, d) for d in ranked[:most] if d in given]
        if not out:
            return "\n".join(["No document has these words in its name, title or number. Try the number alone, or find_words.", *self._missed()])
        return "\n".join([*out, *([f"({len(ranked) - most} more: give the number, or fewer and rarer words)"] if len(ranked) > most else [])])

    def _missed(self, n: int = 0) -> list[str]:
        """The line on papers a search did not see."""
        return [NOT_ALL_SEARCHED.format(n=n or len(self.unread), names=self.unread_called())] if n or self.unread else []

    @staticmethod
    def _joined_up(asked: str) -> tuple[list[str], str, re.Pattern[str]]:
        """The same for pages in one plain form (`_plain_form`): a word broken at a line's end or by a soft hyphen, a joined letter, a small figure, a sign beside its
        number. (For SQL, pages with a broken word: only the ends of one longer word at a time; for SQL, every other page: the words whole; the pattern that finds them.)"""
        asked = _plain_form(asked)
        parts = [re.findall(r"[^\W_]+|[^\w\s]|_", w) for w in asked.split()]
        # the figures and the letters go to SQL, signs and what may be one joined letter are left open
        words = [x for w in parts for y in w for x in ([y] if y.isdigit() or y.isalpha() else re.findall(r"[^\W\d_]{2,}", y))]
        whole = [f"{x[:-3]}%{x[-3:]}" if x.isdigit() and len(x) > 3 else x for x in words]
        halves = [n for n, x in enumerate(words) if x.isalpha() and len(x) > 4][:8]  # a page breaks one word of a phrase, hardly ever two
        some = [whole, *([*whole[:n], f"{words[n][:2]}%{words[n][-2:]}", *whole[n + 1:]] for n in halves)]
        unbroken, *broken = ("%" + "%".join(re.sub(r"f[fil]|(?<=^)[fil](?=%)|f%|%f", "%", x, flags=re.IGNORECASE) for x in one) + "%" for one in some)
        between = [r"\s*".join("-?" if x == "-" and 0 < n < len(w) - 1 and (w[n - 1] + w[n + 1]).isalpha() else re.escape(x) for n, x in enumerate(w)) for w in parts]  # "cross-section", broken at its own hyphen
        pattern = ""
        for n, w in enumerate(between):  # "40 \u00b0C" and "40\u00b0C", ">= 50" and ">=50"
            loose = n and not (parts[n - 1][-1][-1:].isalnum() and parts[n][0][:1].isalnum())
            pattern += (r"\s*" if loose else r"\s+" if n else "") + w
        return broken, unbroken, re.compile(pattern, re.IGNORECASE)

    @staticmethod
    def _spelled(asked: str) -> tuple[str, re.Pattern[str]]:
        """(for SQL, which pages may have the words; the pattern that finds them): a hyphen, a dash, a minus sign, an apostrophe or a quotation mark of any
        shape is the same sign, and a word may go on in the next line behind its hyphen. A search that says "0 pages" ends as "the contract does not say"."""
        like = "%".join(re.sub(r"([%_\\])", r"\\\1", w) for w in asked.split())
        like = re.sub(f"[{_QUOTES}]", "_", re.sub(f"[{_DASHES}]", "%", like))
        words = [re.sub(f"[{_QUOTES}]", f"[{_QUOTES}]", re.sub(rf"\\?[{_DASHES}]", lambda m: rf"[{_DASHES}]" + (r"\s*" if m.end() < len(m.string) else ""), re.escape(w))) for w in asked.split()]
        return f"%{like}%", re.compile(r"\s+".join(words), re.IGNORECASE)

    def find_words(self, words: str, document_id: str | None = None, limit: int | None = None, skip: int | None = None) -> str:
        asked = _one_line(words)
        if len(asked) < 2:
            raise Refused("Give at least two characters.")
        within = [self._open(document_id)["id"]] if document_id else sorted(self.ids)
        most, before = _limit(limit, 25, 100), _skipped(skip)
        # whatever stands between the words on the page (line breaks, runs of spaces) counts as one space: SQL finds the pages that have the
        # words in this order, the pattern keeps those where nothing else stands between them
        like, exact = self._spelled(asked)
        found, rows = 0, []
        text, pages = "COALESCE(p.text, '') || ' ' || COALESCE(o.text, '')", (
            "pages p LEFT JOIN page_ocr o ON o.document_id = p.document_id AND o.page_no = p.page_no AND o.error IS NULL")  # fmt: skip
        with connect() as conn:
            # a common word stands on tens of thousands of pages: which pages first, as one row, then their texts some at a time (`rows_at_once`)
            hits = rows_at_once(conn, f"SELECT p.rowid AS r FROM {pages} WHERE p.document_id IN (SELECT value FROM json_each(?)) AND {text} LIKE ? ESCAPE '\\' "
                                "ORDER BY p.document_id, p.page_no", (json.dumps(within), like))  # fmt: skip
            for i in range(0, len(hits), PAGES_A_TIME):
                if len(rows) == most and not re.search(f"[ \0{_DASHES}{_QUOTES}]", asked):  # one word: SQL has found it exactly, and only the first pages are shown
                    found += len(hits) - i
                    break
                some = json.dumps([r for (r,) in hits[i : i + PAGES_A_TIME]])
                for d, n, words_there in rows_at_once(conn, f"SELECT p.document_id AS d, p.page_no AS n, {text} AS t FROM {pages} "
                                                      "WHERE p.rowid IN (SELECT value FROM json_each(?)) ORDER BY p.document_id, p.page_no", (some,)):  # fmt: skip
                    if at := exact.search(words_there):
                        found += 1
                        if found > before and len(rows) < most:
                            rows.append((d, n, _one_line(words_there[max(0, at.start() - 100) : at.end() + 200])))
            if not found:  # nothing in the words as they stand: once more on pages in one plain form, so that "0 pages" says something
                broken, unbroken, exact = self._joined_up(asked)
                hits = rows_at_once(conn, f"SELECT r FROM (SELECT p.rowid AS r, p.document_id AS d, p.page_no AS n, {text} AS t FROM {pages} WHERE p.document_id IN (SELECT value FROM json_each(?))) "
                                    f"WHERE t LIKE ? OR (({' OR '.join('instr(t, ?)' for _ in _BREAKS)}) AND ({' OR '.join('t LIKE ?' for _ in broken) or '0'})) ORDER BY d, n", (json.dumps(within), unbroken, *_BREAKS, *broken))  # fmt: skip
                for i in range(0, len(hits), PAGES_A_TIME):
                    for d, n, there in rows_at_once(conn, f"SELECT p.document_id AS d, p.page_no AS n, {text} AS t FROM {pages} "
                                                    "WHERE p.rowid IN (SELECT value FROM json_each(?)) ORDER BY p.document_id, p.page_no", (json.dumps([r for (r,) in hits[i : i + PAGES_A_TIME]]),)):  # fmt: skip
                        if at := exact.search(there := _plain_form(there)):
                            found += 1
                            if found > before and len(rows) < most:
                                rows.append((d, n, _one_line(there[max(0, at.start() - 100) : at.end() + 200])))
        given = self._may_go(d for d, _n, _t in rows)
        lines, room, end = [], MAX_CHARS, before
        for d, n, text in rows:  # what does not fit is read with the next `skip`, never cut away
            line = f"{d} | {self._documents[d]['display_name'] or self._documents[d]['filename']} | page {n} | ...{text}..." if d in given else ""
            if lines and len(line) > room:
                break
            room, end = room - len(line) - 1, end + 1
            lines += [line] if line else []
        rest = f" (go on with skip={end}, or name one document, or use rarer words)" if rows and end < found else ""
        here = f", none after number {before}." if found and not rows else f", numbers {before + 1} to {end}{rest}:" if before else f", the first {end}{rest}:" if rest else ":"
        out_of_reach = len(self.unread) + len({d for d, _n, _t in rows} - given) if not document_id else 0
        gap = [*([] if found else [OTHER_WORDS]), *(self._missed(out_of_reach) if out_of_reach else [])]
        return "\n".join([f"{found} page(s) have these words{here}", *lines, *gap])

    def unread_called(self) -> str:
        """The names of the papers that are not read in, those that may go out: whoever searches sees whether one of them could matter."""
        ask = getattr(self._hand_over, "lets_out", self._hand_over)  # only a name is shown: the gate's question without its record of papers handed over
        names = sorted(self.unread_names[d] for d in frozenset(ask(self.unread)) & self.unread) if self.unread else []
        more = f" and {len(names) - 5} more" if len(names) > 5 else ""
        return f" (not read in: {'; '.join(names[:5])}{more})" if names else ""

    def list_contents(self, document_id: str) -> str:
        d = self._open(document_id)
        with connect() as conn:
            rows = conn.execute("SELECT section, MIN(page_start) AS page FROM chunks WHERE document_id = ? AND section IS NOT NULL AND section <> '' "
                                "GROUP BY section ORDER BY MIN(ordinal)", (d["id"],)).fetchall()  # fmt: skip
            out = [f"page {r['page']}: {_one_line(r['section'])[:160]}" for r in rows]
            if len(out) < 3:  # no headings were read: the first words of each page
                rows = conn.execute("SELECT p.page_no, substr(COALESCE(p.text, '') || ' ' || COALESCE(o.text, ''), 1, 400) AS t FROM pages p LEFT JOIN page_ocr o "
                                    "ON o.document_id = p.document_id AND o.page_no = p.page_no AND o.error IS NULL WHERE p.document_id = ? ORDER BY p.page_no",
                                    (d["id"],)).fetchall()  # fmt: skip
                out = [f"page {r['page_no']}: {_one_line(r['t'])[:160] or NO_TEXT}" for r in rows]
            more = len(out) > MAX_HEADINGS
            return "\n".join([self._head(conn, d["id"]), *out[:MAX_HEADINGS],
                              *(["(the list is cut here: use find_words inside this document for the rest)"] if more else [])])  # fmt: skip

    def read_pages(self, document_id: str, first_page: int, last_page: int | None = None) -> str:
        d = self._open(document_id)
        first = int(first_page)
        asked = int(last_page) if last_page is not None else first
        last = min(asked, first + PAGES_AT_ONCE - 1)
        with connect() as conn:
            rows = conn.execute(
                "SELECT p.page_no, p.text, p.tables_json, o.text AS seen FROM pages p LEFT JOIN page_ocr o ON o.document_id = p.document_id "
                "AND o.page_no = p.page_no AND o.error IS NULL WHERE p.document_id = ? AND p.page_no BETWEEN ? AND ? ORDER BY p.page_no",
                (d["id"], first, last)).fetchall()  # fmt: skip
            if not rows:
                raise Refused(f"This document has pages 1 to {d['page_count']}.")
            out, room, shown = [self._head(conn, d["id"])], MAX_CHARS, []
            for r in rows:
                page = f"===== page {r['page_no']} =====\n" + _page_words(r["text"], r["seen"])
                if r["tables_json"] and r["tables_json"] not in ("[]", "null"):
                    tables = str(r["tables_json"])
                    page += "\nTables on this page, as read:\n" + tables[:TABLE_CHARS] + (" (cut here: look at the page)" if len(tables) > TABLE_CHARS else "")
                if d["id"] not in self._bare and (more := _also_seen(r["text"], r["seen"])):  # last, so that a long one never pushes the page's own words or tables out
                    page += "\n" + more
                if shown and len(page) > room:  # the first page always goes, whole
                    break
                room -= len(page)
                out.append(page)
                shown.append(int(r["page_no"]))
        if asked > shown[-1] and shown[-1] < (d["page_count"] or 0):
            out.append(f"(no more in one answer: go on from page {shown[-1] + 1})")
        with self._lock:
            self.opened |= {(d["id"], n) for n in shown}
        return "\n".join(out)

    def look_at_page(self, document_id: str, page: int, left: float = 0, top: float = 0, right: float = 1, bottom: float = 1) -> list[dict]:
        from PIL import Image

        from . import pageimage

        d = self._open(document_id)
        box = [max(0.0, min(1.0, float(v))) for v in (left, top, right, bottom)]
        wide, high = box[2] - box[0], box[3] - box[1]
        if wide < 0.05 or high < 0.05:
            raise Refused("The part is too small: give left, top, right and bottom between 0 and 1.")
        part = min(wide, high) < 0.95
        with self._heavy:
            try:
                with Image.open(pageimage.render_page(d, int(page), dpi=300 if part else 150)) as whole:
                    w, h = whole.size
                    picture = whole.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h))).convert("RGB")
            except pageimage.PageOutOfRange as exc:
                raise Refused(f"This document has pages 1 to {d['page_count']}.") from exc
        picture.thumbnail((PICTURE_EDGE, PICTURE_EDGE))
        data, kind = io.BytesIO(), "image/png"
        picture.save(data, "PNG")
        if data.tell() > PICTURE_BYTES:
            data, kind = io.BytesIO(), "image/jpeg"
            picture.save(data, "JPEG", quality=88)
        with self._lock:
            self.opened.add((d["id"], int(page)))
            self.pictured.add((d["id"], int(page)))
        return [{"type": "text", "text": f"{self.line(d['id'])}, page {int(page)}" + (", part of the page" if part else "")},
                {"type": "image", "data": base64.b64encode(data.getvalue()).decode("ascii"), "mimeType": kind}]  # fmt: skip


def _page_words(text: str | None, recognised: str | None) -> str:
    """A page's own words; for a scan the recognised ones, said to be so. A page that has words of its own: `_also_seen` gives the rest."""
    words, seen = str(text or "").strip(), str(recognised or "").strip()
    if len(words) >= THIN_PAGE or not seen:
        return words or NO_TEXT
    return "\n".join(p for p in (words, RECOGNISED, seen) if p)


def _marks(text: str) -> str:
    """The words, figures and signs in their order, one space around each; a dash or a comparison written another way is the same sign."""
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", text.casefold()).replace(">=", "\u2265").replace("<=", "\u2264")
    return f" {' '.join(_MARK.findall(text))} "


def _also_seen(text: str | None, recognised: str | None) -> str:
    """The recognised lines that the page's own words do not have: on a drawing the text layer is often only the stamps, while the search and the
    quote check know the rest. Only a line that stands there word for word, figure for figure and sign for sign is left out: a misread line
    comes in twice, but no other tag, unit or "not" is dropped (review of 27 Dec 2026)."""
    seen = str(recognised or "").strip()
    if len(str(text or "").strip()) < THIN_PAGE or not seen:
        return ""
    words = _marks(str(text))
    more = [line for line in seen.splitlines() if (marks := _marks(line)).strip() and marks not in words]
    return "\n".join([ALSO_SEEN, *more]) if more else ""


def own_words(pages: str) -> str:
    """What `read_pages` gave, without the lines only the recognition read beside a page's own words."""
    return re.sub(re.escape(ALSO_SEEN) + r".*?(?=\n===== page |\Z)", "", pages, flags=re.DOTALL)


def _whole(text: str) -> str:
    return text if len(text) <= ANSWER_CHARS else text[: ANSWER_CHARS - 200] + "\n(cut here, more follows: ask for less at a time, use find_words inside the document, or look at the page)"
