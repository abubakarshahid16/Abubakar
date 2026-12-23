"""THE QUESTION'S WORDING, SETTLED FROM THE FORM'S OWN PAGES before Claude answers it (read of the live queries, 23 Dec 2026: of 113 stored
questions about 50 were older wordings, and some were cut before the actual request, held one request twice because the form came as PDF
and as Word, took a table row of the form with its field names as an item, or counted the lines of one list as items).

`settled(proposals, context)` tidies the requests found in a query's attachments, by code only, from their stored pages:
  * a request that was cut is read whole again from the page it stands on;
  * a row of the form's table gives only what stands in its question cell;
  * a dash line belongs to the request above it, not an item of its own;
  * a request whose words all stand in the others (the same form, attached twice) is listed once.
Nothing else is left out: a lost request is worse than a doubled one. `renew(query_id)` stores the wording today's rules make, when a
reply is about to be written and no person has confirmed or written the wording. No AI, nothing sent, no document text in a log."""

from __future__ import annotations

import json
import re
from typing import Any

from .db import connect

#: A request as long as this, read whole again after it was cut (characters).
MAX_WHOLE = 4000
_CUT_END = re.compile(r"\s*…\s*The rest of (?:the question|this request) is in the email files\.\s*$")
_BLANK = re.compile(r"\n\s*\n")
_DASH = re.compile(r"^\s*[-\u2022\u2013*]\s+(?=\S)")
_OWN_NUMBER = re.compile(r"^\s*(?:item\s{1,3})?\(?\d{1,2}[.):]\s+(?=\S)", re.IGNORECASE)
#: The cell of a form's table that names its question.
_QUESTION_CELL = re.compile(r"^\W*(?:technical\s+)?(?:question|query|clarification required|(?:details|description) of (?:the )?(?:query|question))\W*$", re.IGNORECASE)
#: A cell after the question's own that opens the form's next part.
_NEXT_CELL = re.compile(r"^\W*(?:answer|reply|response|company (?:evaluation|resolution|response|reply)\b.{0,80}|approved(?: by)?|prepared by|signature|originator)\W*$", re.IGNORECASE)
_WORD = re.compile(r"[^\W_]+(?:[.,/-][^\W_]+)*")
#: The fewest words in a row that count as a piece of another request, the shortest request compared so, and the longest.
RUN, SHORTEST, MOST_WORDS = 4, 12, 1500


def _flat(text: str) -> str:
    return " ".join(str(text or "").split())


def whole(question: str, page_text: str) -> str:
    """A request that ends with the cut sentence, read again to the end of its paragraph; as it was when it is not found on its page."""
    if not _CUT_END.search(question):
        return question
    start = _flat(_CUT_END.sub("", question))
    for block in _BLANK.split(page_text or ""):
        flat = _flat(block)
        at = flat.casefold().find(start.casefold())
        if start and at >= 0 and len(flat) - at <= MAX_WHOLE:
            return flat[at:]
    return question


def _question_cell(question: str) -> str:
    """What stands in the question cell of a form's table row, the row's other fields left out; as it was when it has no such cell."""
    cells = [c.strip() for c in question.split("|")]
    if len(cells) < 4:
        return question
    named = [i for i, c in enumerate(cells) if _QUESTION_CELL.match(c)]
    if not named:
        return question
    taken: list[str] = []
    for cell in cells[named[0] + 1 :]:
        if _NEXT_CELL.match(cell):
            break
        if cell and not _QUESTION_CELL.match(cell):
            taken.append(cell)
    said = _flat(" ".join(taken))
    return said if len(_WORD.findall(said)) >= 4 else question


def _words(text: str) -> list[str]:
    return [w.casefold() for w in _WORD.findall(_OWN_NUMBER.sub("", text, count=1))]


def _made_of(mine: list[str], others: list[list[str]]) -> bool:
    """`mine` is nothing but pieces of the others, word for word and in order, joined where one of them ends or begins: a word added,
    changed or left out in the middle ("not", another number) is no joint, so the request stays."""
    at, ended = 0, True
    while at < len(mine):
        best, best_starts, best_ends = 0, False, False
        for other in others:
            for k in range(len(other)):
                n = 0
                while at + n < len(mine) and k + n < len(other) and other[k + n] == mine[at + n]:
                    n += 1
                if n > best or (n == best and n and k == 0):
                    best, best_starts, best_ends = n, k == 0, k + n == len(other)
        if best < RUN or not (ended or best_starts):
            return False
        at, ended = at + best, best_ends
    return True


def _once(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The requests without second copies: one made only of the words of the OTHERS kept (`_made_of`) is left out. The longest are looked
    at first, so a whole table row goes before the separate requests it repeats."""
    kept = list(range(len(items)))
    words = [_words(item["question"]) for item in items]
    for i in sorted(kept, key=lambda i: -len(words[i])):
        others = [words[j] for j in kept if j != i and not items[j].get("lead")]
        if not items[i].get("lead") and SHORTEST <= len(words[i]) <= MOST_WORDS and _made_of(words[i], others):
            kept.remove(i)
    return [items[i] for i in kept]


def settled(proposals: list[dict[str, Any]], context: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The requests found, tidied as the module note says. Each keeps its file and page."""
    pages = {(c.get("filename"), c.get("page")): str(c.get("text") or "") for c in context or [] if isinstance(c, dict)}
    out: list[dict[str, Any]] = []
    for p in proposals or []:
        said = str(p.get("question") or "").strip()
        if not said:
            continue
        said = _question_cell(whole(said, pages.get((p.get("filename"), p.get("page")), "")))
        above = out[-1] if out else None
        if _DASH.match(said) and above and (above.get("filename"), above.get("page")) == (p.get("filename"), p.get("page")):
            line = "\n   - " + _DASH.sub("", said, count=1)
            out[-1] = {**{k: v for k, v in above.items() if k != "lead"}, "question": above["question"] + line}
            continue
        out.append({**p, "question": said})
    return _once(out)


def renew(query_id: str) -> bool:
    """Store the wording today's rules make from the query's own stored pages, and count the sources found so far as found for it (the
    same query, read whole; the look-through searches again with the new wording). Never when a person confirmed or wrote the wording, or
    when nothing comes out. True when the wording changed."""
    from . import technical_queries
    from .technical_query_auto import key
    from .technical_query_jobs import composed_question

    with connect() as conn:
        row = conn.execute("SELECT proposed_question, confirmed_question, edited_question FROM technical_queries WHERE id=?", (query_id,)).fetchone()
        if row is None or (row[1] or "").strip() or (row[2] or "").strip():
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
