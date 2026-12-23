"""THE QUESTION'S WORDING, SETTLED FROM THE FORM'S OWN PAGES before Claude answers it (read of the live queries, 23 Dec 2026: of 113 stored
questions about 50 were older wordings, and some were cut before the actual request, held one request twice because the form came as PDF
and as Word, took a table row of the form with its field names as an item, or counted the lines of one list as items).

`settled(proposals, context)` tidies the requests found in a query's attachments, by code only, from their stored pages:
  * a request that was cut is read whole again from the page it stands on;
  * a row of the form's table gives only what stands in its question cell;
  * a dash line belongs to the request above it, not an item of its own;
  * a request whose words all stand in the others (the same form, attached twice) is listed once;
  * a sentence of the form's request section that asks COMPANY itself and that no request holds is added after them (`unread`).
Nothing else is left out: a lost request is worse than a doubled one. `renew(query_id)` stores the wording today's rules make, when a
reply is about to be written and no person has confirmed or written the wording. No AI, nothing sent, no document text in a log."""

from __future__ import annotations

import itertools
import json
import re
from collections import Counter
from typing import Any

from .db import connect

#: A request as long as this, read whole again after it was cut (characters).
MAX_WHOLE = 4000
_CUT_END = re.compile(r"…\s*The rest of (?:the question|this request) is in the email files\.\s*$")
_BLANK = re.compile(r"\n\s*\n")
_DASH = re.compile(r"^\s*[-\u2022\u2013*]\s+(?=\S)")
_ENDS = re.compile(r"[.?!][\"')\]\u201d]{0,3}$")
_MARK = re.compile(r"^\s*(?:\(?(?:\d{1,2}|[a-h])[.)]|[-\u2022*])\s*", re.IGNORECASE)
#: The cell of a form's table that names its question.
_QUESTION_CELL = re.compile(r"^\W*(?:technical\s+)?(?:question|query|clarification required|(?:details|description) of (?:the )?(?:query|question))\W*$", re.IGNORECASE)
#: A cell after the question's own that opens the form's next part.
_NEXT_CELL = re.compile(r"^\W*(?:answer|reply|response|company (?:evaluation|resolution|response|reply)\b.{0,80}|approved(?: by)?|prepared by|signature|originator)\W*$", re.IGNORECASE)
_WORD = re.compile(r"[^\W_]+(?:[.,/-][^\W_]+)*")
#: A field of the form that says nothing of what is asked: only these, and the short value after each, are ever left out of a row.
_ADMIN_CELL = re.compile(
    r"^\W*(?:(?:date|time|department|discipline|division|section|priority|originator|page|sheet|revision|rev|status|name|position|title|signature|from|to|cc|project|"
    r"contract|company|contractor|distribution)(?: of (?:issue|query|request|reply|response))?|(?:(?:contract|project|query|tq|cfc|document|doc|ref|reference|job|"
    r"serial)\W*)?(?:no|number|num)|(?:attachments?|documents? affected)\b.{0,80}|(?:date|response|reply|answer) (?:required|needed|due|raised|issued|received)(?: by)?|"
    r"(?:prepared|checked|approved|reviewed|issued|raised|submitted|requested)(?: by)?(?: date)?|yes|no|n/?a)\W*$", re.IGNORECASE)  # fmt: skip
#: A short request with one of these speaks of something said elsewhere in the row.
_POINTS = re.compile(r"\b(?:this|these|those|it|above|below|same|such)\b", re.IGNORECASE)
#: The fewest words in a row that count as a piece of another request, the shortest request compared so, and the longest.
RUN, SHORTEST, MOST_WORDS = 4, 12, 1500


def _flat(text: str) -> str:
    return " ".join(str(text or "").split())


