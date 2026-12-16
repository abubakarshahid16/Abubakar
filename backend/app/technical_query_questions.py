"""The questions a contractor's query attachment asks, proposed ONE BY ONE with their page, for an engineer to confirm each (order 14, F4).

Before, every new line of the first pages was copied into one block of text. Now the LOCAL model reads one page at a time and lists
each separate question it finds; a proposal is kept only if its words stand on that page as printed (a question the model made up is
dropped), and it carries its file and page. Nothing here is an answer, a verdict or a pass: the engineer ticks the questions that are
real and confirms them. No document text leaves the machine (the local engine only, never Claude). A page whose reading fails says so;
it never makes up questions.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
from typing import Any

log = logging.getLogger(__name__)

STEP = "technical_query_questions"
PROMPT_VERSION = "tq-questions-v2"
MAX_PER_PAGE = 12
MAX_TOTAL = 30
MODEL_UNAVAILABLE = "model_unavailable"
#: Why nothing was proposed, recorded on the query and said on its page (lead-4, 26 Nov 2026: an empty proposal with no reason was a hidden
#: failure): the AI listed no question at all, or every one it listed was not word for word on the page (so it was dropped).
NONE_FOUND = "none_found"
NOT_ON_PAGE = "not_on_page"
SCHEMA = {
    "type": "object",
    "properties": {"questions": {"type": "array", "items": {"type": "string"}}},
    "required": ["questions"],
}
SYSTEM = (
    "You read ONE page of a query a contractor sent to an engineer. List every separate technical question the page asks, each copied "
    "EXACTLY as printed (same words, same numbers). A request the contractor makes of the engineer counts as a question even without a "
    "question mark: a point to confirm, approve, clarify or answer, often a numbered point under a heading such as Question. Do not "
    "answer, summarise, merge, reword or add anything. A heading, a label, a reference number or a plain statement of fact is not a "
    "question. If the page asks nothing, return an empty list."
)


#: A request that points at a list: "the following", "the above", "each item", "the positions below", "items 1 to 8".
_REFERS_TO_LIST = re.compile(
    r"\b(following|above|below|listed|each (of the )?(item|point|conflict|position|option)s?|these (items|points|conflicts)|"
    r"items? \d|points? \d|positions?|options?)\b",
    re.IGNORECASE,
)
_REFERENCES_HEAD = re.compile(r"^\s*references?\s*:?\s*$", re.IGNORECASE)


def page_items(page_text: str) -> list[str]:
    """The page's numbered items as printed (wrapped lines joined), never those of a "References" list."""
    from .technical_query_items import items_of

    kept, skipping = [], False
    for line in (page_text or "").splitlines():
        if _REFERENCES_HEAD.match(line):
            skipping = True
            continue
        if skipping and not line.strip():
            skipping = False
        if not skipping:
            kept.append(line)
    return items_of("\n".join(kept))


def _squash(text: str | None) -> str:
    return " ".join((text or "").split()).casefold()


def _ask(page_text: str) -> list[str]:
    """The model's list for one page. Raises when the model cannot answer."""
    from . import reasoning_provider as rp

    packet = rp.Packet(
        prompt="Page text:\n" + page_text[:12000],
        num_ctx=8192,
        num_predict=1500,
        json_schema=SCHEMA,
        system=SYSTEM,
        step=STEP,
        prompt_version=PROMPT_VERSION,
        timeout_s=240.0,
    )
    # Claude-only reasoning (owner, 16 Dec 2026): the connected Claude app proposes them (its send gate decides what goes); the local
    # model only with the way back LOCAL_REASONING_ENABLED
    response = rp.local_provider(timeout=240.0, step=STEP).reason(packet)
    data = json.loads(response.text or "{}")
    return [str(q).strip() for q in (data.get("questions") or []) if str(q).strip()]


