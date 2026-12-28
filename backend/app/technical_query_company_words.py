"""COMPANY'S OWN WORDS, TAKEN OUT ONCE, before anything reads a query (two reviews of 24 Dec 2026: the writer did not see them, but the step that reads the
question, a second copy of the form and the search for sources still did).

A form that comes in with COMPANY's boxes already written gets the app's own reply (owner, 24 Dec 2026, "Draft a reply every time"), decided from the contract
alone. So every step that reads the query reads it through this module: the pages stored with the query (`context`), the attachments and e-mails given to the
writer (`separate`, `mail`), and the page pictures (`written`). A person still sees COMPANY's words on the page (`technical_query_files.with_answer`).

ONLY WHERE IT IS CERTAIN WHOSE WORDS THEY ARE (`separate`; two more reviews the same day: a rule for every layout takes the contractor's own question in some):
each box ends on the form (or is the last on it), no line of what is taken out is a title of the contractor's, and the contractor's request is still there
afterwards. NOTHING IS TAKEN OUT WITHOUT SAYING SO (`said_of`, among the query's reading notes): COMPANY's answers ask for things too, so no list of words can
tell a contractor's later question in COMPANY's box from COMPANY's own; a person is told to look. Where it is not certain, the steps of the Claude app are given what stands before the first box and no more, no reply is written by itself, and the query says so
(`technical_query_app_draft.after_preparation`). A form that prints ANOTHER query's number is an earlier ruling and is given whole.

No picture of a page, or of a Word form's box, that holds COMPANY's words is handed over either (`closed_pictures`). A scan this computer could not read is known
only from its picture; that reading passes through here too, before any step that thinks about the query. An e-mail is handled by paragraph (`mail`)."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

log = logging.getLogger(__name__)

#: Stands in place of COMPANY's words in the query's stored pages, which a person reads too.
LEFT_OUT = "(COMPANY's own text in this box is left out here.)"
#: Said where a file would have been given to the app.
NOT_GIVEN = "the rest of this file is not given: COMPANY has written in it, and its words could not be told apart from the contractor's for certain"
#: Said of every file and e-mail from which COMPANY's words were taken.
TAKEN_OUT = (
    "a part of it is titled as COMPANY's own answer. The app does not read that part and answers from the contract alone. "
    "Read it yourself: if the contractor asks something more in it, add that to the question"
)
#: Said of every file with a picture that is not given, or not whole: a picture says nothing of who placed it there.
PICTURES_OUT = (
    "a picture in or after COMPANY's box is not given to the app, because it may hold COMPANY's answer. "
    "Look at it: if it is the contractor's, describe it in the question"
)
#: More pages or pictures than one file holds: all of them.
MOST_PARTS = 5000
#: "CONTRACTOR:", "CONTRACTOR (3 May):", "Contractor's further comment": a title line of the contractor's, no sentence about the contractor.
_CONTRACTOR_TITLE = re.compile(
    r"^\W*contractor\W{0,2}s?(?:\s*\([^)]{0,30}\))?(?:\s*:.*|\W*|\s+(?:\w+\s+)?(?:query|question|response|reply|comments?|clarification|statement|remarks?)\b.{0,40})$", re.IGNORECASE)  # fmt: skip
#: What the reader of pictures writes for an empty field (`part_reading.SYSTEM`), and of its own under a reading.
_SAID_EMPTY = re.compile(r"^(?:write here\W{0,3})?(?:[(\[]\s?(?:left\s|is\s|field\s|box\s)?(?:blank|empty|not filled|no (?:response|entry|text|answer|words)|placeholder)\b[^)\]]{0,120}[)\]]\W{0,3}|\W{0,2}(?:blank|empty|write here)\W{0,2})$", re.IGNORECASE)
_READER_ADDS = "\nnot understood by the reader:"
#: An e-mail only: a pasted answer that asks is left in.
_REQUEST = re.compile(r"\?|\b(?:please|kindly|requests?|requested)\b", re.IGNORECASE)


def names_box(line: str) -> bool:
    """The line is the title of a COMPANY box: nobody else writes there. A clause of a contract ("8.4 COMPANY Response") is none."""
    from . import tq_form_boxes as T

    low = str(line or "").casefold()
    if "company" not in low:
        return False
    kind = T.label_kind(line) or T.label_kind(line.partition(":")[0])
    return kind == T.EVALUATION or (kind == T.RESOLUTION and "resolution" in low) or (kind == T.REPLY and not re.match(r"\W*\d+\.\d", low))


def _not_ticked(said: str) -> bool:
    """Boxes nobody ticked with a form's own short choices beside them ("\u2610 Accepted \u2610 Accepted with comments")."""
    from .docx_signs import UNKNOWN

    if re.search(r"[\u2611-\u2613\u2713-\u2718]", said) or UNKNOWN in said:
        return False
    first, *choices = said.split("\u2610")
    return bool(choices) and not first.strip() and all(len(choice.split()) <= 6 for choice in choices)