def whole(question: str, text: str, others: list[str] | tuple[str, ...] = ()) -> str:
    """A request that ends with the cut sentence, read again from its file's `text`: to the end of its paragraph, the form's foot, or the
    line where one of the `others` found in that form begins. As it was, its cut sentence with it, when the text does not hold it, or when
    the next one would begin in the middle of a sentence."""
    from .technical_query_questions import foot

    if not _CUT_END.search(question):
        return question
    start = _flat(_CUT_END.sub("", question)).casefold()
    if not start:
        return question
    begins = [b for b in (_opening(o) for o in others if o != question) if b]
    for block in _BLANK.split(text or ""):
        lines = [_flat(line) for line in block.splitlines() if line.strip()]
        flat = " ".join(lines)
        at = flat.casefold().find(start)
        if at < 0:
            continue
        end, upto, stopped = at + len(start), 0, False
        for line in lines:
            if upto >= end and foot(line):
                break
            if upto >= end and any(here.startswith(b) or b.startswith(here) for b in begins if (here := _opening(line))):
                stopped = True
                break
            upto += len(line) + 1
        said = flat[at:upto].strip()
        return said if len(said) <= MAX_WHOLE and not (stopped and not _ENDS.search(said)) else question
    return question


def _opening(text: str) -> str:
    """The first words of a request, its own number or mark left out, for finding the line it begins on."""
    words = _WORD.findall(_MARK.sub("", _flat(text), count=1).casefold())[:7]
    return " ".join(words) if len(words) >= 4 else ""


def _question_cell(question: str) -> str:
    """What stands in the question cells of a form's table row, the row's administrative fields (`_ADMIN_CELL`) left out. The row stays
    as it was when it has no such cell, when any other field would be left out (a proposal, a tag, a background), or when what is left only
    points at something."""
    from .technical_query_questions import _LIMITS, _POINTS_BACK, hollow

    cells = [c.strip() for c in question.split("|")]
    if len(cells) < 4 or not any(_QUESTION_CELL.match(c) for c in cells):
        return question
    taken: list[str] = []
    inside = named = False  # in a question cell; right after an administrative field's name
    for cell in cells:
        if _QUESTION_CELL.match(cell):
            inside = True
        elif inside and _NEXT_CELL.match(cell):
            inside = False
        elif inside and cell:
            taken.append(cell)
        elif (parts := cell.partition(":"))[2].strip() and _ADMIN_CELL.match(parts[0]) and len(_WORD.findall(parts[2])) <= 5 and not _LIMITS.search(parts[2].casefold()):
            named = False  # the field and its short value in one cell ("Date: 1/1/26")
        elif _ADMIN_CELL.match(cell) or _NEXT_CELL.match(cell) or not re.search(r"\w", cell):
            named = bool(_ADMIN_CELL.match(cell)) or (named and not cell)
        elif named and len(_WORD.findall(cell)) <= 5 and not _LIMITS.search(cell.casefold().replace("n/a", "")):
            named = False
        elif not re.fullmatch(r"\d{1,3}\W?", cell):  # the row's own number
            return question
    said = _flat(" ".join(taken))
    count = len(_WORD.findall(said))
    points = _POINTS_BACK.search(said) or (count < 15 and _POINTS.search(said))
    return question if count < 4 or hollow(said) or points else said


Said = tuple[tuple[str, int], ...]  # a request's words, each with the number of its sentence (`technical_query_questions._tokens`)


def _limited(other: Said, first: int, end: int) -> bool:
    """The words `other` adds around its piece [first, end), in the piece's own sentences, limit it or turn it round (not, only, except ...)."""
    from .technical_query_questions import _LIMITS

    low, high = other[first][1], other[end - 1][1]
    return bool(_LIMITS.search(" ".join(w for k, (w, n) in enumerate(other) if (k < first or k >= end) and low <= n <= high)))


def _made_of(mine: Said, others: list[Said]) -> bool:
    """`mine` is nothing but pieces of the others, word for word and in order, joined where one of them ends or begins: a word added,
    changed or left out in the middle ("not", another number) is no joint, and a piece that the other request limits there ("do not ...",
    "... only where ...") says something else, so the request stays."""
    at, ended = 0, True
    while at < len(mine):
        best, best_starts, best_ends = 0, False, False
        for other in others:
            for k in range(len(other)):
                n = 0
                while at + n < len(mine) and k + n < len(other) and other[k + n][0] == mine[at + n][0]:
                    n += 1
                if n >= RUN and (n > best or (n == best and k == 0)) and not _limited(other, k, k + n):
                    best, best_starts, best_ends = n, k == 0, k + n == len(other)
        if best < RUN or not (ended or best_starts):
            return False
        at, ended = at + best, best_ends
    return True


