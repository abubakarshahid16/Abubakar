"""Conversations, messages, and follow-up resolution.

Two rules govern this module, and the second one is the important one.

1. A follow-up must be answerable. "and its curing time" is a real question
   an engineer types, and on its own it retrieves nothing. The last few USER
   questions in the same conversation supply the missing subject.

2. A previous ANSWER is never evidence. Retrieval reads documents and nothing
   else. Prior assistant messages are stored for display and replay, and are
   never fed into search or into follow-up resolution. If they were, a wrong
   answer would become the grounds for the next one and the whole citation
   guarantee would quietly stop meaning anything.

   CHANGED 2026-09-26 (owner order, chat redesign), and only this far: the
   MODEL now sees the recent conversation, permission-filtered, so "that",
   "in points" and "more detail" work (`chat_model.history`). It sees it as
   context labelled "not a source", and a document claim still has to cite a
   passage retrieved for THIS question - so an earlier answer can shape the
   wording but never become the evidence. Retrieval is unchanged.

Resolution is deliberately conservative and inspectable. It carries forward
identifiers and designators - the terms whose absence produces a confidently
wrong answer rather than an empty one - and reports exactly what it carried,
so the reader can see what was assumed instead of the question being silently
rewritten underneath them.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone

from . import access
from . import answer as answer_mod
from . import analysis as analysis_mod
from . import chat_answers, chat_original_pages, chat_reference
from . import chat_db_tools, chat_records
from . import chat_agentic, chat_analyst, chat_comparison, chat_continuation, chat_documents_compare, chat_library_counts, chat_queries, chat_query_reader, chat_quick, first_matter
from . import chat_project_facts
from . import family_search
from . import chat_model
from . import chat_presentation, chat_visual_blocks
from . import chat_tools
from . import corpus as corpus_mod
from . import intent as intent_mod
from . import fts_index
from . import search as search_mod
from . import technical_query_revisions
from . import understanding as understanding_mod
from .config import settings
from .db import connect

#: How many previous USER questions resolution may look at. Beyond about three
#: turns the subject has usually moved on, and carrying stale terms turns a
#: fresh question into a constrained one.
FOLLOWUP_WINDOW = 3

#: A follow-up carries at most this many topic words, so a long earlier
#: question cannot swamp a short new one.
MAX_TOPIC_TERMS = 4

TITLE_MAX = 80

#: Words that mark a question as pointing back at something already said.
ANAPHORA = {
    "it", "its", "that", "this", "they", "them", "their", "those", "these",
    "there", "same", "one", "ones", "above", "former", "latter",
}

#: Openers that continue a previous question rather than starting a new one.
FOLLOWUP_OPENERS = (
    "and ", "but ", "what about", "how about", "also ", "then ",
    "so ", "why", "ok ", "okay ",
)

#: Finite verbs that turn a noun phrase into a question. A clause has one; a
#: bare noun phrase does not, and that is the difference the completeness test
#: turns on. Auxiliaries and copulas only - deliberately NOT a list of lexical
#: verbs, which would never be complete and would drift with the corpus.
FINITE_VERBS = {
    "is", "are", "was", "were", "be", "am",
    "does", "do", "did", "done",
    "has", "have", "had",
    "can", "could", "shall", "should", "will", "would", "must", "may", "might",
    "need", "needs", "gives", "give", "says", "say", "means", "mean",
    "applies", "apply", "requires", "require", "specifies", "specify",
    "stands", "stand", "allows", "allow", "happens", "happen",
}


def is_complete_question(question: str) -> bool:
    """Can this question stand on its own, grammatically?

    A COMPLETE question contains a finite verb - "what is the warranty period",
    "how often must humidity be checked". A bare noun phrase does not -
    "system 4?", "the minimum", "warranty".

    This replaces a word-count test, `len(_content_words(question)) < 3`, which
    was not a test of whether a question is a follow-up at all. It classified
    "what is the warranty period" - a complete, self-contained question with
    two content words - as a follow-up, so it inherited terms from whatever was
    asked before it. Measured over 200 shuffled orderings of the evaluation
    set, that single misclassification made 72 of them return a confident wrong
    answer where a refusal was correct: 36% of conversations, and the ONLY
    failure in any of them.

    Length was never the signal. Completeness is.
    """
    words = set(_WORD.findall(question.lower()))
    return bool(words & FINITE_VERBS)


#: Function words. Excluded when judging whether a question carries enough of
#: its own subject to stand alone. Deliberately does NOT include specification
#: verbs like "shall", "required" or "specified", which are meaningful here.
STOPWORDS = {
    "what", "about", "how", "why", "which", "the", "for", "and", "but", "is",
    "are", "of", "in", "to", "a", "an", "does", "do", "did", "that", "this",
    "it", "its", "they", "them", "those", "these", "there", "same", "when",
    "where", "who", "with", "on", "at", "be", "was", "were", "will", "would",
    "can", "could", "any", "all", "then", "so", "ok", "okay", "also", "me",
    "you", "my", "our", "tell", "give", "show", "please",
    # pure connectives inside a designator phrase: "system no. 1" is
    # normalised to "system 1", so these carry no meaning on their own
    "no.", "no", "number", "nr", "nr.",
}

_WORD = re.compile(r"[\w.\-/]{2,}")


def _now() -> str:
    """Millisecond precision on purpose.

    At second precision, creating two conversations and asking in the first
    left both with the same updated_at, so "most recently used first" fell
    through to created_at DESC and listed them backwards. A timestamp used for
    ordering has to be finer-grained than the thing it orders.
    """
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


class ConversationNotFound(Exception):
    pass


class MessageNotFound(Exception):
    pass


# ------------------------------------------------------- follow-up resolution


def _content_words(question: str) -> list[str]:
    return [
        w for w in (t.lower() for t in _WORD.findall(question))
        if w not in STOPWORDS
    ]


def is_followup(question: str) -> bool:
    """Does this question lean on an earlier one to make sense?

    Three independent signals, any of which is enough:
      * it contains an anaphor ("its curing time")
      * it opens as a continuation ("and the roughness requirement")
      * it is grammatically INCOMPLETE - a bare noun phrase with no finite
        verb ("system 4?", "the minimum")

    The third signal used to be `len(_content_words(question)) < 3`. Word count
    is not a test of dependence: "what is the warranty period" is complete and
    self-contained, and being two content words long is not a reason to feed it
    somebody else's subject. See is_complete_question.
    """
    lowered = question.strip().lower()
    if not lowered:
        return False
    words = set(_WORD.findall(lowered))
    if words & ANAPHORA:
        return True
    if lowered.startswith(FOLLOWUP_OPENERS):
        return True
    # A substantial noun phrase is often a complete search request even when
    # it has no finite verb (for example, "inherent problems of P&IDs"). Do
    # not inject an unrelated prior designator into it. Short designator
    # phrases such as "system 4?" remain follow-ups through the completeness
    # rule below.
    if len(_content_words(question)) >= 2 and not fts_index.find_designators(question):
        return False
    return not is_complete_question(lowered)


def soft_identifiers(carried: list[str]) -> list[str]:
    """The carried terms that are IDENTIFIERS (`API 610`, `5.3.2`).

    resolve_followup carries an identifier only when the new question does not
    already name it, so every one of these came from an earlier turn - up to
    FOLLOWUP_WINDOW turns back - and is made soft downstream: it steers
    retrieval and is never a requirement. Designators ("system 1") are not
    here: the conflict rule already governs which one a follow-up keeps.
    """
    return [c for c in carried if fts_index.IDENTIFIER.findall(c) == [c]]


def _designator_words(question: str) -> set[str]:
    """The designator NOUNS present, e.g. {"system"} for "system 4"."""
    return {d.partition(" ")[0] for d in fts_index.find_designators(question)}


#: A pressure-class rating written the way engineers type it: "150#", "600 lb".
#: It names the same thing as the designator "class 150".
_RATING = re.compile(r"\b\d+\s*(?:#|lbs?\b)", re.IGNORECASE)

#: A bare number, as `_content_words` yields it ("600", "4.5").
_NUMBER = re.compile(r"^\d+(?:\.\d+)*$")


def identifier_family(ident: str) -> str:
    """What KIND of identifier this is: "API 682" and "API 610" are both API
    standards, "ASME B31.1" and "ASME B31.3" both ASME codes, "5.3.2" and
    "5.3.4" both clause numbers.

    THE CONFLICT RULE FOR IDENTIFIERS (FOUND 2026-09-30, audit): "and API
    610?" after a question about API 682 used to resolve to "and API 610? API
    682" - the old standard carried in beside the new one, the same wrong
    answer the designator conflict rule below exists to prevent. A newly
    named identifier of a family REPLACES the carried one of that family."""
    lead = re.match(r"[A-Za-z]+", ident)
    return lead.group(0).upper() if lead else "#number"


def resolve_followup(
    question: str, prior_questions: list[str]
) -> tuple[str, list[str]]:
    """Return the question retrieval should actually run, and what was carried.

    `prior_questions` are earlier USER questions, oldest first. Assistant
    answers are not accepted here and must never be passed in.
    """
    # A greeting is short enough to look like a follow-up. Carrying "system 1"
    # into "hi" would search the corpus for a word the reader never asked
    # about, which is the bug this ordering exists to prevent.
    if not intent_mod.is_document_question(question):
        return question, []
    # A definition is not context-dependent. "what is ndft" asks what the
    # letters mean, and carrying "system 4" in from the previous turn changes
    # the question into a different one. Restricted to a single-word term, so
    # "what is its curing time" stays a follow-up and keeps inheriting its
    # subject - that one genuinely does depend on what came before.
    term = search_mod.definitional_term(question)
    if term and len(term.split()) == 1 and term.lower() not in ANAPHORA:
        return question, []

    if not prior_questions or not is_followup(question):
        return question, []

    have_identifiers = set(fts_index.IDENTIFIER.findall(question))
    have_families = {identifier_family(i) for i in have_identifiers}
    have_designator_words = _designator_words(question)
    # "150#" / "600 lb" is a class designator by another spelling, and a bare
    # clause number ("5.3.4") is a clause/section designator: either one
    # replaces the carried designator of that kind.
    if _RATING.search(question):
        have_designator_words.add("class")
    if "#number" in have_families:
        have_designator_words |= fts_index.STRUCTURAL_DESIGNATORS
    have_words = set(_content_words(question))
    # A question that names a value of its own ("150#") does not borrow the
    # earlier value ("600") as a loose topic word: the new value replaces it.
    has_own_number = any(_NUMBER.match(w) for w in have_words)

    carried: list[str] = []

    # Most recent first: the nearest question is the one being followed up.
    for prior in reversed(prior_questions[-FOLLOWUP_WINDOW:]):
        for ident in fts_index.IDENTIFIER.findall(prior):
            if ident in have_identifiers or ident in carried:
                continue
            family = identifier_family(ident)
            if family in have_families:
                continue      # the new question named its own of this family
            carried.append(ident)
            have_identifiers.add(ident)
            have_families.add(family)
        for des in fts_index.find_designators(prior):
            word = des.partition(" ")[0]
            # The conflict rule, and the reason this module exists in this
            # shape: if the new question says "system 4", carrying "system 1"
            # from the previous turn would retrieve the wrong system and read
            # perfectly plausible doing it.
            if word in have_designator_words:
                continue
            if des not in carried:
                carried.append(des)
                have_designator_words.add(word)

    # A question that still has almost no subject of its own also borrows the
    # earlier topic words. These are OR-ed by the query builder rather than
    # required, so they steer retrieval without excluding anything.
    #
    # Threshold is < 2, not < 3. "tell me about system design" has two content
    # words of its own ("system", "design") - a complete, self-sufficient
    # subject - and used to still qualify under < 3, dragging in up to four
    # unrelated topic words from whatever was asked earlier in the same
    # conversation (a prior "wave equation" question leaking "wave", "4.00",
    # "inherent" into a plain system-design query, and burying the real
    # subject under noise the corpus has nothing to match). A question with
    # only zero or one content words of its own ("the minimum", "curing
    # time") still has no real subject and still needs the borrow; two or
    # more content words is already enough of a subject on its own.
    if len(_content_words(question)) < 2:
        borrowed_from = " ".join(prior_questions[-FOLLOWUP_WINDOW:])
        # Every token belonging to a designator in the earlier text is off
        # limits. A designator dropped by the conflict rule above must not
        # sneak back in as a loose topic word - carrying the "1" out of
        # "system no. 1" into a question about system 4 is the same wrong
        # answer by a quieter route.
        designator_tokens = {
            t for d in fts_index.find_designators(borrowed_from)
            for t in d.lower().split()
        }
        skip = have_words | {w for c in carried for w in _content_words(c)}
        topics: list[str] = []
        for w in _content_words(borrowed_from):
            if w in skip or w in topics or w in designator_tokens:
                continue
            if has_own_number and _NUMBER.match(w):
                continue
            topics.append(w)
            if len(topics) >= MAX_TOPIC_TERMS:
                break
        carried.extend(topics)

    if not carried:
        return question, []
    return f"{question} {' '.join(carried)}", carried


# ------------------------------------------------------------- conversations


def create_conversation(title: str = "New conversation", document_id: str | None = None,
                        owner_user_id: str | None = None) -> dict:
    """Start a conversation, recording who started it.

    `owner_user_id` is what every later read is checked against. It was a
    column for weeks before anything wrote it - 0 of 81 rows populated on the
    demo database - and the existence of the column made the table LOOK owned
    while every read path ignored it. Under `disabled` there is no identity and
    the owner is NULL; under `demo_required` the route refuses to create a
    conversation with no owner, because a conversation nobody owns is one
    nobody can ever read again.
    """
    conn = connect()
    now = _now()
    cid = f"conv_{uuid.uuid4().hex[:12]}"
    with conn:
        conn.execute(
            """INSERT INTO conversations (id, title, document_id, message_count,
                                          created_at, updated_at, owner_user_id)
               VALUES (?, ?, ?, 0, ?, ?, ?)""",
            (cid, title[:TITLE_MAX], document_id, now, now, owner_user_id),
        )
    return get_conversation(cid)


def get_conversation(conversation_id: str) -> dict:
    row = connect().execute(
        "SELECT * FROM conversations WHERE id = ?", (conversation_id,)
    ).fetchone()
    if row is None:
        raise ConversationNotFound(conversation_id)
    return dict(row)


#: `list_conversations(owner=EVERYONE)` means the unrestricted scope - auth is
#: off and there is no identity to filter by. It is a distinct sentinel and not
#: None, because None is the OWNER VALUE of every legacy row, and a caller that
#: passed None meaning "no filter" would be handed exactly the conversations
#: the plan says nobody may read. The two must not be confusable.
EVERYONE = object()


def list_conversations(limit: int = 20, offset: int = 0,
                       owner: str | None | object = EVERYONE,
                       include_unowned: bool = False) -> dict:
    """Recent conversations, most recently used first.

    Filtered IN THE QUERY on `owner_user_id`, for the reason /api/documents
    already gives: dropping rows in Python works while there is no LIMIT and
    turns into a leak the day there is one. Both the page and `total` are
    filtered, so the count never admits to rows the page will never show.

    An owner of None (an unauthenticated caller under demo_required) matches
    NOTHING - `owner_user_id = NULL` is false in SQL for every row, including
    the legacy rows whose owner is NULL. That is the behaviour plan line 1017
    requires and it falls out of the comparison rather than from a branch.

    `include_unowned` adds the NULL-owner rows to `owner`'s own. The route
    passes it for the admin capability only - the decision for the legacy rows
    - and it is a separate flag rather than a magic owner value so that a
    caller passing owner=None can never receive them by accident.
    """
    conn = connect()
    if owner is EVERYONE:
        where, args = "", []
    elif include_unowned:
        where, args = " WHERE (c.owner_user_id = ? OR c.owner_user_id IS NULL)", [owner]
    else:
        where, args = " WHERE c.owner_user_id = ?", [owner]
    rows = conn.execute(
        f"""SELECT c.*,
                  (SELECT text FROM messages m
                    WHERE m.conversation_id = c.id AND m.role = 'user'
                    ORDER BY m.ordinal LIMIT 1) AS first_question
           FROM conversations c{where}
           ORDER BY c.updated_at DESC, c.created_at DESC
           LIMIT ? OFFSET ?""",
        [*args, limit, offset],
    ).fetchall()
    total = conn.execute(
        "SELECT COUNT(*) FROM conversations c" + where, args).fetchone()[0]
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "conversations": [dict(r) for r in rows],
    }


def delete_conversation(conversation_id: str) -> int:
    get_conversation(conversation_id)
    conn = connect()
    with conn:
        conn.execute("DELETE FROM messages WHERE conversation_id = ?", (conversation_id,))
        cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
    return cur.rowcount


def _row_to_message(r) -> dict:
    return {
        "id": r["id"],
        "conversation_id": r["conversation_id"],
        "ordinal": r["ordinal"],
        "role": r["role"],
        "text": r["text"],
        "resolved_question": r["resolved_question"],
        "carried_terms": json.loads(r["carried_terms"]) if r["carried_terms"] else [],
        "answer_type": r["answer_type"],
        "reason": r["reason"],
        "explains_id": r["explains_id"],
        "payload": json.loads(r["payload"]) if r["payload"] else None,
        "created_at": r["created_at"],
    } | _lifted(r["payload"])


def _lifted(raw: str | None) -> dict:
    try:
        payload = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        payload = {}
    return {k: payload[k] for k in _LIFTED if isinstance(payload, dict) and k in payload}


#: What a reopened assistant turn shows when it cites a document the caller
#: can no longer read. Fixed text: the notice itself must not name the document.
WITHHELD_TEXT = (
    "This answer cited a document you no longer have access to, so it is not shown."
)
_ID_LIST_KEYS = frozenset({"scope_ids", "document_ids", "derived_document_ids", "context_document_ids"})


def referenced_document_ids(value) -> set[str]:
    """Every document id a stored payload refers to, at any depth.

    Walks the whole structure rather than a list of known keys, so a field
    added to the payload later is covered without anyone remembering this.
    """
    found: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "document_id" and isinstance(item, str):
                found.add(item)
            elif key in _ID_LIST_KEYS and isinstance(item, list):
                found.update(x for x in item if isinstance(x, str))
            else:
                found |= referenced_document_ids(item)
    elif isinstance(value, list):
        for item in value:
            found |= referenced_document_ids(item)
    return found


def _withhold(message: dict) -> dict:
    return {
        **{k: v for k, v in message.items() if k not in _LIFTED},
        "text": WITHHELD_TEXT,
        "payload": {"withheld": True},
        "reason": "cited document no longer readable",
        "answer_type": None,
    }


def get_messages(conversation_id: str, *, allowed_document_ids: frozenset[str],
                 user_key: str | None = None, analysis_open: Callable[[dict], bool] | None = None) -> list[dict]:
    """Every turn, filtered by what the caller may read NOW.

    A stored answer is a copy of document text taken when it was asked. A
    grant revoked since then must still hide it, so an assistant turn citing
    any document outside `allowed_document_ids` is withheld whole - text and
    payload - not partially redacted: its prose quotes the passages too.
    Required and keyword-only, like every other scope parameter.
    `analysis_open`: for an answer of the side panel's analyst, which rests on contractor questions and their attachments too
    (`chat_analyst.still_open`); not given, it is held to `allowed_document_ids` like any other (what a model reads as history).
    """
    get_conversation(conversation_id)
    rows = connect().execute(
        "SELECT * FROM messages WHERE conversation_id = ? ORDER BY ordinal",
        (conversation_id,),
    ).fetchall()
    messages = []
    for r in rows:
        message = _row_to_message(r)
        shut = message["role"] == "assistant" and (
            not analysis_open(message["payload"]) if analysis_open is not None and ((message["payload"] or {}).get("analysis") or ((message["payload"] or {}).get("quick") or {}).get("everything"))
            else bool(referenced_document_ids(message["payload"]) - allowed_document_ids))
        if shut:
            message = _withhold(message)
        messages.append(message)
    # The caller's own "Was this right?" and any comment filed from an answer
    # (chat redesign PR 5), so a reopened chat shows them as they were left.
    # A filing is shown only while its document is readable, like the answer.
    from . import chat_actions
    ids = [m["id"] for m in messages if m["role"] == "assistant"]
    if user_key is not None:
        mine = chat_actions.feedback_for(ids, user_key=user_key)
        for m in messages:
            if m["id"] in mine:
                m["feedback"] = mine[m["id"]]
    filed = chat_actions.filed_for(ids)
    for m in messages:
        f = filed.get(m["id"])
        if f and f["document_id"] in allowed_document_ids:
            m["filed_comment"] = f
    return messages


#: Words that point back at what an earlier turn talked about.
_BACK_REFERENCE = re.compile(r"\b(?:it|its|that|this|they|them|their|those|these|there|the\s+same)\b", re.IGNORECASE)


def _leans_back(question: str) -> bool:
    """The question leans on an earlier turn: it points back (an anaphor: "and ITS curing time?") or has no complete subject of its
    own ("and the second one?"). An "and ..." opener alone is not enough: "and what is the boiling point of water?" is a complete,
    self-contained question (review of #2099)."""
    lowered = (question or "").strip().lower()
    if _BACK_REFERENCE.search(lowered):
        return True
    rest = _OPENER_ALONE.sub("", lowered)  # judged without its "and ..." opener; a substantial request stands on its own (is_followup)
    return bool(rest) and is_followup(rest)


def _sweep_asked(question: str, model: str | None, selection: frozenset[str], document_id: str | None) -> bool:
    """The whole-contract sweep would take this message (`chat_contracts.asks`, Claude chosen, nothing picked): it keeps its trigger."""
    if model != chat_model.CLAUDE or selection or document_id:
        return False
    from . import chat_contracts

    return chat_contracts.enabled() and chat_contracts.asks(question)


#: The openers of a continuation ("and", "also", "what about"), taken off before the question itself is judged.
_OPENER_ALONE = re.compile(r"^(?:and|also|plus|then|so|but|what\s+about|how\s+about)\b[\s,]*", re.IGNORECASE)


def _library_conversation(conversation_id: str, recent: int = 4) -> bool:
    """One of the last `recent` answers of this chat was a document turn (its route, or the passages it read). Read for routing
    only: a yes or no; nothing of the earlier turn is carried by it."""
    rows = connect().execute(
        "SELECT payload FROM messages WHERE conversation_id = ? AND role = 'assistant' ORDER BY ordinal DESC LIMIT ?",
        (conversation_id, recent),
    ).fetchall()
    for r in rows:
        try:
            payload = json.loads(r["payload"] or "{}") or {}
        except (TypeError, ValueError):
            continue
        if payload.get("route") == intent_mod.DOCUMENT or payload.get("passages"):
            return True
    return False


def prior_user_questions(conversation_id: str, window: int = FOLLOWUP_WINDOW) -> list[str]:
    """The last `window` USER questions, oldest first.

    Restricted to role='user' in SQL rather than filtered afterwards, so no
    future edit here can accidentally start feeding answers back in.

    A greeting is stored as a user turn - it belongs in the transcript - but
    it is not a question and must never become context for one. Typing "hi",
    "thanks", then "what is ndft" searched for "what is ndft hi thanks" and
    refused a question the document answers. Non-questions are dropped here,
    and a wider window is read so dropping them does not silently shorten it.
    """
    rows = connect().execute(
        """SELECT text FROM messages
           WHERE conversation_id = ? AND role = 'user' AND text IS NOT NULL
           ORDER BY ordinal DESC LIMIT ?""",
        (conversation_id, window * 4),
    ).fetchall()
    questions = [
        r["text"] for r in rows if intent_mod.is_document_question(r["text"])
    ]
    return list(reversed(questions[:window]))


def _insert_message(conn, conversation_id: str, **fields) -> dict:
    """Append one message and advance the conversation, in one transaction.

    The message and the conversation's counters move together for the same
    reason every other state transition in this codebase does: a stored
    message with a stale message_count is a conversation that renders wrong.
    """
    now = _now()
    mid = f"msg_{uuid.uuid4().hex[:12]}"
    with conn:
        # THE NEXT ORDINAL IS CHOSEN INSIDE THE INSERT, NOT BEFORE IT. It used
        # to be read by a SELECT that ran before the INSERT took the write
        # lock, so two requests in one conversation could both read the same
        # MAX(ordinal) and the second INSERT failed the (conversation_id,
        # ordinal) unique index - HTTP 500 at 20 concurrent engineers, and
        # when it hit the answer turn the question was left without its
        # answer (scripts/load_test.py, 2026-09-29). One INSERT ... SELECT is
        # one write statement: SQLite holds the write lock from the read of
        # MAX to the insert, so no other writer can take the same number.
        conn.execute(
            """INSERT INTO messages
                 (id, conversation_id, ordinal, role, text, resolved_question,
                  carried_terms, answer_type, reason, explains_id, payload, created_at)
               SELECT ?, ?, COALESCE(MAX(ordinal), 0) + 1, ?, ?, ?, ?, ?, ?, ?, ?, ?
               FROM messages WHERE conversation_id = ?""",
            (
                mid,
                conversation_id,
                fields["role"],
                fields.get("text"),
                fields.get("resolved_question"),
                json.dumps(fields["carried_terms"]) if fields.get("carried_terms") else None,
                fields.get("answer_type"),
                fields.get("reason"),
                fields.get("explains_id"),
                json.dumps(fields["payload"]) if fields.get("payload") is not None else None,
                now,
                conversation_id,
            ),
        )
        conn.execute(
            """UPDATE conversations
               SET message_count = message_count + 1, updated_at = ?
               WHERE id = ?""",
            (now, conversation_id),
        )
    row = conn.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()
    return _row_to_message(row)


def _title_from(question: str) -> str:
    cleaned = " ".join(question.split())
    return cleaned[:TITLE_MAX] if cleaned else "New conversation"


#: The parts of an answer worth replaying when a conversation is reopened.
#: Deliberately explicit rather than storing the whole response, so a future
#: field cannot silently start being persisted.
_PAYLOAD_KEYS = (
    "passage", "supporting", "passages", "cited", "rejected_citations",
    "retrieval_mode", "reranked", "candidates_considered", "model",
    "prompt_tokens", "output_tokens", "seconds", "timings",
    "input_kind", "examples", "answer_passages", "lexical",
    # Without this, reopening a conversation would show a complete-looking
    # answer with the partial-coverage warning silently gone - worse than
    # never having shipped the field.
    "coverage", "summary_coverage", "evidence_removed",
    # several selected papers (note A, 25 Nov 2026): reopened without them, "read 8 of 10" and the Review offer would vanish
    "paper_coverage", "review_offer",
    # a comparison of picked papers (package 009): reopened without it, the values table and what was read would vanish
    "document_comparison",
    # The same reason, three more times. Reopened without `corpus`, a two-part reply
    # would lose its database half; without `counts_bounded`, a re-bounded
    # count would lose the note that says it was; without `truncated`, a cut-off
    # answer would reopen looking complete.
    "corpus", "counts_bounded", "truncated",
    # Plan C3: a comparison's own side breakdown - reopened without it, a
    # per-side answer would look like one undivided search.
    "comparison",
    # B6C: what the question was understood to be about, and any document
    # ambiguity - reopened without them, a scoped answer would look unscoped.
    "understanding", "scope_ambiguity",
    # Plan step 4: which clause applies when clauses differ by condition -
    # reopened without it, an options answer would look like one answer.
    "condition_choice",
    # B8: the answer-level verdict, reopened exactly as it was given.
    "answerability",
    # Chat redesign (2026-09-26): what the answer says about itself - see
    # chat_presentation. Additive: a turn stored before these existed simply
    # has none of them, and renders as it always did.
    "answer_kind", "used_line", "sources", "verification", "steps",
    "suggestions", "draft", "provider", "cost_usd", "history_turns",
    # Audit 101: the reader asked for Claude and the local model answered.
    "requested_provider", "provider_note",
    "route", "notices", "claims", "claims_removed", "removed_points", "rewrite_of", "records", "cancelled",
    # A rewrite/action of a DOCUMENT turn carries that turn's document ids
    # (chat_answers.rewrite), so a revoked grant withholds the reworded copy
    # exactly as it withholds the original.
    "derived_document_ids",
    # the documents whose picture readings an answer read as context: a revoked grant withholds the answer too
    "context_document_ids",
    # Chat redesign PR 6: the web lane's consent and what it sent.
    "web_phrase", "web_available", "web_searched",
    # the papers this turn was asked with ("@ a document"): a reopened chat picks them again, shown, so a follow-up keeps its
    # scope unless the person removes them (owner's live test); a revoked grant withholds the turn (its document_id)
    "picked",
    # the server's number check of each chart/diagram block, keyed by the block's hash (chat_visual_blocks.finalize_result)
    "visual_checks",
    # statements the evidence check did not show, kept to be opened and labelled "not verified" (chat_presentation.unverified_points)
    "unverified_points", "unverified_more",
    # W18 (e): the original page pictures an answer shows ({document_id, page, name, why}); the person's access decides each
    "page_pictures",
    # W18 (f): the document a "that drawing / the second one" resolved to ({document_id, page}); the turn is withheld with it
    "reference",
    # W18 PR 3: the contract sweep's coverage counts (`chat_contracts`), counts only
    "contract_coverage",
    # W18 PR 3: the background job of a whole-contract investigation ({job_id, state}); the screen follows it
    "contract_job",
    # W19 F2: the project facts the turn used (fact ids, the dates code calculated, counts; never a note or a passage's words)
    "project_facts",
    # a weak fit read by the model and labelled (`answer.WEAK_MATCH_NOTICE`): the label survives a reload
    "weak_match",
    # which engine wrote the answer (`chat_presentation.engine`): a reopened turn says it too
    "engine",
    # the lane that answered ("claude_app" / "claude_api") when no model name is recorded: the wording never claims another lane
    "lane",
    # goal 8: the answer used the library's counts (`chat_library_counts`): never sent to a model as history (`chat_model.history`)
    "library_counted",
    # the in-app assistant: the queries an answer names, for the screen's links (`chat_queries`); never read by a model
    "query_records",
    # ... and what its analyst found, for the screen's cards (`chat_analyst`): its papers are `context_document_ids`, so a revoked grant withholds it
    "analysis",
    # ... and a known question's answer, for the screen's points and its next step (`chat_quick`): counts; a paper it names is in `context_document_ids`
    "quick",
)

#: Payload keys lifted to the top of a message, so the Chat screen reads one
#: shape for a fresh answer and a reopened one.
_LIFTED = ("answer_kind", "used_line", "sources", "verification", "steps",
           "suggestions", "draft", "notices", "model", "provider", "seconds", "cost_usd",
           "requested_provider", "provider_note", "paper_coverage", "review_offer", "document_comparison", "picked") + (
    "visual_checks", "unverified_points", "unverified_more", "page_pictures", "reference", "contract_coverage", "contract_job",
    "weak_match", "engine", "query_records", "analysis", "quick")  # the server's number check of each chart/diagram block (chat_visual_blocks)


def picked_papers(conn, document_ids, allowed_document_ids: frozenset[str]) -> list[dict]:
    """The papers a turn was asked with, as the person picked them ({document_id, name}): only ones they may read (an
    intersection, never a union), in the order picked."""
    from . import chat_agentic

    allowed = frozenset(allowed_document_ids)
    return [{"document_id": d, "name": chat_agentic._shown_name(conn, d) or d}
            for d in dict.fromkeys(str(x) for x in document_ids or ()) if d in allowed]


def _payload(result: dict) -> dict:
    return {k: result[k] for k in _PAYLOAD_KEYS if k in result}


def conversation_document_ids(conversation_id: str) -> set[str]:
    """Every document any stored turn of this conversation refers to
    (`referenced_document_ids` over each payload). #806 S3: the history a
    chat prompt carries is made of these turns, so they are what the turn
    declares to the Claude lane - all of them, whatever the history budget
    later keeps, because declaring too much can only refuse, never leak."""
    found: set[str] = set()
    for row in connect().execute(
            "SELECT payload FROM messages WHERE conversation_id = ?", (conversation_id,)):
        try:
            found |= referenced_document_ids(json.loads(row["payload"] or "{}"))
        except (TypeError, ValueError):
            continue
    return found


def _declaring_the_conversation(fn):
    """Run a chat turn with the conversation's documents declared for the
    Claude lane (#806 S3); the call sites inside add what they retrieve or
    read. `functools.wraps` keeps the turn's own signature and defaults."""
    import functools

    @functools.wraps(fn)
    def declared(conversation_id: str, question: str, *args, **kwargs):
        from . import claude_approved, claude_only
        if claude_only.on() and kwargs.get("model") in (None, "", "auto"):
            # CLAUDE-ONLY REASONING (owner, 16 Dec 2026): a turn with no engine named is a Claude turn (the connected app, with its
            # own binding and consent below); an explicit Local choice stays Local and is refused in plain words (`chat_model`)
            kwargs["model"] = chat_model.CLAUDE
        # An explicit Claude+document choice is per-request consent for exactly
        # those files. It replaces old conversation scope, while tool reads
        # remain bounded by `allowed_document_ids` inside `ask`.
        selected = frozenset(kwargs.get("document_ids") or ())
        if not selected:
            explicit_doc = kwargs.get("document_id")
            if explicit_doc is None and len(args) > 1:
                explicit_doc = args[1]  # ask's positional document_id
            if explicit_doc:
                selected = frozenset({explicit_doc})
        if kwargs.get("model") == "claude" and selected:
            with claude_approved.per_request_consent(selected):
                return fn(conversation_id, question, *args, **kwargs)
        if kwargs.get("model") == "claude" and chat_continuation.app_lane(kwargs.get("model")):
            # W19: through the connected Claude app every document the person may open NOW may go (owner, 1 Dec 2026 21:43 and
            # 21:45 PKT), so the history covers their current read access (re-checked: grants, block file). The lane is decided
            # ONCE here and the turn is bound to it: `ask` declares the documents of exactly the turns it gives the model (consented
            # for the app only), and while bound no request of this turn goes to the Claude API (`chat_model.provider`, the gate)
            readable = chat_continuation.app_readable(frozenset(kwargs.get("allowed_document_ids") or ()))
            with claude_approved.carrying(()), chat_continuation.app_turn(
                    readable, chat_continuation.hidden_turns(conversation_id, readable)):  # fmt: skip
                return fn(conversation_id, question, *args, **kwargs)
        if kwargs.get("model") == "claude":
            # Claude may still answer a general question, but a selected model
            # alone is not consent to send documents from chat history (the Claude API's rule, unchanged).
            with claude_approved.carrying(()):
                return fn(conversation_id, question, *args, **kwargs)
        declared_ids = set(conversation_document_ids(conversation_id))
        if chat_project_facts.enabled() and chat_project_facts.local_lane(kwargs.get("model")):
            # W19 F2: the project facts a local turn may give the model are declared with their scope documents (nothing leaves; a
            # request that ever reached the Claude API would be refused for them, never sent)
            with connect() as facts_conn:
                declared_ids |= chat_project_facts.gather(
                    facts_conn, frozenset(kwargs.get("allowed_document_ids") or ()), lane=chat_project_facts.LANE_LOCAL,
                    user_id=kwargs.get("asker_user_id")).document_ids()  # fmt: skip
        with claude_approved.carrying(declared_ids):
            return fn(conversation_id, question, *args, **kwargs)
    return declared


#: The notice of a Claude-mode turn whose document tools had no documents to read (planner 19 Nov 02:05).
NO_DOCUMENTS_NOTICE = (
    "No documents were given to search, so this answer does not come from your documents. Choose documents with @, "
    "or open the Claude app on this computer, which searches the whole library."
)
#: The same notice when the Claude app is connected (owner's corrective action 1, 2 Dec 2026): a question about the documents is
#: read by the app over the documents the person may open, so the local model is not the only way to search them.
NO_DOCUMENTS_NOTICE_APP = (
    "No documents were searched for this answer: none of the documents you may open could be read by the Claude app for it "
    "(a blocked file is not named)."
)
#: The notice of a "check in my documents" follow-up asked in Claude mode with no document chosen: searched locally.
LOCAL_LIBRARY_NOTICE = (
    "No documents were chosen for Claude, so your whole library was searched on the local model on this computer; "
    "nothing was sent."
)
#: The same follow-up when the Claude app was asked to search the library and did not give the answer (owner, 15 Dec 2026: say what
#: really happened; the reason is the notice beside it): never "no documents were chosen".
LOCAL_LIBRARY_NOTICE_APP = (
    "The Claude app's search of your library did not give this answer (the reason is below), so your whole library was searched "
    "on the local model on this computer; nothing was sent."
)


@_declaring_the_conversation
def ask(
    conversation_id: str,
    question: str,
    tier: str = "extract",
    document_id: str | None = None,
    limit: int | None = None,
    explain_of: str | None = None,
    *,
    allowed_document_ids: frozenset[str],
    progress_id: str | None = None,
    model: str | None = None,
    include_unowned_records: bool = False,
    query_attachment_ids: frozenset[str] = frozenset(),
    document_ids: frozenset[str] | None = None,
    web: bool = False,
    asker_user_id: str | None = None,
    asker_unrestricted: bool = False,
    query_id: str | None = None,
    analyst: bool = False,
    facts: str | None = None,
) -> dict:
    """Answer a question inside a conversation and persist both turns.

    `query_id`: the technical query open beside the assistant. "Is it approved" is answered from its record; any other question that
    points at it is asked with the query named, its attachments' words only where this turn's engine may have them.

    `facts`: what the app itself gives the analyst beside a fixed question of its own (`assistant_today`): no way of answering is chosen by these
    words, and only the analyst may answer.

    `analyst`: asked in the side panel. What code cannot count there is answered by `chat_analyst`, from every contractor question the person
    may see and the papers it opens.

    `explain_of` is the Tier 2 path: it upgrades an existing extract answer
    rather than asking a new question, so the conversation does not grow a
    duplicate user turn every time the reader presses Explain, and the
    already-resolved question is reused rather than resolved a second time.

    `limit` defaults to `settings.answer_top_k` (answer.gate_candidates): the
    chat considers the same top-k the benchmark reports recall at.
    """
    conversation = get_conversation(conversation_id)
    selected_document = document_id
    document_id = document_id or conversation["document_id"]
    # "@ a document" (chat redesign 2h): the documents the reader picked.
    # AN INTERSECTION, NEVER A UNION (CLAUDE.md rule 5) - a picked id the
    # caller may not read is simply not searched. It narrows RETRIEVAL only;
    # what the model may remember of the conversation is still the caller's
    # whole permission, so picking a document does not blank the history.
    retrieval_allowed = (allowed_document_ids & frozenset(document_ids)
                         if document_ids else allowed_document_ids)
    claude_document_selection = (frozenset(document_ids) if document_ids else
                                 frozenset({selected_document}) if selected_document else
                                 frozenset())
    # the documents the reader PICKED for this turn (the picker's list, else the one document sent with the turn): a whole-document
    # question about one picked document reads all of it (`intent.is_collection_summary`) on the local model; on Claude one picked
    # document (and a request with no engine or "auto", which may be Claude-first) keeps its own route exactly as before (its
    # investigation reads the paper; a count of 0 and 1 were the same there)
    picked_count = len(claude_document_selection)
    if model != chat_model.LOCAL and picked_count == 1:
        picked_count = 0
    history_allowed = allowed_document_ids
    # W19: on the connected Claude app with nothing picked, the person's current read access less blocked files
    # (`chat_continuation.app_readable`, set by `_declaring_the_conversation` with the documents declared); else the old rule
    app_turn = chat_continuation.current_app_turn() if model == "claude" and not claude_document_selection else None
    if model == "claude":
        # the history of the app lane follows CHAT_CONTINUATION_ENABLED (its way back); the binding itself does not (15 Dec 2026)
        history_allowed = (allowed_document_ids & claude_document_selection if claude_document_selection else
                           allowed_document_ids & app_turn.readable if app_turn is not None and chat_continuation.enabled()
                           else frozenset())  # fmt: skip
    continuation: chat_continuation.Decision | None = None
    continuation_result: dict | None = None
    continuation_notices: list[str] = []
    # W19 F2: the intent step's own answer (kept when it says "a new question") and the passages of the answer it works on
    intent_decision: chat_continuation.Decision | None = None
    intent_step_ran = False
    facts_passages: list[dict] = []
    if app_turn is not None and chat_continuation.enabled():
        # the history the model is given this turn, built ONCE (the budget `memory` uses on Claude); the documents of exactly those
        # turns are declared and consented for the app, and nothing else of the chat is
        sent_ids: set[str] = set()
        # an Explain upgrade sees the turns before the question it explains, as `memory` gives it (before_ordinal)
        asked_at = connect().execute(
            "SELECT MAX(u.ordinal) FROM messages u JOIN messages t ON t.conversation_id = u.conversation_id "
            "WHERE t.id = ? AND t.conversation_id = ? AND u.role = 'user' AND u.ordinal < t.ordinal",
            (explain_of, conversation_id)).fetchone()[0] if explain_of is not None else None  # fmt: skip
        sent_turns = chat_model.history(conversation_id, allowed_document_ids=history_allowed, before_ordinal=asked_at,
                                        token_budget=settings.chat_history_token_budget, ids_out=sent_ids, app_lane=True)
        app_turn.transcript, app_turn.turns = chat_model.transcript(sent_turns), len(sent_turns)
        app_turn.declare(sent_ids)
        if app_turn.hidden:
            continuation_notices.append(chat_continuation.HIDDEN_NOTICE.format(n=app_turn.hidden))
    if document_ids and document_id not in retrieval_allowed:
        # the picked documents win over the conversation's older single scope
        document_id = None
    # the technical query open beside the assistant: its standing is told by code; any other question that points at it is named below,
    # after the typed words were routed. The typed words are what is stored; the name serves this turn's search only.
    beside = {"user_id": conversation.get("owner_user_id"), "is_admin": include_unowned_records, "readable": allowed_document_ids | query_attachment_ids}
    open_query = query_id if explain_of is None and not document_ids and document_id is None else None
    # a question the word rules cannot place whole is read by the connected Claude app into a closed form; code counts either way
    asked_back = chat_query_reader.asked_back(conversation_id)
    reader = chat_query_reader.for_turn(asked_back, app_turn is not None)
    of_open_query = chat_queries.answer(question, **beside, about=open_query, reader=reader, replying=asked_back is not None) if open_query else None
    named: chat_queries.Named | None = None
    conn = connect()
    understood: dict | None = None
    reference: dict | None = None
    documents_map: dict[str, str] = {}
    route_kind = intent_mod.DOCUMENT
    routed: dict = {"styles": [], "small_talk": None, "compliance": False, "text": question}

    if explain_of is not None:
        target = conn.execute(
            "SELECT * FROM messages WHERE id = ? AND conversation_id = ?",
            (explain_of, conversation_id),
        ).fetchone()
        if target is None or target["role"] != "assistant":
            raise MessageNotFound(explain_of)
        asked = conn.execute(
            """SELECT * FROM messages
               WHERE conversation_id = ? AND role = 'user' AND ordinal < ?
               ORDER BY ordinal DESC LIMIT 1""",
            (conversation_id, target["ordinal"]),
        ).fetchone()
        if asked is None:
            raise MessageNotFound(explain_of)
        user_message = _row_to_message(asked)
        resolved = asked["resolved_question"] or asked["text"]
        original = typed = asked["text"]
        # the scope the original answer was retrieved under, reused
        try:
            understood = (json.loads(target["payload"] or "{}") or {}).get("understanding")
        except (TypeError, ValueError):
            understood = None
    else:
        original = typed = question
        # OWNER ORDER 2026-09-26 (chat redesign, 2c): ROUTED BEFORE ANYTHING
        # IS SEARCHED. Only a document-kind message reaches retrieval; small
        # talk, general questions, rewrites, actions and record searches never
        # do - so none of them can produce a passage, a citation or a finding.
        previous = last_answer(conversation_id, allowed_document_ids=history_allowed)
        in_scope = bool(selected_document or conversation["document_id"] or document_ids)
        routed = intent_mod.route(
            question, has_previous_answer=previous is not None,
            document_in_scope=in_scope, web_enabled=web)
        if previous is None and model == chat_model.CLAUDE and not claude_document_selection:
            # Claude mode hides the earlier answer from the model, not from the router: "check in database" re-asks the
            # reader's own earlier QUESTION of the documents (on the local model, below; planner 19 Nov 02:00). Any other
            # rewrite still has no previous answer to rewrite.
            again = intent_mod.route(
                question, has_previous_answer=last_answer(
                    conversation_id, allowed_document_ids=allowed_document_ids) is not None,
                document_in_scope=in_scope, web_enabled=web)
            if again["kind"] == intent_mod.REWRITE and "check_documents" in again["styles"]:
                routed = again
        route_kind = routed["kind"]
        tier = routed.get("tier") or tier
        # OWNER'S RULE (live test, 2 Dec 2026 21:15 PKT): a question about the project, contract, documents, queries or standards
        # searches the library, in new chats and follow-ups alike, on both engines. Project words make it one whatever the phrasing
        # ("Answer as COMPANY" is a voice, never a reason to stop searching); a follow-up ("and its curing time?") in a chat whose
        # earlier turns were document turns stays one. A self-contained general question ("what is a gate valve", "the boiling
        # point of water") stays general, even in such a chat. Access is unchanged.
        # A request for help with a task ("help me implement FEED documentation for an EPC project") stays general knowledge,
        # labelled (owner order, chat redesign 2c, 26 Sep 2026): it asks for advice, not for what the documents say.
        if not routed.get("small_talk") and intent_mod.classify(question) != intent_mod.ADVICE_REQUEST and (
            (route_kind in (intent_mod.EITHER, intent_mod.GENERAL) and chat_agentic.library_question(question))
            or (route_kind == intent_mod.EITHER and _leans_back(question) and _library_conversation(conversation_id))
        ):
            route_kind = intent_mod.DOCUMENT
        elif route_kind == intent_mod.DOCUMENT and chat_agentic.everyday_phrase(question) and not chat_agentic.library_question(question):
            # "the standard deviation of a sample" names no document: the router's word "standard" is an everyday phrase here
            route_kind = intent_mod.EITHER
        # W18 (f): "that drawing", "the second one": an item of the PREVIOUS ANSWER (its page pictures or numbered sources, ids and
        # pages only), resolved by code against what the caller may still read; the assumption is stated, an unclear one asks once
        if (bool(getattr(settings, "chat_followup_references_enabled", True)) and not routed.get("small_talk") and not in_scope
                and chat_reference.mentions(question) is not None):
            reference = chat_reference.resolve(
                question, last_answer(conversation_id, allowed_document_ids=allowed_document_ids), allowed=allowed_document_ids)
            if reference and reference.get("item") and route_kind == intent_mod.GENERAL:
                route_kind = intent_mod.DOCUMENT
            elif reference and reference.get("clarify"):
                route_kind = intent_mod.GENERAL
        # The side panel's own thinking answer came last: "why?" and "make it shorter" are about THAT answer, which its analyst reads again
        # (`chat_analyst._earlier`); never about an older document answer, and never small talk.
        of_analysis = analyst and app_turn is not None and not in_scope and not routed.get("command") and chat_analyst.came_last(conversation_id)
        if of_analysis and routed.get("small_talk") == "not_a_question" and chat_analyst.ASKS_ON.search(question):
            routed = {**routed, "small_talk": None}
        # W19 CONTINUATION: the previous answer was a document turn the person may still read -> ONE intent step on this turn's own
        # engine reads whether this message works on it (`chat_continuation.decide`); code validates the answer and keeps access.
        # Slash commands, small talk, the web, records, an action on the answer and the whole-contract sweep keep their own routes.
        # A SHORT follow-up of a document answer ("why?", "and?", "ok and the dates?") is not small talk until the step says so
        # (review B of #2223: "why" was answered as small talk with the @ notice). Greetings, thanks and farewells stay small talk.
        # With documents picked (or the chat's own document) the word routes already keep the scope: the step runs there only for
        # another FORM of the answer (a chart, Gantt chart, timeline, table, diagram), to tell a rework from a new question.
        short = routed.get("small_talk") in chat_continuation.SHORT_FOLLOW_UPS
        # The newest answer may be a general one while the document answer is a turn or two back ("what is a gate valve", then
        # "show me a Gantt chart"): a visual or short follow-up then works on the last document answer the person may still read.
        anchor = previous if chat_continuation.is_document_turn(previous) else None
        if (anchor is None and chat_continuation.enabled() and (short or set(routed["styles"]) & set(chat_continuation.VISUAL_FORMATS))
                and not routed.get("command")):
            anchor = last_document_answer(conversation_id, allowed_document_ids=history_allowed)
        if (of_open_query is None and not of_analysis and chat_continuation.enabled() and anchor is not None and (not routed.get("small_talk") or short)
                and not routed.get("command") and route_kind not in (intent_mod.WEB, intent_mod.RECORDS, intent_mod.ACTION)
                and (not in_scope or set(routed["styles"]) & set(chat_continuation.VISUAL_FORMATS))
                and not (reference and reference.get("clarify")) and not _sweep_asked(original, model, claude_document_selection,
                                                                                         document_id)):  # fmt: skip
            if anchor is previous:
                transcript = app_turn.transcript if app_turn is not None else chat_model.transcript(
                    chat_model.history(conversation_id, allowed_document_ids=history_allowed, max_turns=chat_continuation.TURNS))
            else:  # from the document answer forward, within the step's own size
                carries: set[str] = set()
                transcript = chat_model.transcript(chat_model.history(
                    conversation_id, allowed_document_ids=history_allowed, from_ordinal=anchor["ordinal"] - 1,
                    max_turns=chat_continuation.TURNS * 2, token_budget=chat_continuation.TRANSCRIPT_CHARS // chat_model.CHARS_PER_TOKEN,
                    ids_out=carries))  # fmt: skip
                if app_turn is not None:
                    app_turn.declare(carries)  # the documents the step's transcript carries, declared like the history's
            continuation = chat_continuation.decide(original, transcript, model=model)
            intent_decision, intent_step_ran = continuation, continuation is not None
            if continuation is None:
                continuation_notices.append(chat_continuation.FALLBACK_NOTICE)
                if route_kind in (intent_mod.EITHER, intent_mod.DOCUMENT) or (short and routed.get("small_talk") == "not_a_question"):
                    # the step failed after a document answer: never the general lane that asks for @; the question is
                    # investigated with the history (the previous answer in it); a word route (a rework, a document question) stands
                    routed, route_kind = {**routed, "small_talk": None}, intent_mod.DOCUMENT
                    tier = "generated"  # it leans on the previous answer: written with the history, never a bare quotation
            elif not continuation.uses_previous_answer:
                continuation = None  # a new question (or small talk after all): routed as it always was
            else:
                routed = {**routed, "small_talk": None}  # it works on the previous answer: never small talk
            if continuation is not None:
                previous = anchor  # the answer this message works on (the newest one when it was a document turn)
            if continuation is None:
                pass
            elif continuation.format == "drawing" and not continuation.needs_more_documents and (pages := chat_continuation.previous_pages(
                    previous, conn, allowed=history_allowed)):  # fmt: skip
                # the original pages the previous answer cites, through the access-checked page-image route; nothing is sent
                continuation_result = {**chat_answers._base(original, "previous_pages"), "answer_type": "guidance",
                                       "answer": chat_continuation.PAGES_ANSWER, "reason": None, "examples": [], "seconds": 0.0,
                                       "page_pictures": pages, "notices": [chat_original_pages.notice(pages)]}  # fmt: skip
                route_kind = intent_mod.DOCUMENT
            elif continuation.needs_more_documents or continuation.format == "drawing":
                # more document text is needed: investigated with the previous answer in the history (never the empty-scope lane)
                route_kind = intent_mod.DOCUMENT
            else:  # the previous answer and its cited sources, re-authorized now (`last_answer` over `history_allowed`)
                route_kind = intent_mod.REWRITE
                routed = {**routed, "styles": chat_continuation.styles_for(continuation)}
        if continuation is not None and previous is not None:
            facts_passages = list((previous.get("payload") or {}).get("passages") or [])  # the answer it works on (re-authorized)
        if app_turn is not None and previous is not None and route_kind in (intent_mod.REWRITE, intent_mod.ACTION):
            # a rework of the previous answer sends that answer and its sources even when the history budget left it out: its
            # documents (re-authorized now: `last_answer` over the readable set, block file honoured) are declared for the app
            app_turn.declare(referenced_document_ids(previous.get("payload") or {}))
        earlier_questions = prior_user_questions(conversation_id)
        carried: list[str] = []
        if (open_query and of_open_query is None and continuation is None and not routed.get("small_talk")
                and route_kind in (intent_mod.DOCUMENT, intent_mod.EITHER)
                # "make it shorter" is about an answer, also where the earlier one may not be seen
                and intent_mod.route(question, has_previous_answer=True, document_in_scope=False, web_enabled=False)["kind"] != intent_mod.REWRITE):
            # what the query is about, from its attachments only where this turn's engine may have them (filed, and the person's own to
            # read); a turn on the Claude API without the app gets the number alone
            named = chat_queries.named(
                routed["text"], open_query, **beside, title=model == chat_model.LOCAL or app_turn is not None,
                papers=allowed_document_ids & app_turn.readable if app_turn is not None else allowed_document_ids)
            if named is not None and not named.title:
                of_open_query = {**chat_answers._base(original, "clarify"), "answer_type": "guidance", "reason": None, "examples": [], "seconds": 0.0,
                                 "answer": f"I know only the number of {named.number or 'this query'} here, not what it is about, so I did not search. "
                                           "Write in a few words what you want to know."}  # fmt: skip
                named = None
            elif named is not None:
                original = question = named.question
                routed, route_kind = {**routed, "text": question}, intent_mod.DOCUMENT
                if app_turn is not None and named.papers:
                    app_turn.declare(named.papers)
        resolved = question
        collection_request = intent_mod.is_collection_summary(
            question, selected_document_count=picked_count)
        if collection_request:
            route_kind = intent_mod.DOCUMENT
        if route_kind in (intent_mod.DOCUMENT, intent_mod.EITHER) and not collection_request:
            resolved, carried = resolve_followup(
                routed["text"], prior_user_questions(conversation_id)
            )
            # Identifiers carried from earlier turns are SOFT: context that
            # steers retrieval, never a requirement (search._keyword_candidates)
            # and never a named document that narrows the scope. The reader
            # makes one hard again by typing it (then it is not carried).
            soft = soft_identifiers(carried)
            # B6C: what the question is about - document scope, clause,
            # ambiguity. Retrieval input only; never an answer. The resolved
            # query is stored and shown, as the follow-up rewrite already was.
            documents_map = understanding_mod.document_names(retrieval_allowed)
            understanding = understanding_mod.understand(
                search_mod.without_terms(resolved, soft) if soft else resolved,
                allowed_document_ids=retrieval_allowed,
                documents=documents_map,
                conversation_document_id=conversation["document_id"],
                context=understanding_mod.prior_context(conversation_id),
            )
            understood = understanding.to_dict()
            understood["soft_identifiers"] = soft
            if reference and reference.get("item"):
                # narrows only (`_document_answer` intersects with the caller's grants); never a selection for Claude
                understood["document_id"] = reference["item"]["document_id"]
                understood["scope_reason"] = reference["assumption"]
            resolved = understanding.retrieval_query
            if soft:
                resolved = f"{resolved} {' '.join(soft)}"
        user_message = _insert_message(
            conn,
            conversation_id,
            role="user",
            text=typed,
            resolved_question=named.short if named else resolved,
            carried_terms=[] if of_analysis else carried,  # the analyst reads the whole conversation: no word was added to a search
        )
        if conversation["message_count"] == 0:
            with conn:
                conn.execute(
                    "UPDATE conversations SET title = ? WHERE id = ?",
                    (_title_from(typed), conversation_id),
                )

    # W19 F2: the person-confirmed project facts (`chat_project_facts`): current date facts of the scopes this person may read on
    # this turn's lane (the app's readable set; the local model: their grants; never sent to the Claude API), when the intent step
    # says the message is about dates or no step answered. A labelled block beside the conversation, never in a passage.
    facts_turn: chat_project_facts.TurnFacts | None = None
    if chat_project_facts.enabled() and chat_project_facts.wanted(intent_decision, step_ran=intent_step_ran):
        facts_lane = chat_project_facts.lane_for(model, app_turn)
        facts_turn = chat_project_facts.gather(
            conn, app_turn.readable & allowed_document_ids if app_turn is not None else allowed_document_ids, lane=facts_lane,
            user_id=asker_user_id)  # fmt: skip
        facts_turn.asked_dates = chat_project_facts.asked_dates(intent_decision, step_ran=intent_step_ran)
        if facts_turn.given:
            facts_turn.computed, facts_turn.refused = chat_project_facts.calculate(
                facts_passages, facts_turn.facts, source_words="the previous answer's source")
            if app_turn is not None:
                app_turn.declare(facts_turn.document_ids())  # declared and consented for the app like the history's documents
    facts_text = facts_turn.block() if facts_turn is not None else ""

    def memory(always: bool = False) -> str:
        """The permission-filtered conversation for the model (chat_model), and the turn's project facts after it (W19 F2)."""
        if not always and tier != "generated":
            return ""
        if facts_text and facts_turn is not None:
            facts_turn.sent = True  # the block goes into this prompt (`chat_project_facts.notices` says so only then)
        return _conversation() + facts_text

    def _conversation() -> str:
        if app_turn is not None and app_turn.transcript is not None:
            # W19: the one history built and declared for this app turn (never rebuilt wider or narrower than what was declared)
            memory.turns = app_turn.turns
            return app_turn.transcript
        local = not chat_model.claude_will_answer(model)
        turns = chat_model.history(
            conversation_id, allowed_document_ids=history_allowed,
            before_ordinal=user_message["ordinal"],
            token_budget=(settings.chat_history_local_token_budget if local
                          else settings.chat_history_token_budget))
        memory.turns = len(turns)
        return chat_model.transcript(turns)
    memory.turns = 0

    # PLAN N7: a count of the library comes from the database, in code,
    # never from a model - on EITHER engine. Decided BEFORE Claude-first for
    # the same reason the spec-shaped gate below is: on Model=Claude, "how
    # many standards do we have and contractor submittals" reached Claude
    # with tools and no counting tool to call, so it answered "I don't have
    # a list everything tool"; on Model=Local it reached the same
    # database-backed answer `answer.answer` already computes
    # (`corpus.classify`/`statement`). Checked here so both engines give the
    # identical, code-computed answer rather than one of them guessing at a
    # capability it does not have. NOT when scoped to one document
    # (`corpus.classify`'s own rule: a document's own standards are content
    # for retrieval, not a library count) or mid Tier-2 upgrade.
    # OWNER'S ITEM 8 (2 Dec 2026): a pure count question ("how many standards", "total documents", "how many CFCs") is answered
    # by code from the app's own records, BEFORE any model, on both engines; counts only, never a name or a word of a document.
    # THE IN-APP ASSISTANT, STAGE 1 (owner, 24 Dec 2026): a question about the technical queries themselves (how many came this month,
    # which are overdue, what needs me, where TQ-9001 stands) is answered by code from the TQ and CFC page's own rows, before any model.
    asks_the_app = continuation is None and explain_of is None and not document_ids and document_id is None
    # "what should I decide today" asks for judgement, not a count: the panel's analyst first, the count only when it cannot answer
    deciding = asks_the_app and analyst and app_turn is not None and chat_analyst.enabled() and (facts is not None or chat_analyst.DECIDES.search(original) is not None or first_matter.asked(original))

    def from_the_records():
        return chat_queries.answer(
            original,
            user_id=conversation.get("owner_user_id"),
            is_admin=include_unowned_records,
            readable=allowed_document_ids | query_attachment_ids,
            reader=reader,
            replying=asked_back is not None,
        )

    # beside an open query it was asked above
    # what a manager asks every day and code knows whole (is it searchable, what to do today, what is new) comes at once, before any model
    quick = chat_quick.answer(typed, allowed=allowed_document_ids, attachments=query_attachment_ids, user_id=conversation.get("owner_user_id"),
                              is_admin=include_unowned_records, web=web,
                              alone=query_id is None and user_message["ordinal"] <= 1) if asks_the_app and facts is None and of_open_query is None and not routed.get("command") else None  # fmt: skip
    counted = quick or of_open_query or (from_the_records() if asks_the_app and not open_query and not deciding else None)
    kept = None
    if counted is not None and counted.get("part_unread") and analyst and app_turn is not None and chat_analyst.enabled():
        counted, kept = None, counted  # "which subject causes most of them, and why": more than a count, so the panel's analyst is asked
    counted = counted or (
        chat_queries.library_count(
            original,
            allowed_document_ids=allowed_document_ids,
            query_attachment_ids=query_attachment_ids,
            user_id=conversation.get("owner_user_id"),
            is_admin=include_unowned_records,
        )
        if asks_the_app
        else None
    )
    if counted is None and asks_the_app:
        # goal 8: "documents by kind / by role" (a chart of it, a breakdown) is counted by code, on every engine, with its chart
        counted = chat_library_counts.answer(original, allowed_document_ids=allowed_document_ids)
        if counted is None and corpus_mod.inventory_question(original) is None and ((reader and reader.unread) or chat_query_reader.app_away(model)):
            counted = chat_queries.not_read(original)  # "tq cnt" with Claude away: said at once, no search
    # "what is CFC 101 about and what should we do" on the Chat page too: the question names a contractor question, so its own record is read,
    # not a search of the library for a paper of that name (live, 25 Dec 2026: "CFC 101 is not in the library", which held its written reply)
    names_one = app_turn is not None and not picked_count and not in_scope and bool(chat_analyst.named_in(original))
    # and a question for what the contract settles or what a standard asks: the same session answers it more fully, in half the words and less
    # time than the Chat page's own investigation (both tried on real papers, 25 Dec 2026)
    from . import chat_contracts  # every contract at once is a background job of its own (below)

    of_papers = (app_turn is not None and not web and not picked_count and not in_scope and route_kind in (intent_mod.DOCUMENT, intent_mod.EITHER)
                 and chat_agentic.for_the_reader(original) and not chat_contracts.asks(original) and not chat_original_pages.asks(original)
                 # two standards named by their numbers keep the comparison whose sides code finds and checks
                 and not (chat_comparison.is_comparison_question(original) and chat_agentic._names_standards(original, allowed_document_ids)))
    whole_pages_missed = None
    # THE PAPERS A PERSON TICKED, and ten papers named in one line (live, 25 Dec 2026: ten ticked papers fell to the small model, "0 of 10 read",
    # and ten named ones took three minutes in the long form): the same session reads them, a card for each. A drawing, a table and a
    # comparison keep their own ways below.
    ticked = tuple(document_ids or ()) or ((selected_document,) if selected_document else ())
    several = intent_mod.is_collection_summary(original, selected_document_count=len(ticked)) and len(ticked) != 1
    reads_ticked = (counted is None and model == chat_model.CLAUDE and 0 < len(ticked) <= chat_analyst.PAPERS_MOST and continuation is None and explain_of is None and not web
                    and not routed.get("small_talk") and not routed.get("command") and (several or route_kind in (intent_mod.DOCUMENT, intent_mod.EITHER))
                    and not chat_agentic.wants_a_form(original) and not chat_original_pages.asks(original) and not chat_documents_compare.asks(original, len(ticked)))
    names_several = (counted is None and asks_the_app and app_turn is not None and several and not web and not deciding and not chat_original_pages.asks(original) and not chat_agentic.wants_a_form(original)
                     and not chat_contracts.asks(original) and chat_analyst.names_papers(original, allowed_document_ids & app_turn.readable))
    if (reads_ticked or names_several) and chat_analyst.enabled() and chat_continuation.app_lane(model):
        from . import chat_stream

        live = chat_stream.current()
        counted = chat_analyst.answer(
            typed, user_id=conversation.get("owner_user_id"), is_admin=include_unowned_records, allowed=allowed_document_ids if ticked else allowed_document_ids & app_turn.readable,
            conversation_id=None if ticked else conversation_id, picked=ticked, each=several,
            before=(app_turn.transcript or "") if app_turn is not None else chat_model.transcript(chat_model.history(conversation_id, allowed_document_ids=history_allowed, max_turns=chat_continuation.TURNS)),
            before_papers=frozenset(app_turn.ids or ()) if app_turn is not None else frozenset(ticked) & history_allowed,
            stop=live.cancel if live is not None else None,
            first=(lambda words: live.emit("first", {"text": words})) if live is not None else None,
            tell=(lambda words: live.emit("step", {"label": words, "count": None, "done": False})) if live is not None else None)
        named_were_asked = counted is None and names_several
        whole_pages_missed = chat_analyst.MISSED if counted is None else None
    else:
        named_were_asked = False
    if (counted is None and not named_were_asked and asks_the_app and (analyst or names_one or of_papers) and app_turn is not None and not routed.get("small_talk") and not routed.get("command") and chat_analyst.enabled()
            and corpus_mod.inventory_question(original) is None):  # "how many contracts are loaded" is counted by code below
        # the side panel: what the records and the papers mean together (`chat_analyst`); None: the ways below answer as before
        from . import chat_stream

        live = chat_stream.current()
        # the dates people typed in ("when does phase 2 start") go with the question as they go with the ways below
        dates_from = facts_turn.document_ids() if facts_text and facts is None else frozenset()
        typed_in = facts_text if facts is None and chat_analyst.hand_over(dates_from) == dates_from else ""
        order = first_matter.for_the_reader(access.AccessScope(user_id=conversation.get("owner_user_id"), allowed_document_ids=allowed_document_ids, unrestricted=include_unowned_records, query_attachment_ids=query_attachment_ids)) if facts is None and analyst else ("", frozenset())
        counted = chat_analyst.answer(
            typed, user_id=conversation.get("owner_user_id"), is_admin=include_unowned_records, allowed=allowed_document_ids & app_turn.readable, order=order,
            attachments=query_attachment_ids, beside=query_id, facts=facts, papers=of_papers and not analyst, typed_in=(typed_in, dates_from), conversation_id=conversation_id, before=app_turn.transcript or "", before_papers=frozenset(app_turn.ids or ()),
            stop=live.cancel if live is not None else None,
            first=(lambda words: live.emit("first", {"text": words})) if live is not None else None,
            tell=(lambda words: live.emit("step", {"label": words, "count": None, "done": False})) if live is not None else None)
        if typed_in and counted is not None and counted.get("analysis"):
            facts_turn.sent = True
        if counted is not None and counted.get("answer_type") == "guidance" and not (analyst or names_one):
            counted = None  # busy, away or out of time: the investigation below answers this one
        if counted is None:
            counted = kept or (from_the_records() if deciding and not open_query else None)
        if counted is None:
            whole_pages_missed = chat_analyst.MISSED
    collection_result = continuation_result if continuation_result is not None else counted
    # the investigation's turn (decided below for a document question; for a whole-library summary here): its notices go with the answer
    agentic = chat_agentic.Turn()
    summary_app_away = False  # a whole-library summary asked of Claude while the app (chat's Claude route) is away
    if continuation_result is not None:
        pass  # W19: the original pages the previous answer cites (decided above)
    elif collection_result is not None:
        route_kind = intent_mod.GENERAL
    elif continuation is None and explain_of is None and intent_mod.is_collection_summary(
            original, selected_document_count=picked_count):
        if app_turn is not None and not document_ids and not selected_document:
            # owner, 15 Dec 2026: with nothing picked the connected Claude app itself finds, reads and compares the documents the
            # person may open (USD 0); the local summary below runs only when the app did not give the answer, and says why
            agentic = chat_agentic.for_turn(
                original, allowed_document_ids=allowed_document_ids & app_turn.readable, selected=frozenset(),
                retrieval_allowed=retrieval_allowed & app_turn.readable, history=lambda: memory(always=True),
                key=user_message["id"], document_question=True, earlier=earlier_questions, history_ids=app_turn.ids,
                counts_scope=allowed_document_ids)  # fmt: skip
            collection_result = agentic.result
        elif model == chat_model.CLAUDE and not document_ids and not selected_document and chat_agentic._app_away():
            # the app is chat's Claude route but is away (B of #2259): said, a reconnection asked; the local summary below says how
            # much it can cover, never asking for a pick
            agentic, summary_app_away = chat_agentic.Turn(notices=[chat_agentic.not_connected_words()]), True
    if collection_result is None and continuation_result is None and counted is None and continuation is None and (
            explain_of is None and intent_mod.is_collection_summary(original, selected_document_count=picked_count)):
        # Pass the reader's actual selection to the collection gate. Passing
        # only the permission intersection would silently drop a revoked
        # document and present the remaining subset as a complete summary.
        summary_ids = (frozenset(document_ids) if document_ids else
                       frozenset({document_id}) if document_id else
                       retrieval_allowed)
        collection_result = analysis_mod.collection_summary(
            original, summary_ids, allowed_document_ids=retrieval_allowed,
            model=model,
            explicit_document_selection=bool(document_ids or selected_document),
            **({"app_away": True} if summary_app_away else {}))  # said only when it is so (older callers' fakes unchanged)
    no_comparison = None
    investigated = False  # the investigation already ran for this turn (a comparison of picked papers): never asked twice
    if (collection_result is None and explain_of is None and document_ids
            and chat_documents_compare.asks(original, len(document_ids))
            and len(chat_comparison.resolve_sides(original, understanding_mod.document_names(retrieval_allowed))[0]) < 2):
        # two to twenty PICKED papers and a comparison verb: one structured comparison (values by code, quoted points checked on
        # their pages; package 009). Standards NAMED in the question keep their own per-side comparison (chat_comparison) below.
        # The caller's whole permission is passed, so a picked paper they may not read stops it (rule 5).
        # On Claude with the app connected, the INVESTIGATION reads the picked papers first (MR01/MR03, scoring of ce58353c: the
        # quick route gave the AI only 13 to 20 of 177 to 419 pages of a long paper and missed a held value; every comparison the
        # investigation answered scored KEEP). The quick route below answers only when the investigation gave no answer.
        compared = None
        if model == chat_model.CLAUDE and chat_agentic.enabled():
            investigated = True
            agentic = chat_agentic.for_turn(
                original, allowed_document_ids=allowed_document_ids, selected=frozenset(document_ids),
                retrieval_allowed=retrieval_allowed, history=lambda: memory(always=True), key=user_message["id"],
                document_question=True, earlier=earlier_questions, history_ids=frozenset(), counts_scope=allowed_document_ids)  # fmt: skip
            if agentic.result is not None:
                compared = agentic.result
                compared.setdefault("notices", [])
                compared["notices"] = [*compared["notices"], *chat_agentic.pages_read_notice(compared, frozenset(document_ids))]
        if compared is None and not agentic.skip_app:
            compared = chat_documents_compare.compare(
                original, frozenset(document_ids), allowed_document_ids=allowed_document_ids, model=model)
        elif compared is None:  # the app was asked and did not answer: the quick route would wait on it again
            compared = {"comparison_why": "the Claude app did not answer in time."}
        if (compared.get("answer_type") in ("generated", "cancelled")
                or compared.get("app_not_connected")):
            # the comparison itself; stopped by the reader (never another answer after a Stop); or Claude asked with the app not
            # connected: said with the code's table, never handed to an answer that could reach the paid API (review of 448cdd77)
            collection_result = compared
            route_kind = intent_mod.DOCUMENT
        else:  # no quoted point: the ordinary answer follows, and says why no comparison was written (review A8 of 3ae52368)
            no_comparison = f"No comparison was written: {compared.get('comparison_why') or 'no point quoted two documents.'}"
    if collection_result is None and continuation is None and explain_of is None and not document_ids and document_id is None:  # the app's own records, by code; never over picked papers
        collection_result = chat_records.result(original, allowed=allowed_document_ids, user_id=conversation.get("owner_user_id"), is_admin=include_unowned_records)  # fmt: skip

    inventory_result = None
    if collection_result is None and continuation is None and explain_of is None and document_id is None:
        roles = corpus_mod.inventory_question(original)
        if roles is not None:
            inventory_result = corpus_mod.inventory_statement(
                roles, allowed_document_ids=retrieval_allowed)

    if reference and reference.get("clarify") and collection_result is None and explain_of is None:
        # nothing to point back at: one short line, no search (never a guess at which document was meant)
        collection_result = {**chat_answers._base(original, "clarify"), "answer_type": "guidance", "answer": reference["clarify"],
                             "reason": None, "examples": [], "seconds": 0.0}
        route_kind = intent_mod.GENERAL

    # THE WHOLE CONTRACT COLLECTION (W18 PR 3): a question that asks of every contract document (`chat_contracts.asks`), nothing picked
    # (a pick narrows, it never widens), Claude chosen and the app connected: queued as a BACKGROUND JOB (`chat_contract_jobs`) and
    # answered at once with its progress; the finished answer replaces this turn (`complete_background`).
    if (collection_result is None and inventory_result is None and explain_of is None and model == chat_model.CLAUDE
            and not claude_document_selection and not document_id):
        from . import chat_contract_jobs

        if chat_contracts.enabled() and chat_contracts.asks(original):
            collection_result = chat_contract_jobs.begin(  # the job belongs to whoever ASKED (their grants are re-checked per batch)
                conversation_id, original, allowed_document_ids,
                asker_user_id or (chat_contract_jobs.DEV_OWNER if asker_unrestricted else None))
            if collection_result is not None:
                route_kind = intent_mod.DOCUMENT

    # AGENTIC CHAT (owner priorities 1 and 7, 2 Dec 2026): Claude chosen, the Claude app connected and a question that needs
    # several documents: the shared loop of the technical queries investigates it (`chat_agentic`), only through the app, only in
    # the caller's grants (the picked documents when picked), every quote checked by code. None: everything below, as before.
    if (
        collection_result is None
        and inventory_result is None
        and explain_of is None
        and model == chat_model.CLAUDE
        and route_kind in (intent_mod.DOCUMENT, intent_mod.EITHER)
        and not investigated
    ):
        agentic = chat_agentic.for_turn(
            original,
            allowed_document_ids=allowed_document_ids,
            # the picked papers; else the one paper this conversation is about (`document_id`: the turn's own, else the
            # conversation's): a follow-up there stays on that paper (owner's live test). An intersection with the
            # caller's grants inside (`chat_agentic.scope`), never a union.
            selected=claude_document_selection or (frozenset({document_id}) if document_id else frozenset()),
            retrieval_allowed=retrieval_allowed,
            history=lambda: memory(always=True),
            key=user_message["id"],
            # a limit or a figure, and what a contract settles (money, time, duties), is looked up in several searches, never given up after
            # one ("what are the delay penalties and is there a maximum" was refused in 14 s although the contract answers it, 25 Dec 2026)
            document_question=route_kind == intent_mod.DOCUMENT or intent_mod.is_spec_shaped(original) or chat_agentic.about_contract_terms(original),
            earlier=earlier_questions,
            # the documents the history carries (W19, the app lane): declared and consented with every request of the loop
            history_ids=app_turn.ids if app_turn is not None else frozenset(),
            # the library's counts by kind and role (`chat_library_counts`): over the caller's own grants, the coverage's set
            counts_scope=allowed_document_ids,
        )
        collection_result = agentic.result
        route_kind = intent_mod.DOCUMENT if collection_result is not None else route_kind

    # OWNER ORDER 2026-09-27 (Claude-first chat): when Model=Claude and Claude
    # is available, a DOCUMENT/EITHER/GENERAL turn goes to Claude WITH TOOLS
    # instead of the router+gate+template pipeline below - Claude decides
    # itself whether this needs a document search, a page image, or neither.
    # `explain_of` (the Tier-2 upgrade) and every other route (web-consent,
    # rewrite, action, records) are untouched. Returns None to mean "use the
    # pipeline below exactly as it always has" (Model=Local, Claude
    # unavailable, or the very first call of the loop could not run at all).
    # FOUND 2026-09-28: a spec-shaped EITHER question ("what is the hafnium
    # concentration limit") reached Claude-first below on the same footing as
    # a plain definitional one ("what is ABAP") and was answered from the
    # model's own memory - honestly labelled, but still a guess about a real
    # engineering limit. NORTH-STAR forbids reconstructing a requirement from
    # model memory (see intent.is_spec_shaped). Decided BEFORE Claude-first
    # runs, so this closes that path AND the EITHER-to-general fallback
    # further down in one place.
    # FOUND 2026-09-29: the same guard only checked route_kind == EITHER, so a
    # spec-shaped question that ALSO carries a document signal ("what is the
    # hafnium limit in our spec", routed DOCUMENT per intent.route rule 6)
    # skipped this gate entirely and reached Claude-first on its own judgement
    # whether to search - the same guess this gate exists to stop, just
    # reached through the route intent.py itself says must "never" be
    # answered from general knowledge (see intent.py's ONE ASYMMETRY comment).
    # DOCUMENT joins EITHER here for exactly that reason.
    # PLAN C3 (docs/chat-requirements-b6c-b9.md): a comparison names its own
    # sides ("compare SAES-W-010 and ASME Section VIII"), and each side is
    # retrieved on its own top-k budget - never one shared search where one
    # named standard can crowd another out of the ranking. Decided before
    # spec-shaped and Claude-first for the same reason those are decided up
    # here: a question this file can answer per side, with a real per-side
    # citation or a real per-side "not found", must not reach a path that
    # would answer it from one merged retrieval or from a model's own words.
    comparison_result = None
    # EITHER questions with no explicitly selected documents are still safe
    # for Claude-first: its tool scope and history are empty, so it can only
    # answer from general knowledge. If that first answer declines/fails, the
    # existing local retrieval pipeline below still handles the ambiguity.
    # A clearly document-scoped question, however, stays local unless the
    # reader explicitly chose the files for Claude.
    # RULE 1 (review of #2256): with nothing picked, library text reaches Claude ONLY through the connected Claude app (owner,
    # 1 Dec 2026 21:43 / 21:45 PKT; `app_turn` bound). On the Claude API lane every document answer of this turn (spec-shaped,
    # comparison, family, the EITHER fallback, strong or weak match) is written by the local model.
    # Owner, 15 Dec 2026: on the connected Claude app (`app_turn` bound) nothing picked is never a reason to answer locally: named
    # standards, families, spec-shaped questions, Explain and document answers go to the app over the person's readable library.
    document_model = (chat_model.LOCAL if model == chat_model.CLAUDE
                      and not claude_document_selection and app_turn is None else model)
    claude_preference = model
    if (model == chat_model.CLAUDE and not claude_document_selection and app_turn is None
            and route_kind == intent_mod.DOCUMENT
            and not chat_db_tools.asks_the_records(original)):
        # A document question with no explicit file selection stays on the
        # local path; Claude may still answer a document-free general question.
        # A question about the library's RECORDS (which papers, their latest review) goes to Claude with the database tools
        # when their switch is on (`chat_db_tools.asks_the_records`): its document tools still read nothing unselected.
        claude_preference = chat_model.LOCAL
    # the app did not answer (or is busy): this turn never waits on it again
    if agentic.skip_app:
        document_model = claude_preference = chat_model.LOCAL
    if app_turn is not None and document_model == chat_model.CLAUDE:
        # what the app may be given this turn: the readable set (an intersection: a file the owner blocked is never retrieved for it)
        retrieval_allowed = retrieval_allowed & app_turn.readable
        if explain_of is not None or route_kind in (intent_mod.DOCUMENT, intent_mod.EITHER, intent_mod.GENERAL):
            app_turn.open_library(retrieval_allowed)  # consented for the app only, for this turn's document answer
    if (collection_result is None and inventory_result is None and explain_of is None
            and route_kind in (intent_mod.DOCUMENT, intent_mod.EITHER)
            and chat_comparison.is_comparison_question(resolved)):
        comparison_sides, comparison_missing = chat_comparison.resolve_sides(
            resolved, documents_map)
        if comparison_sides and len(comparison_sides) + len(comparison_missing) >= 2:
            comparison_result = chat_comparison.compare(
                resolved, comparison_sides, tier=tier,
                allowed_document_ids=retrieval_allowed, progress_id=progress_id,
                model=document_model, history=memory(), missing=comparison_missing)

    # ISSUE #373: a question naming a FAMILY of standards in general words
    # ("the welding standards") is searched per standard, never in one shared
    # pass. Same slot and same reasons as the comparison above.
    family_notice = None
    if (collection_result is None and comparison_result is None and inventory_result is None and explain_of is None
            and document_id is None
            and route_kind in (intent_mod.DOCUMENT, intent_mod.EITHER)):
        comparison_result, family_notice = family_search.run(
            resolved, documents_map, tier=tier, allowed_document_ids=retrieval_allowed,
            progress_id=progress_id, model=document_model, history=memory())

    spec_shaped_result = None
    if (collection_result is None and inventory_result is None and comparison_result is None and explain_of is None
            and route_kind in (intent_mod.EITHER, intent_mod.DOCUMENT)
            and intent_mod.is_spec_shaped(original)):
        spec_shaped_result, resolved = _document_answer(
            conversation_id, resolved, understood, tier=tier, document_id=document_id,
            selected_document=selected_document, limit=limit,
            allowed_document_ids=retrieval_allowed, progress_id=progress_id,
            model=document_model, history=memory())

    claude_first_result = None
    #: USD a failed first Claude call was charged before this turn fell back
    #: to the existing pipeline - part of THIS answer's cost (audit leftover
    #: 2026-09-30: the ledger counted it, the answer did not show it).
    fallback_spent: list[float] = []
    #: Why the first Claude call could not be used (plain words), when it
    #: could not - the cause the downgrade notice reports.
    fallback_why: list[str] = []
    if collection_result and collection_result.get("provider_note"):
        fallback_why.append(str(collection_result["provider_note"]))
    #: Points the claim checker removed when it removed ALL of Claude's points
    #: and the turn was handed to the existing pipeline (audit 118).
    claude_unverified: list[list[dict]] = []
    # "hi", "thanks" and "bye" are answered by code at once: a greeting that waited 10 s for a model, with its warnings, helped nobody
    # (owner, 25 Dec 2026). A question about the assistant itself still goes to the model.
    code_talks = routed.get("small_talk") in intent_mod.SAID_BY_CODE
    if (collection_result is None and inventory_result is None and comparison_result is None and spec_shaped_result is None
            and explain_of is None and not code_talks
            and route_kind in (intent_mod.DOCUMENT, intent_mod.EITHER, intent_mod.GENERAL)):
        from . import chat_claude_first
        claude_first_result = chat_claude_first.answer(
            original, history=memory(always=True),
            allowed_document_ids=(
                claude_scope(retrieval_allowed, document_id=document_id,
                             picked=bool(document_ids), understood=understood)
                if model != chat_model.CLAUDE or claude_document_selection
                # owner, 15 Dec 2026: on the connected app with nothing picked, the app decides itself what to search among the
                # documents the person may open (the readable set: grants, block file); the Claude API lane still gets none
                else claude_scope(retrieval_allowed & app_turn.readable, document_id=document_id, picked=False,
                                  understood=understood) if app_turn is not None
                else frozenset()),
            library=app_turn is not None and not claude_document_selection,
            web_enabled=web, preference=claude_preference, on_fallback_cost=fallback_spent.append,
            on_fallback_reason=fallback_why.append, on_unverified=claude_unverified.append,
            # the owner's database lane (#1584, 25 Nov 2026): the caller's OWN read set, never wider; off: not offered
            database_scope=allowed_document_ids if model == chat_model.CLAUDE else None,
            # the library's counts by kind and role, by code, numbers only (`chat_library_counts`): the caller's own grants, any engine
            counts_scope=allowed_document_ids)

    if collection_result is not None:
        result = collection_result
    elif inventory_result is not None:
        result = {
            "question": original, "retrieval_mode": "metadata", "reranked": False,
            "timings": {}, "candidates_considered": 0, "answer_type": "metadata",
            "answer": inventory_result["text"],
            "reason": "counted from the database, not from document text",
            "input_kind": "corpus_question", "corpus": inventory_result,
            "examples": [], "passages": [], "seconds": 0.0,
        }
        route_kind = intent_mod.GENERAL
    elif comparison_result is not None:
        result = comparison_result
    elif spec_shaped_result is not None:
        # Never falls to chat_answers.general below, even when this came back
        # insufficient_evidence - that fallback is exactly the guess this
        # gate exists to stop.
        result = spec_shaped_result
    elif claude_first_result is not None:
        result = claude_first_result
        if any(st.get("label") == chat_tools.NO_DOCUMENTS_LABEL for st in result.get("steps") or []):
            # code's words, whatever the model wrote: nothing was searched, the library was not found empty
            notice = NO_DOCUMENTS_NOTICE_APP if chat_model._host_ready() else NO_DOCUMENTS_NOTICE
            result["notices"] = [*(result.get("notices") or []), notice]
        if routed.get("small_talk") and result.get("answer_type") == "general" and not result.get("passages"):
            result["examples"] = intent_mod.example_questions(allowed_document_ids=retrieval_allowed)
    elif explain_of is not None or route_kind in (intent_mod.DOCUMENT, intent_mod.EITHER):
        result, resolved = _document_answer(
            conversation_id, resolved, understood, tier=tier, document_id=document_id,
            selected_document=selected_document, limit=limit,
            allowed_document_ids=retrieval_allowed, progress_id=progress_id,
            model=document_model, history=memory())
        if (route_kind == intent_mod.EITHER
                and result["answer_type"] == "insufficient_evidence"):
            # NO DOCUMENT SIGNAL, AND THE DOCUMENTS DO NOT ANSWER IT: general
            # knowledge, labelled, with a note that the documents were checked.
            general = chat_answers.general(original, styles=routed["styles"],
                                           history=memory(always=True), preference=model)
            if general["answer_type"] == "general":
                route_kind = intent_mod.GENERAL
                result = {**general, "notices": [
                    "Your documents don't cover this, so this answer is general knowledge."]}
    elif route_kind == intent_mod.GENERAL and routed["small_talk"]:
        result = chat_answers.small_talk(
            routed["small_talk"], model=model,
            examples=[] if analyst else intent_mod.example_questions(allowed_document_ids=allowed_document_ids))  # the side panel shows none
        result["question"] = original
    elif route_kind == intent_mod.GENERAL:
        result = chat_answers.general(
            original, styles=routed["styles"], history=memory(always=True), preference=model,
            input_kind=intent_mod.classify(original))
    elif route_kind == intent_mod.REWRITE and "check_documents" in routed["styles"]:
        # "Check against my documents": the previous QUESTION, asked of the
        # documents - a real retrieval, not a rewrite of an earlier answer.
        asked = _previous_user_question(conversation_id, before=user_message["ordinal"])
        route_kind = intent_mod.DOCUMENT
        # Model=Claude with no document chosen: the library is searched on the LOCAL model, never sent (privacy rule 1;
        # the same narrowing `document_model` makes for a document question), and the answer says so
        local_only = model == chat_model.CLAUDE and not claude_document_selection
        # with the Claude app connected, the documents the person may open are read by the app (corrective action 1, 2 Dec 2026)
        checked = chat_agentic.Turn()
        if local_only:
            checked = chat_agentic.for_turn(
                asked or original,
                allowed_document_ids=allowed_document_ids,
                selected=frozenset(),
                retrieval_allowed=retrieval_allowed,
                history=lambda: memory(always=True),
                key=user_message["id"],
                document_question=True,
            )
        result, resolved = (checked.result, asked or original) if checked.result is not None else _document_answer(
            conversation_id, asked or original, None, tier="generated", document_id=document_id,
            selected_document=selected_document, limit=limit,
            # the @-picked documents narrow this search too (intersection,
            # CLAUDE.md rule 5) - it used to search every readable document
            allowed_document_ids=retrieval_allowed, progress_id=progress_id,
            model=chat_model.LOCAL if local_only else document_model, history=memory(always=True))
        if local_only and checked.result is None:
            asked_app = app_turn is not None or bool(checked.notices)  # the app's search was asked (or found away): say so
            result["notices"] = [*(result.get("notices") or []), LOCAL_LIBRARY_NOTICE_APP if asked_app else LOCAL_LIBRARY_NOTICE,
                                 *checked.notices]  # fmt: skip
    elif route_kind == intent_mod.REWRITE:
        result = chat_answers.rewrite(previous, styles=routed["styles"], history=memory(always=True),
                                      preference=model, question=original, app_lane=app_turn is not None,
                                      extra=chat_continuation.rewrite_extra(continuation) if continuation is not None else "")
    elif route_kind == intent_mod.ACTION:
        result = chat_answers.rewrite(
            previous, styles=routed["styles"], history=memory(always=True), preference=model,
            question=original, kind="action", app_lane=app_turn is not None,
            extra=("as a short, polite review comment to the contractor: what is missing or "
                   "unclear, and what they should provide"))
    elif route_kind == intent_mod.WEB:
        # ASKS, SENDS NOTHING: the consent turn shows the one phrase that
        # would leave. `chat_web.search` sends it only when the reader says so.
        from . import chat_web
        result = chat_web.consent(original, allowed_document_ids=allowed_document_ids)
    else:  # records
        result = chat_answers.records(routed["text"], allowed_document_ids=allowed_document_ids,
                                      include_unowned=include_unowned_records)

    if fallback_spent:
        charged = round(sum(fallback_spent), 6)
        result["cost_usd"] = round(float(result.get("cost_usd") or 0.0) + charged, 6)
        if claude_unverified:
            result["removed_points"] = claude_unverified[0]
            # Claude's own text from passages whose documents this answer does not carry: kept for the audit, never shown, so a
            # revoked grant cannot leave it on the screen (the points are not in the payload's document ids)
            result["unverified_hidden"] = True
            result["notices"] = [*(result.get("notices") or []), (
                "None of Claude's own points could be checked against the pages, so they were "
                f"dropped (USD {charged:.4f}, included in the cost); this answer comes from the "
                "passages found in the document.")]
        else:
            result["notices"] = [*(result.get("notices") or []), (
                f"A Claude call for this turn failed and was charged USD {charged:.4f}; "
                "the answer came from the local pipeline, and its cost includes that call.")]
    elif claude_unverified:
        result["removed_points"] = claude_unverified[0]
        result["unverified_hidden"] = True
    if family_notice:
        result["notices"] = [*(result.get("notices") or []), family_notice]
    # why the investigation's answer is not the one shown (plain words, counts only)
    if agentic.notices:
        result["notices"] = [*(result.get("notices") or []), *agentic.notices]
    if app_turn is not None and memory.turns and app_turn.ids:
        # W19: the history this turn's model saw carried these documents' answers: a revoked grant withholds this turn too
        result["context_document_ids"] = sorted(set(result.get("context_document_ids") or ()) | app_turn.ids)
    if continuation_notices:  # W19: the intent step's fallback; earlier answers not given to the AI (counted, never named)
        result["notices"] = [*(result.get("notices") or []), *continuation_notices]
    over = chat_documents_compare.over_limit_notice(original, len(document_ids or ()))
    for extra in (no_comparison, over):
        if extra:
            result["notices"] = [*(result.get("notices") or []), extra]
    result["route"] = route_kind
    result["history_turns"] = memory.turns
    # AUDIT 101: Model=Claude was asked for and the local model answered.
    result.update(chat_model.downgrade_fields(model, result, fallback_why[0] if fallback_why else None))
    # the Claude call was refused (the send gate) or failed before it could be used and nothing above said so (Automatic, or an
    # answer the local model did not write): the person is told, in code's words (review of #2161)
    told = chat_model.fallback_notice(result, fallback_why[0] if fallback_why else None)
    if told:
        result["notices"] = [*(result.get("notices") or []), told]
    if route_kind in (intent_mod.DOCUMENT, intent_mod.EITHER) and routed.get("compliance"):
        # THE CHAT NEVER RECORDS A VERDICT: a compliance question is answered
        # from the evidence and ends with the engineer notice.
        result["notices"] = [*(result.get("notices") or []), intent_mod.ENGINEER_NOTICE]
    if document_ids and "paper_coverage" not in result and "document_comparison" not in result:
        # several selected papers, on either engine: the line "read 8 of 10; 2 still processing" by code (note A, 25 Nov)
        from . import chat_coverage

        result = chat_coverage.attach(result, original, allowed_document_ids & frozenset(document_ids),
                                      chat_coverage.sources_of(result))
    if result.get("answer_type") in ("generated", "comparison") and result.get("answer"):
        # what each cited source IS (owner, 2 Dec 2026, corrective action 2): a requirement resting only on the contractor's own
        # proposal, unapproved correspondence or an AI reading, and two contract parts said to conflict, are marked (never changed)
        from . import evidence_authority

        marks = evidence_authority.check_answer(result["answer"], chat_presentation.used_passages(result), allowed_document_ids)
        if marks:
            result["notices"] = [*(result.get("notices") or []), *marks]
    if result.get("answer"):
        older = technical_query_revisions.older_cited(conn, result, chat_presentation.used_passages(result), allowed_document_ids)
        if older:
            result["notices"] = [*(result.get("notices") or []), older]
    if document_ids:
        result["picked"] = picked_papers(conn, document_ids, allowed_document_ids)
    if reference and reference.get("item") and explain_of is None:
        result["notices"] = [*(result.get("notices") or []), reference["assumption"]]  # an assumption is always said
        # the notice names a file and a page: the turn carries the document id as DATA, whichever path answered (Claude-first, the
        # investigation, the local pipeline), so a revoked grant withholds the whole turn (`referenced_document_ids`)
        result["reference"] = {"document_id": reference["item"]["document_id"], "page": reference["item"].get("page")}
    if (explain_of is None and chat_original_pages.on() and not (reference and reference.get("clarify"))
            and result.get("answer_type") not in ("guidance", "web", "web_consent")):
        # W18 (e): a request to SEE a drawing gets the document's own page picture (the page-image route), never an AI sketch
        seen_page = None
        if (reference and reference.get("item") and reference["item"].get("page")
                and (chat_original_pages.asks(original) or (reference["item"].get("picture") and chat_original_pages.sees(original)))):
            item = reference["item"]
            seen_page = [{"document_id": item["document_id"], "page": int(item["page"]), "name": item["name"], "why": "the page you pointed back at"}]
        elif chat_original_pages.asks(original) and not (reference and reference.get("item")):
            seen_page = chat_original_pages.cited_pages(result, conn, allowed=retrieval_allowed)  # exactly the pages the answer cites
            if not seen_page:
                result["notices"] = [*(result.get("notices") or []), chat_original_pages.NO_PAGE_CITED]
        if seen_page:
            result["page_pictures"] = seen_page
            if isinstance(result.get("answer"), str):
                result["answer"], _gone = chat_original_pages.without_sketch(result["answer"])
            result["notices"] = [*(result.get("notices") or []), chat_original_pages.notice(seen_page)]
    if whole_pages_missed and result.get("answer_type") != "cancelled":
        result["notices"] = [*(result.get("notices") or []), whole_pages_missed]
    owner_dates: frozenset[str] = frozenset()
    if facts_turn is not None:
        if facts_turn.given and facts_turn.sent:
            # code works out "N days from the <fact kind>" in the answer's own sources too; the answer says which fact it used
            computed, refused = chat_project_facts.calculate(chat_presentation.used_passages(result), facts_turn.facts)
            chat_project_facts.merge(facts_turn, computed, refused)
            owner_dates = facts_turn.dates()
        told_facts = chat_project_facts.notices(facts_turn, result.get("answer") if isinstance(result.get("answer"), str) else "")
        if result.get("query_records") or result.get("quick"):
            told_facts = []  # code answered from the queries' own records: no AI was given, or refused, a fact
        if result.get("analysis"):
            told_facts = [n for n in told_facts if n != chat_project_facts.NOT_USED]  # said under nearly every short answer, it would only be clutter
        if told_facts:
            result["notices"] = [*(result.get("notices") or []), *told_facts]
        result["project_facts"] = chat_project_facts.record(facts_turn)
        if told_facts or owner_dates or chat_project_facts.holds_fact(result["project_facts"]):
            # the turn carries something of a fact (its value, a date from it, its id): a revoked grant withholds the whole turn
            # (`referenced_document_ids`), whichever path answered
            result["context_document_ids"] = sorted(set(result.get("context_document_ids") or ()) | facts_turn.document_ids())
    # every path's answer ends here: each chart/diagram block rebuilt with the server's number check, or made ordinary text; a date
    # of a project fact (or calculated by code from one) the sources do not print is an owner assumption (W19 F2)
    if named is not None:
        result["question"] = typed
        if named.papers:  # the answer may repeat what they say: it is withheld, and declared, as they are
            result["context_document_ids"] = sorted(set(result.get("context_document_ids") or ()) | named.papers)
    chat_visual_blocks.finalize_result(result, chat_presentation.used_passages(result), owner_dates)
    result.update(chat_presentation.present(result))
    thought_seconds = result.pop("thought_seconds", None)
    if thought_seconds is not None:
        # Baked into the stored `used_line` string itself (never a new
        # payload/schema field): a reopened turn shows it exactly as given,
        # with no extra field to keep additive, and none to reject if the
        # response schema does not know it.
        shown = f"{thought_seconds:.0f} s" if thought_seconds >= 1 else "under 1 s"
        result["used_line"] = (result.get("used_line") or "") + f" · Thought for {shown}"

    assistant_message = _insert_message(
        conn,
        conversation_id,
        role="assistant",
        text=result.get("answer"),
        answer_type=result["answer_type"],
        reason=result.get("reason"),
        explains_id=explain_of,
        payload=_payload(result),
    )

    return {
        **result,
        # after the spread, so the question shown is the one the reader typed
        # rather than the rewritten one retrieval ran
        "conversation": get_conversation(conversation_id),
        "user_message": user_message,
        "assistant_message": assistant_message,
        "question": typed,
        "resolved_question": named.short if named else resolved,
        "carried_terms": user_message["carried_terms"],
    }


def complete_background(conversation_id: str, job_id: str, result: dict, *, allowed: frozenset[str]) -> bool:
    """Replace the placeholder turn of a background job (`chat_contract_jobs`) with its finished answer, built as `ask` builds one: the
    same visual checks, the same presentation. False: the placeholder is not in the conversation (it was deleted)."""
    from . import evidence_authority

    result = dict(result)
    if result.get("answer_type") == "generated" and result.get("answer"):
        marks = evidence_authority.check_answer(result["answer"], chat_presentation.used_passages(result), allowed)
        if marks:
            result["notices"] = [*(result.get("notices") or []), *marks]
    chat_visual_blocks.finalize_result(result, chat_presentation.used_passages(result))
    result.update(chat_presentation.present(result))
    result["contract_job"] = {"job_id": job_id, "state": "done"}
    conn = connect()
    if conn.execute("SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)).fetchone() is None:
        return False  # the chat was deleted: there is nothing to replace and nobody to wait for
    for _ in range(60):  # the placeholder is stored a moment after the job is queued
        rows = conn.execute("SELECT id FROM messages WHERE conversation_id = ? AND role = 'assistant' "
                            "AND json_extract(payload, '$.contract_job.job_id') = ?", (conversation_id, job_id)).fetchall()
        if rows:
            break
        time.sleep(0.5)
    else:
        return False
    with conn:  # EVERY message holding the job (a second ask that only mirrored it too), never just the first
        for row in rows:
            conn.execute("UPDATE messages SET text = ?, answer_type = ?, reason = ?, payload = ? WHERE id = ?",
                         (result.get("answer"), result["answer_type"], result.get("reason"), json.dumps(_payload(result)), row["id"]))
    return True


def claude_scope(retrieval_allowed: frozenset[str], *, document_id: str | None,
                 picked: bool, understood: dict | None = None) -> frozenset[str]:
    """What the Claude-first tools may read this turn: ONLY EVER NARROWER than
    `retrieval_allowed` (intersection, CLAUDE.md rule 5).

    FOUND 2026-09-30 (audit): the Claude lane got `retrieval_allowed` alone,
    so a conversation opened on one document - or a request that selected one
    - let Claude's tools search every document the caller may read, while the
    old pipeline answered from that one document. Now: documents the reader
    @-picked are the scope (already intersected into `retrieval_allowed`);
    otherwise the selected or conversation document narrows it to itself.

    FOUND 2026-10-06 (real machine, real Claude): a question that NAMED a
    standard ("What does STD-A-001 say about ...") narrowed the old pipeline
    to that standard but not the Claude lane, so Claude searched every
    document and answered from the wrong ones. A document the question names
    (`understood`, "named in the question") now narrows this lane the same
    way `_document_answer` narrows the old one. Still only ever narrower."""
    if picked:
        return retrieval_allowed
    if not document_id and understood:
        named = understood.get("document_id")
        if named and named in retrieval_allowed:
            return retrieval_allowed & frozenset({named})
        if understood.get("scope_ids"):
            return retrieval_allowed & frozenset(understood["scope_ids"])
    if not document_id:
        return retrieval_allowed
    return retrieval_allowed & frozenset({document_id})


def last_answer(conversation_id: str, *, allowed_document_ids: frozenset[str]) -> dict | None:
    """The most recent assistant turn the caller may still read, with text."""
    for message in reversed(get_messages(conversation_id, allowed_document_ids=allowed_document_ids)):
        if message["role"] != "assistant":
            continue
        if (message.get("payload") or {}).get("withheld") or not (message.get("text") or "").strip():
            return None
        return message
    return None


def last_document_answer(conversation_id: str, *, allowed_document_ids: frozenset[str], max_back: int = 6) -> dict | None:
    """The newest document turn (`chat_continuation.is_document_turn`) among the last `max_back` assistant turns that the caller may
    still read: withheld turns (a document the caller may no longer open) and empty ones are skipped, never named. For a follow-up
    that works on the last DOCUMENT answer when a general answer came after it ("show me a Gantt chart")."""
    from . import chat_continuation

    seen = 0
    for message in reversed(get_messages(conversation_id, allowed_document_ids=allowed_document_ids)):
        if message["role"] != "assistant":
            continue
        seen += 1
        if seen > max_back:
            return None
        if (message.get("payload") or {}).get("withheld") or not (message.get("text") or "").strip():
            continue
        if chat_continuation.is_document_turn(message):
            return message
    return None


def _previous_user_question(conversation_id: str, *, before: int) -> str | None:
    row = connect().execute(
        """SELECT text FROM messages WHERE conversation_id = ? AND role = 'user'
           AND ordinal < ? ORDER BY ordinal DESC LIMIT 1""", (conversation_id, before)).fetchone()
    return row["text"] if row else None


def _document_answer(conversation_id: str, resolved: str, understood: dict | None, *, tier: str,
                     document_id: str | None, selected_document: str | None, limit: int | None,
                     allowed_document_ids: frozenset[str], progress_id: str | None,
                     model: str | None, history: str) -> tuple[dict, str]:
    """The document pipeline, as it was before the router: scope, retrieve,
    answer, ambiguity, the B8 re-judgement. Returns (result, resolved)."""
    # SCOPE ONLY NARROWS (CLAUDE.md rule 5). A document the reader selected
    # wins over a name in the question; a named or referenced document narrows
    # an unscoped question; several matching documents narrow to those, none
    # of them chosen.
    # The first step a streamed reader sees, and only for a real search:
    # `progress.start` records it silently, so it is announced here.
    from . import progress
    progress.stage(progress_id, "retrieving")
    scoped_allowed = allowed_document_ids
    if understood and not selected_document:
        if understood.get("document_id") in allowed_document_ids:
            document_id = understood["document_id"]
        elif understood.get("scope_ids"):
            scoped_allowed = allowed_document_ids & frozenset(understood["scope_ids"])

    with answer_mod.chat_calc():  # goal 6: the calculation instruction, and ```calc blocks kept whole for the final step
        result = answer_mod.answer(
            resolved, tier=tier, document_id=document_id, limit=limit,
            allowed_document_ids=scoped_allowed,
            progress_id=progress_id,
            history=history,
            model=model,
            # Carried with the understanding, so an Explain of this answer
            # (which reuses the stored understanding) keeps them soft too.
            soft_identifiers=tuple((understood or {}).get("soft_identifiers") or ()),
            # goals first (owner, 6 Dec 2026): a weak fit is read by the model and labelled, never refused unread (way back: the switch)
            label_weak_matches=bool(getattr(settings, "chat_weak_match_answer_enabled", True)),
        )
    if understood is not None:
        result["understanding"] = understood
    # B6C: the same text in several documents makes "which document" an
    # accident of ranking. Reported, never resolved silently - only for a
    # question that was not scoped to one document.
    if not document_id:
        same = understanding_mod.ambiguous_source(result)
        if same:
            names = understanding_mod.document_names(frozenset(same))
            result["scope_ambiguity"] = {
                "reason": "the same text appears in more than one document; "
                          "name the document to answer from one of them",
                "documents": [{"document_id": d, "filename": names.get(d)} for d in same],
            }
    # B8: judged again now the scope and ambiguity are known. An accepted
    # model judgement from answer() is kept while the structure still agrees.
    from . import answerability
    rejudged = answerability.assess(resolved, result, allowed_document_ids=scoped_allowed)
    earlier = result.get("answerability") or {}
    if not (rejudged["verdict"] == earlier.get("verdict") == answerability.SUPPORTED
            and (earlier.get("judge") or {}).get("accepted")):
        result["answerability"] = rejudged
    return result, resolved

