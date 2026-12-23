"""The questions a contractor's query attachment asks, proposed ONE BY ONE with their page, for an engineer to confirm each (order 14, F4).

Before, every new line of the first pages was copied into one block of text. Now the LOCAL model reads one page at a time and lists
each separate question it finds; a proposal is kept only if its words stand on that page as printed (a question the model made up is
dropped), and it carries its file and page. Nothing here is an answer, a verdict or a pass: the engineer ticks the questions that are
real and confirms them. No document text leaves the machine (the local engine only, never Claude). A page whose reading fails says so;
it never makes up questions.
"""

from __future__ import annotations

import contextlib
import difflib
import functools
import itertools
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


#: A number broken at a line's end after its hyphen ("12-LIDS-" / "005") is the number on one line.
_BROKEN_NUMBER = re.compile(r"(?<=[\w]-)[ \t]*\n[ \t]*(?=\d)(?!\d{1,2}[.)](?:\s|$))|(?<=[A-Za-z]-)[ \t]+(?=\d)(?!\d{1,2}[.)](?:\s|$))|(?<=\d-)[ \t]*\n[ \t]*(?=[A-Z])")


def _squash(text: str | None) -> str:
    text = text or ""
    return " ".join((_BROKEN_NUMBER.sub("", text) if "-" in text else text).split()).casefold()


#: A leading item mark ("1.", "(b)", "ii)", "-") and the end punctuation of a request: not part of what the request says.
_LEADING_MARK = re.compile(r"^(?:\(?(?:\d{1,2}|[a-h]|ix|iv|v?i{1,3}|v|x|xi{1,2})[.)]|[-•*])\s+")
#: Requests at least this long are compared by containment too (shorter ones only when equal: "Yes" is inside many requests).
_CONTAINED_MIN = 15


def _item_key(text: str | None) -> str:
    """What a request says, for telling two copies of one request apart: its words folded, its leading item mark and its end
    punctuation left out (the AI's "1. Invented point" and the page's "Invented point." are one item; the live read of 22 Dec 2026:
    three items listed twice as six)."""
    return _LEADING_MARK.sub("", _squash(text), count=1).rstrip(" .;:?!")


#: Any mark that opens a line of a form as an item of its own: "1.", "1.1 ", "(b)", "ii)", "- ", "• ", "Item 3:".
_UNIT_MARK = re.compile(r"^\s*+(?:item\s{1,3}\d{1,3}\s{0,2}[:.)-]|\d{1,2}(?:\.\d{1,2}){1,3}[.)]?(?=\s)|"
                        r"\(?(?:\d{1,2}|[a-h]|ix|iv|v?i{1,3}|v|x|xi{1,2})[.)]|[-\u2022*\u2013])\s*+", re.IGNORECASE)  # fmt: skip


def _unit_key(text: str | None) -> str:
    """What a request says, its case, spacing, opening item mark ("1.", "1.1 ", "(a)", "ii)", "- ", "Item 1:") and end punctuation
    left out: two requests with the same key are the same request."""
    return _squash(_UNIT_MARK.sub("", text or "", count=1)).rstrip(" .;:?!")


def _merge(out: list[dict[str, Any]], item: dict[str, Any]) -> bool:
    """Add `item` to `out` unless the SAME request is listed already (its words equal after case, spacing and the opening item mark:
    `_unit_key`). Nothing else is ever dropped here (lead decision on #2329, round 5: a lost item is an unanswered question, worse than
    a doubled one); a request wholly inside another is joined to it afterwards, for showing and counting only (`fold`). True when
    `item` was added."""
    key, plain = _unit_key(item.get("question")), _item_key(item.get("question"))
    if not key or not plain:
        return False
    if any(_unit_key(kept.get("question")) == key or _item_key(kept.get("question")) == plain for kept in out):
        return False
    out.append(item)
    return True


#: A word of a request, whole: "316L", "40S", "1.5", "class" (never "316" inside "316L", or "5" inside "15" or "1.5"); a sentence end is
#: a token of its own, so what a longer request adds is read only in the sentence that holds the shorter one.
_TOKEN = re.compile(r"[^\W_]+(?:[.,/-][^\W_]+)*|[.;?!]")
#: Words that, added around a request, change what it asks: "Do NOT use ...", "... for hot service ONLY", "... is NOT required".
_LIMITS = re.compile(r"\b(?:not|no|nor|never|neither|none|only|except|excl|excluding|without|unless|instead|cannot|if|or|n/a)\b"
                     r"|\b(?:other than|subject to)\b")
_MAX_TOKENS = 2000


@functools.lru_cache(maxsize=512)
def _tokens(text: str | None) -> tuple[tuple[str, int], ...]:
    """The words of a request, its item mark left out, each with the number of the sentence it stands in (first 2,000 words)."""
    words: list[tuple[str, int]] = []
    sentence = 0
    for m in _TOKEN.finditer(_unit_key(text).replace("n\u2019t", " not").replace("n't", " not")):
        if len(words) >= _MAX_TOKENS:
            break
        if m.group() in ".;?!":
            sentence += 1
        else:
            words.append((m.group(), sentence))
    return tuple(words)