def _once(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The requests without second copies: one made only of the words of the OTHERS kept (`_made_of`) is left out. The longest are looked
    at first, so a whole table row goes before the separate requests it repeats."""
    from .technical_query_questions import _tokens

    kept = list(range(len(items)))
    words = [_tokens(item["question"]) for item in items]
    for i in sorted(kept, key=lambda i: -len(words[i])):
        others = [words[j] for j in kept if j != i and not items[j].get("lead")]
        if not items[i].get("lead") and SHORTEST <= len(words[i]) <= MOST_WORDS and _made_of(words[i], others):
            kept.remove(i)
    return [items[i] for i in kept]


def pages_of(context: list[dict[str, Any]]) -> tuple[dict[tuple, str], dict[Any, str]]:
    """(each stored page's text by file and page, each file's pages joined in order): a request can run onto the next page. The lines a
    file prints at the head or foot of several pages (its code, "page 2 of 3") are left out of the joined text after its first page."""
    pages = {(c.get("filename"), c.get("page")): str(c.get("text") or "") for c in context or [] if isinstance(c, dict)}
    of_file: dict[Any, list[str]] = {}
    for (filename, _page), text in pages.items():
        of_file.setdefault(filename, []).append(text)
    return pages, {name: one_text(texts) for name, texts in of_file.items()}


_COUNTER = re.compile(r"^\W{0,3}page\W{0,3}\d{1,3}\W{0,3}$|\b(?:page|sheet)\W{0,3}\d{1,3}\s?(?:of|/)\s?\d{1,3}\b|^\W{0,3}\d{1,3}\s?of\s?\d{1,3}\W{0,3}$|^\W?[-\u2013\u2014]\s?\d{1,3}\s?[-\u2013\u2014]\W?$")
#: A line that asks is never a page's printed head or foot, also when two pages hold the same one.
_ASKS_HERE = re.compile(r"\?|\b(?:please|kindly|confirm|clarify|advise)\b", re.IGNORECASE)
#: The title of the part that answers: it ends the request above it.
_ANSWER_TITLE = re.compile(r"^\W*(?:(?:company|contractor)\W{0,2}s?\s+)?(?:(?:proposed|final)\s+)?(?:answer|reply|response|solution|evaluation|resolution)\b[^.;?]{0,60}$", re.IGNORECASE)
_FORM_NOTE = re.compile(r"^\W{0,3}notes?\s*:", re.IGNORECASE)
#: The form's own name, printed at the top of every page.
_FORM_TITLE = re.compile(r"^\W*technical\s+quer(?:y|ies)\b", re.IGNORECASE)
#: How many lines at the head and at the foot of a page may be its printed head and foot.
EDGE = 12


def _edges(lines: list[str]) -> tuple[set[int], set[int]]:
    """The places of a page's first EDGE lines that hold something, and of the last ones in its lower half (a short page's foot stands among its first ones)."""
    filled = [i for i, line in enumerate(lines) if line.strip()]
    return set(filled[:EDGE]), set(filled[min(EDGE, (len(filled) + 1) // 2) :][-EDGE:])


def one_text(texts: list[str]) -> str:
    """The pages of one file as one text, without the lines they print at their head and foot between two halves of it."""
    def same(line: str) -> str:
        flat = _flat(line).casefold()  # another number is another line (a size, a tag of a list), but for a page count
        return re.sub(r"\d+", "#", flat) if _COUNTER.search(flat) else flat

    seen: Counter[str] = Counter()
    for text in texts:
        lines = text.splitlines()
        seen.update({same(lines[i]) for i in set().union(*_edges(lines))} - {""})
    from .technical_query_questions import _FIELD, _SECTION_END, _SECTION_LABEL

    out: list[str] = []
    opening = texts[0].splitlines() if texts else []
    first = {same(opening[i]) for i in sorted(_edges(opening)[0] - _edges(opening)[1])[: EDGE // 2]}  # what stands at the top of page 1 is the form's own head
    for n, text in enumerate(texts):
        lines = text.splitlines()
        head, tail = _edges(lines)
        # a section's title left at the end of the page, above its foot, and printed again on the next one: this copy opens the section
        tail = {i for i in tail if not (_SECTION_LABEL.match(lines[i].strip()) and same(lines[i]) not in first)}
        # the head of a later page and the foot of an earlier one stand between two halves of one text
        between = (head if n else set()) | (tail if n < len(texts) - 1 else set())
        drop = {i for i in between if seen[same(lines[i])] > 1 and not _ASKS_HERE.search(lines[i])}
        filled = [i for i, line in enumerate(lines) if line.strip()]
        run = {i for part in (filled, filled[::-1]) for i in itertools.takewhile(drop.__contains__, part)}  # a head or foot stands at the edge itself, unbroken
        top = set(itertools.takewhile(drop.__contains__, filled)) if n else set()
        if top:  # the form's titles printed again at the top of this page: the answer's title ends the request, and a request's title opens the next one
            before = [line.strip() for text_ in out for line in text_.splitlines() if line.strip()]
            title = next((line for line in reversed(before) if _ANSWER_TITLE.match(line) or _SECTION_END.match(line) or _SECTION_LABEL.match(line) or _FIELD.match(line)), "")
            closed = bool(_ANSWER_TITLE.match(title) or _SECTION_END.match(title))
            asked = bool(before) and bool(re.search(r"\?\W*$|[.]\W*$", before[-1])) and bool(_ASKS_HERE.search(before[-1]))
            opens = {i for i in top if _SECTION_LABEL.match(lines[i].strip())}
            named = {i for i in opens if not _FORM_TITLE.match(lines[i].strip())}
            under = next((lines[i] for i in filled if i not in top), "")
            if _FORM_NOTE.match(under):  # under its own title the form prints only its closing note: no request opens there
                opens = named
            drop -= {i for i in top if _ANSWER_TITLE.match(lines[i].strip())} | ((named or opens) if closed else named if asked else set())
        drop = {i for i in drop if i in run or _COUNTER.search(_flat(lines[i]).casefold())}
        out.append("\n".join(line for i, line in enumerate(lines) if i not in drop).strip("\n"))
    return "\n".join(out)


#: The form's own title line read as a request: one line that opens with "Subject:" and gives the contract's number. It asks for nothing.
_TITLE_LINE = re.compile(r"^\W*subject\s*:[^\n?]{1,400}\bcontract\s?(?:no|number|ref)\b[^\n?]{0,200}$", re.IGNORECASE)
_ASKING = re.compile(r"\b(?:verif|waiv|conflict|discrepan|instead|extension|differ|can|may|confirm|clarif|advi[sc]e|approv|accept|provid|specif|inform|indicat|request|kindly|please|concur|agree|whether|propos|shall|should|need|requir|decid|seek|which|"
                     r"what|how|would like|wish|discuss|missing|deviat|review)\w*", re.IGNORECASE)  # fmt: skip


def _title_line(question: str) -> bool:
    return bool(_TITLE_LINE.match(question.strip())) and not _ASKING.search(question)


#: A plain statement of the form read as a request of its own: "However, for the red lid this is not shown on its sheet."
#: Closed on purpose: only what a paper does not show, or what a named paper gives; never what the contractor does, wants or cannot find.
_FACT = re.compile(r"^\W{0,3}However,[ ](?!.*[?\n])(?:(?!\b(?:contractor|we|our|i)\b).)*?(?:\b(?:is|are|was|were)[ ]not[ ](?:indicated|shown|mentioned|stated|listed|included|reflected|given)\b"
                   r"|\bdo(?:es)?[ ]not[ ](?:indicate|show|mention|state|list|include|reflect)\b|[A-Z]{2,5}-[A-Z0-9-]{1,12}[ ](?:provides|states|specifies|gives)\b)")
_ORDERS = re.compile(r"\b(?:shall|should|must|to be|need\w*|please|kindly|whether|propos\w*|would|wish\w*|seek\w*|request\w*|company|contractor|we|our|may|can|could|cannot|will|required|"
                     r"requires|sought|await\w*|unclear|not clear|instead|alternative\w*|deviat\w*|intends?|plans?|recommend\w*|suggest\w*|asks?|conflict\w*|contradict\w*|discrepan\w*|"
                     r"differ\w*|confirm|clarify)\b|\b(?:clarification|approval|acceptance|confirmation|agreement)\b.{0,40}\b(?:is|are|was|were)\b", re.IGNORECASE)  # fmt: skip


def _facts_joined(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Such a statement stands with the request before it on its page that asks (the next one when none stands before), never as one more request to
    answer. No word is lost."""
    out: list[dict[str, Any]] = []
    asking = [p for p in items if _ASKS_COMPANY.search(p["question"]) or "?" in p["question"]]
    joined: dict[int, str] = {}
    for n, p in enumerate(items):
        near = [a for a in asking if (a.get("filename"), a.get("page")) == (p.get("filename"), p.get("page"))]
        before = [a for a in near if any(a is q for q in items[:n])]
        if near and p not in asking and len(p["question"]) <= 500 and _FACT.match(p["question"]) and not _ORDERS.search(p["question"]):
            to = id(before[-1] if before else near[0])
            joined[to] = f"{joined.get(to, '')}\n   {p['question'].strip()}"
        else:
            out.append(p)
    return [{**p, "question": p["question"] + joined[id(p)]} if id(p) in joined else p for p in out]