def record_consent(query_id: str, context: list[dict[str, Any]], user_id: str | None) -> None:
    """Claude-only reasoning: the attachments whose pages go to the connected Claude app to propose the questions are recorded in the
    query's consent record (`technical_query_claude.record`) BEFORE anything is handed over, as for the query's pictures. A blocked
    attachment is not recorded (the gate refuses it). With the way back on (the local model proposes), nothing is recorded."""
    from . import claude_only, technical_query_claude, technical_query_material
    from .db import connect

    if not claude_only.on():
        return
    with connect() as conn:
        own = {str(c["document_id"]) for c in context if c.get("document_id")}
        own = {d for d in own if not technical_query_material._blocked(conn, d)}
        if own:
            technical_query_claude.record(conn, query_id, frozenset(own), user_id)


@contextlib.contextmanager
def _declared(document_id):
    """The page's own attachment, declared to the send gate as this query's own attachment (the same lane as the query's pictures,
    `technical_query_pictures`): it may go only to the connected Claude app, and the block list, access and Local only still decide.
    A page with no attachment id declares nothing (the gate then refuses it: nothing is sent)."""
    from . import claude_approved

    docs = frozenset({str(document_id)}) if document_id else frozenset()
    with claude_approved.carrying(docs), claude_approved.technical_query_lane(docs, own_attachments=docs):
        yield