#: What heads a column of a table, beside the contractor's own titles.
_COLUMN = re.compile(r"\W*(?:(?:sr|s|no|nr|item|ref|reference|id|rev|revision|date|status|remarks?|description|subject|query|question|clarification|closed|action|by|name|signature|response|reply)\b\W*){1,3}", re.IGNORECASE)


def _says(text: str) -> bool:
    """Words somebody wrote: no placeholder, no print of the form, not taken out already."""
    from . import correspondence as C
    from . import tq_form_boxes as T

    return bool(text) and LEFT_OUT not in text and C.REPLY_HIDDEN not in text and not (
        C._PLACEHOLDER.match(text) or T.is_prompt(text) or T.is_foot(text) or _SAID_EMPTY.match(text) or T.label_kind(text) or _not_ticked(text) or C._only_print([text]))


#: More titles of COMPANY's own words, in a table only: in running text they may head what the contractor quotes to answer it.
_DECIDES = re.compile(r"\W*company(?:['\u2019]?s)?\s+(?:\w+\s+){0,2}(?:decision|disposition|approval|determination|review status)\W*(?::.*)?$", re.IGNORECASE)


def _table_boxes(pages: list[str]) -> tuple[list[str], list[str]]:
    """(the pages without what stands in COMPANY's cells of a table, those words and their titles). COMPANY's cells are the ones beside its title and the
    column its title heads: the table itself says whose they are, so nothing else is taken. The rows under a title that stands alone are `_once`'s."""
    from . import correspondence as C
    from . import tq_form_boxes as T

    out, taken = [], []
    columns: set[int] = set()  # headed by a COMPANY title

    def heads(cell: str) -> bool:
        return bool(_CONTRACTOR_TITLE.match(cell) or _COLUMN.fullmatch(cell) or not re.search(r"\w", cell))

    for page in pages:
        lines = page.splitlines()
        for n, line in enumerate(lines):
            if "|" not in line:
                if line.strip():
                    columns = set()
                continue
            cells = [cell.strip() for cell in line.split("|")]
            said = [k for k, cell in enumerate(cells) if cell]
            if not said:
                continue
            hide: list[list[int]] = []  # cells that say one thing together
            titles = [k for k in said if names_box(cells[k]) or _DECIDES.match(cells[k])]
            if titles:
                columns = set()
                for t in titles:
                    taken.append(cells[t])
                    title, colon, rest = cells[t].partition(":")
                    if colon and _says(rest.strip()):
                        taken.append(rest)
                        cells[t] = f"{title}: {LEFT_OUT}"
                    beside = []
                    for k in (k for k in said if k > t):
                        if k in titles or _CONTRACTOR_TITLE.match(cells[k]):
                            break
                        beside.append(k)
                    left = [k for k in said if k < t]
                    if (left and heads(cells[left[-1]]) and not cells[left[-1]].isdigit()) or (beside and all(heads(cells[k]) for k in beside)):
                        columns.add(t)
                    elif beside:
                        hide.append(beside)
                    elif [k for k in left if re.search(r"[^\W\d_]{2}", cells[k])]:
                        columns.add(t)
            elif columns:
                first, whole = cells[said[0]], " ".join(cells[k] for k in said)
                if C._BOX_ENDS.match(first) or C._BOX_ENDS.match(whole) or _CONTRACTOR_TITLE.match(first) or T.is_foot(whole):
                    columns = set()
                else:
                    hide += [[k] for k in said if k in columns]
            for group in hide:
                alone = [cells[k] for k in group if "\u2610" not in cells[k] and cells[k - 1] != "\u2610"]  # not the word of a tick box
                if _says(words := " ".join(cells[k] for k in group)) or any(_says(cell) for cell in alone):
                    taken.append(words)
                    for k in group:
                        cells[k] = ""
                    cells[group[0]] = LEFT_OUT
            if any(LEFT_OUT in cell for cell in cells):
                lines[n] = " | ".join(cells).strip()
        now = "\n".join(lines)
        out.append(now if LEFT_OUT in now and now != page else page)
    return out, taken