def _within(short: tuple[tuple[str, int], ...], long: tuple[tuple[str, int], ...]) -> bool:
    """True when the SHORTER request's whole words stand, in order and together, inside the longer, and what the longer adds in that
    sentence does not limit or turn it round (not, only, except, without, unless, instead, other than ...). Review A of #2329, round 5:
    characters joined "316" with "316L", "class 150" with "class 1500", "Use a 5 mm" with "Do not use a 5 mm"."""
    small = [w for w, _n in short]
    big = [w for w, _n in long]
    if not small or len(small) >= len(big):
        return False
    hay, needle = " " + " ".join(big) + " ", " " + " ".join(small) + " "
    at = hay.find(needle)
    while at >= 0:
        start = hay.count(" ", 0, at)  # the token where the run begins
        end = start + len(small)
        first, last = long[start][1], long[end - 1][1]
        added = " ".join(w for k, (w, n) in enumerate(long) if (k < start or k >= end) and first <= n <= last)
        if not _LIMITS.search(added):
            return True
        at = hay.find(needle, at + 1)
    return False


_OPPOSITES = (("increase", "decrease"), ("increased", "decreased"), ("upper", "lower"), ("maximum", "minimum"), ("max", "min"), ("inlet", "outlet"), ("add", "remove"),
              ("inside", "outside"), ("internal", "external"), ("upstream", "downstream"), ("above", "below"), ("larger", "smaller"), ("open", "closed"))  # fmt: skip


def _near(a: tuple[tuple[str, int], ...], b: tuple[tuple[str, int], ...]) -> bool:
    """Two requests that read almost alike but are not joined: one inside the other by its letters only ("316" and "316L") or with a
    limiting word added ("Do not use ..."), or 85% of their first 60 words the same, in order (a plural "s" left out)."""
    x, y = [w for w, _n in a], [w for w, _n in b]
    if not x or not y or x == y or len(" ".join(min(x, y, key=len))) < _CONTAINED_MIN:
        return False
    if _within(a, b) or _within(b, a):
        return False  # one request, joined (`fold`)
    if " ".join(x) in " ".join(y) or " ".join(y) in " ".join(x):
        return True
    if any((a in x and b in y and b not in x and a not in y) or (b in x and a in y and a not in x and b not in y) for a, b in _OPPOSITES):
        return False  # "increase the lid" and "decrease the lid": two requests
    x, y = [w.rstrip("s") for w in x[:60]], [w.rstrip("s") for w in y[:60]]
    if min(len(x), len(y)) * 10 < max(len(x), len(y)) * 8:
        return False
    match = difflib.SequenceMatcher(None, x, y, autojunk=False)
    return match.real_quick_ratio() >= 0.85 and match.quick_ratio() >= 0.85 and match.ratio() >= 0.85