def from_pages(
    context: list[dict[str, Any]], progress=None
) -> tuple[list[dict[str, Any]], str]:
    """`(proposals, note)`. A proposal is `{"question", "filename", "page"}`; the note is "" when something was proposed, else why not:
    `MODEL_UNAVAILABLE`, `NONE_FOUND` or `NOT_ON_PAGE` (the pages are then shown to the engineer as they are)."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    listed = 0
    for n, part in enumerate(context, 1):
        if progress:
            progress(
                n - 1, len(context), f"reading attachment page {n} of {len(context)}"
            )
        page_text = str(part.get("text") or "")
        if not page_text.strip():
            continue
        try:
            with _declared(part.get("document_id")):
                found = _ask(page_text)
        except Exception as exc:  # noqa: BLE001 - logged and said on the query: the engineer writes the questions, nothing is invented
            log.warning(
                "technical query: questions not proposed (%s)", type(exc).__name__
            )
            return out, MODEL_UNAVAILABLE
        printed = _squash(page_text)
        listed += len(found)
        for item in tidy(found[:MAX_PER_PAGE], page_text):
            key = _squash(item["question"])
            if (
                key and key in printed and key not in seen
            ):  # only words that stand on the page as printed
                seen.add(key)
                # checked on its FULL words above; only what is kept and shown is cut (a paragraph a request points back at can be long)
                out.append({**item, "question": _capped(item["question"]), "filename": part.get("filename"), "page": part.get("page")})
        # a request that refers to the page's numbered list ("each item above", "the following positions") brings the items with
        # it, as printed (lead-4's blind test, 27 Nov 2026: the model lists only the closing request, never the items it refers to)
        if any(_REFERS_TO_LIST.search(q) for q in found):
            for item in page_items(page_text):
                key = _squash(item)
                if key and key not in seen:
                    seen.add(key)
                    out.append({"question": item, "filename": part.get("filename"), "page": part.get("page")})
        if len(out) >= MAX_TOTAL:
            return out[:MAX_TOTAL], ""
    if out or not any(str(part.get("text") or "").strip() for part in context):
        return out, ""
    return out, NOT_ON_PAGE if listed else NONE_FOUND


# ------------------------------------------------------------------ the list tidied (builder F's trace of the planner's 15:18 fault, 27 Nov 2026)
#: A LEAD-IN, not a question: a line that introduces a list ("CONTRACTOR requests confirmation on the following two points:"). It is shown
#: as an unnumbered lead line above the items it introduces, never as a numbered item of its own.
_LEAD_IN = re.compile(r":\s*$")
#: A request that points BACK at what is written above it ("COMPANY confirmation is kindly requested on the above understanding", a bare
#: "COMPANY to confirm."): the real question is the paragraph above it, which the model did not list.
_POINTS_BACK = re.compile(
    r"\b(?:on|of|with|for)\s+(?:the\s+)?(?:above|this|that|said)\s+(?:understanding|proposal|approach|interpretation|assumption|statement|"
    r"point|position|clarification)s?\b|\b(?:above|this)\s+understanding\b|^\W*(?:company|contractor)[\w\s]{0,40}\bto\s+confirm\W*$",
    re.IGNORECASE,
)
#: A form's answer-choice cell ("Yes / No", "Y/N"): never a question.
_ANSWER_CHOICE = re.compile(r"^\W*(?:yes|y)\s*/\s*(?:no|n)\W*$|^\W*(?:yes|no)\W*$", re.IGNORECASE)
#: Paragraphs: a blank line ends one.
_BLANK = re.compile(r"\n\s*\n")


def _paragraph_above(question: str, page_text: str) -> str | None:
    """The words a back-pointing request refers to, as printed: the text before it in its own paragraph when there is enough of it,
    else the paragraph above. None when the request is not found on the page or nothing stands above it."""
    blocks = [b.strip() for b in _BLANK.split(page_text or "") if b.strip()]
    key = _squash(question)
    for i, block in enumerate(blocks):
        flat = " ".join(block.split())
        at = flat.casefold().find(" ".join(question.split()).casefold())
        if at < 0 and key not in _squash(block):
            continue
        before = flat[:at].strip() if at > 0 else ""
        if len(before.split()) >= 8:
            return before
        if i > 0:
            return " ".join(blocks[i - 1].split())
        return None
    return None


#: A found request is kept and shown up to this many words, cut after a whole word with the plain sentence (builder H and F on #2009: the
#: paragraph a back-pointing request is replaced by has no length of its own; live, the longest was 91 words).
MAX_ITEM_WORDS = 120
ITEM_CUT = "\u2026 The rest of the question is in the email files."


def _capped(question: str) -> str:
    """The request as kept and shown: whole, or its first MAX_ITEM_WORDS words and the plain cut sentence. Never cut mid-word."""
    words = question.split()
    if len(words) <= MAX_ITEM_WORDS:
        return question
    return " ".join(words[:MAX_ITEM_WORDS]).rstrip(" ,;:-") + ITEM_CUT


def tidy(found: list[str], page_text: str) -> list[dict[str, Any]]:
    """The model's list for one page made into requests: `{"question", "lead"?}`. A lead-in line becomes an unnumbered lead (`lead: True`);
    a request that points back at the text above it is replaced by that text as printed; a form's answer-choice cell is dropped.
    Everything kept still stands on the page word for word (the caller checks it)."""
    out: list[dict[str, Any]] = []
    for question in found:
        q = question.strip()
        if not q or _ANSWER_CHOICE.match(q):
            continue
        if _POINTS_BACK.search(q):
            above = _paragraph_above(q, page_text)
            if above:
                out.append({"question": above})
                continue
        out.append({"question": q, "lead": True} if _LEAD_IN.search(q) else {"question": q})
    return out


#: A form's question field label ("Question:", "Query", "Description of query", "Details of the query"), alone or before its text.
_FIELD = re.compile(
    r"^\s*(technical\s+)?(question|query|description|clarification required|details of (the )?(query|question)|description of (the )?"
    r"(query|question))\s*(?P<sep>:|-|$)\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
#: The next field of the form ends the question's text.
_NEXT_FIELD = re.compile(
    r"^\s*(answer|reply|response|proposed (answer|solution)|contractor|company|date|ref(erence)?|attachments?|prepared by|"
    r"signature|remarks|discipline|status|originator)\b.{0,40}[:\-]?\s*$|^\s*(answer|reply|response)\s*[:\-]",
    re.IGNORECASE,
)
#: A short heading standing alone that names the request (six words at most, below the form's title lines): "Question", or a CFC form's
#: heading naming the contractor's clarification (lead-4, 26 Nov 2026: learned from the label shapes of the stored forms, quoting none).
_SECTION_LABEL = re.compile(
    r"^(?!.*\b(cfc|tq)\b)(?=.*\b(clarifications?|questions?|query|queries)\b)[^\W\d][\w'\u2019/&() .-]{0,58}:?\s*$",
    re.IGNORECASE,
)
TITLE_LINES = 3
#: A references block at the start of a question section: skipped up to the next blank line (the request follows it).
_REFERENCES = re.compile(r"^\s*references?\s*:?\s*$", re.IGNORECASE)
#: A section heading that ends a question SECTION (a label standing alone, the form's next part): the answer, approval or sign-off part.
_SECTION_END = re.compile(
    r"^\s*(answer|reply|response|approved|approval|signature|name|position|date|company|contractor('s)? (proposal|response)|"
    r"proposed (answer|solution)|query no\.?|to be (answered|completed|filled)\b.*)\s*[:\-]?\s*$",
    re.IGNORECASE,
)
#: A question or a request in a field's text.
_REQUEST = re.compile(
    r"\?|\b(confirm|clarify|clarification|advise|approve|approval|accept|acceptable|propose|proposed|request|requested|provide|please|"
    r"kindly|whether|allow|permit|agree|consider|review|instruct|instruction|require|required|need|needs|can|could|may|shall)\b",
    re.IGNORECASE,
)
MAX_FIELD = 1200
CUT = "… The rest of the question is in the email files."


def form_question(context: list[dict[str, Any]]) -> str:
    """The text of the attached form's own question field, as printed (the first one found), or "" when the form has none. A label with
    its text on the same line ("Question: ...") gives that text up to the next field or a blank line; a label standing ALONE (a section
    heading, "Question") gives its whole section, blank lines included, up to the next section heading (lead-4, 26 Nov 2026: the real
    forms hold a section of numbered requests with no question mark). Longer than MAX_FIELD: cut with a visible mark. Used when the model
    proposed no question and the mail itself asks nothing: the question is never taken from the mail's introduction."""
    for part in context:
        lines = str(part.get("text") or "").splitlines()
        for i, line in enumerate(lines):
            field = _FIELD.match(line)
            heading = (
                i >= TITLE_LINES
                and len(line.split()) <= 6
                and _SECTION_LABEL.match(line.strip())
            )
            if field and field.group(2).lower() == "query" and not field.group("sep"):
                field = None  # "Technical Query" alone is the form's title, not its question field
            if not field and not heading:
                continue
            rest = field.group("rest").strip() if field else ""
            taken = [rest] if rest else []
            section: list[str] = []
            for following in lines[i + 1 :]:
                if rest and (_NEXT_FIELD.match(following) or not following.strip()):
                    break
                if not rest and _SECTION_END.match(following):
                    break
                section.append(following)
            body = [line for line in section if line.strip()]
            if not rest and body and _REFERENCES.match(body[0]):
                # a references block first: skipped up to the next blank line, when one ends it (else nothing is skipped)
                start = next((n for n, line in enumerate(section) if line.strip()), 0)
                blank = next(
                    (
                        n
                        for n in range(start + 1, len(section))
                        if not section[n].strip()
                    ),
                    None,
                )
                if blank is not None and any(line.strip() for line in section[blank:]):
                    body = [line for line in section[blank:] if line.strip()]
            taken += [line.strip() for line in body]
            text = " ".join(taken).strip()
            # a field holds words and a question or a request, never only a reference number (F's test on update 13)
            if (
                text
                and len(re.findall(r"[^\W\d_]{2,}", text)) >= 4
                # a section under a heading naming the clarification is a request by its heading (a CFC states the comment)
                and (_REQUEST.search(text) or heading)
            ):
                from .technical_query_items import cut_whole_words

                return cut_whole_words(text, MAX_FIELD, CUT)
    return ""