def _titles(pages: list[str]) -> list[list[int]]:
    """The lines of each page that are the title of an answer box: COMPANY's evaluation and resolution where the form prints them, else any reply title."""
    from . import correspondence as C
    from . import tq_form_boxes as T

    lines = [[line.strip() for line in page.splitlines()] for page in pages]
    kinds = [[T.label_kind(line) or T.label_kind(line.partition(":")[0]) or (T.REPLY if C._heading(line)[0] is not None else None) for line in page] for page in lines]
    own = any(k in (T.EVALUATION, T.RESOLUTION) for page in kinds for k in page)
    return [[n for n, k in enumerate(page) if k and (not own or k != T.REPLY or "company" in said[n].casefold())] for page, said in zip(kinds, lines, strict=True)]


def _open_titles(pages: list[str]) -> bool:
    """A title of an answer box that is no numbered clause of a contract."""
    return any(not re.match(r"\W*\d+\.\d", page.splitlines()[n]) for page, found in zip(pages, _titles(pages), strict=True) for n in found)


def _asks(pages: list[str]) -> bool:
    from .technical_query_questions import _asks_here

    return any(_asks_here(line) for page in pages for line in page.splitlines())


def _last_box(pages: list[str], out: list[str]) -> bool:
    """A box without an end that is still COMPANY's: its evaluation or resolution on the form's last page (a Word form stored without its foot)."""
    changed = [n for n, (was, now) in enumerate(zip(pages, out, strict=True)) if was != now]
    return changed == [len(pages) - 1] and any(names_box(line) for line in pages[-1].splitlines())


def _taken(was: str, now: str) -> str:
    left = set(now.splitlines())
    return "\n".join(line for line in was.splitlines() if line not in left)


def _once(pages: list[str]) -> list[str] | None:
    """The pages of ONE form without COMPANY's words, the same pages when there are none, None when it is not certain."""
    from . import correspondence as C

    said, out, ended = C.own_reply(pages)
    if said and not ended and not _last_box(pages, out):
        return None
    if len(pages) > 1:  # the same words on every page pass for the form's own print: each page once more alone
        titles = _titles(pages)
        for n, page in enumerate(out):
            if not titles[n]:
                continue
            bare = "\n".join(line for line in page.splitlines() if line != C.REPLY_HIDDEN)
            more, alone, ends = C.own_reply([bare])
            if more and not ends:
                return None
            if more:
                out = [*out[:n], alone[0], *out[n + 1 :]]
    if out == pages:
        return pages
    last = max(n for n, (was, now) in enumerate(zip(pages, out, strict=True)) if was != now)
    if any(page.strip() for page in pages[last + 1 :]) and not any(C._CLOSED.match(line.strip()) for line in pages[last].splitlines()):
        return None  # only the form's own closing line says that the answer does not run on to the next page
    taken = "\n".join(_taken(was, now) for was, now in zip(pages, out, strict=True))
    if any(_CONTRACTOR_TITLE.match(line) for line in taken.splitlines()) or (_asks(pages) and not _asks(out)):
        return None  # the contractor wrote on in COMPANY's box, or its own request would go
    return out


#: A short title that may be COMPANY's, whatever the form calls its decision ("COMPANY Approval", "Decision").
_MAY_BE_OURS = re.compile(r"\b(?:company|decision|disposition|approval|response|reply|evaluation|resolution|review status)\b", re.IGNORECASE)


#: A longer line that begins as such a title ("COMPANY Evaluation - to be completed by COMPANY Representative only").
_OPENS_AS_OURS = re.compile(r"\W*(?:\w+\W+){0,2}company\W+(?:\w+\W+){0,3}(?:decision|disposition|approval|response|reply|evaluation|resolution|instruction|review|use|comments?|remarks?)\b", re.IGNORECASE)
#: A line of any length that says who fills the part in, or who decides.
_FOR_US = re.compile(r"\b(?:complete[ds]?|completion|fill(?:ed)?|sign(?:ed)?|tick(?:ed)?|use[ds]?|decision|decided|approval|evaluation)\b.{0,60}\b(?:by|for|of)\b.{0,40}\bcompany\b|\bcompany\b.{0,40}\bto (?:complete|fill|sign|tick|decide)\b",
                     re.IGNORECASE)  # fmt: skip