#: Whole headings printed on a query form, nothing else: a line with one more word or a number may be a request.
_FORM_HEADING = re.compile(
    r"\W*(?:\(?\w{1,2}[.)]\s*)?(?:(?:contractor|company)(?:['\u2019]s)?\s+)?(?:(?:proposed|suggested)\s+(?:solution|resolution)s?|(?:description|details|background|basis|reason)s?\s+(?:of|for)\s+(?:the\s+)?"
    r"(?:conflict|query|issue|request|clarification)(?:\s+finding)?|(?:technical\s+)?query\s+(?:description|details)|(?:supporting|reference|attached)\s+(?:documents|drawings)|attachments?|references?|background|subject|"
    r"conflict\s+finding(?:\s+clarification)?|technical\s+query)\W*", re.IGNORECASE)  # fmt: skip


def _form_heading(said: str) -> bool:
    return "?" not in said and len(said) <= 90 and _FORM_HEADING.fullmatch(said) is not None


def settled(proposals: list[dict[str, Any]], context: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The requests found, tidied as the module note says. Each keeps its file and page."""
    _pages, files = pages_of(context)
    asked = [str(p.get("question") or "") for p in proposals or []]
    out: list[dict[str, Any]] = []
    for p in proposals or []:
        said = str(p.get("question") or "").strip()
        if not said:
            continue
        said = _question_cell(whole(said, files.get(p.get("filename"), ""), asked))
        above = out[-1] if out else None
        if _DASH.match(said) and above and (above.get("filename"), above.get("page")) == (p.get("filename"), p.get("page")):
            line = "\n   - " + _DASH.sub("", said, count=1)
            out[-1] = {**{k: v for k, v in above.items() if k != "lead"}, "question": above["question"] + line}
            continue
        out.append({**p, "question": said})
    out = _facts_joined(_once(out))
    out = [p for p in out if not _title_line(p["question"]) and not _form_heading(p["question"])] or out  # never the last one: a query keeps something to read
    return out + unread(files, [p["question"] for p in out]) if out else out


_SENTENCE_END = re.compile(r"(?<=[.?!])\s+(?=[A-Z])")
#: A sentence that asks COMPANY itself. Never a quoted rule, a fact, or a task of someone else (scored on 23 Dec 2026: 40 of 54 lines a wider rule added
#: were such text of the form).
_ASKS_COMPANY = re.compile(
    r"\bcompany(?:['\u2019]s)?\W{1,3}(?:is|are)\W{1,3}(?:hereby |kindly |therefore |also )?requested\b|\bcompany(?:['\u2019]s)? (?:confirmation|clarification|approval|acceptance|concurrence|advice|guidance)\b.{0,60}\brequested\b"
    r"|\b(?:contractor|we)\W{1,3}(?:hereby |kindly |also |therefore |further )?requests?\b|\bcompany to (?:kindly |please )?(?:clarify|confirm|advise|provide|specify|inform|indicate|decide|approve|accept)\b"
    r"|\b(?:please|kindly) (?:also |kindly )?(?:clarify|confirm|advise|provide|specify|inform|indicate)\b", re.IGNORECASE)  # fmt: skip
#: A wish to settle a point with COMPANY; never a rule about it, nor a thing told or already settled.
_WISHES = re.compile(
    r"\b(?:contractor|we)\W{1,3}(?:would like to|wish(?:es)? to)\b.{1,60}\bwith company\b(?!\W{1,3}(?:standards?|specifications?|requirements?|drawings?|procedures?)\b)"
    r"|\b(?:contractor|we)\W{1,3}(?:seeks?|asks? for)\W{1,3}company(?:['\u2019]s)?\W{1,3}(?:confirmation|clarification|approval|acceptance|concurrence|agreement|advice|guidance|decision)\b"
    r"|\b(?:confirmation|approval|acceptance|concurrence) (?:of|from|by) company\b(?:(?!\band\b)[^.;]){0,60}\bis (?:hereby |kindly )?(?:sought|requested)\b", re.IGNORECASE)  # fmt: skip
_TOLD = re.compile(r"^\W*(?:if|where|when|as per|under)\b|\b(?:shall|any|every)\b|\balready (?:agreed|approved|accepted)\b|\bwas (?:received|obtained|granted|discussed)\b"
                   r"|\b(?:would like|wish(?:es)?) to (?:confirm that|thank|inform|state|highlight|note|clarify that|point out)\b", re.IGNORECASE)  # fmt: skip
_OTHERS = re.compile(r"[\"\u201c\u201d]|\bto be confirmed by\b|\b(?:vendor|supplier|sub-?contractor|licensor)s? (?:shall|will|to|is|are)\b", re.IGNORECASE)
_BOX = r"(?:evaluation|resolution|response|reply|answer|decision|disposition|comments?|remarks|clarifications?|status|representative|approval)"
#: Where the contractor's words end: a short heading or field that names an answer, or a sign-off, with whatever stands on the line. Too early only leaves
#: an addition out.
_STOP = re.compile(
    r"^(?=(?:\W*[\w'\u2019&/().-]+){1,6}\W*$)(?!.*[.?!]\s*$).*\b" + _BOX + r"\b|^[^:|.?]{0,60}\b(?:" + _BOX + r"|company use(?: only)?)\b[^:|.?]{0,30}(?:[:|]|$)"
    r"|^\W*(?:\d{1,2}(?:\.\d{1,2}){0,3}\W+)?company(?:['\u2019]s)?\s+" + _BOX + r"\b"
    r"|\b(?:prepared|checked|reviewed|approved|issued|signed|originated|submitted|raised|requested|initiated)\s+by\b\s*(?:[:|]|$)"
    r"|^\W*(?:originator|signature|signed|name|position)\s*[:|]", re.IGNORECASE)  # fmt: skip
#: A heading of COMPANY's answer that also names the query, so that it reads like the start of another request section.
_ANSWER_HEAD = re.compile(r"^\W*(?:\d{1,2}(?:\.\d{1,2}){0,3}\W+)?(?:(?:response|reply|answer)s?\s+(?:to|on|by|from)\b|(?:clarifications?|comments?)\s+(?:by|from)\s+company\b"
                          r"|company(?:['\u2019]s)?\s+(?:clarifications?|" + _BOX + r")\b)(?=[^.?!]{0,60}$)", re.IGNORECASE)  # fmt: skip
#: "Please clarify the following: 1.": the requests it leads to are listed already.
_LEADS_ON = re.compile(r":\s{0,3}(?:\(?\w{1,2}[.)]?)?\s{0,3}$")
#: The form's own standing text asks for nothing of the project.
_FORM_TEXT = re.compile(r"\b(?:this form|supporting documents|(?:prompt|early|earliest|soonest)\b.{0,20}\b(?:response|reply|convenience)|(?:cost|schedule|time) impact)\b", re.IGNORECASE)
#: A request is read already when this share of its words stands in the requests listed; at most this many are added for one form, the last ones first.
READ, MOST_ADDED = 0.6, 3


def unread(files: dict[Any, str], shown: list[str]) -> list[dict[str, Any]]:
    """The sentences of each form's request section that ask COMPANY itself and that the list does not hold yet, as printed, after the list (audit of
    23 Dec 2026: a request in prose beside a numbered list was never read). Read from the end of the section, where a form asks. Only ever adds."""
    from .technical_query_questions import _section_bodies, foot, hollow

    def words(text: str) -> set[str]:
        return {w.casefold() for w in _WORD.findall(text) if len(w) > 2 or any(c.isdigit() for c in w)}

    known = set().union(*(words(s) for s in shown)) if shown else set()
    out: list[dict[str, Any]] = []
    for filename, text in files.items():
        said: list[str] = []
        lines = text.splitlines()
        answered = next((n for n, line in enumerate(lines) if _ANSWER_HEAD.match(line)), len(lines))
        for body in _section_bodies(lines[:answered]):
            end = next((n for n, line in enumerate(body) if foot(line) or _STOP.search(line)), len(body))
            said += [_MARK.sub("", s, count=1).strip() for block in _BLANK.split("\n".join(body[:end])) for s in _SENTENCE_END.split(_flat(block))]
        added: list[str] = []
        for s in reversed(said):
            mine = words(s)
            if len(added) >= MOST_ADDED or len(mine) < 6 or _LEADS_ON.search(s) or "|" in s or not (_ASKS_COMPANY.search(s) or (_WISHES.search(s) and not _TOLD.search(s))) or _OTHERS.search(s) or _FORM_TEXT.search(s) or hollow(s):
                continue
            if len(mine & known) < READ * len(mine):
                added.append(s)
                known |= mine
        out += [{"question": s, "filename": filename, "page": None} for s in reversed(added)]
    return out


def renew(query_id: str) -> bool:
    """Store the wording today's rules make from the query's own stored pages, and count the sources found so far as found for it (the
    same query, read whole; the look-through searches again with the new wording). Never when a person confirmed or wrote the wording, or
    when nothing comes out. True when the wording changed."""
    from . import technical_queries
    from .technical_query_auto import key
    from .technical_query_jobs import PREPARABLE, composed_question

    with connect() as conn:
        row = conn.execute("SELECT proposed_question, confirmed_question, edited_question, status FROM technical_queries WHERE id=?", (query_id,)).fetchone()
        if row is None or (row[1] or "").strip() or (row[2] or "").strip() or row[3] not in (*PREPARABLE, "awaiting_review"):
            return False
        old, new = (row[0] or "").strip(), (composed_question(conn, query_id) or "").strip()
        if not new or new == old:
            return False
        conn.execute("UPDATE technical_queries SET proposed_question=?, evidence_question=CASE WHEN evidence_question=? THEN ? ELSE "
                     "evidence_question END, updated_at=? WHERE id=?", (new, row[0], new, technical_queries.now(), query_id))  # fmt: skip
        if old:
            conn.execute("UPDATE query_evidence SET found_for=? WHERE query_id=? AND found_for=?", (key(new), query_id, key(old)))
        technical_queries._event(conn, query_id, "question_renewed", None, json.dumps({"words before": len(old.split()), "words now": len(new.split())}))
    return True
