"""A technical query arrives READY: what the contractor asks, what the contract and standards say, and a proposed reply are made by the
system with no click in the middle (owner, 26 Nov 2026 21:29 and 21:36: "if I have to open the email and check, then what is the point of
telling the app to do that"). One human step stays, at the end: the approval (and sending stays off).

- The wording the system works from (`working`): an engineer's confirmed question, else an engineer's own saved wording, else the system's
  proposal. Confirming is an approval flag; it is never needed before evidence or a draft.
- After the evidence is prepared (the evidence job), the LOCAL model writes a draft from the passages (`write_draft`). Passages an engineer
  kept come first; when none is kept, the passages the system found for this wording may be cited, and the draft says so in one line.
  Nothing is approved or sent by this: approval still needs every found passage kept or rejected and a kept, current citation.
- Changing the wording (`edit`, or confirming another one) queues the same job again (`refresh`), so evidence and draft never stay behind
  the question; `ready` tells the screen what is there and whether it was made for the current wording.
- Claude is never used by the automatic draft. A Claude draft is asked for on the query page (api/technical_queries.py), with its
  consent record; through the connected Claude app with nothing ticked it reads `app_passages` (owner, #1584, 1 Dec 2026).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any

from . import technical_query_reply_checks as RC
from .db import connect

log = logging.getLogger(__name__)

#: `query_drafts.prompt_version` of a draft the system wrote by itself after preparing the evidence. 2 = the query-reply prompt (no
#: "Yes." / "No." opening; each numbered request answered, or "Not found in the documents searched") and the relevance floor; a query whose
#: latest draft is an older system draft, with no decision on it, is drafted again at the next start (builder C's walk, 26 Nov 2026).
SYSTEM_DRAFT = "system-draft-3"
#: A passage the SYSTEM found is a draft's source only at or above this reranker score: the answer lane's own calibration (answer.py:
#: answerable questions -1.19 .. 7.36, plausible but wrong -10.32 .. -4.73). Measured on a copy of live (32 drafts): 29 of 82 cited
#: passages were below it; with it, 23 of 32 queries keep a source (median 7). A passage an engineer KEPT always counts.
RELEVANCE_FLOOR = -1.19
#: The passages a system draft is written from when no engineer has kept one: the best found for this wording.
MAX_DRAFT_PASSAGES = 8  # = answer.QUERY_REPLY_PASSAGES: what the local draft can read
#: Of those, at most this many earlier COMPANY replies (technical_query_rulings), placed first among the finds.
RULING_PASSAGES = 3
#: For the connected Claude app: this many, the ones past RULING_PASSAGES in places of their OWN on top of the budget (each is a few
#: sentences), so an earlier reply never takes the place of a contract passage (22 Dec 2026).
APP_RULING_PASSAGES = 8
#: The states in which the wording may change and evidence and draft refresh (as `technical_queries.prepare_evidence` accepts); a query
#: awaiting review on a MODEL-written draft is refreshed too (its draft is replaced by a new version), never one on an engineer's own draft.
PREPARABLE = ("received", "triage", "drafting", "changes_requested")

NO_QUESTION = "no question was found to answer: write it in the question box and the draft follows"
NO_PASSAGE = "no source was found in the documents you can open"
TOO_WEAK = "no source answers the question closely enough. Keep a source by hand, then press Write the reply again (under Redo)"
MODEL_DOWN = "the AI on this computer did not answer. Once it is back, press Write the reply again (under Redo)"
OUTSIDE = "the reply used sources outside this query, so it was not kept"
TYPED_KEPT = "an engineer's own reply is kept. Press Write the reply again (under Redo) for a new one"
FOUND_NOT_KEPT = (
    "The AI wrote this reply from the sources it found. Nobody has kept them yet."
)


def key(text: str | None) -> str | None:
    """A short fingerprint of a wording (which wording found a passage, which one a draft answers)."""
    text = (text or "").strip()
    return hashlib.sha256(text.encode()).hexdigest()[:16] if text else None


def working(item: dict[str, Any]) -> tuple[str, str]:
    """(the wording the system works from, where it comes from: confirmed, edited, proposed or none)."""
    for column, source in (
        ("confirmed_question", "confirmed"),
        ("edited_question", "edited"),
        ("proposed_question", "proposed"),
    ):
        text = (item.get(column) or "").strip()
        if text:
            return text, source
    return "", "none"


def _held_out(item: dict[str, Any] | None = None) -> frozenset[str]:
    """Held-out numbers (strict benchmark) and, in a benchmark, this query's own answer and every COMPANY reply not dated before it
    (`correspondence_store.benchmark_out_ids`)."""
    from . import correspondence_store
    from .db import connect

    conn = connect()
    item = item or {}
    out = correspondence_store.benchmark_out_ids(conn, item.get("ref_key"), item.get("ref_type"), item.get("ref_number"))
    return correspondence_store.held_out_ids(conn) | out


def draft_passages(
    item: dict[str, Any],
    allowed,
    attachment_documents,
    *,
    unrestricted: bool = False,
    limit: int | None = None,
    replies: int = RULING_PASSAGES,
) -> list[dict[str, Any]]:
    """The passages a draft is written from: the kept, current ones the caller may read FIRST, then the best the system found FOR THE
    CURRENT WORDING that are close enough (RELEVANCE_FLOOR) and not rejected, up to MAX_DRAFT_PASSAGES in all (every kept one stays,
    however many). Keeping one good source never narrows the draft to it alone (F's walk, 26 Nov 2026); rejecting the others ("keep the
    sources the draft cites, reject the others") leaves exactly the kept set. A contractor's own attachment is never one; nor is a
    superseded source."""
    question, _source = working(item)
    readable = _readable(item, allowed, attachment_documents, unrestricted)
    kept = [
        e
        for e in readable
        if e["evidence_state"] == "verified" and e["supersession_state"] == "current"
    ]
    # a found passage must also bear on the question by its words (`technical_query_relevance`): the search lists every part's best
    # passage, so a part with nothing on the subject padded the draft's sources and the AI cited them (live read, 16 Dec 2026); the
    # ones left out are counted and marked on the page (`off_subject`), never hidden
    named = named_documents(item, allowed, attachment_documents, unrestricted)
    found = _given(item, question, readable, named)[0]
    if not kept:  # nothing kept yet: a kept passage of an unconfirmed source still counts, as before
        kept = [
            e
            for e in readable
            if e["evidence_state"] == "verified"
            and e["supersession_state"] != "superseded"
        ]
    # an earlier COMPANY reply found for this wording (technical_query_rulings: named by the request, or on the same subject) comes
    # first among the finds, so the draft can say whether an earlier ruling applies; at most RULING_PASSAGES, the rest stay for sources
    # (which rows are earlier replies, and their signing, read NOW: never from the place stored with the row; review A of #2268)
    from .technical_query_revisions import ranked, standings
    from .technical_query_rulings import is_ruling_row, placed, ruling_docs

    with connect() as conn:
        docs = ruling_docs(conn)
        # two revisions of one contract part both held (live read of 22 Dec 2026): the newest first, an older one after the rest and
        # marked; the comparison is among the documents the caller may read (stored revision facts only, never a guess)
        standing = standings(conn, set(allowed or ()) | {str(e["document_id"]) for e in readable})
    found = ranked(found, standing)
    kept = ranked(kept, standing)
    # each earlier reply once, its first (best-placed) passage: the same reply found for two items, or by the subject search and by
    # its number, never takes two of the RULING_PASSAGES places (review B of #2268); its other passages stay among the rest
    rulings: list[dict[str, Any]] = []
    for e in found:
        if is_ruling_row(e, docs) and all(r["document_id"] != e["document_id"] for r in rulings):
            rulings.append(e)
    first = {r["document_id"] for r in rulings[:RULING_PASSAGES]}
    rulings = rulings[:replies]
    extra = max(0, len(rulings) - RULING_PASSAGES)
    taken = {id(e) for e in rulings}
    # the documents the query itself names by number (technical_query_named): right after the earlier rulings, at most MAX_DRAFT
    from .technical_query_named import MAX_DRAFT

    by_number = [e for e in found if id(e) not in taken and e["document_id"] in named][:MAX_DRAFT]
    taken |= {id(e) for e in by_number}
    # an earlier reply past the first ones never comes back among the contract passages, whatever its score
    rest = [e for e in found if id(e) not in taken and (e["document_id"] in first or not is_ruling_row(e, docs))]
    picked = kept + (rulings + by_number + by_item(rest))[: max(0, (limit or MAX_DRAFT_PASSAGES) + extra - len(kept))]
    return [placed(e, docs) for e in picked]


def _given(item: dict[str, Any], question: str, rows: list[dict[str, Any]],
           named: dict[str, str] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:  # fmt: skip
    """(the found passages for this wording above the reranker floor that bear on the question, those that do not). A passage of a
    document the query itself names by number (`named`, technical_query_named) is always given, first, as a clause the form cites."""
    from .technical_query_relevance import on_topic

    named = named or {}
    current = [
        e for e in rows
        if e["evidence_state"] == "proposed" and e["supersession_state"] != "superseded" and e.get("found_for") == key(question)
    ]  # fmt: skip
    by_number = [e for e in current if e["document_id"] in named]
    found = [e for e in current if e["document_id"] not in named and close_enough(e)]
    given = by_number + on_topic(question, str(item.get("title_short") or item.get("subject") or ""), found)
    taken = {id(e) for e in given}
    return given, [e for e in found if id(e) not in taken]


def named_documents(item: dict[str, Any], allowed, attachment_documents, unrestricted: bool = False) -> dict[str, str]:
    """{document id: number} of the held documents the query names that the caller may read (technical_query_named); {} when that
    cannot be read (logged by its class: the draft then rests on the search alone, as before)."""
    from . import technical_query_named

    try:
        with connect() as conn:
            return technical_query_named.readable_named(conn, item, allowed, attachment_documents, unrestricted=unrestricted)
    except Exception as exc:  # noqa: BLE001 - a help for the draft, never a reason to lose it
        log.info("technical query: the documents the query names were not read (%s)", type(exc).__name__)
        return {}


def _readable(item: dict[str, Any], allowed, attachment_documents, unrestricted: bool) -> list[dict[str, Any]]:
    """The query's evidence rows a draft for this caller may rest on: never a query's own attachment, never a held-out one (benchmarks:
    the query's own answer, even unrestricted), and only documents the caller may read. ONE home for the draft and its disclosure."""
    held = _held_out(item)
    try:  # an earlier reply to THIS query's own number is its history, never support (technical_query_rulings.same_query_reply_ids)
        from .technical_query_rulings import same_query_reply_ids

        with connect() as conn:
            held = held | same_query_reply_ids(conn, item)
    except Exception as exc:  # noqa: BLE001 - a fault here never stops a draft; logged by its class
        log.info("technical query: same-query replies not checked (%s)", type(exc).__name__)
    return [
        e for e in item.get("evidence", [])
        if e["document_id"] not in attachment_documents and e["document_id"] not in held
        and (unrestricted or e["document_id"] in allowed)
    ]  # fmt: skip


#: Said on the query and in its team Word file when found passages were not given to the draft (`annotate_off_subject`). Its count is
#: over the found sources THIS person can see (the boundary is in the sentence).
OFF_SUBJECT_MARK = (
    "{n} of the {m} found sources you can see {were} not given to the draft (not on the question's subject, by a word check). "
    "{They} {are} still listed under the sources, marked \u201cnot given to the draft\u201d; keep one by hand to use it."
)


def off_subject(item: dict[str, Any], allowed, attachment_documents, *, unrestricted: bool = False) -> tuple[list[dict[str, Any]], int]:
    """(the found passages for the current wording that `draft_passages` leaves out because they do not bear on the question, how many
    found passages for the current wording it judged). The same function and inputs as the draft: `_readable`, then `_given`."""
    question, _source = working(item)
    if not question:
        return [], 0
    named = named_documents(item, allowed, attachment_documents, unrestricted)
    given, left = _given(item, question, _readable(item, allowed, attachment_documents, unrestricted), named)
    return left, len(given) + len(left)


def annotate_off_subject(item: dict[str, Any], allowed, attachment_documents, *, unrestricted: bool = False) -> dict[str, Any]:
    """The item with each evidence row marked `not_given_to_draft` (True only for a row the draft is not given for its words) and, when
    any is, the count sentence among its `ready` marks and as `off_subject_mark` (the Word file prints it). Call it on the item AFTER
    the rows this person may not see were taken out."""
    left, judged = off_subject(item, allowed, attachment_documents, unrestricted=unrestricted)
    ids = {e["id"] for e in left}
    # why a source is there, in one line on the page: the query names its document by this number (technical_query_named)
    named = named_documents(item, allowed, attachment_documents, unrestricted) if item.get("evidence") else {}
    evidence = [{**e, "not_given_to_draft": e["id"] in ids, "named_number": named.get(e["document_id"])} for e in item.get("evidence") or []]
    out = {**item, "evidence": evidence, "off_subject_mark": None}
    if ids:
        one = len(ids) == 1
        mark = OFF_SUBJECT_MARK.format(n=len(ids), m=judged, were="was" if one else "were", They="It" if one else "They",
                                       are="is" if one else "are")
        ready = dict(item.get("ready") or {})
        ready["marks"] = [*(ready.get("marks") or []), mark]
        out.update(off_subject_mark=mark, ready=ready)
    return out


def app_passages(
    item: dict[str, Any], allowed, attachment_documents
) -> list[dict[str, Any]]:
    """The passages the connected Claude app drafts from when no engineer chose any (owner and planner, 1 Dec 2026, goal-first
    direction: no mandatory manual source selection; adaptive evidence by the task's size; owner, #1584, 1 Dec 2026 21:43 PKT: "Claude
    through MCP ... may use every project document held in the library ... Not only contracts and standards"): the same selection as
    the local draft (kept first, then the best found FOR THE CURRENT WORDING above the relevance floor, item by item; never an attached
    file of any query, never a superseded revision, never a document the caller may not read), up to `app_budget` passages. Every one
    is still asked of the send gate inside the app's request, and recorded before anything is sent."""
    return draft_passages(item, allowed, attachment_documents, limit=app_budget(item), replies=APP_RULING_PASSAGES)


def app_budget(item: dict[str, Any]) -> int:
    """How many passages a Claude-app reply may read: 6 per requested item plus 4 for the whole request, at least the local 8, at most
    the app's ceiling (`claude_app_context_passages`). One item gets 10; a form of 8 items gets 30."""
    from .config import settings

    question, _source = working(item)
    items = max(1, len(items_of_question(question) or []))
    return max(
        MAX_DRAFT_PASSAGES,
        min(int(settings.claude_app_context_passages), 6 * items + 4),
    )


def by_item(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The finds in turns, ITEM BY ITEM (each numbered item's best, then each one's second best ...), then the whole request's own finds:
    so every item of a long request reaches the draft (technical_query_items). Finds with no item keep their order."""
    groups: dict[int, list[dict[str, Any]]] = {}
    rest = []
    for e in found:
        if e.get("item_no"):
            groups.setdefault(int(e["item_no"]), []).append(e)
        else:
            rest.append(e)
    turns = []
    depth = max((len(g) for g in groups.values()), default=0)
    for r in range(depth):
        turns += [groups[n][r] for n in sorted(groups) if r < len(groups[n])]
    return turns + rest


def close_enough(row: dict[str, Any]) -> bool:
    """A system-found passage scores at or above RELEVANCE_FLOOR (a passage with no score, a clause the form itself cites, counts)."""
    score = row.get("rank_score")
    return score is None or float(score) >= RELEVANCE_FLOOR


def none_usable_note(item: dict[str, Any]) -> str:
    """Why no passage can carry a draft: nothing was found, or what was found is too far from the question."""
    question, _source = working(item)
    found = any(e.get("found_for") == key(question) for e in item.get("evidence", []))
    return TOO_WEAK if question and found else NO_PASSAGE


def citations_of(
    result: dict[str, Any], passages: list[dict[str, Any]]
) -> list[dict[str, Any]] | None:
    """The draft's citations as evidence rows of the query (label, evidence id, document, page, quote), or None when one cited passage is
    not one of `passages` (the draft is then not kept). One home for the generate-draft route and the system draft."""
    from .technical_queries import pages_words

    shown = result.get("passages") or []
    cited = result.get("cited") or []
    out = []
    for index in cited:
        if not isinstance(index, int) or index < 1 or index > len(shown):
            return None
        passage = shown[index - 1]
        text = passage.get("text") or ""
        # the source whose words the passage IS (a table row's old copy of one cell stands inside the whole row), or whose start it is
        # (a passage shortened to fit), before one that only stands in it
        match = next(
            (
                e for same in (lambda q: q == text, lambda q: len(text) >= 60 and q.startswith(text), lambda q: q in text)
                for e in passages
                if e["document_id"] == passage.get("document_id") and e["page_start"] is not None
                and passage.get("page_start") is not None and e["page_start"] <= passage.get("page_end", 0)
                and e["page_end"] >= passage["page_start"] and same(e["exact_quote"])
            ),
            None,
        )  # fmt: skip
        if match is None:
            return None
        first = match.get("quote_page_start") or match["page_start"]  # the pages the quote check matched (technical_queries.quote_span)
        last = match.get("quote_page_end") or match.get("page_end") or first
        out.append({"label": f"S{index}", "evidence_id": match["id"], "document_id": match["document_id"], "page": first,
                    "page_end": last, "pages": pages_words(first, last),
                    "exact_quote": match["exact_quote"],
                    **({"evidence_kind": match["evidence_kind"], "ai_reading": True} if match.get("evidence_kind") else {}),
                    })  # fmt: skip
    if not cited and not result.get("not_found"):
        return None
    return out


#: A phrase the draft puts in quotation marks (straight or curly double quotes), at least this many characters.
_QUOTED = re.compile(r'["\u201c]([^"\u201c\u201d\n]{4,}?)["\u201d]')
#: A short word in quotation marks ("No"): its closing mark never opens the next quote. After a digit the mark is an inch sign and opens nothing.
_SHORT_WORD = re.compile(r'(?<!\d)["\u201c]([^\W\d_]{1,3})["\u201d]')


def _quoted(line: str) -> list[re.Match]:
    """The quoted phrases of a line of four characters or more, each where it stands."""
    if re.search(r"\d[\"\u201d]", line):  # an inch sign may stand in it: every reading counts, so that no quote behind it is missed
        found = {m.span(): m for text in (line, _SHORT_WORD.sub(r" \1 ", line)) for m in _QUOTED.finditer(text)}
        return [m for _span, m in sorted(found.items()) if m.group(1).strip()]
    return [m for m in _QUOTED.finditer(_SHORT_WORD.sub(r" \1 ", line)) if m.group(1).strip()]


#: The app's own fixed sentences, which a note may suggest for the letter: nobody's quotation.
_OWN_SENTENCES = "This reply does not decide cost or time. This reply does not decide cost. This reply does not decide time."
_LABEL = re.compile(r"\[S(\d+)")
FALSE_QUOTE = (
    "the draft put quotation marks round words that its cited source does not contain, so it is not shown: "
    "press Write the reply again (under Redo), or write the reply yourself"
)
FALSE_QUOTE_MARK = "A quote in this reply is not in its source."
#: The faults a draft is kept with, labelled, once its one retry did no better (owner, 6 Dec 2026, goals first: a rule labels a
#: result, never hides it). The first person stays a hold at approval (`technical_query_reply_checks.stored_first_person`); a source
#: number it was not given is taken out of the text and said; a bare "Yes" / "No" is said beside the reply. The engineer decides.
LABELLED_FAULTS = (FALSE_QUOTE, RC.FIRST_PERSON_NOTE, RC.UNKNOWN_SOURCE_NOTE, RC.BARE_NOTE)
#: Put in place of a source number the AI was not given, so the claim it marked can be found (as QUOTE_LABEL marks a false quote).
SOURCE_LABEL = "(source not given to the AI - to be checked)"
UNKNOWN_SOURCE_MARK = (
    "The AI named unknown sources ({tags}). Add the real source, then delete the label."
)
BARE_MARK = (
    "A question has only \u201cYes\u201d or \u201cNo\u201d. Add the clause or document, then approve."
)
#: Said when approval is refused (`approval_hold`), in plain words.
SOURCE_HOLD = (
    "A sentence has the \u201csource not given\u201d label. Add its source, delete the label."
)
BARE_HOLD = (
    "A question has only \u201cYes\u201d or \u201cNo\u201d. Add the clause or document."
)
#: The starts of marks written before 8 Dec 2026 (WORDS.md rewrite): replies drafted then keep these in the database, so they still show.
_OLD_MARK_STARTS = (
    "The AI also gave advice.", "The AI also wrote about cost or schedule", "A COMPANY position in this reply cites no source.",
    "Sentences of the AI's reply were removed", "A conclusion in this reply cites no source", "The AI ran out of room",
    "The reply's last line ends mid-sentence", "The AI could not show where", "The AI named source number(s) it was not given",
    "A request is answered with only", "A question is answered with only", "The AI named sources it was not given",
)  # fmt: skip
#: Every start a stored 'source not given' mark has had (the one the holds read): old wording first.
_UNKNOWN_SOURCE_STARTS = (
    "The AI named source number(s) it was not given", "The AI named sources it was not given", UNKNOWN_SOURCE_MARK.split("{tags}")[0],
)
_TAG = re.compile(r"\[S(\d{1,4})[^\]\n]{0,80}\]")
#: SOURCE_LABEL as a person may retype it when pasting the reply back: any case, any spacing, any dash.
_SOURCE_LABEL_LOOSE = re.compile(r"\(\s*source\s+not\s+given\s+to\s+the\s+AI\s*[-\u2010-\u2015\u2212]+\s*to\s+be\s+checked\s*\)", re.I)


def label_tags(answer: str, numbers: list[int]) -> str:
    """The reply with each source mark of `numbers` (each "[Sn...]" whole) replaced by SOURCE_LABEL; nothing else changes."""
    drop = set(numbers)
    return _TAG.sub(lambda m: SOURCE_LABEL if int(m.group(1)) in drop else m.group(0), answer or "")


#: A reply of the older AI on this computer while Claude writes the replies (owner's list, 23 Dec 2026: 49 of them stood one press away
#: from approval, one against COMPANY's signed answer, and none carried a mark).
LOCAL_HOLD = "This is an old reply by the AI on this computer. Write it again with Claude, or write it yourself, before you approve."


def approval_hold(draft: dict[str, Any] | None) -> str | None:
    """Why a draft may not be approved yet, in plain words, or None: it still holds SOURCE_LABEL (whoever is named as its writer), an
    AI draft still carries the mark of a source number it was not given, or an AI draft answers a request with a bare "Yes" / "No" (an engineer's own reply is only marked)."""
    if not draft:
        return None
    answer = draft.get("answer") or ""
    if _SOURCE_LABEL_LOOSE.search(answer) or (draft.get("model") and _stored_has(draft, _UNKNOWN_SOURCE_STARTS)):
        return SOURCE_HOLD
    if draft.get("model") and RC.bare_answer(answer):  # an engineer's own (or edited) reply is a human decision: marked, never held
        return BARE_HOLD
    if (draft.get("model") or "").strip() and "claude" not in draft["model"].lower():
        from . import technical_query_app_draft

        return LOCAL_HOLD if technical_query_app_draft.claude_only() else None  # with the Claude app off, its replies are the replies
    return None


def _stored_has(draft: dict[str, Any], start: str | tuple[str, ...]) -> bool:
    try:
        stored = json.loads(draft.get("unresolved_json") or "[]")
    except (TypeError, ValueError):
        return False
    return any(isinstance(m, str) and m.startswith(start) for m in stored or [])


#: How many more times the automatic draft is written when its fault is one a reply is never shown with: a false quote, the first
#: person, a source it was not given (the model varies from run to run).
FALSE_QUOTE_RETRIES = 1


def _found_in(quote: str, source: str, *, exact: bool = True) -> bool:
    """The quoted words are in `source`: the answer lane's own claim check for three words or more (word boundaries, the closed
    normalisation list); for a shorter quote, the same normalisation and whole words."""
    from .model_evidence import MIN_CLAIM_QUOTE_WORDS, _collapse, claim_quote_verified

    if exact and len(quote.split()) >= MIN_CLAIM_QUOTE_WORDS:
        return claim_quote_verified(quote, source)
    needle = re.escape(_collapse(quote).casefold())
    return (
        bool(needle)
        and re.search(rf"(?<!\w){needle}(?!\w)", _collapse(source).casefold())
        is not None
    )


def _sentence_spans(line: str) -> list[tuple[int, int]]:
    """Where each sentence of one line starts and ends (the answer lane's own split, `answer._segments`); a piece that is only citation
    marks belongs to the sentence before it, as the quote check reads it (`answer._join_stranded_citations`)."""
    from .answer import _ONLY_CITATIONS_PUNCT, _segments

    spans: list[tuple[int, int]] = []
    cursor = 0
    for piece in _segments(line):
        at = line.find(piece, cursor) if piece else -1
        if at < 0:
            continue
        end = at + len(piece)
        if spans and _ONLY_CITATIONS_PUNCT.match(piece):
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((at, end))
        cursor = end
    return spans or [(0, len(line))]


def _quote_checks(line: str, sources: dict[int, str], question: str = "") -> list[tuple[bool, int]]:
    """For each quoted phrase of one line: (is it in the passage it is credited to, where the sentence holding it ends). A quote is
    credited by the [Sn] of its OWN sentence (the sentences it spans), checked against exactly those passages; a sentence that cites
    none may quote only the contractor's own question or a cited passage (scorer, 16 Dec 2026: a citation of ANOTHER sentence on the
    same line held a quote of the contractor's words, and the label went to the line's last sentence, often a correct one)."""
    found = _quoted(line)
    if not found:
        return []
    spans = _sentence_spans(line)

    def at(pos: int) -> int:
        return next((k for k, (a, b) in enumerate(spans) if a <= pos < b), len(spans) - 1)

    out = []
    for m in found:
        first, last = at(m.start()), at(max(m.end() - 1, m.start()))
        own = line[spans[first][0]: spans[last][1]]
        q = m.group(1).strip()
        labels = [int(n) for n in _LABEL.findall(own)]
        if labels:  # credited: exactly in the cited passages (the answer lane's own claim rule)
            ok = any(_found_in(q, sources.get(n, "")) for n in labels)
        else:  # not credited: a cited passage, or the contractor's own words (any case: the model re-types them)
            ok = any(_found_in(q, t) for t in sources.values() if t) or (bool(question) and _found_in(q, question, exact=False))
        out.append((ok, spans[last][1]))
    return out


def _line_quotes(line: str, sources: dict[int, str], question: str = "") -> list[bool]:
    """For each quoted phrase of one line of a draft: is it in the passage its own sentence credits (`_quote_checks`)?"""
    return [ok for ok, _end in _quote_checks(line, sources, question)]


def unsupported_quotes(answer: str, sources: dict[int, str], question: str = "") -> int:
    """How many quoted phrases of a draft are NOT in the passage they are credited to (owner, 26 Nov 2026, on a live draft: "it must
    check a quoted phrase against the cited SOURCE passage, not against anything on the page")."""
    return sum(_line_quotes(line, sources, question).count(False) for line in (answer or "").splitlines())


#: Written at the end of each point of a kept draft whose quoted words are not in their source (owner, 6 Dec 2026, goals first: the
#: quote check labels a point, never refuses the whole draft). No quotation mark in it (it is never a quote itself), and no "not found"
#: (the conclusion check reads "not found" as a disclosure and would stop marking an unsourced conclusion on that point).
QUOTE_LABEL = "(quote not in the source - to be checked)"
QUOTE_CHECK_MARK_HEAD = "Quote check: "


def label_false_quotes(answer: str, sources: dict[int, str], question: str = "") -> tuple[str, dict[str, int]]:
    """The draft with QUOTE_LABEL at the end of each line holding a quote that is not in its source (every other line as written), and
    the counts: points of the reply, quotes, found, not found."""
    # The SAME line split as `unsupported_quotes` (`splitlines`: form feed, \r, \v, \x85, line/paragraph separators too), each line's
    # own break kept: a split that saw fewer lines let a false quote share a line with another citation and pass unlabelled (review B
    # of #2231).
    parts = (answer or "").splitlines(keepends=True)
    found = not_found = 0
    for i, part in enumerate(parts):
        line = part.splitlines()[0] if part.splitlines() else ""
        brk = part[len(line):]
        checks = _quote_checks(line, sources, question)
        found += sum(1 for ok, _ in checks if ok)
        not_found += sum(1 for ok, _ in checks if not ok)
        # the label stands right after the SENTENCE whose quote failed (a line is often a paragraph of several sentences), never on another
        for end in sorted({end for ok, end in checks if not ok}, reverse=True):
            head, tail = line[:end].rstrip(), line[end:]
            if head.endswith(QUOTE_LABEL) or tail.lstrip().startswith(QUOTE_LABEL):
                continue
            line = f"{head} {QUOTE_LABEL}{tail}" if tail.strip() else f"{head} {QUOTE_LABEL}"
        parts[i] = f"{line}{brk}"
    labelled = "".join(parts)
    return labelled, {"points": len(RC._points(labelled)), "quotes": found + not_found, "found": found, "not_found": not_found}


def label_reply_quotes(reply: str, result: dict[str, Any], question: str) -> tuple[str, dict[str, int]]:
    """`label_false_quotes` of a whole stored reply. The letter's quotes must stand in the words kept for their source, as the approval counts
    them again. A note for the engineer is never sent: its quotes may stand anywhere on the cited page (`page_texts`, given by the direct way)."""
    from .technical_query_reply_format import notes_span

    kept, pages = seen_sources(result), result.get("page_texts") or {}
    lines = reply.split("\n")
    first, end = notes_span(lines) if pages else (0, 0)
    if first == end:
        return label_false_quotes(reply, kept, question)
    wide = {n: f"{text}\n{pages.get(n, '')}" for n, text in kept.items()}
    noted = f"{question}\n{_OWN_SENTENCES}"
    done = [label_false_quotes("\n".join(part), sources, asked) for part, sources, asked in ((lines[:first], kept, question), (lines[first:end], wide, noted), (lines[end:], kept, question)) if part]
    text = "\n".join(t for t, _c in done)
    return text, {"points": len(RC._points(text)), **{k: sum(c[k] for _t, c in done) for k in ("quotes", "found", "not_found")}}


def _n(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def quote_check_mark(counts: dict[str, int]) -> str:
    """The plain mark beside a kept draft with quotes not in their source: the counts, what the label means, and that it is not approved
    until an engineer fixes it (the approval refuses it: `technical_queries.decide`)."""
    return (
        f"{QUOTE_CHECK_MARK_HEAD}{_n(counts['quotes'], 'quote')}, {counts['found']} found, {counts['not_found']} not found. "
        "Fix each labelled point, then approve."
    )


def false_quote_kinds(answer: str, sources: dict[int, str], question: str = "") -> list[dict[str, Any]]:
    """Why each quote of a refused draft failed, with NO text: its masked shape (`RC.line_shape`), its length in words, whether it
    was credited to a source, and which near miss it is: "other_source" (in a source it was not credited to), "case_or_spacing" (in
    the cited source once case and spaces are ignored), "words_all_there" (every word in the cited source, not as one phrase: a
    paraphrase in quotation marks), else "not_there" with the share of its words found. Logged when a draft is refused for it, so
    the cause can be found again without keeping the refused reply (the draft itself is never stored)."""
    out = []
    for line in (answer or "").splitlines():
        labels = [int(n) for n in _LABEL.findall(line)]
        cited = [sources.get(n, "") for n in labels] if labels else [t for t in sources.values() if t]
        for quote in (m.group(1).strip() for m in _quoted(line)):
            if any(_found_in(quote, t) for t in cited) or (not labels and question and _found_in(quote, question, exact=False)):
                continue
            words = re.findall(r"\w+", quote.casefold())
            text = " ".join(cited).casefold()
            have = set(re.findall(r"\w+", text))
            if labels and any(_found_in(quote, t) for n, t in sources.items() if n not in labels and t):
                kind = "other_source"
            elif " ".join(words) and " ".join(words) in " ".join(re.findall(r"\w+", text)):
                kind = "case_or_spacing"
            elif words and all(w in have for w in words):
                kind = "words_all_there"
            else:
                kind = "not_there"
            out.append({"shape": RC.line_shape(quote), "words": len(words), "credited": bool(labels), "kind": kind,
                        "found_share": round(sum(w in have for w in words) / len(words), 2) if words else 0.0})  # fmt: skip
    return out


def seen_sources(result: dict[str, Any]) -> dict[int, str]:
    """The passages the model was given, by their [Sn] number: what a quote must be in."""
    return {
        n: (p.get("text") or "") for n, p in enumerate(result.get("passages") or [], 1)
    }


def stored_unsupported(
    draft: dict[str, Any], _item: dict[str, Any] | None = None
) -> int:
    """The same check on a stored draft: its citations' passages, by label (S1 -> the cited evidence row's text)."""
    try:
        cited = json.loads(draft.get("citations_json") or "[]")
    except ValueError:
        cited = []
    sources = {}
    for c in cited:
        if (
            isinstance(c, dict)
            and str(c.get("label") or "").startswith("S")
            and str(c["label"])[1:].isdigit()
        ):
            sources[int(str(c["label"])[1:])] = c.get("exact_quote") or ""
    return (
        unsupported_quotes(
            draft.get("answer") or "", sources, draft.get("question") or ""
        )
        if draft.get("model")
        else 0
    )


_QUOTE_CHECK_OPEN = re.compile(re.escape(QUOTE_CHECK_MARK_HEAD) + r".*?(?<!\d)([1-9]\d*) not found\b")
#: QUOTE_LABEL as a person may retype it when pasting the reply back: any case, any spacing, any dash (review A of #2231).
#: Also `answer.QUERY_QUOTE_LABEL` (a sentence the quote check kept, 15 Dec 2026).
_QUOTE_LABEL_LOOSE = re.compile(
    r"\(\s*(?:quote\s+not\s+in\s+the\s+source|quote\s+not\s+confirmed\s+in\s+its\s+source)\s*[-\u2010-\u2015\u2212]+\s*to\s+be\s+checked\s*\)",
    re.I,
)
#: `answer.QUERY_NO_SOURCE_LABEL` and `answer.QUERY_UNCONFIRMED`, as a person may retype them (any case, spacing, dash).
_NO_SOURCE_LABEL_LOOSE = re.compile(r"\(\s*no\s+source\s+given\s+for\s+this\s*[-\u2010-\u2015\u2212]+\s*to\s+be\s+checked\s*\)", re.I)
_UNCONFIRMED_LABEL_LOOSE = re.compile(
    r"\(\s*not\s+confirmed\s+in\s+the\s+sources\s*[-\u2010-\u2015\u2212]+\s*to\s+be\s+checked\s*\)", re.I
)
#: Why a reply may not be approved, one plain sentence per reason (owner rule 4: nothing to be checked reaches the contractor; the
#: engineer clears each by correcting the sentence and removing its label). The decision and the item's marks use these words.
QUOTE_REASON = FALSE_QUOTE_MARK
NO_SOURCE_REASON = "A figure, code or COMPANY position in this reply has no source (labelled \u201cno source given for this\u201d)."
UNCONFIRMED_REASON = "A sentence of this reply is kept unconfirmed (labelled \u201cnot confirmed in the sources - to be checked\u201d)."
#: `answer.QUERY_POSITION_LABEL`, held on its own.
_POSITION_LABEL_LOOSE = re.compile(r"\(\s*position\s+with\s+no\s+source\s+cited\s+for\s+it\s*[-\u2010-\u2015\u2212]+\s*to\s+be\s+checked\s*\)", re.I)
POSITION_LABEL_REASON = "A position in this reply accepts a proposal with no source cited (labelled \u201cposition with no source cited for it\u201d)."
#: `RC.PART_LABEL` (one evidence line for a part whose quotes were all found), as a person may retype it.
_PART_LABEL_LOOSE = re.compile(r"\(\s*evidence\s+for\s+this\s+part\s*:", re.I)
PART_REASON = ("A part of this reply has statements with no source of their own (labelled \u201cEvidence for this part: unverified, "
               "needs confirmation\u201d).")
NO_REPLY_REASON = "The reply has no text yet: only a proposed position, which the engineer confirms and adds."
RECOMMENDATION_REASON = (
    "An AI recommendation in this reply is still open (\u201cAI recommendation, to be checked\u201d): accept it by deleting those "
    "words, or change it."
)
MARKED_REASON = "A point is still marked to be checked."
#: The holds of `technical_query_unsupported`'s labels (a sentence kept out of the letter as fact until an engineer edits or removes it).
UNSUPPORTED_REASON = "A sentence of this reply is not supported by its source"
POSITION_REASON = "A COMPANY position in this reply has no source: an engineer confirms it with its source, or removes it"
ABBREVIATION_REASON = "An abbreviation in this reply is given a meaning the AI wrote, not one found in the sources"
#: Each held sentence is named: "<reason>. Point N: “<sentence>”." (review of #2329: the reason must say WHICH sentence).
_HELD_SENTENCE = "{reason}. Point {n}: “{sentence}”."
#: A cost or schedule position the AI wrote, with or without its clause: a person confirms it (24 Dec 2026: it said "no source" beside a named clause) (#2301 review A).
COST_REASON = "This AI reply takes a position on cost or time: check it against its contract clause, or change it."
#: A clause number left unchecked by the quote check ("(clause not checked)"): held on its own.
CLAUSE_REASON = "A clause number in this reply was not checked against its source (labelled \u201cclause not checked\u201d)."
_CLAUSE_LABEL_LOOSE = re.compile(r"\(\s*clause\s++not\s++checked\s*\)", re.IGNORECASE)
#: Any "to be checked" left in the reply, in any case and with any punctuation round it: it holds approval (the label strings above are
#: only the commonest forms).
_TO_BE_CHECKED = re.compile(r"\bto\s++be\s++checked\b", re.IGNORECASE)
UNPROVEN_REASON = ("A decision of this reply may not be proven by its source: see the first note for the engineer. Correct the decision, or take "
                   "the note out when the source does prove it.")
RULE_REASON = ("A rule this reply decides by was not shown to fit this case: see the first note for the engineer. Correct the decision, or take the note "
               "out when the rule does fit.")
DECIDED_REASON = ("The letter leaves out a decision, a condition or the cost position, or says it another way than it was decided: see the first note for the "
                  "engineer. Correct the letter, or take the note out when the letter is right.")
NOT_DECIDED_REASON = ("A request of the contractor was not decided: see the notes for the engineer. Answer it in the letter, or take the note out when it is answered.")
EXCEPTION_REASON = ("A clause this reply rests on has an exception that was not settled: see the notes for the engineer. Look at what the exception points to, then "
                    "correct the decision or take the note out.")
CONFLICT_REASON = ("Two design papers contradict each other and an engineer has to decide which one stands: see the notes for the engineer. Correct the letter if "
                   "needed, then take the note out.")
SMALL_AI_REASON = "This reply was written by the earlier, smaller AI and may answer another question: have Claude write it again, or write it yourself."
WORKING_NOTES_REASON = "This is an old reply with working notes inside the letter: have Claude write it again, or write it yourself."
SETTLE_REASON = "COMPANY has a point of its own to settle before this letter goes: see the notes for the engineer, then take the note out."
#: A check that did not finish is no check passed (independent audit, 23 Dec 2026: this note alone held nothing).
RULE_NOT_RUN_REASON = ("The check that each contract rule fits this case did not finish, so nothing is shown yet: press Write the reply again, or look at "
                       "the rules this reply uses and take that note out.")
#: What follows the reasons when approval is refused for them (the decision and the screen's `approval_hold` say the same words).
REASONS_TAIL = (" Correct each and remove its label, press Write the reply again (under Redo), or write the reply yourself, "
                "before approval.")
#: The team's mark beside a reply that holds an AI recommendation (read back with the draft: `stored_reply_marks`).
RECOMMENDATION_MARK = "AI recommendation to check: "


def approval_reasons(draft: dict[str, Any] | None, item: dict[str, Any] | None = None) -> list[str]:
    """Every reason, in its own sentence, why `draft` may not be approved yet for its labels: a quote not in its source (recounted on
    an AI draft, labelled, or an open quote-check count), a figure / code / position with no source, a sentence kept unconfirmed, an
    AI recommendation still open. Whoever is named as the writer: a pasted-back label holds too. Empty: none of these."""
    from .answer import _AI_RECOMMENDATION_LOOSE

    if not draft:
        return []
    # the notes for COMPANY's engineer never leave with the letter, so a mark that stands only in them holds nothing (23 Dec 2026)
    from .technical_query_reply_format import letter_part

    whole = draft.get("answer") or ""
    answer = letter_part(whole)
    out = []
    in_notes = len(_QUOTE_LABEL_LOOSE.findall(whole)) - len(_QUOTE_LABEL_LOOSE.findall(answer))
    if stored_unsupported({**draft, "answer": answer}, item) or labelled_quotes_open({**draft, "answer": answer}, in_notes):
        out.append(QUOTE_REASON)
    if _NO_SOURCE_LABEL_LOOSE.search(answer):
        out.append(NO_SOURCE_REASON)
    if _UNCONFIRMED_LABEL_LOOSE.search(answer):
        out.append(UNCONFIRMED_REASON)
    from .technical_query_decide import CONFLICT_OPEN, EXCEPTION_OPEN, HELD, NOT_DECIDED
    from .technical_query_rule_fit import NOT_RUN, NOT_SHOWN
    from .technical_query_second_look import UNPROVEN

    told = " ".join(whole.lower().split())
    if HELD.strip().lower() in told:
        out.append(DECIDED_REASON)
    if NOT_DECIDED.strip().lower() in told:
        out.append(NOT_DECIDED_REASON)
    if EXCEPTION_OPEN.strip().lower() in told:
        out.append(EXCEPTION_REASON)
    if CONFLICT_OPEN.strip().lower() in told:
        out.append(CONFLICT_REASON)
    # any "decide first" left, however it is written: the brief sends COMPANY's open points there, so a missed one would look settled
    from .word_fold import fold_compat

    bare = " ".join(re.sub(r"[*_`]", "", fold_compat(whole)).lower().split()).replace(CONFLICT_OPEN.strip().lower(), " ")
    if re.search(r"\bdecide(?: this)?[ ,-]{1,2}first\b", bare):
        out.append(SETTLE_REASON)
    if NOT_SHOWN.strip().lower() in told:
        out.append(RULE_REASON)
    if NOT_RUN.split(". ")[0].lower() in told:
        out.append(RULE_NOT_RUN_REASON)
    if UNPROVEN.strip().lower() in told:  # a decision the comparison found not proven: no tick clears it
        out.append(UNPROVEN_REASON)
    if _PART_LABEL_LOOSE.search(answer):
        out.append(PART_REASON)
    from .technical_query_position import NO_REPLY_YET, SUSPECT_REASON, suspect

    if NO_REPLY_YET.lower() in " ".join(answer.lower().split()):
        out.append(NO_REPLY_REASON)
    # a proposed position may be inside an AI draft's text (a broken marker pair, a heading-like line): held, never moved
    if draft.get("model") and suspect(answer):
        out.append(SUSPECT_REASON)
    if _AI_RECOMMENDATION_LOOSE.search(answer):
        out.append(RECOMMENDATION_REASON)
    # a sentence the source check found unsupported, a COMPANY position with no source, an abbreviation meaning no source holds: each
    # labelled in place (technical_query_unsupported) and held here until an engineer edits or removes it (live read, 22 Dec 2026)
    from . import technical_query_unsupported as US

    reason_of = {US.UNSUPPORTED: UNSUPPORTED_REASON, US.POSITION: POSITION_REASON, US.ABBREVIATION: ABBREVIATION_REASON}
    for hold in US.holds(answer):  # one per sentence, with every reason it is held for (review B of #2329)
        why = [reason_of[k] for k in hold["kinds"]]
        reason = " and ".join([why[0], *(w[:1].lower() + w[1:] for w in why[1:])])
        out.append(_HELD_SENTENCE.format(reason=reason, n=hold["n"], sentence=US.named(hold["sentence"])))
    if _POSITION_LABEL_LOOSE.search(answer):
        out.append(POSITION_LABEL_REASON)
    rest = _SOURCE_LABEL_LOOSE.sub(" ", answer)
    for pattern in US.LOOSE.values():
        rest = pattern.sub(" ", rest)
    # a label that already has its own reason above is not counted a second time as "marked to be checked" (24 Dec 2026)
    for pattern, reason in ((_QUOTE_LABEL_LOOSE, QUOTE_REASON), (_NO_SOURCE_LABEL_LOOSE, NO_SOURCE_REASON), (_UNCONFIRMED_LABEL_LOOSE, UNCONFIRMED_REASON),
                            (_AI_RECOMMENDATION_LOOSE, RECOMMENDATION_REASON), (_POSITION_LABEL_LOOSE, POSITION_LABEL_REASON)):
        if reason in out:
            rest = pattern.sub(" ", rest)
    # any "to be checked" left, in any form: a hold, said plainly (the source-not-given label has its own hold: `approval_hold`)
    from .technical_query_letter import open_marks

    if _TO_BE_CHECKED.search(rest) or open_marks(rest):  # and whatever else the letter takes out as open: never gone without a hold
        out.append(MARKED_REASON)
    if _CLAUSE_LABEL_LOOSE.search(answer):
        out.append(CLAUSE_REASON)
    from .technical_query_approval import small_ai, working_notes

    if small_ai(draft):
        out.append(SMALL_AI_REASON)
    if working_notes(draft):
        out.append(WORKING_NOTES_REASON)
    # an AI's cost / schedule position with no source of its own stays in its reply (highlighted) and holds approval by itself
    from .technical_query_checked import ai_cost_open, without_checked

    if ai_cost_open(draft, answer) or draft.get("model") and RC.split_unsourced_cost(without_checked(draft, answer))[1]:
        out.append(COST_REASON)
    return out


def letter_may_be_released(query: dict[str, Any] | None) -> bool:
    """THE ONE CHECK a download or release of the clean reply letter calls (#2328's Optional mode included): False while the query's
    latest reply holds anything (`approval_hold`, `approval_reasons`: a sentence not supported by its source, a COMPANY position with no
    source, an AI expansion, a quote not found, any "to be checked"). The clean letter takes those labels out, so a letter released
    with a hold standing would show unverified sentences as plain fact (review A of #2329)."""
    drafts = (query or {}).get("drafts") or []
    if not drafts:
        return False
    latest = drafts[-1]
    return approval_hold(latest) is None and not approval_reasons(latest, query)


def approval_refusal(draft: dict[str, Any] | None, item: dict[str, Any] | None = None) -> str | None:
    """The approval refusal for `approval_reasons`, or None: ONE home for the decision (`technical_queries.decide`) and the screen's
    `approval_hold` (`ready`), so both say the same words."""
    reasons = approval_reasons(draft, item)
    return " ".join(reasons) + REASONS_TAIL if reasons else None


def labelled_quotes_open(draft: dict[str, Any] | None, in_notes: int = 0) -> bool:
    """The draft still carries a quote-check label or an open quote-check count ("... K not found", K > 0), WHOEVER is named as its
    writer: an engineer who pastes the labelled AI reply back as their own draft is held by the same approval lock (review A of
    #2231). The full recount (`stored_unsupported`) stays for model drafts only: an engineer's own reply stores no sources to count
    against, and their own words are theirs. `in_notes`: how many of the counted quotes are labelled in the notes, which never leave."""
    if not draft:
        return False
    if _QUOTE_LABEL_LOOSE.search(draft.get("answer") or ""):
        return True
    try:
        marks = json.loads(draft.get("unresolved_json") or "[]")
    except (TypeError, ValueError):
        marks = []
    found = (_QUOTE_CHECK_OPEN.search(m) for m in marks or [] if isinstance(m, str))
    return any(int(m.group(1)) > in_notes for m in found if m)


def checked_reply(
    result: dict[str, Any], passages: list[dict[str, Any]], question: str, *, label_quotes: bool = False
) -> tuple[dict[str, Any], list[dict[str, Any]] | None, str | None, str | None]:
    """A draft reply made fit to show, or the reason it may not be shown; ONE home for the system draft and the generate-draft route.
    Returns (the result with the reply's own text and sources, its citation rows or None when it cites outside `passages`, the
    first-person advice taken out of it for the engineer, the fault it may never be shown with or None). The reply is COMPANY's:
    first-person advice goes beside it, the old cost/schedule stand-in goes (the page offers COMPANY's usual sentence), and its
    sources are the ones still named in it (technical_query_reply_checks)."""
    if RC.cut_off(result):  # judged on the model's own text, before anything is taken out of it
        log.info("draft cut off; last line shape %r", RC.line_shape(result.get("answer") or ""))
        # labelled, never hidden (owner, 6 Dec 2026, goals first): a reply that ran out of room loses only its unfinished last line;
        # a last line that merely ends mid-sentence stays as written; either way the engineer is told (`reply_marks`)
        whole = result.get("answer") or ""
        kept = RC.without_last_line(whole) if result.get("truncated") else whole
        if not kept.strip():
            return result, [], None, RC.CUT_OFF_NOTE
        # the line taken out is kept beside the mark for the engineer (never cut without its full text beside it, owner 15 Nov 2026)
        dropped = whole.rstrip()[len(kept) :].strip() if result.get("truncated") else ""
        result = {**result, "answer": kept, "cut_off": "truncated" if result.get("truncated") else "mid_sentence", "cut_line": dropped}
    reply, advice = RC.split_advice(result.get("answer") or "")
    # the AI's proposed COMPANY position is taken out of the reply (never left in it as decided) and offered beside it, labelled, for
    # the engineer to confirm and add with one action (`technical_query_position`); its sources stay among the reply's sources, so
    # the citation still resolves once the engineer adds it
    from .technical_query_position import NO_REPLY_YET, split_proposed

    reply, proposed = split_proposed(reply)
    if proposed and not reply.strip():  # the whole reply was a proposal: stored beside it, never left in it; said, and held
        reply = NO_REPLY_YET
    # a cost or schedule POSITION with no source of its own is the AI's position and STAYS in its reply (owner, 16 Dec 2026: COMPANY's
    # position on cost and schedule must be in the reply text, not only beside it); it is found here only to be said beside the reply,
    # and the letter view highlights it (`technical_query_letter`); code never moves, writes or decides it
    reply = RC.drop_cost_standin(reply)
    from .technical_query_reply_format import letter_part

    cost = RC.split_unsourced_cost(letter_part(reply))[1]  # the letter's own words; the notes weigh cost and time for the engineer and never leave
    cited = RC.cited_in(reply + "\n" + (proposed or ""), result.get("cited") or [])
    # a sentence left holding only a citation mark goes; its source stays among the reply's sources (scorer, 8 Dec 2026)
    reply = RC.drop_hollow_citations(reply)
    # a second cost / schedule message with no source goes beside the reply for the engineer (reply_marks), never in it
    if proposed and unsupported_quotes(proposed, seen_sources(result), question):  # its quotes face the same check, labelled in place
        proposed, _counts = label_false_quotes(proposed, seen_sources(result), question)
    result = {
        **result,
        "answer": reply,
        "cited": cited,
        "cost_words": cost,
        "proposed_position": proposed,
    }
    if not reply:  # the whole draft was advice
        return result, [], advice, RC.FIRST_PERSON_NOTE
    citations = citations_of(result, passages)
    if citations is None:
        return result, None, advice, None
    if (unsupported_quotes(reply, seen_sources(result), question) and not (label_quotes and label_reply_quotes(reply, result, question)[1]["not_found"] == 0)):
        # its quotes' masked shapes and near-miss kinds are logged, no text (7 Dec 2026)
        log.warning("draft with a false quote (%s): %s", "labelled" if label_quotes else "written again",
                    false_quote_kinds(reply, seen_sources(result), question))  # fmt: skip
        if not label_quotes:  # the caller writes it again once (FALSE_QUOTE_RETRIES)
            return result, citations, advice, FALSE_QUOTE
        # kept, labelled point by point (owner, 6 Dec 2026, goals first; scorer, 8 Dec 2026: a whole draft was refused for it)
        reply, counts = label_reply_quotes(reply, result, question)
        result = {**result, "answer": reply, "quote_check": counts}
    labels: list[str] = []
    if RC.first_person(reply):
        if not label_quotes:  # the caller writes it again once; then it is kept, and held at approval while it speaks as "I"
            return result, citations, advice, RC.FIRST_PERSON_NOTE
        labels.append(RC.FIRST_PERSON_MARK)
    unknown = RC.unknown_sources(result)
    if unknown:
        if not label_quotes:
            return result, citations, advice, RC.UNKNOWN_SOURCE_NOTE
        reply = label_tags(reply, unknown)
        result = {**result, "answer": reply}
        labels.append(UNKNOWN_SOURCE_MARK.format(tags=", ".join(f"source {n}" for n in unknown)))
    if RC.bare_answer(reply):
        if not label_quotes:
            return result, citations, advice, RC.BARE_NOTE
        labels.append(BARE_MARK)
    if labels:
        result = {**result, "fault_marks": labels}
    # each "Numbers compared:" line's difference worked out again by code and labelled in place (technical_query_numbers)
    from . import technical_query_numbers

    # a sentence saying a cited clause is not in the contract keeps its boundary ("not found in the contract documents held"), else it
    # is labelled to be checked (technical_query_clause_exists; #2301 review A)
    from .technical_query_clause_exists import label_unbounded

    bounded, unbounded = label_unbounded(result.get("answer") or "")
    if unbounded:
        result = {**result, "answer": bounded, "clause_boundary": unbounded}
    numbered, counts = technical_query_numbers.check(result.get("answer") or "")
    if any(counts.values()):
        result = {**result, "answer": numbered, "number_check": counts, "number_marks": technical_query_numbers.marks(counts)}
    from .technical_query_reply_format import plain_notes

    return {**result, "answer": plain_notes(result.get("answer") or "")}, citations, advice, None


def labelled_reply(
    result: dict[str, Any], passages: list[dict[str, Any]], question: str
) -> tuple[dict[str, Any], list[dict[str, Any]], str | None, None] | None:
    """`checked_reply` of a reply kept with its faults labelled (`LABELLED_FAULTS`: a false quote point by point; the first person, a
    source number it was not given and a bare answer said beside it); None when it cites outside `passages` or is empty."""
    checked = checked_reply(result, passages, question, label_quotes=True)
    return checked if checked[1] is not None and checked[3] is None else None  # type: ignore[return-value]


_Attempt = tuple[dict[str, Any], list[dict[str, Any]], "str | None", None]


def kept_attempt(new: _Attempt | None, old: _Attempt | None) -> _Attempt | None:
    """Of two labelled attempts (`labelled_reply`), the one to keep: the one with fewer whole-reply labels (the first person, a source
    it was not given, a bare answer), so an attempt whose only fault is a false quote (labelled point by point) comes first; on a tie
    the newer one."""
    if new is None or old is None:
        return new or old
    return old if len(new[0].get("fault_marks") or []) > len(old[0].get("fault_marks") or []) else new


def reply_marks(result: dict[str, Any], advice: str | None, allowed=None) -> list[str]:
    """The marks beside a reply that passed `checked_reply`: the advice taken out of it, a COMPANY position and an engineering conclusion
    with no source, and the authority marks (`evidence_authority.check_answer`: a requirement or COMPANY position resting only on the
    contractor's own document, correspondence that is not a signed reply or an AI reading; two cited contract parts that conflict,
    decided by the contract's order of precedence or said to be unresolved). `allowed`: the ids the caller may read."""
    from . import evidence_authority

    out = [RC.ADVICE_MARK + advice] if advice else []
    if result.get("proposed_position"):  # offered beside the reply for the engineer to confirm and add (`technical_query_position`)
        from .technical_query_position import PROPOSED_MARK

        out.append(PROPOSED_MARK + str(result["proposed_position"]))
    out += [m for m in result.get("fault_marks") or [] if isinstance(m, str)]  # kept and labelled, never hidden (`checked_reply`)
    out += [m for m in result.get("number_marks") or [] if isinstance(m, str)]  # a difference code works out otherwise
    if (result.get("quote_check") or {}).get("not_found"):  # points whose quote was not found: labelled in the reply, counted here
        out.append(quote_check_mark(result["quote_check"]))
    if result.get("cut_off"):  # the reply stopped before its end: shown, and said
        out.append(RC.cut_off_mark(result.get("cut_line") or "") if result["cut_off"] == "truncated" else RC.MID_SENTENCE_MARK)
    if result.get("cost_words"):
        out.append(RC.COST_KEPT_MARK + result["cost_words"])
    from .answer import _AI_RECOMMENDATION_LOOSE

    recommended = len(_AI_RECOMMENDATION_LOOSE.findall(result.get("answer") or ""))
    if recommended:  # the AI's recommended position: the engineer accepts it by deleting the opening words, or changes it
        out.append(f"{RECOMMENDATION_MARK}{recommended} point{'' if recommended == 1 else 's'} of this reply "
                   f"{'is' if recommended == 1 else 'are'} the AI's recommended position. {RECOMMENDATION_REASON} "
                   "The reply cannot be approved while one stands.")
    kept = RC.unconfirmed_mark(result.get("unconfirmed_points") or [])
    if kept:  # kept and labelled in the reply by the quote check (`answer.verify_claims`, label_failed); listed for the team only
        out.append(kept)
    removed = int(result.get("claims_removed") or 0)
    if removed:  # each removed whole by the quote check (`answer.verify_claims`); said, never silent (2 Dec 2026)
        out.append(f"{RC.REMOVED_MARK}{removed}.")
    if RC.unsourced_positions(result.get("answer") or ""):
        out.append(RC.UNSOURCED_MARK)
    conclusions = RC.conclusions_mark(RC.unsourced_conclusions(result.get("answer") or ""))
    if conclusions:  # a judging sentence with no source in its point: not a finding (owner, 2 Dec 2026)
        out.append(conclusions)
    out += evidence_authority.check_answer(result.get("answer") or "", result.get("passages") or [], allowed)
    passages = result.get("passages") or []
    from . import technical_query_basis

    out += technical_query_basis.marks(result.get("answer") or "", passages)  # a Basis line that names another paper or clause than its source
    from .technical_query_revisions import reply_marks as revision_marks

    # a reply citing an older revision of a contract part while a newer one is held (or a copy whose revision is not known): flagged
    out += revision_marks([p if isinstance(p, dict) else {} for p in passages], list(result.get("cited") or []))
    from .technical_query_revisions import doubts

    if allowed:
        try:
            with connect() as conn:
                out += doubts(conn, [p if isinstance(p, dict) else {} for p in passages], list(result.get("cited") or []), allowed)
        except Exception as exc:  # noqa: BLE001 - a help for the engineer, never a reason to lose a written reply
            log.warning("technical query: the revisions of its sources were not compared (%s)", type(exc).__name__)
    if any(isinstance(passages[n - 1], dict) and passages[n - 1].get("ai_reading")
           for n in (result.get("cited") or []) if isinstance(n, int) and 1 <= n <= len(passages)):
        out.append(evidence_authority.READING_MARK)  # said on the item and in the file, whatever the sentence states
    return out


def marks(item: dict[str, Any], cited_ids=None) -> list[str]:
    """Honest one-line marks instead of gates (owner 21:36, item 5): where the system is unsure, it says so on the item."""
    _question, source = working(item)
    out = []
    if source == "proposed":
        out.append("The AI suggested this question. Nobody has confirmed it yet.")
    elif source == "edited":
        out.append("An engineer changed this question. Nobody has confirmed it yet.")
    rows = [
        e for e in item.get("evidence", []) if cited_ids is None or e["id"] in cited_ids
    ]
    if cited_ids is not None and any(e["evidence_state"] != "verified" for e in rows):
        out.append(FOUND_NOT_KEPT)
    unknown = sorted(
        {
            e.get("source_name") or e["document_id"]
            for e in rows
            if e["supersession_state"] == "unknown"
        }
    )
    if cited_ids is not None and unknown:
        out.append(
            f"The revision of {', '.join(unknown)} is not confirmed yet. Confirm it under Documents, Details."
        )
    return out


def _note(query_id: str, note: str | None) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE technical_queries SET draft_note=? WHERE id=?", (note, query_id)
        )


def write_draft(
    query_id: str, allowed, user_id, is_admin: bool, unrestricted: bool
) -> str | None:
    """After the evidence is prepared: the local model writes a draft for the current wording. Returns None when a draft was written, else
    the plain reason, which is also stored as the query's draft note (shown on the page). Never Claude; nothing is approved or sent."""
    from . import technical_queries as tq
    from . import technical_query_jobs, verified_passages

    if technical_query_jobs.is_drafting(query_id):  # a person's own request is writing the reply now: it is not raced by this one
        return None
    item = tq.get(query_id, user_id, is_admin, unrestricted)
    if item is None or item["status"] not in PREPARABLE:
        return None
    from .technical_query_word_import import is_import

    if any(not d.get("model") for d in item.get("drafts", [])) or is_import((item.get("drafts") or [None])[-1]):
        _note(query_id, TYPED_KEPT)
        return TYPED_KEPT
    question, _source = working(item)
    if not question:
        _note(query_id, NO_QUESTION)
        return NO_QUESTION
    with connect() as conn:
        attachment_documents = tq.query_attachment_document_ids(conn)
    passages = draft_passages(
        item, frozenset(allowed), attachment_documents, unrestricted=unrestricted
    )
    if not passages:
        note = none_usable_note(item)
        _note(query_id, note)
        return note
    from .answer import query_reply
    from .technical_query_direction import by_code, default

    direction = by_code(item) or default()  # who asks whom, by code only: this draft is the local model's (`technical_query_direction`)
    # ONE retry when the only fault is a false quote (27 Nov 2026, measured on a live snapshot: redrafting the three queries stopped
    # for one, 8 of 9 attempts passed; 6 of the 7 rejected phrases were the contractor's own words credited to a source). The new
    # draft faces the same check; a draft whose quotes still fail is KEPT, each such point labelled and counted, and it is never
    # approved while one stands (owner, 6 Dec 2026, goals first: a rule labels a result, never blocks it).
    labelled = None
    for attempt in range(1 + FALSE_QUOTE_RETRIES):
        try:
            with query_reply(direction):  # the query-reply prompt of its frame: each request answered, no "Yes." / "No." opening
                result = verified_passages.answer(question, evidence=passages, tier="generated",
                                                  allowed_document_ids=frozenset(p["document_id"] for p in passages), model="local")  # fmt: skip
        except Exception as exc:  # noqa: BLE001 - logged by its class; the page says the draft waits for the model
            log.info(
                "technical query: system draft not written (%s)", type(exc).__name__
            )
            _note(query_id, MODEL_DOWN)
            return MODEL_DOWN
        if result.get("answer_type") != "generated" or not result.get("answer"):
            reason = "the passages were not enough for a grounded draft" + (
                f": {result['reason']}" if result.get("reason") else ""
            )
            _note(query_id, reason)
            return reason
        raw = result
        result, citations, advice, fault = checked_reply(raw, passages, question)
        if citations is None:
            _note(query_id, OUTSIDE)
            return OUTSIDE
        if fault is None:
            break
        if fault in LABELLED_FAULTS:
            labelled = kept_attempt(labelled_reply(raw, passages, question), labelled)
        if attempt == FALSE_QUOTE_RETRIES:
            if labelled is None:  # nothing could be kept (an empty reply): the reason is said
                _note(query_id, fault)
                return fault
            result, citations, advice, fault = labelled
    unresolved = ([result["reason"]] if result.get("reason") else []) + marks(
        item, {c["evidence_id"] for c in citations}
    )
    gap = unanswered_mark(
        result["answer"], question
    )  # an item the draft leaves unanswered is said, never silently dropped
    if gap:
        unresolved.append(gap)
    unresolved += reply_marks(
        result, advice, allowed
    )  # the advice is for the engineer only, never part of the reply
    # a source that may not say its sentence: pointed at, and the sentence labelled in place, never kept in the letter as fact
    result, kept_out = unsupported_labelled(result, item, question)
    unresolved += kept_out
    from .technical_query_refs import mark as refs_mark

    named = refs_mark(
        item.get("cross_refs") or []
    )  # another held query the request names: read it before replying
    if named:
        unresolved.append(named)
    earlier_marks, earlier = ruling_marks(item, allowed, unrestricted, passages, user_id, is_admin)
    unresolved += earlier_marks
    tq.add_draft(query_id, result["answer"], [], unresolved, None, user_id, is_admin, unrestricted, citations=citations,
                 model=result.get("model"), prompt_version=SYSTEM_DRAFT, question=question, earlier_rulings=earlier, direction=direction)  # fmt: skip
    _note(query_id, None)
    return None


def known_texts(item: dict[str, Any], question: str, result: dict[str, Any]) -> list[str]:
    """What a reply's words may rest on besides its sources: the query's own words (its question, its e-mail's question, its form's
    pages) and the passages the reply was given."""
    texts = [question or "", str(item.get("extracted_question") or ""), str(item.get("proposed_question") or "")]
    texts += [str(c.get("text") or "") for c in item.get("attachment_context") or [] if isinstance(c, dict)]
    return texts + list(seen_sources(result).values())


def unsupported_labelled(result: dict[str, Any], item: dict[str, Any], question: str, app=None) -> tuple[dict[str, Any], list[str]]:
    """(the result with every sentence the source check found unsupported, every COMPANY position with no source and every abbreviation
    meaning no source holds LABELLED in its reply, the marks beside it: the source check's own and the labels' count). ONE home for the
    system draft and the generate-draft route (`technical_query_unsupported`; live read of 22 Dec 2026)."""
    from . import technical_query_unsupported as US
    from .technical_query_source_fit import judge

    backed: list[str] = []  # a COMPANY position its pointed-at source ("See [S1].") was found saying
    fit, unsupported = judge(result.get("answer") or "", seen_sources(result), app=app, backed=backed)
    text, kept_out = US.label(result.get("answer") or "", unsupported, known_texts(item, question, result), backed)
    return {**result, "answer": text}, fit + kept_out


def ruling_marks(item: dict[str, Any], allowed, unrestricted: bool, passages: list[dict[str, Any]], user_id,
                 is_admin: bool) -> tuple[list[str], dict[str, list[str]]]:  # fmt: skip
    """The earlier-ruling lines beside a LOCAL draft (`technical_query_rulings.marks`): the earlier replies among its sources, the
    earlier query records found (read by the engineer: the local model is given library replies only), what the request names that is
    not held; and what the draft rests on, ids only (`technical_query_rulings.refs_of`), stored with it. A fault here never stops a
    draft (logged by its class); the draft is then stored as resting on nothing earlier, and has no line about it."""
    from . import technical_queries as tq
    from . import technical_query_rulings as R

    try:
        with connect() as conn:
            found = R.find(conn, item, frozenset(allowed or ()), unrestricted=unrestricted, search=False,
                           visible=tq.rulings_visible(user_id, is_admin, unrestricted),
                           attachment_documents=tq.query_attachment_document_ids(conn))  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - help for the engineer, never a reason to lose the draft
        log.info("technical query: earlier-ruling marks not made (%s)", type(exc).__name__)
        return [], {}
    given = sum(1 for p in passages if R.is_ruling_row(p))
    return R.marks(found, given=given), R.refs_of(found)


def refresh(
    query_id: str, allowed, user_id, is_admin: bool, unrestricted: bool
) -> bool:
    """Queue the evidence job (which writes the draft at its end) for the current wording. A query awaiting review on a MODEL-written draft
    goes back to drafting first (its draft answers an older wording); one on an engineer's own draft, or approved and later, is left as it
    is. True when a job was queued."""
    from . import technical_queries as tq
    from . import technical_query_jobs

    item = tq.get(query_id, user_id, is_admin, unrestricted)
    if item is None or not (reopen(item) or item["status"] in PREPARABLE):
        return False
    technical_query_jobs.enqueue(query_id, allowed, user_id, is_admin, unrestricted)
    return True


def _reopenable(item: dict[str, Any]) -> bool:
    from .technical_query_word_import import is_import

    drafts = item.get("drafts") or []
    return item.get("status") == "awaiting_review" and bool(drafts) and bool(drafts[-1].get("model")) and not is_import(drafts[-1])


def reopen(item: dict[str, Any]) -> bool:
    """A query awaiting review on a MODEL-written draft goes back to drafting, so a new draft (or new evidence) can replace it; one on an
    engineer's own typed draft, or decided, is left as it is. True when it was reopened."""
    from . import technical_queries as tq

    if not _reopenable(item):
        return False  # a corrected Word reply is changed by a person only: by hand, or by loading a newer file
    with connect() as conn:
        conn.execute("UPDATE technical_queries SET status='drafting',updated_at=? WHERE id=? AND status='awaiting_review'",
                     (tq.now(), item["id"]))  # fmt: skip
    item["status"] = "drafting"
    return True


#: a reply a person corrected is replaced only after a person sent it back; an approved one only after its approval was taken back
CORRECTED_REPLY_STAYS = ('A person corrected this reply, so the AI does not write over it. Press "Send back with a note" first, then "Write the reply again". '
                         "The corrected reply stays in the history.")
APPROVED_REPLY_STAYS = ('This reply is approved, so the AI does not write over it. Press "Take back the approval to correct the reply" first. '
                        "The approved reply stays in the history.")


def keeps_its_reply(item: dict[str, Any]) -> str | None:
    """Why a newly written reply could not be stored on this query, in words that say what to press; None when it could. Asked before the
    writing starts (25 Dec 2026: the AI wrote for eight minutes and only then heard that the reply was not taken)."""
    if item.get("status") == "approved":
        return APPROVED_REPLY_STAYS
    return CORRECTED_REPLY_STAYS if item.get("status") == "awaiting_review" and item.get("drafts") and not _reopenable(item) else None


def reopen_for_new_draft(query_id: str, user_id, is_admin: bool, unrestricted: bool) -> bool:
    """A reply a person asked for has just been written: a query that meanwhile awaits review on a MODEL's draft, with no engineer's
    decision on it, goes back to drafting so the newer reply replaces it (the old draft stays in the history). Never an engineer's own
    reply, an approved, sent or closed query, or one an engineer already decided on. True when it was reopened."""
    from . import technical_queries as tq

    item = tq.get(query_id, user_id, is_admin, unrestricted)
    if item is None or item["status"] != "awaiting_review" or item.get("decisions"):
        return False
    return reopen(item)


def approve_question(conn, item: dict[str, Any], actor_user_id) -> None:
    """Approving a draft confirms the wording it answers when no engineer has confirmed one (the approver is the one human step; owner 26
    Nov 2026 21:36); a draft written for an older wording is never approved (it is being refreshed)."""
    from . import technical_queries as tq
    from .technical_query_word_import import is_import

    latest = (item.get("drafts") or [None])[-1] or {}
    question, _source = working(item)
    answered = (latest.get("question") or "").strip()
    if is_import(latest):  # it answers the contractor's form itself, whatever wording the app read from it
        answered = question
    if answered and answered != question:
        raise ValueError(
            "the draft answers an older wording of the question; a new draft is being written for the current one"
        )
    if not (item.get("confirmed_question") or "").strip() and (answered or question):
        text = answered or question
        conn.execute("UPDATE technical_queries SET confirmed_question=?,confirmed_question_by=?,confirmed_question_at=? WHERE id=?",
                     (text, actor_user_id, tq.now(), item["id"]))  # fmt: skip
        tq._event(
            conn,
            item["id"],
            "question_confirmed",
            actor_user_id,
            f"chars={len(text)}; with the approval",
        )


def edit(
    query_id: str,
    question: str,
    allowed,
    user_id,
    is_admin: bool,
    unrestricted: bool,
    actor_user_id,
) -> dict[str, Any] | None:
    """An engineer saves their own wording WITHOUT confirming it; evidence and draft refresh from it."""
    from . import technical_queries as tq

    current = tq.get(query_id, user_id, is_admin, unrestricted)
    if current is None:
        return None
    text = (question or "").strip()
    if not text:
        raise ValueError("the question cannot be empty")
    if len(text) > tq.MAX_CONFIRMED_QUESTION:
        raise ValueError(
            f"the question is longer than {tq.MAX_CONFIRMED_QUESTION} characters"
        )
    drafts = current.get("drafts") or []
    if current["status"] not in (*PREPARABLE, "awaiting_review"):
        raise ValueError("the question cannot be changed once the response is approved")
    with connect() as conn:
        conn.execute(
            "UPDATE technical_queries SET edited_question=?,updated_at=? WHERE id=?",
            (text, tq.now(), query_id),
        )
        tq._event(
            conn, query_id, "question_edited", actor_user_id, f"chars={len(text)}"
        )
    if text != (current.get("evidence_question") or "") or not drafts:
        refresh(query_id, allowed, user_id, is_admin, unrestricted)
    return tq.get(query_id, user_id, is_admin, unrestricted)


def _match_terms(question: str) -> list[str]:
    from .technical_query_match import key_terms

    return key_terms(question or "")


def stored_reply_marks(draft: dict[str, Any] | None) -> list[str]:
    """The marks an AI draft was written WITH, kept in its unresolved list: the advice and the cost words taken out of it, a COMPANY
    position with no source (`reply_marks`), and a source that may not say its sentence (technical_query_source_fit). They are about
    THAT reply's text, so they are read back as stored; the rest of that list (the question's own marks) is worked out fresh by `ready`.
    An engineer's edit of it carries them on (`technical_query_checked.kept_through_edit`), a reply typed from nothing has none (builder H, 27 Nov 2026 on live: 11 of 33 replies held a fit mark that no screen showed)."""
    from .technical_query_source_fit import MARK, NOT_RUN, OLDER_NOT_CHECKED

    from .technical_query_checked import CHECKED, EDITED, edited

    if not draft or not (draft.get("model") or edited(draft)):
        return []
    try:
        stored = json.loads(draft.get("unresolved_json") or "[]")
    except ValueError:
        return []
    fit_start = MARK.split("{tags}")[0]
    from .evidence_authority import MARK_STARTS
    from .technical_query_clause_exists import MARK_START as CLAUSE_MARK_START
    from .technical_query_design_duty import MARK_START as DESIGN_MARK_START
    from .technical_query_revisions import MARK_START as REVISION_MARK_START
    from .technical_query_rulings import MARK_START as RULING_MARK_START
    from .technical_query_unsupported import MARK_START as KEPT_OUT_MARK_START

    starts = (*_OLD_MARK_STARTS, *_UNKNOWN_SOURCE_STARTS, BARE_MARK, RC.ADVICE_MARK, RC.COST_MARK, RC.COST_KEPT_MARK, RC.OLD_COST_KEPT_MARK, CLAUSE_MARK_START,
              DESIGN_MARK_START, RC.REMOVED_MARK, RC.UNCONFIRMED_MARK, RECOMMENDATION_MARK, RC.UNSOURCED_MARK, RC.CONCLUSION_MARK, RC.CUT_OFF_MARK,
              RC.MID_SENTENCE_MARK, fit_start, NOT_RUN, OLDER_NOT_CHECKED, *MARK_STARTS, RULING_MARK_START,
              REVISION_MARK_START, KEPT_OUT_MARK_START, CHECKED, EDITED)  # fmt: skip
    return [m for m in stored if isinstance(m, str) and m.startswith(starts)]


def _proposed_of(draft: dict[str, Any] | None) -> str | None:
    """The AI's proposed COMPANY position stored beside an AI draft (`technical_query_position.PROPOSED_MARK`), or None. Never shown
    among the marks: the page offers it with the position, labelled, for the engineer to confirm and add."""
    from .technical_query_position import proposed_of

    if not draft or not draft.get("model"):
        return None
    try:
        return proposed_of(json.loads(draft.get("unresolved_json") or "[]"))
    except (TypeError, ValueError):
        return None


def ready(item: dict[str, Any]) -> dict[str, Any]:
    """For the screen: what is there, and whether it was made for the current wording."""
    question, source = working(item)
    job = item.get("evidence_job") or {}
    busy = job.get("state") in ("queued", "running")
    now_key = key(question)
    has_evidence = any(
        (now_key is not None and e.get("found_for") == now_key)
        or e["evidence_state"] == "verified"  # no wording: none found for it
        for e in item.get("evidence", [])
    )
    drafts = item.get("drafts") or []
    latest = drafts[-1] if drafts else None
    try:
        cited = {
            c.get("evidence_id")
            for c in json.loads((latest or {}).get("citations_json") or "[]")
            if isinstance(c, dict)
        }
    except ValueError:
        cited = set()
    found_marks = marks(item, cited if latest else None)
    from . import technical_query_follow_up, technical_query_run_notes

    # the exact finds first: a newer e-mail, a number on no page (audit of 28 Dec 2026: stored, and shown on no screen)
    found_marks = [*technical_query_follow_up.points(item, latest), *technical_query_run_notes.points(latest), *[item[k] for k in ("mail_cut", "files_missing") if item.get(k)], *found_marks]
    # each reason a draft is held for its labels, in the same words as the approval refusal (a false quote: FALSE_QUOTE_MARK)
    found_marks += approval_reasons(latest, item)
    if RC.stored_first_person(
        latest
    ):  # an older AI draft that speaks as "I" says so, and is not approved
        found_marks.append(RC.FIRST_PERSON_MARK)
    hold = approval_hold(latest)  # worked out fresh too: a pasted-back label in an engineer's own reply
    if latest and RC.bare_answer(latest.get("answer") or ""):  # shown on any reply; held only on an AI draft (`approval_hold`)
        found_marks.append(BARE_MARK)
    handed_back = RC.turned_back_mark(latest.get("answer") or "") if latest else None
    if handed_back:  # an answer that only asks the contractor for what the query asks: said, never rewritten, never held
        found_marks.append(handed_back)
    if hold == SOURCE_HOLD and not _stored_has(latest, _UNKNOWN_SOURCE_STARTS):
        found_marks.append(SOURCE_HOLD)
    gap = (
        unanswered_mark(latest.get("answer") or "", latest.get("question") or question)
        if latest and latest.get("model")
        else None
    )
    if gap and gap not in found_marks:
        found_marks.append(gap)
    if evidence_outdated(
        item
    ):  # an older search found these sources: said, and "Find the sources again" is offered
        found_marks.append(OUTDATED_MARK)
    from .technical_query_refs import mark as refs_mark

    named = refs_mark(
        item.get("cross_refs") or []
    )  # another held query the request names: "see it before replying"
    if named:
        found_marks.append(named)
    from .technical_query_files import number_note

    if number := number_note(item):
        found_marks.append(number)
    for stored in stored_reply_marks(
        latest
    ):  # the marks written beside the reply when it was drafted (builder H, 27 Nov 2026: never shown)
        if stored not in found_marks:
            found_marks.append(stored)
    found_marks += technical_query_run_notes.made(latest)  # how it was made: folded on the page, never a point
    from .technical_query_position import offer
    from .technical_query_unfinished import stored as unfinished

    return {
        "question": question,
        "question_source": source,
        "evidence": "refreshing"
        if busy
        else "failed"
        if job.get("state") == "failed"
        else "ready"
        if has_evidence
        else "none",
        "evidence_fresh": bool(question)
        and (item.get("evidence_question") or "") == question
        and not evidence_outdated(
            item
        ),  # found by an older search: not fresh, so the page offers "Find the sources again"
        "evidence_outdated": evidence_outdated(item),
        # how many key words the CURRENT question holds: a source scored against more was searched for a longer text (a whole mail),
        # not for this question (lead-5's 1f, 27 Nov 2026: a composed ask of several items holds more than 60 on its own)
        "question_terms": len(_match_terms(question)),
        "draft": "refreshing"
        if busy
        else "waiting_app"
        if item.get("draft_note") == _APP_WAITING
        else "ready"
        if latest
        else "not_written"
        if item.get("draft_note")
        else "none",
        "draft_fresh": bool(latest) and (latest.get("question") or "") == question,
        # the latest reply is an AI draft from before today's draft checks, and today's rewrite of it was STOPPED (its note says why): the
        # page shows it as an old reply, never as the current proposal (builder A's scope of fault 2, 27 Nov 2026: 13 such on live)
        "draft_old": not busy
        and bool(latest)
        and bool(item.get("draft_note"))
        and bool(latest.get("model"))
        and (latest.get("prompt_version") or "").startswith("system-draft-")
        and latest.get("prompt_version") != SYSTEM_DRAFT,
        "draft_note": None if busy else _waiting_words(item.get("draft_note")),
        "marks": found_marks,
        # why approval would be refused right now, or None (the screen disables Approve and says why before anything is saved)
        "approval_hold": approval_refusal(latest, item) or hold,
        # the reply was written before its search had finished: said ABOVE the reply, never only among the marks (owner, 2 Dec 2026)
        "unfinished": unfinished(latest),
        # a search runs, but the reply shown is not replaced by it: the job writes a draft only for a query still being drafted
        "reply_stays": busy and bool(latest) and item.get("status") not in PREPARABLE,
        "cited": cited_by_contractor(item),
        "items": items_of_question(question),
        "position": offer(
            question, (latest or {}).get("answer"), _proposed_of(latest)
        ),  # COMPANY's usual cost / schedule sentence, offered to the engineer beside the draft (never put in by code)
        "cross_refs": item.get("cross_refs")
        or [],  # other queries the request names, held or not (technical_query_refs)
    }


_NUMBER_WORDS = re.compile(
    r"\b(?:item|request|point)(s?)\s+(\d{1,2}(?!\d)(?:\s*(?:,\s*and|,|and|&|to|through|-|\u2013|\u2014)\s*\d{1,2}(?!\d))*)",
    re.IGNORECASE,
)
_NUMBER_RANGE = re.compile(r"(\d{1,2})(?:\s*(?:to|through|-|\u2013|\u2014)\s*(\d{1,2}))?", re.IGNORECASE)
_NUMBERED_LINE = re.compile(r"(?m)^\s*(?:[-*]\s*)?(?:\*\*)?\(?(\d{1,2})[.):]")


def answered_items(answer: str) -> set[int]:
    """The request item numbers a draft answers: a line numbered n ("1.", "**2)", "(3)") or words naming them ("Items 1 and 2",
    "request 3", "items 4 to 6", "Items 1 to 3, 5 and 6")."""
    from .technical_query_direction import before_information

    answer = before_information(answer)  # the numbered information-required list is requests to the asking party, never items answered
    found = {int(n) for n in _NUMBERED_LINE.findall(answer or "")}
    for plural, group in _NUMBER_WORDS.findall(answer or ""):
        if not plural:  # "Item 1 - 24 inch line": after one item a dash opens its text, it is not a range of items
            group = re.split(r"[-\u2013\u2014]", group)[0]
        for first, last in _NUMBER_RANGE.findall(group):  # "1 to 3, 5 and 6": each range, then each number
            low, high = int(first), int(last or first)
            found.update(range(low, high + 1) if low <= high <= 30 else (low, high))
    return found


def unanswered_mark(answer: str, question: str) -> str | None:
    """An honest mark when a draft of a request with numbered items leaves some unanswered (lead-4's blind re-score, 27 Nov 2026: a
    draft silently dropped item 3 instead of saying "Not found"). Never a block: the engineer checks those items."""
    items = items_of_question(question)
    if len(items) < 2:
        return None
    from . import technical_query_match as match
    from .technical_query_reply_format import letter_part

    answer = letter_part(answer)  # a note for the engineer answers nothing
    numbered = answered_items(answer)
    # an item answered in prose, unnumbered, counts too: its own key words stand in the draft (the owner's regression query, 27 Nov 2026: item 3 was
    # answered in a paragraph after "1." and "2.", and the mark wrongly said it was not)
    missing = [n for n in range(1, len(items) + 1)
               if n not in numbered and not match.score(match.key_terms(items[n - 1]), answer)["matches"]]  # fmt: skip
    if not missing:
        return None
    if len(missing) == len(items):
        return "Look whether each numbered question is answered: the reply does not number its answers."
    plural = len(missing) > 1
    return f"Look whether question{'s' if plural else ''} {', '.join(map(str, missing))} {'are' if plural else 'is'} answered. The app only compares words and found no match."


def items_of_question(question: str) -> list[str]:
    """The numbered items of the current wording (technical_query_items.items_of), [] for a single request: each evidence row's
    `item_no` (1-based) names one of them, so the page can group the sources by request."""
    from .technical_query_items import items_of

    return items_of(question)


def cited_by_contractor(item: dict[str, Any]) -> list[dict[str, Any]]:
    """What the contractor's form itself cites, one plain line each, and whether we hold it (lead-4, the owner's note of 26 Nov 2026,
    item 4: shown FIRST, because a cited document we do not hold is the real answer). Read from the preparation's own lines
    (`technical_query_cited.cited_first`, stored as evidence_coverage.cited_first); "held" is False for "not held" and for a lookup
    that failed."""
    lines = (item.get("evidence_coverage") or {}).get("cited_first") or []
    return [
        {
            "line": str(line),
            "held": "not held" not in str(line)
            and "could not be looked up" not in str(line),
        }
        for line in lines
        if str(line).strip()
    ]


#: The draft note of a NEW query whose first reply waits for the connected Claude app (`technical_query_app_draft.WAITING_NOTE`).
_APP_WAITING = "Waiting for the Claude app to write the reply. It writes one reply at a time, after any question a person is waiting on."


_APP_WAITING_SHOWN = "Waiting for the Claude app to write the reply. It starts when the app is free."

#: The same wait while the app is not connected (owner, 16 Dec 2026: Claude only; the reply is written when the app reconnects).
_APP_AWAY_WAITING = "Waiting for the Claude app: it is not connected. The reply will be written when it reconnects."


def _waiting_words(note: str | None) -> str | None:
    """The stored note as shown: a reply waiting for the app says whether the app is connected now."""
    if note != _APP_WAITING:
        return note
    from . import claude_host

    # the stored note is a key (`technical_query_app_draft.recover` finds it after a restart); its old "one at a time" is no longer true
    return _APP_WAITING_SHOWN if claude_host.state(claude_host.TECHNICAL_QUERY) != "not_connected" else _APP_AWAY_WAITING


def backlog(conn) -> list[str]:
    """The queries that are not ready and can be made ready: never prepared (or prepared under older question rules), or prepared with no
    draft and no stored reason why none was written. Oldest first."""
    from . import technical_query_jobs

    ids = technical_query_jobs.unprepared(conn)
    seen = set(ids)
    for row in conn.execute(
        f"SELECT q.id FROM technical_queries q WHERE q.status IN ({','.join('?' * len(PREPARABLE))}) AND q.draft_note IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM query_drafts d WHERE d.query_id=q.id) AND NOT EXISTS (SELECT 1 FROM query_evidence_jobs j "
        "WHERE j.query_id=q.id AND j.state IN ('queued','running')) ORDER BY q.received_at",
        PREPARABLE,
    ):
        if row[0] not in seen:
            ids.append(row[0])
            seen.add(row[0])
    for qid in stale_system_drafts(conn):
        if qid not in seen:
            ids.append(qid)
            seen.add(qid)
    return ids


OUTDATED_MARK = (
    "These sources came from an older search. Press Find the sources again, under Redo."
)


def _search_version(row) -> int:
    try:
        return int(row["evidence_search_version"] or 1)
    except (TypeError, ValueError, KeyError, IndexError):
        return 1


def evidence_outdated(item: dict[str, Any]) -> bool:
    """The query's evidence was found by an older SEARCH than today's (technical_query_items.SEARCH_VERSION): one prepared at all
    (evidence_question set) and stamped with an older version, or never stamped (the search before stamps: version 1)."""
    from .technical_query_items import SEARCH_VERSION

    return (
        bool(item.get("evidence_question")) and _search_version(item) < SEARCH_VERSION
    )


def stale_system_drafts(conn) -> list[str]:
    """The queries to prepare and draft again with today's search and prompt, nothing an engineer did being undone. Oldest first:
    - awaiting review on a SYSTEM draft (a model wrote it, no decision names it) whose draft version or evidence SEARCH is older;
    - not yet drafted or still drafting (no decision, no engineer-typed draft) whose evidence an older search found;
    - still drafting (or any other preparable status, no decision) whose latest draft is an OLDER system draft (F, 27 Nov 2026, H's
      rescan of Install 1: a draft-version bump re-drafted only the queries awaiting review, so 13 queries in "drafting" kept their
      system-draft-1/2 replies). NOT one that was already tried after its latest draft and stored why no draft was written (F, after
      Install 2c: 6 queries whose sources are too weak were re-queued at EVERY start, never writing a draft; their note asks a person
      to keep a source by hand, and "Write the reply again" retries them then)."""
    from .technical_query_items import SEARCH_VERSION

    out = []
    for row in conn.execute(
        "SELECT q.id, q.status, q.evidence_question, q.evidence_search_version, "
        "(SELECT d.prompt_version FROM query_drafts d WHERE d.query_id=q.id ORDER BY d.version DESC LIMIT 1) AS pv, "
        "(SELECT d.model FROM query_drafts d WHERE d.query_id=q.id ORDER BY d.version DESC LIMIT 1) AS model, "
        "(SELECT COUNT(*) FROM query_drafts d WHERE d.query_id=q.id) AS drafts, "
        # tried AFTER its latest draft, with the reason no draft was written stored: retrying at every start writes nothing new.
        # NOT when the reason is that the local AI did not answer: that passes, so the next start tries again (C's read of #2022)
        "(q.draft_note IS NOT NULL AND q.draft_note <> ? AND EXISTS (SELECT 1 FROM query_evidence_jobs j WHERE j.query_id=q.id AND j.state='done' AND "
        "j.created_at > COALESCE((SELECT MAX(d.created_at) FROM query_drafts d WHERE d.query_id=q.id), ''))) AS tried "
        "FROM technical_queries q "
        "WHERE NOT EXISTS (SELECT 1 FROM query_decisions x WHERE x.query_id=q.id) "
        "AND NOT EXISTS (SELECT 1 FROM query_evidence_jobs j WHERE j.query_id=q.id AND j.state IN ('queued','running')) ORDER BY q.received_at",
        (MODEL_DOWN,),
    ):
        older_search = (
            bool(row["evidence_question"]) and _search_version(row) < SEARCH_VERSION
        )
        # written by a MODEL: the automatic draft (system-draft-N) or "Write the reply again" (no version label); never an engineer's
        # own typed draft (no model). the owner's regression query, 27 Nov 2026: its latest draft came from "Write the reply again", so the redo skipped
        # it and its sources stayed those of the old single search.
        model_draft = bool(row["model"])
        old_system_draft = (
            model_draft
            and (row["pv"] or "").startswith("system-draft-")
            and row["pv"] != SYSTEM_DRAFT
        )
        if row["status"] == "awaiting_review":
            # tried without a new reply: `technical_query_redraft.left_drafting` has just put it back here, and it stays (live, 28 Dec 2026:
            # three replies went back to "drafting" and were searched again at every start)
            if model_draft and (older_search or (old_system_draft and not row["tried"])):
                out.append(row["id"])
        elif row["status"] in PREPARABLE and (
            (older_search and (not row["drafts"] or model_draft))
            or (old_system_draft and not row["tried"])
        ):
            out.append(row["id"])
    return out


def queue_backlog() -> int:
    """At server start: every query in the backlog is queued with its owner's read scope (the mailbox owner for an imported query), one at
    a time on the evidence job's one thread, so nobody has to press "Prepare evidence for all". A query with no owner (one the library
    opened) is queued with the admin button's own scope (`technical_query_jobs.prepare_unowned`), never one awaiting review or decided;
    with no administrator its history says why. Returns how many were queued."""
    from . import access, technical_query_jobs, technical_query_word_import

    with connect() as conn:
        rows = [(qid, conn.execute("SELECT owner_user_id FROM technical_queries WHERE id=?", (qid,)).fetchone()[0])
                for qid in backlog(conn)]  # fmt: skip
    queued = 0
    for query_id, owner in rows:
        if not owner:
            try:
                queued += technical_query_jobs.prepare_unowned(query_id) == "queued"
            except Exception as exc:  # noqa: BLE001 - logged by class; the button still works
                log.info("technical query: not queued at start (%s)", type(exc).__name__)
            continue
        try:
            scope = access.scope_for_user(owner)
            with (
                connect() as conn
            ):  # an older system draft: back to drafting, so the job may prepare and draft again
                conn.execute(
                    "UPDATE technical_queries SET status='drafting' WHERE id=? AND status='awaiting_review'" + technical_query_word_import.KEPT,
                    (query_id,),
                )
            technical_query_jobs.enqueue(query_id, scope.readable_with_attachments, scope.user_id, scope.is_admin, scope.unrestricted,
                                         start_thread=False)  # fmt: skip
            queued += 1
        except Exception as exc:  # noqa: BLE001 - logged by class; the button still works
            log.info("technical query: not queued at start (%s)", type(exc).__name__)
    return queued