#: What only the one who decides ticks, whatever the box is called.
_VERDICT = re.compile(r"\b(?:accept(?:ed|able)|reject(?:ed)?|(?:dis)?approved|(?:dis)?agreed|no objection|refused)\b", re.IGNORECASE)


def ours(text: str) -> bool:
    """A line or cell that may be the title of a part COMPANY fills in."""
    if "?" in text or not _MAY_BE_OURS.search(text):
        return False
    return len(text.split()) <= 8 or bool(_OPENS_AS_OURS.match(text) or _FOR_US.search(text)) or names_box(text)


def may_be_company(line: str) -> bool:
    """A line that may be COMPANY's or lead to its words: a title of its boxes, a verdict, "please find below the COMPANY response"."""
    answer = re.search(r"\bcompany\b", line, re.IGNORECASE) and re.search(r"\b(?:response|reply|answer|decision|comments?|evaluation|resolution)\b", line, re.IGNORECASE)
    return ("?" not in line and bool(answer or _VERDICT.search(line))) or any(ours(cell) for cell in line.split("|"))


def _unmarked(pages: list[str]) -> list[str]:
    """The pages of a Word file without its marks (ticked boxes, crossed-out choices) from the first short title that may be COMPANY's on, up to the contractor's own title, and of
    every ticked verdict: the words stay, as they always did. A ticked "Accepted" is a decision, and neither a list of titles nor one of layouts covers every form's box."""

    from .docx_signs import MARK, STRUCK
    from .docx_signs import unmarked as bare

    paged, inside, near, choices, told = [page.splitlines() for page in pages], False, False, [], False
    for lines in paged:
        for n, line in enumerate(lines):
            parts = [bare(cell) for cell in line.split("|")]
            # the title may stand in one cell with its choices, and with a note in brackets
            heads = [re.sub(r"\([^)]*\)", " ", re.split("\u2610", MARK.sub("\u2610", cell), maxsplit=1)[0]).strip() for cell in line.split("|")]
            for part in (p for whole in heads for p in (whole, whole.partition(":")[0].strip()) if p):
                if _CONTRACTOR_TITLE.match(part):
                    inside = False
                elif ours(part):
                    inside = True
                    break
            boxed = bool(MARK.search(line) or "\u2610" in line)
            # any line that names COMPANY, however long, speaks for the boxes in it and straight under it
            near = any("?" not in head and re.search(r"\bcompany\b", head, re.IGNORECASE) for head in heads) or (near and boxed)
            verdict = _VERDICT.search(line) and (STRUCK not in line or len(line.split()) <= 12)  # crossed-out words of a sentence are no choice
            if boxed and (inside or near or verdict):
                choices.append((lines, n, " | ".join(parts).strip()))
                told = told or bool(MARK.search(line))
    if not told:
        return pages  # boxes nobody ticked tell nothing
    for lines, n, plain in choices:  # the empty boxes go too: the one line without a box would be the choice
        lines[n] = plain
    return ["\n".join(lines) if lines != page.splitlines() else page for lines, page in zip(paged, pages, strict=True)]


def ticks_held_back(filename: str, pages: list[str]) -> bool:
    """Ticked boxes of this Word file are not given to the AI because they may be COMPANY's own choice."""

    def ticks(page: str) -> int:
        return len(re.findall("[\u2611\u2612\u2713-\u2718]", page))

    return filename.lower().endswith(".docx") and any(ticks(was) > ticks(now) for was, now in zip(pages, _unmarked(pages), strict=True))


def separate(filename: str, pages: list[str], own: str | None) -> list[str] | None:
    """`_separate`, and in a Word file no mark of a tick box where the box may be COMPANY's (`_unmarked`)."""
    bare = _unmarked(pages) if filename.lower().endswith(".docx") else pages
    out = _separate(filename, bare, own)
    return pages if out == pages else out