def fold(out: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The requests as SHOWN and COUNTED: a request whose whole words stand together inside another's, with nothing added there that
    limits it (`_within`), is joined to it, so the question shows the longer text once and each request counts once for the passage
    budget (nothing is lost: the shorter's words are in the longer, meaning the same). The longer takes the place of the first of its
    group; it carries `joined` (how many readings were joined into it), which `reading_notes` says under the longer's file. Requests of
    two attached files are joined too (the same form attached as a PDF and as a Word file); a lead-in line ("... the following:") never
    is."""
    toks = [_tokens(p.get("question")) for p in out]
    host: dict[int, int] = {}
    for i, mine in enumerate(toks):
        if out[i].get("lead") or len(_unit_key(out[i].get("question"))) < _CONTAINED_MIN:
            continue
        holders = [j for j, other in enumerate(toks) if j != i and not out[j].get("lead") and _within(mine, other)]
        if holders:
            host[i] = max(holders, key=lambda j: (len(toks[j]), -j))

    def top(i: int) -> int:
        while i in host:  # a longer holder is always longer: no loop
            i = host[i]
        return i

    roots = {i: top(i) for i in host}
    placed: set[int] = set()
    shown: list[dict[str, Any]] = []
    for i in range(len(out)):
        target = roots.get(i, i)
        if target in placed:
            continue
        placed.add(target)
        joined = sum(1 for t in roots.values() if t == target) + int(out[target].get("joined") or 0)
        shown.append({**out[target], "joined": joined} if joined else out[target])
    return shown


def joined_already(question: str, shown: list[str]) -> bool:
    """True when `question` is said already by a text shown (the e-mail's question, an item listed): equal, or its whole words inside
    one with nothing added there that limits it (`_within`)."""
    mine = _tokens(question)
    words = [w for w, _n in mine]
    return bool(mine) and any([w for w, _n in _tokens(t)] == words or _within(mine, _tokens(t)) for t in shown)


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


def _clean(out: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The proposals as stored: the working marks (a text taken from above a hollow line, which reading found it) are not kept."""
    return [{k: v for k, v in item.items() if k not in ("from_above", "pass")} for item in out]


def from_pages(
    context: list[dict[str, Any]], progress=None
) -> tuple[list[dict[str, Any]], str]:
    """`(proposals, note)`. A proposal is `{"question", "filename", "page"}`; the note is "" when something was proposed, else why not:
    `MODEL_UNAVAILABLE`, `NONE_FOUND` or `NOT_ON_PAGE` (the pages are then shown to the engineer as they are)."""
    out: list[dict[str, Any]] = []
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
            return _clean(out), MODEL_UNAVAILABLE
        printed = _squash(page_text)
        listed += len(found)
        for item in _tidy(found[:MAX_PER_PAGE], page_text):
            key = _squash(item["question"])
            if key and key in printed:  # only words that stand on the page as printed; a request already listed is listed once
                # checked on its FULL words above; only what is kept and shown is cut (a paragraph a request points back at can be long)
                _merge(out, {**item, "question": _capped(item["question"]), "filename": part.get("filename"), "page": part.get("page"),
                             "pass": "ai"})  # fmt: skip
        # a request that refers to the page's numbered list ("each item above", "the following positions") brings the items with
        # it, as printed (lead-4's blind test, 27 Nov 2026: the model lists only the closing request, never the items it refers to)
        if any(_REFERS_TO_LIST.search(q) for q in found):
            for item in page_items(page_text):
                if hollow(_LEADING_MARK.sub("", item.strip(), count=1)):
                    continue
                _merge(out, {"question": item, "filename": part.get("filename"), "page": part.get("page"), "pass": "list"})
        if len(out) >= MAX_TOTAL:
            return _clean(out[:MAX_TOTAL]), ""
    # THE FORM'S OWN REQUEST SECTION, read by code over ALL its pages (live read of 22 Dec 2026: the real ask was on page 2 and was never
    # proposed; a request kept only its last sentence): each numbered item and each asking paragraph of the section, as printed, that the
    # list does not hold yet (never in place of a request the AI listed). Nothing listed at all: the form's question field is the
    # fallback, as before (`form_question`, which also reads the pages of a form joined)
    if out:
        for item in section_requests(context):
            if hollow(_LEADING_MARK.sub("", str(item.get("question") or "").strip(), count=1)):
                continue  # "1. Please advise." only asks: the requests listed carry the content
            _merge(out, {**item, "pass": "section"})
            if len(out) >= MAX_TOTAL:
                return _clean(out[:MAX_TOTAL]), ""
    if out or not any(str(part.get("text") or "").strip() for part in context):
        return _clean(out), ""
    return _clean(out), NOT_ON_PAGE if listed else NONE_FOUND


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


#: A line of a form's header ("Query No: ...", "Date: ...", "Subject: ..."): a short label and a colon.
_HEADER_LINE = re.compile(r"^\s*+[A-Za-z][\w ./&()-]{0,30}?:(?:\s|$)")


def _unlabelled(lines: list[str]) -> list[str]:
    """The block's lines without the section label glued in front ("Query", "Description of query"; review B of #2329: the label made
    the same paragraph count twice)."""
    lines = [ln for ln in lines if ln.strip()]
    if lines and len(lines[0].split()) <= 6 and _SECTION_LABEL.match(lines[0].strip()):
        return lines[1:]
    return lines


def _header(lines: list[str]) -> bool:
    """A block of a form's header fields (most lines "Label: value", or short lines only), never a request's content (review A, D6)."""
    filled = [ln for ln in lines if ln.strip()]
    if not filled:
        return True
    fields = sum(1 for ln in filled if _HEADER_LINE.match(ln) or len(ln.split()) <= 3)
    return fields * 2 > len(filled) or len(" ".join(filled).split()) < 8


def _paragraph_above(question: str, page_text: str) -> str | None:
    """The words a back-pointing request refers to, as printed: the text before it in its own paragraph when there is enough of it,
    else the paragraph above (its section label left out). None when the request is not found on the page, nothing stands above it,
    or what stands above is the form's header."""
    blocks = [b.strip() for b in _BLANK.split(page_text or "") if b.strip()]
    key = _squash(question)
    for i, block in enumerate(blocks):
        flat = " ".join(block.split())
        at = flat.casefold().find(" ".join(question.split()).casefold())
        if at < 0 and key not in _squash(block):
            continue
        before = flat[:at].strip() if at > 0 else ""
        if len(before.split()) >= 8:
            own = _unlabelled(block.splitlines())
            joined = " ".join(" ".join(own).split())
            cut = joined.casefold().find(" ".join(question.split()).casefold())
            text = joined[:cut].strip() if cut > 0 else before
            return None if _header(own) else text
        if i > 0:
            above = _unlabelled(blocks[i - 1].splitlines())
            return None if _header(above) else " ".join(" ".join(above).split())
        return None
    return None


#: A found request is kept and shown up to this many words, cut after a whole word with the plain sentence (builder H and F on #2009: the
#: paragraph a back-pointing request is replaced by has no length of its own; live, the longest was 91 words).
MAX_ITEM_WORDS = 400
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
    return [{k: v for k, v in item.items() if k != "from_above"} for item in _tidy(found, page_text)]


def _tidy(found: list[str], page_text: str) -> list[dict[str, Any]]:
    """`tidy`, with each paragraph put in for a hollow line marked `from_above` (so `from_pages` lets the section's own reading of that
    paragraph replace it, never add it twice); the mark never leaves this module."""
    out: list[dict[str, Any]] = []
    content = [_item_key(f) for f in found if f.strip() and not hollow(f) and len(_item_key(f)) >= _CONTAINED_MIN]
    for question in found:
        q = question.strip()
        if not q or _ANSWER_CHOICE.match(q):
            continue
        empty = hollow(q)
        # only a request that POINTS at something ("the above", "this", "the same") is replaced by what stands above it; "Please review
        # and confirm." alone points at nothing (review A of #2329, D6): kept as it is, or dropped when the page's requests are listed
        if _POINTS_BACK.search(q) or (empty and _POINTING.search(q)):
            above = _paragraph_above(q, page_text)
            # a HOLLOW request ("Please approve the above proposal.") whose words above are already listed adds nothing: dropped
            if empty and above and any(c in _item_key(above) for c in content):
                continue
            if above:
                out.append({"question": above, "from_above": True})
                continue
        if empty and content:  # the page's real requests are listed: a line that only asks carries no content of its own
            continue
        out.append({"question": q, "lead": True} if _LEAD_IN.search(q) else {"question": q})
    return out


#: The words a HOLLOW request is made of: asking, politeness, pointing and the two parties. A request of these words only says nothing
#: of its own ("Please approve the above proposal.", "Kindly review and confirm the same."): the live read of 22 Dec 2026 found queries
#: whose whole question was such a line.
_HOLLOW_WORDS = frozenset(
    """please kindly request requests requested requesting confirm confirms confirmed confirmation approve approves approved approval
    review reviewed advise clarify clarification accept acceptance agree agreement comment comments note noted the a an above below
    same this that these those such said aforementioned abovementioned mentioned attached enclosed proposal proposals proposed
    understanding approach point points item items matter query is are be to of on for with and or our your their its it we us company
    contractor hereby may can could would will shall sought favour favor receive grateful appreciate appreciated if as per in from by
    at your earliest convenience requested herein thereof acceptable satisfactory correct fine okay ok in order""".split()
)
#: A hollow request that POINTS at text ("the above", "this", "the same", "said proposal"): the text it points at is the request.
_POINTING = re.compile(r"\b(?:above|below|this|that|these|those|same|said|aforementioned|abovementioned|mentioned|herein|proposal|"
                       r"proposed|understanding|approach)\b", re.IGNORECASE)  # fmt: skip
#: A hollow request asks something (a line of pointing words alone is no request at all).
_ASKS = re.compile(r"\b(?:approv\w*|confirm\w*|review\w*|advis\w*|clarif\w*|accept\w*|agree\w*|comment\w*)\b", re.IGNORECASE)
_WORDS = re.compile(r"[^\W\d_]+")


def hollow(line: str) -> bool:
    """True for a request that only asks and points, with no subject of its own: every word is a `_HOLLOW_WORDS` word and one of them
    asks. A lead-in line (ending ":") is never hollow: it introduces the items below it."""
    text = (line or "").strip()
    if not text or _LEAD_IN.search(text) or not _ASKS.search(text):
        return False
    return all(w in _HOLLOW_WORDS for w in _WORDS.findall(text.casefold()))


#: An asking paragraph of a form's request section (an unnumbered request): a question mark, or a word that asks.
_ASKING = re.compile(r"\?|\b(?:confirm|clarify|advise|approve|accept|agree|whether|indicate|specify|instruct)\w*\b", re.IGNORECASE)

#: A party asks, whatever the word: "CONTRACTOR requests approval to ...", "kindly asks to provide ...", "Owner to extend ...". A cell that leaves a value to a supplier asks nobody.
_PARTY_ASKS = re.compile(
    r"\bcontractor\b[^.;?]{0,60}\b(?:requests?|asks?|seeks?|proposes?|wish(?:es)?)\b|\b(?:company|owner|client|you)\b[^.;?]{0,40}\b(?:to|kindly|please|requested|shall)\s+(?:kindly\s+|please\s+)?"
    r"(?:confirm|provide|extend|evaluate|concur|approve|clarify|advise|review|issue|send|give|accept|instruct)\b|\b(?:kindly|please)\s+(?:asks?|requests?|confirm|provide|extend|evaluate|advise|"
    r"clarify|approve|send|issue|give|review)\b|\b(?:approval|concurrence|confirmation|clarification)\s+(?:is|are)\s+(?:kindly\s+)?(?:requested|sought|required)\b", re.IGNORECASE)  # fmt: skip
_LEFT_TO_OTHERS = re.compile(r"\b(?:to be |tb)?(?:confirmed|advised|specified|indicated|approved)\s+(?:by|with)\s+(?:the\s+)?(?:vendor|supplier|manufacturer|others)\w*", re.IGNORECASE)


_LIST_UNDER = 12
_BREAKS_OFF = re.compile(r"\b(?:asks?|requests?|requested|to|that|the|of|for|and|or|with|whether|if|is|are)$", re.IGNORECASE)


def _asks_here(paragraph: str) -> bool:
    said = _LEFT_TO_OTHERS.sub(" ", " ".join(paragraph.split()))
    return bool(_ASKING.search(said) or _PARTY_ASKS.search(said))


def _asking_paragraphs(text: str) -> list[str]:
    """Each paragraph that asks, as printed; one that only asks ("Owner to confirm.") goes with the paragraph above it, which says what; one that ends in a colon goes
    with the list under it, and one the end of a page broke with its other half (132 stored forms, 24 Dec 2026: "send the following papers:" was kept without the papers)."""
    out: list[str] = []
    blocks = [" ".join(p.split()) for p in _BLANK.split(text) if p.strip()]
    for n, said in enumerate(blocks):
        if not _asks_here(said):
            continue
        short = hollow(said) or len(_WORDS.findall(said)) < 4 or bool(_POINTS_BACK.search(said) and len(said.split()) < 8)
        if short and n and not _header([blocks[n - 1]]) and blocks[n - 1] not in out:
            said = f"{blocks[n - 1]} {said}"
        for more in blocks[n + 1 : n + 1 + _LIST_UNDER]:
            broken = not re.search(r"[.?!:;)\"\u201d]$", said) and (more[:1].islower() or bool(_BREAKS_OFF.search(said)))
            if foot(more) or not (broken or (_LEAD_IN.search(blocks[n]) and not _asks_here(more) and not _HEADER_LINE.match(more))):
                break
            said = f"{said} {more}"
        out.append(said)
    return out


def _file_pages(context: list[dict[str, Any]]) -> list[tuple[Any, list[tuple[Any, str]]]]:
    """The attachments' pages grouped by file, in reading order: [(filename, [(page, text)])]."""
    files: dict[Any, list[tuple[Any, str]]] = {}
    for part in context:
        text = str(part.get("text") or "")
        if text.strip():
            files.setdefault(part.get("filename"), []).append((part.get("page"), text))
    return list(files.items())


#: The form points to a paper that came with it; and it points to the requests themselves there.
_ENCLOSED = re.compile(r"\b(?:attach\w*|enclos\w*|annex\w*|appendi\w*)\b", re.IGNORECASE)
_LISTED = re.compile(r"\b(?:quer(?:y|ies)|questions?|clarifications?|comments?|requests)\b", re.IGNORECASE)
#: ... or a list there that is to be answered ("confirm the items in the attached list"); "the attached list of pumps" alone is only a list.
_LIST = re.compile(r"\b(?:lists?|items?|points?|letter|table|register)\b", re.IGNORECASE)
_ANSWERED = re.compile(r"\b(?:answer|confirm|clarify|respond|reply|advi[cs]e|approve|address)\b|\bbe\s+(?:answered|confirmed|clarified|approved|addressed)\b", re.IGNORECASE)
#: A form's request of fewer words than this, outside the sentences that point to an enclosure, may be a covering letter: no list of polite words tells them
#: apart, so then every page is read. A contractor's own statement of a question is longer (it says what conflicts with what).
OWN_QUESTION_WORDS = 120


def _asks_itself(said: str) -> bool:
    """The form states its request itself: enough words for a question of its own, one sentence that asks and points to no enclosure, and none that says the
    requests stand in an enclosure. In doubt every page is read."""
    sentences = [s for s in re.split(r"(?<=[.?;:])\s+", said) if s.strip()]
    pointing = [s for s in sentences if _ENCLOSED.search(s)]
    if any(_LISTED.search(s) or (_LIST.search(s) and _ANSWERED.search(s)) for s in pointing):
        return False
    own = [s for s in sentences if s not in pointing]
    return len(re.findall(r"[^\W\d_]{2,}", " ".join(own))) >= OWN_QUESTION_WORDS and any(_REQUEST.search(s) for s in own)


def asking(context: list[dict[str, Any]], own: str | None) -> list[dict[str, Any]]:
    """The pages the query's question is read from: those of its own form when that form states its request, never an enclosure's (live, 23 Dec 2026: 87 % of one
    query's question was the text of its enclosure). All pages when no file is known to be its form, or the form leaves its requests to an enclosure."""
    from .technical_query_files import own_forms

    files = _file_pages(context)
    names = {files[n][0] for n in own_forms(own, [(str(name or ""), [text for _page, text in pages]) for name, pages in files])}
    form = [part for part in context if part.get("filename") in names]
    return form if len(names) < len(files) and _asks_itself(form_question(form)) else context


def not_asked_in(context: list[dict[str, Any]], asked_in: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The line that says which files the question was NOT taken from, for the engineer; [] when every file was used."""
    used = {part.get("filename") for part in asked_in}
    left = list(dict.fromkeys(str(part.get("filename") or "a file") for part in context if part.get("filename") not in used))
    line = f"The question was taken from the contractor's form. Not used for the question: {', '.join(left)}."
    return [{"filename": "", "pages_read": 0, "page_count": None, "line": line}] if left else []


def _section_bodies(lines: list[str]) -> list[list[str]]:
    """Every request SECTION of a form's text (`form_question`'s reading, all of them, not only the first): a label standing alone
    ("Question", a heading naming the clarification) gives its lines up to the next section heading; a field with its text on the same
    line ("Question: ...") gives that text up to the next field or a blank line. A references block first is skipped."""
    out: list[list[str]] = []
    # where COMPANY's answer begins: its title with nothing asked under it before the next one. An answer the contractor quotes in the question does not end it
    titles = [n for n, line in enumerate(lines) if _ANSWER_LINE.match(line)]
    under = lambda n, after: itertools.takewhile(lambda line: not _SECTION_LABEL.match(line.strip()) and not _FIELD.match(line), lines[n + 1 : after])  # noqa: E731
    answers = {n for n, after in itertools.zip_longest(titles, titles[1:]) if after is None or not any(_asks_here(line) or _NUMBERED.match(line) for line in under(n, after))}
    i = 0
    while i < len(lines):
        line = lines[i]
        field = _FIELD.match(line)
        heading = i >= TITLE_LINES and len(line.split()) <= 6 and _SECTION_LABEL.match(line.strip())
        if field and field.group(2).lower() == "query" and not field.group("sep"):
            field = None
        if not field and not heading:
            i += 1
            continue
        rest = field.group("rest").strip() if field else ""
        body: list[str] = [rest] if rest else []
        j = i + 1
        while j < len(lines):
            following = lines[j]
            if rest and (_NEXT_FIELD.match(following) or not following.strip()):
                break
            if not rest and (_SECTION_END.match(following) or j in answers or (j > i + 1 and len(following.split()) <= 6
                                                              and _SECTION_LABEL.match(following.strip()))):
                break
            body.append(following)
            j += 1
        if not rest:
            filled = [n for n, b in enumerate(body) if b.strip()]
            if filled and _REFERENCES.match(body[filled[0]]):
                blank = next((n for n in range(filled[0] + 1, len(body)) if not body[n].strip()), None)
                body = body[blank:] if blank is not None else body
        if any(b.strip() for b in body):
            out.append(body)
        i = max(j, i + 1)
    return out


def _page_of(question: str, pages: list[tuple[Any, str]]) -> Any:
    """The page a request starts on: the first page holding its first words as printed (else the first page)."""
    head = " ".join(_squash(question).split()[:8])
    return next((p for p, text in pages if head and head in _squash(text)), pages[0][0] if pages else None)


#: The start of a line that goes on with the question before it ("If so, ...", "Otherwise ..."), never a request of its own.
_GOES_ON = re.compile(r"^\W*(?:if|otherwise|else|and|or|also|this|that|these|those|it|its|in (?:this|that|such) case|where|when|then|so)\b", re.IGNORECASE)


def _own_lines(lines: list[str]) -> list[str]:
    """The lines of a request section, with a mark before each unnumbered request that stands right under a numbered one ("2. ... ?" / "Can the lid ... ?"): no blank
    line parts them on the form, and the two were read as one request (23 Dec 2026)."""
    from .technical_query_items import _ITEM_START

    out: list[str] = []
    last, inside = "", False  # the line before; within a numbered item
    for n, line in enumerate(lines):
        said = line.strip()
        marked = bool(_ITEM_START.match(line))
        if inside and not marked and last.endswith("?") and re.match(r"[A-Z]", said) and not _GOES_ON.match(said):
            rest = []
            for following in lines[n:]:
                if not following.strip() or _ITEM_START.match(following):
                    break
                rest.append(following.strip())
            if "?" in " ".join(rest) and len(_WORDS.findall(" ".join(rest))) >= 4:
                line = f"- {said}"
        inside = marked or (inside and bool(said))
        last = said
        out.append(line)
    return out


def section_requests(context: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The requests of each attached form's request section(s), read by code over ALL the form's pages joined (a section that runs onto
    page 2 is read whole, without what the pages print at their head and foot): each numbered item as printed with every question that stands beside the list, else each
    asking paragraph. `{"question", "filename", "page"}`; every one
    stands on the form as printed. No model, nothing sent."""
    from .technical_query_items import _ITEM_START, items_of
    from .technical_query_wording import one_text

    out: list[dict[str, Any]] = []
    for filename, pages in _file_pages(context):
        bodies = _section_bodies(one_text([text for _p, text in pages]).splitlines())
        before = len(out)
        for body in bodies:
            text = _BROKEN_NUMBER.sub("", "\n".join(_own_lines(body)))
            found = items_of(text)
            if found:
                loose = ["\n".join(itertools.takewhile(lambda ln: not _ITEM_START.match(ln), p.splitlines())) for p in _BLANK.split(text)]  # a paragraph, or what stands above its first number
                found += [said for p in loose if p.strip()
                          and ((said := " ".join(p.split())).endswith("?") or (_PARTY_ASKS.search(_LEFT_TO_OTHERS.sub(" ", said)) and not _LEAD_IN.search(said)))]  # fmt: skip
            else:
                found = _asking_paragraphs(text)
            for q in found:
                if len(_WORDS.findall(q)) >= 4 and not hollow(q):
                    out.append({"question": _capped(q), "filename": filename, "page": _page_of(q, pages)})
        if len(out) == before:  # nothing on the form asks: then what the contractor intends is what COMPANY is to answer
            said = [" ".join(p.split()) for body in bodies for p in _BLANK.split("\n".join(_own_lines(body)))]
            out += [{"question": _capped(q), "filename": filename, "page": _page_of(q, pages)} for q in said if _INTENDS.search(q)]
    return out


def reading_notes(context: list[dict[str, Any]], proposals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Plain lines for the engineer when the proposed question was read from fewer pages of a form than ask something (a page with a
    question mark or a request section), or is short beside the form's request sections: `attachment_reading` entries, shown on the
    query. Code only; the boundary is the form's own pages."""
    out: list[dict[str, Any]] = []
    for filename, pages in _file_pages(context):
        used = sorted({p.get("page") for p in proposals if p.get("filename") == filename and p.get("page") is not None})
        asking = sorted({page for page, text in pages if "?" in text}
                        | {r["page"] for r in section_requests([{"filename": filename, "page": p, "text": t} for p, t in pages])
                           if r.get("page") is not None})  # fmt: skip
        missed = [p for p in asking if p not in used]
        name = filename or "the attached form"
        if missed and len(pages) > 1:
            also = ("page " if len(missed) == 1 else "pages ") + ", ".join(str(p) for p in missed)
            asks = "asks" if len(missed) == 1 else "ask"
            if used:
                read = f"page {used[0]} only" if len(used) == 1 else "pages " + ", ".join(str(p) for p in used)
                line = f"The question was read from {read} of {name}; {also} also {asks} something. Read the form before you reply."
            else:
                line = f"The question was not taken from {name}; its {also} {asks} something. Read the form before you reply."
            out.append({"filename": f"{name} (question)", "pages_read": 0, "page_count": None, "line": line})
            continue
        # a request wholly inside another is shown once, as the longer (`fold`): said and counted under the longer's file, so it is visible
        # (lead decision on #2329, round 5); two that are near-equal but neither inside the other are both shown, and said
        mine = [p for p in proposals if p.get("filename") == filename]
        joined = sum(int(p.get("joined") or 0) for p in fold(proposals) if p.get("filename") == filename)
        if joined:
            out.append({"filename": f"{name} (question)", "pages_read": 0, "page_count": None,
                        "line": f"Two readings of the same request were joined: {joined}."})
        keyed = [(_tokens(p.get("question")), p.get("page")) for p in mine if not p.get("lead")]
        found = [pg for i, (x, pg) in enumerate(keyed) for y, _q in keyed[i + 1:] if _near(x, y)]
        pairs = len(found)
        alike = sorted({str(pg) for pg in found if pg is not None})
        if pairs:
            out.append({"filename": f"{name} (question)", "pages_read": 0, "page_count": None,
                        "line": f"{'Two requests look' if pairs == 1 else f'{pairs} pairs of requests look'} alike in {name}"
                                + (f" (page {', '.join(alike)})" if alike else "") + ": both are kept. Read the form before you reply."})
        # a request of the form's request section that is not in the question shown (the list was full, or it could not be placed):
        # said, counted, with its page (review of #2329: an item lost was never said)
        keys = [_item_key(p.get("question")) for p in proposals if _item_key(p.get("question"))]
        section = section_requests([{"filename": filename, "page": p, "text": t} for p, t in pages])
        unplaced = [r for r in section if keys and not any(_item_key(r["question"]) in k or k in _item_key(r["question"])
                                                             for k in keys if len(k) >= _CONTAINED_MIN)]  # fmt: skip
        if keys and unplaced:
            where = sorted({str(r.get("page")) for r in unplaced if r.get("page") is not None})
            n = len(unplaced)
            out.append({"filename": f"{name} (question)", "pages_read": 0, "page_count": None,
                        "line": f"{n} request{'s' if n != 1 else ''} of the request section of {name} "
                                f"{'is' if n == 1 else 'are'} not in the question shown"
                                + (f" (page {', '.join(where)})" if where else "") + ". Read the form before you reply."})
            continue
        asked =sum(len(_WORDS.findall(" ".join(b))) for b in _section_bodies("\n".join(t for _p, t in pages).splitlines()))
        given = sum(len(_WORDS.findall(str(p.get("question") or ""))) for p in proposals if p.get("filename") == filename)
        if asked >= 40 and given * 4 < asked:
            out.append({"filename": f"{name} (question)", "pages_read": 0, "page_count": None,
                        "line": f"The question shown is short beside the request section of {name} ({given} of its {asked} words). "
                                "Read the form before you reply."})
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
#: The line on which the answer begins, its words beside the title or under it: "COMPANY Response: ...", "Response by COMPANY:", "Company Comments".
_ANSWER_LINE = re.compile(r"^\s*(?:(?:company(?:['\u2019]?s)?\s+)(?:answer|reply|response|comments?|evaluation|resolution)\b(?:\s+(?:of|and|to|/)\b[^.;?:]{0,60})?|(?:answer|reply|response|comments?)\s+by\s+(?:the\s+)?company\b|(?:answer|reply|response))\s*(?:\([^()]{0,60}\)\s*)?(?::|$)", re.IGNORECASE)
_NUMBERED = re.compile(r"^\s*\(?(?:\d{1,2}|[a-z])[.)]\s", re.IGNORECASE)
#: What the contractor means to do, put to COMPANY without a word that asks.
_INTENDS = re.compile(r"\b(?:contractor|we)\b[^.;?]{0,40}\b(?:intends?|plans?)\s+to\b", re.IGNORECASE)
#: The form's foot on a line of its own: only the words of a sign-off table ("Prepared Revised", "Approved by:"), never a sentence.
_FOOT = re.compile(
    r"^[\W_]*(?:prepared|revised|originator|originated|signature|signed|distribution|approved|reviewed|checked|issued|response)"
    r"(?:[\W_]+(?:by|and|date|name|position|title|rev|no|prepared|revised|originator|signature|signed|approved|reviewed|checked|issued))*[\W_]*$",
    re.IGNORECASE,
)
#: The head of COMPANY's own box of the form: a line that is only this (three words at most), or one printed in capitals.
_COMPANY_BOX = re.compile(r"^[\W_]*company(?:['\u2019]s)?\s+(?:evaluation|resolution|response|reply|answer)\b", re.IGNORECASE)


def foot(line: str) -> bool:
    if len(line) > 140:
        return False
    first = next((c for c in line if c.isalpha()), "")
    label = first.isupper() and not line.rstrip().endswith((".", ";", ",", "?"))  # never the wrapped end of a sentence ("... reviewed and approved.")
    return (label and bool(_FOOT.match(line))) or (bool(_COMPANY_BOX.match(line)) and (line.isupper() or len(line.split()) <= 3))


#: A question or a request in a field's text.
_REQUEST = re.compile(
    r"\?|\b(confirm|clarify|clarification|advise|approve|approval|accept|acceptable|propose|proposed|request|requested|provide|please|"
    r"kindly|whether|allow|permit|agree|consider|review|instruct|instruction|require|required|need|needs|can|could|may|shall)\b",
    re.IGNORECASE,
)
#: The form's own title: its "Subject:" field with the lines it wraps onto (`form_subject` reads them one by one).
_FORM_SUBJECT = re.compile(r"(?:^|\n|\|)[ \t]*subject[ \t]*[:|\-\u2013][ \t]*(?:\n(?![^\n:]{1,40}:))?(?P<said>[^\n]{1,300}(?:\n[^\n]{1,300}){0,2})", re.IGNORECASE)
_SUBJECT_ENDS = re.compile(
    r"\b(?:contract|project|document|doc|reference|ref)[ \t]*(?:no\b\.?|number\b|:|#)|\b(?:date|rev|revision|page|discipline)[ \t]*:"
    r"|\|", re.IGNORECASE)  # fmt: skip
#: What stands before the title: the discipline letters with GEN or DOC, and a document's own code (four parts or more joined by hyphens, a
#: digit among them). Nothing is cut out of the title itself: a material, a standard's number or a tag is part of what it says.
_TITLE_HEAD = re.compile(r"^(?:(?:[A-Z]{2,3}_(?:GEN|DOC)[-_ ]+|(?:GEN|DOC)[-_]+))?(?:(?:[A-Z]{2,3}_)?(?=[A-Z0-9-]*\d)[A-Z0-9]{1,12}(?:-[A-Z0-9]{1,12}){3,8}(?![A-Za-z0-9-])[-_ :]*)?")
_WRAP_ENDS = re.compile(r"^\s*(?:\(?\d{1,2}[.)]|[-\u2022\u2610\u2611\u2612]|(?:the\s+)?(?:contractor|company)\b|please\b|kindly\b|we\b|references?\b|[^\W\d][^:]{0,40}:)|[.?]\s*$",
                        re.IGNORECASE)  # fmt: skip
_SAYS_NOTHING = re.compile(r"[\s\u2013-]+(?:clarifications?|query|queries)\s*$", re.IGNORECASE)
MAX_SUBJECT = 200


def form_subject(context: list[dict[str, Any]]) -> str:
    """The title the attached form gives its query ("Subject: ..." on its first page), or "" when it has none that says something. A form
    that carries a query's number is read before any other attachment."""
    from .technical_query_about import a_file_name, only_a_number
    from .technical_query_items import cut_whole_words
    from .technical_query_subject import REF

    firsts = ["\n".join(text for _page, text in pages[:1]) for _filename, pages in _file_pages(context)]
    for page in sorted(firsts, key=lambda text: not REF.search(text)):
        for found in _FORM_SUBJECT.finditer(page):
            first, *wrapped = found.group("said").split("\n")
            lines = [first]
            for line in wrapped:
                if not line.strip() or _WRAP_ENDS.search(line) or _FIELD.match(line) or _NEXT_FIELD.match(line) or _SECTION_LABEL.match(line.strip()):
                    break
                lines.append(line)
            said = _SUBJECT_ENDS.split("\n".join(lines), maxsplit=1)[0]
            if number := REF.search(said):  # the form's own number stands before or after its title
                before, after = said[: number.start()], said[number.end() :]
                said = before if len(re.findall(r"[^\W\d_]{4,}", before)) >= 2 else after
            said = _TITLE_HEAD.sub("", " ".join(said.split()))
            said = _SAYS_NOTHING.sub("", said.replace("_", " ")).strip(" -\u2013:;.")
            if re.search(r"[^\W\d_]{4}", said) and not only_a_number(said) and not a_file_name(said):
                return cut_whole_words(said, MAX_SUBJECT, "")
    return ""


def topic(title: str | None, context: list[dict[str, Any]]) -> str | None:
    """What the proposed question says it is about: the query's own title, or the form's when that is only a number or a file's name."""
    from .technical_query_about import a_file_name, only_a_number

    return (form_subject(context) or title) if only_a_number(title) or a_file_name(title) else title


MAX_FIELD = 4000  # 1,200 cut the contractor's actual request, which often stands last (live read, 23 Dec 2026)
CUT = "… The rest of the question is in the email files."


def form_question(context: list[dict[str, Any]]) -> str:
    """The text of the attached form's own question field, as printed (the first one found), or "" when the form has none. A label with
    its text on the same line ("Question: ...") gives that text up to the next field or a blank line; a label standing ALONE (a section
    heading, "Question") gives its whole section, blank lines included, up to the next section heading (lead-4, 26 Nov 2026: the real
    forms hold a section of numbered requests with no question mark). Longer than MAX_FIELD: cut with a visible mark. Used when the model
    proposed no question and the mail itself asks nothing: the question is never taken from the mail's introduction."""
    # the pages of one form are read JOINED, in order: a question section running onto page 2 is read whole (live read, 22 Dec 2026)
    for _filename, pages in _file_pages(context):
        lines = "\n".join(text for _page, text in pages).splitlines()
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
                if not rest and (_SECTION_END.match(following) or foot(following)):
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