def _separate(filename: str, pages: list[str], own: str | None) -> list[str] | None:
    """One attachment's pages without COMPANY's words; the same pages when they hold none; None when it is not certain which words are whose."""
    from . import technical_query_bundle as B
    from . import technical_query_files as F

    if not any(re.search(r"company|response|reply", p, re.IGNORECASE) for p in pages):
        return pages
    named = F._named(filename)
    is_own = bool(named and own and F.same_number(named[0], own))  # a scan may print no number that can be read
    number, parts = None, []  # the forms in the file: [(its number, its pages)]
    for n, page in enumerate(pages):
        keys = [key for key, _said in B.own_numbers(page)]
        # a CFC that grew out of a TQ prints both numbers, in any order: with the query's own among them it is the query's form
        printed = next((key for key in keys if own and F.same_number(key, own)), next(iter(keys), None))
        if not parts or (printed and printed != number):
            parts.append((printed, []))
        number = printed or number
        parts[-1][1].append(n)
    out = list(pages)
    for printed, at in parts:
        these = [pages[n] for n in at]
        other = bool(printed and own and not F.same_number(printed, own))
        if other and not is_own:
            if at[0] and _open_titles(these) and not _asks(before_the_boxes(these)) and _once(these) != these:
                return None  # COMPANY's answer on a further page with another number and no request of its own: whose it is, is not certain
            continue  # an earlier query's form is a ruling the contractor sent along
        if not (printed or is_own or any(names_box(line) for page in these for line in page.splitlines()) or _table_boxes(these)[0] != these):
            continue  # a paper of no number is a copy of the form only with COMPANY's own titles
        titled = any(names_box(line) for page in these for line in page.splitlines()) or _table_boxes(these)[0] != these
        bare = F.named_bare(filename)
        if not (printed or titled or bare) and not _open_titles(these):
            continue  # an enclosure with a numbered clause ("5.1 COMPANY Instructions")
        clean = _once(these)
        if clean is None or (clean != these and (other or not (printed or titled or bare))):
            return None  # named with this query's number, and printing another, or with only a bare "Response" to go by: its form, or an enclosure of it
        clean = _table_boxes(clean)[0]
        for n, page in zip(at, clean, strict=True):
            out[n] = page
    return out if out != pages else pages


def _empty_boxes(text: str) -> bool:
    """The reader of pictures says of every COMPANY box in its reading that it is empty: "(blank)" beside its title or straight under it."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    at = _titles(["\n".join(lines)])[0]

    def empty(n: int) -> bool:
        beside = re.split(r"[:|]", lines[n], maxsplit=1)[1:]
        said = beside[0].strip() if beside and beside[0].strip() else lines[n + 1] if n + 1 < len(lines) else ""
        return bool(_SAID_EMPTY.match(said)) or (n + 1 in at and not (beside and beside[0].strip()))

    return bool(at) and all(empty(n) for n in at)


def _read(text: str, own: str | None) -> str | None:
    """One reading of a picture without COMPANY's words, None when it is not certain. What the reader adds of its own at the end is no answer of COMPANY's."""
    if _empty_boxes(text):
        return text
    body = text.partition(_READER_ADDS)[0]
    clean = separate("picture.docx", [body], own)
    return None if clean is None else text if clean == [body] else clean[0]


def reading(text: str, own: str | None) -> str:
    """What was read from a picture (a whole page, a text box) without COMPANY's words; only what stands before the first box when it is not certain."""
    clean = _read(text, own)
    return before_the_boxes([text])[0] if clean is None else clean


def _pictures_said(own: str | None, rows: list[Any]) -> tuple[list[str], bool]:
    """(the files with a picture, a text box or a reading that is not given whole, all of it is certain). `rows`: each file's name and document id."""
    from . import part_search
    from .db import connect

    names, sure = [], True
    with connect() as conn:
        for row in rows:
            name, doc = str(row["filename"] or ""), str(row["document_id"])
            shut = False
            if name.lower().endswith(".docx"):
                pages = [str(r[0] or "") for r in conn.execute("SELECT text FROM pages WHERE document_id = ? ORDER BY page_no", (doc,))]
                shut = bool(any(names_box(line) for page in pages for line in page.splitlines()) and closed_parts(doc, pages))
            for hit in part_search.readings_of(conn, doc, {doc}, full=True):
                clean = _read(str(hit["text"]), own)
                sure = sure and clean is not None
                shut = shut or clean != str(hit["text"])
            if shut:
                names.append(name)
    return names, sure


def written(filename: str, pages: list[str], own: str | None) -> bool:
    """COMPANY has written in this attachment, or may have: its page pictures are not shown to the one who writes."""
    return separate(filename, pages, own) != pages


def certain(query_id: str) -> bool:
    """COMPANY's words can be told from the contractor's in every file of the query."""
    from . import technical_query_files as F

    query, rows = F._reads(query_id)
    return query is not None and all(separate(r["filename"], F.pages_of(r["document_id"]), query[0]) is not None for r in rows) and _pictures_said(query[0], rows)[1]


def pictures_left_out(query_id: str) -> list[str]:
    """What the query says of its files' pictures and picture readings that are not given whole: worked out when the page is read, for they are read later."""
    from . import technical_query_files as F

    query, rows = F._reads(query_id)
    names = _pictures_said(query[0], rows)[0] if query else []
    return [f"{', '.join(sorted(set(names)))}: {PICTURES_OUT}"] if names else []


def _choices_unmarked(text: str) -> str:
    from .docx_signs import STRUCK

    return _unmarked([text])[0] if STRUCK in text else text


def mail(body: str | None) -> str:
    """An e-mail's own text without what stands under the title of a COMPANY box pasted into it, up to the next empty line, the end of the quoted lines or the
    contractor's own title. The text is left whole when nothing ends an answer under a loose title or when what would go asks something: a new question may stand under it."""
    from . import tq_form_boxes as T

    text = _choices_unmarked(str(body or ""))
    if "company" not in text.casefold():
        return text
    out: list[str] = []
    taken: list[str] = []
    inside: str | None = None  # how the lines of the box are quoted
    own_box = None
    for line in text.splitlines():
        quoted = (re.match(r"[>\s]*", line) or [""])[0].replace(" ", "")
        said = line.strip(" >\t")
        if names_box(said) and not said.partition(":")[2].strip():
            inside, own_box = quoted, T.label_kind(said) or T.label_kind(said.partition(":")[0])
            out += [line, LEFT_OUT]
        elif inside is not None and (not said or quoted != inside or re.match(r"(?:from|contractor\b[^:]{0,40}):", said, re.IGNORECASE)):
            inside = None
            out.append(line)
        else:
            (out if inside is None else taken).append(line)
    # under a loose title ("COMPANY Response:") that nothing ends the contractor may have written on; the form's own boxes hold COMPANY's words only
    if not (not taken or (inside is not None and own_box == T.REPLY) or _REQUEST.search("\n".join(taken))):
        text = "\n".join(out)
    (tables,), words = _table_boxes([text])
    return text if _REQUEST.search("\n".join(words)) else tables


def shows_answer(body: str) -> bool:
    """An e-mail's text still holds words beside or under a COMPANY title after `mail`."""
    body = _choices_unmarked(body)
    text = mail(body)
    return _table_boxes([text])[0] != [text] or any(names_box(line.strip(" >\t")) and (_says(line.partition(":")[2].strip()) or (text == body and not line.partition(":")[2].strip())) for line in text.splitlines())


def said_of(entries: list[dict[str, Any]], bodies: list[str | None], own: str | None) -> list[str]:
    """What the query says of COMPANY's words in its files' pages and e-mails `bodies`: never taken out without a word to the person who reads the query."""
    out = []
    unsure = for_the_app(entries, own)[1]
    if unsure:
        out.append(f"{', '.join(sorted(unsure))}: {NOT_GIVEN}, nor are its pictures. Check the question against the form.")
    clean = context(entries, own)
    names = sorted({str(was.get("filename") or "") for was, now in zip(entries, clean, strict=True) if was != now})
    if any(mail(body) != str(body or "") for body in bodies):
        names.append("an e-mail of this query")
    if names:
        out.append(f"{', '.join(names)}: {TAKEN_OUT}")
    return out


def _files(entries: list[Any]) -> list[tuple[str, list[int]]]:
    """[(file name, the places of its pages)]: two files of one name (the same form attached twice, a corrected one) are two files. Stored pages do not carry their
    document, so a page number that does not go up begins the next file."""
    files: list[tuple[str, list[int]]] = []
    for n, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("filename") or "")
        last = entries[files[-1][1][-1]] if files else {}
        same = files and files[-1][0] == name and entry.get("document_id") == last.get("document_id")
        if same and int(entry.get("page") or 0) > int(last.get("page") or 0):
            files[-1][1].append(n)
        else:
            files.append((name, [n]))
    return files


def context(entries: list[dict[str, Any]], own: str | None) -> list[dict[str, Any]]:
    """The query's stored pages [{filename, page, text}] without COMPANY's words. An older query's pages were stored with them: they are taken out whenever
    they are read, so nothing stored is changed."""
    from . import correspondence as C

    out: list[Any] = list(entries)
    for filename, places in _files(entries):
        was = [str(entries[n].get("text") or "") for n in places]
        for n, before, after in zip(places, was, separate(filename, was, own) or was, strict=True):
            if after != before:
                out[n] = {**entries[n], "text": after.replace(C.REPLY_HIDDEN, LEFT_OUT)}
    return out


def before_the_boxes(pages: list[str]) -> list[str]:
    """What stands before the first title of an answer box, the contractor's part of a form; a line says that the rest is not given.
    COMPANY's cells of a table before it are left out too."""
    pages = _table_boxes(_unmarked(pages))[0]
    out: list[str] = []
    for n, (page, titles) in enumerate(zip(pages, _titles(pages), strict=True)):
        if titles:
            return [*out, "\n".join([*page.splitlines()[: titles[0]], f"({NOT_GIVEN}.)"]), *("" for _ in pages[n + 1 :])]
        out.append(page)
    return out


def for_the_app(entries: list[dict[str, Any]], own: str | None) -> tuple[list[dict[str, Any]], set[str]]:
    """(these stored pages as a step of the Claude app may read them, the files where it is not certain which words are COMPANY's)."""
    out, unsure = list(entries), set()
    for name, places in _files(entries):
        pages = [str(entries[n].get("text") or "") for n in places]
        if separate(name, pages, own) is None:
            unsure.add(name)
            for n, text in zip(places, before_the_boxes(pages), strict=True):
                out[n] = {**entries[n], "text": text}
    return out, unsure


def contractors(row: Any) -> list[dict[str, Any]]:
    """The stored pages of one question's form and attachments in the contractor's words only: COMPANY's are taken out, and where it is not certain
    whose words they are, only what stands before COMPANY's box is given. `row`: `ref_key` and `attachment_context`."""
    try:
        pages = json.loads(row["attachment_context"] or "[]")
    except ValueError:
        pages = []
    pages = context([p for p in pages if isinstance(p, dict)] if isinstance(pages, list) else [], row["ref_key"])
    return for_the_app(pages, row["ref_key"])[0]


def closed_parts(document_id: str, pages: list[str]) -> set[tuple[str, int]] | None:
    """The pictures, equations and text boxes of a Word form that stand in a COMPANY box: straight under its title or after COMPANY's own words. None when the
    file cannot be read: none of them is given then."""
    from . import correspondence as C
    from . import docx_unread, stored_paths
    from .db import connect
    from .docx_signs import squash

    said = squash(" ".join([C.own_reply(pages)[0], *_table_boxes(pages)[1]]))
    titles = {squash(page.splitlines()[n]) for page, found in zip(pages, _titles(pages), strict=True) for n in found}
    try:
        with connect() as conn:
            row = conn.execute("SELECT stored_path FROM documents WHERE id=?", (document_id,)).fetchone()
        found = docx_unread.parts(str(stored_paths.local(row[0])))
    except Exception as exc:  # noqa: BLE001 - whatever stops the reading, what is not known to be the contractor's is not given
        log.warning("a Word form's pictures were not placed (%s): none is given", type(exc).__name__)
        return None
    return {(p.kind, p.no) for p in found if (before := squash(p.before)) and (before in titles or before in said)}


def closed_pictures(conn, document_id: str, filename: str, own: str | None) -> frozenset[int]:
    """What the reader of pictures skips in one attachment: a PDF's pages, a Word form's picture numbers, where COMPANY has written."""
    from .technical_query_material import _as_seen

    rows = conn.execute("SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no", (document_id,)).fetchall()
    seen = _as_seen(conn, document_id, [int(r[0]) for r in rows], [str(r[1] or "") for r in rows])
    clean = separate(filename, seen, own)
    if clean is None:
        return frozenset(range(1, MOST_PARTS))
    if str(filename).lower().endswith(".docx"):
        if clean is seen and not any(names_box(line) for page in seen for line in page.splitlines()):
            return frozenset()
        closed = closed_parts(document_id, seen)
        return frozenset(range(1, MOST_PARTS)) if closed is None else frozenset(no for kind, no in closed if kind == "picture")
    return frozenset(int(r[0]) for r, was, now in zip(rows, seen, clean, strict=True) if was != now)
