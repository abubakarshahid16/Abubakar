"""A FINISHED REPLY GOES BY ITSELF TO COMPANY'S OWN ENGINEER (owner, 25 Dec 2026: nobody at COMPANY approves in the app; "before sending ... they have hired eng so
it will go to their email", and YES to "may the app send finished TQ and CFC replies by itself to your ... email, and only there?").

One e-mail for one reply version, to ONE address: the question, the reply, the points to decide, the filled form. What the engineer answers is shown beside the
reply; it changes nothing by itself. Nothing here ever writes to a contractor.

  * WHO: only the address an administrator stored here (`query_check_mail`), read from the database at every step, never from a request, a mail or a form. One To,
    no Cc, no Bcc. An address of a contractor's company, or in the app's list of contractors, is refused when it is set and again before every send.
  * WHEN: only while an administrator has it switched on. A query that came in after that goes out when its reply is ready; of the older ones at most `per_day`
    a day, the nearest date first; a corrected version of a reply that was mailed before goes at once. Never more than `MOST_A_DAY` of all kinds.
  * WHAT: replies to TQs and CFCs, no other kind of paper; never a reply of the earlier small AI, one whose search or writing stopped before its end, or one with a reply already on record. A reply with an open
    point says NEEDS YOUR DECISION in the subject and on top.
  * BY HAND: a person beside the reply may send it now (owner, 25 Dec 2026: the button on the page never worked). The same address, the same checks, once for a letter;
    only what puts a reply in the line is passed over: a reply on record, a small group a day, the wait after an edit.
  * ONCE: a row is written before Google is called. An outcome that is not known is never repeated by itself.
Way back: the switch on the page, or TECHNICAL_QUERY_CHECK_MAIL_ENABLED=false. No socket here (`gmail_client`), no AI step, no address or text in a log."""

from __future__ import annotations

import hashlib
import html
import json
import logging
import re
import secrets
import textwrap
import threading
import uuid
from datetime import UTC, datetime, timedelta
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate, parseaddr
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import httpx

from . import ai_words
from . import technical_query_return as R
from .db import connect

log = logging.getLogger(__name__)

READY, DECIDE = "ready", "decide"
SENDING, SENT, FAILED, UNCERTAIN = "sending", "sent", "failed", "uncertain"
PER_DAY, MOST_A_DAY = 5, 40
#: After a send that did not leave: how long until that reply is tried again, and how often.
RETRY_AFTER, MOST_TRIES = timedelta(minutes=30), 5
STALE_AFTER = timedelta(minutes=5)
#: A person who checks a reply sentence by sentence makes a new version with each: such a version waits until it is this old.
SETTLED_AFTER = timedelta(minutes=10)
#: The kinds of query a check goes out for (a claim or another letter that came under the same label is no TQ or CFC).
KINDS = ("TQ", "CFC")
#: A try that says nothing about the reply: it does not count as one.
OFFLINE = "Gmail could not be reached"
UNPROVEN = "(A mail came from the engineer's address that could not be confirmed as the engineer's own. Open the mailbox to see it.)"
UNREADABLE = "(An answer came that the app could not read. Open the mailbox to see it.)"
#: How long an answer is looked for, and in how many conversations at one look.
ANSWERS_FOR, LOOK_AT = timedelta(days=60), 20
LONGEST_ANSWER = 5000
EVENT, ANSWER_EVENT = "check_mail", "check_mail_answer"
#: The engineer writes above it; everything below is ours.
ABOVE = "Write your answer above this line"
CODE = re.compile(r"\[check ([0-9a-f]{10})\]", re.IGNORECASE)
OFF_WORDS = "Sending replies to the engineer for a check is switched off on this computer (TECHNICAL_QUERY_CHECK_MAIL_ENABLED)."
CONFIRM_WORDS = "Tick that this is your own engineer's address, not a contractor's."
SEEN_WORDS = "This address stands in an e-mail with a query. Use it only when it is your own engineer's: tick the box to say so."
NO_PERMISSION = "Google has not yet given the app permission to send from the connected mailbox."
NO_MAILBOX = "No mailbox is connected now, so nothing can be sent."


class Refused(ValueError):
    """Nothing was stored; the message is the plain reason."""


def create_tables(conn) -> None:
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS query_check_mail (
        id INTEGER PRIMARY KEY CHECK(id = 1), address TEXT, own_engineer INTEGER NOT NULL DEFAULT 0, is_on INTEGER NOT NULL DEFAULT 0,
        per_day INTEGER NOT NULL DEFAULT 5, on_since TEXT, set_by TEXT, set_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS query_check_mails (
        id TEXT PRIMARY KEY, query_id TEXT NOT NULL REFERENCES technical_queries(id) ON DELETE CASCADE, draft_id TEXT NOT NULL,
        letter_sha TEXT, code TEXT NOT NULL UNIQUE, kind TEXT NOT NULL CHECK(kind IN ('ready','decide')), older INTEGER NOT NULL DEFAULT 0,
        to_address TEXT NOT NULL, mailbox_id TEXT NOT NULL, thread_id TEXT, provider_message_id TEXT, state TEXT NOT NULL, error TEXT,
        created_at TEXT NOT NULL, finished_at TEXT, looked_at TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_query_check_mails_query ON query_check_mails(query_id, created_at);
    CREATE TABLE IF NOT EXISTS query_check_answers (
        message_id TEXT PRIMARY KEY, check_id TEXT NOT NULL REFERENCES query_check_mails(id) ON DELETE CASCADE, words TEXT, at TEXT NOT NULL
    );
    """)


def _z(at: datetime) -> str:
    """A time written as the app stores it, so that two of them compare as text."""
    return at.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


# ------------------------------------------------------------------------------------------------------------ the setting


def allowed_here() -> bool:
    from . import technical_queries
    from .config import settings

    return technical_queries.enabled() and bool(settings.technical_query_check_mail_enabled)


def switched_on() -> bool:
    return allowed_here() and bool(_row()["is_on"])


#: Words of a claim or a legal letter: one that names the query it arises from is still no TQ or CFC.
_OTHER_PAPER = re.compile(r"\b(?:claim(?:s|ed|ing)?|disputes?|legal|litigation|arbitration|without prejudice|extension of time|eot|compensation (?:claim|event)s?|(?:additional|cost|delay|financial|time) compensation|entitle\w+|additional costs?|prolongation|damages|loss and expense|termination of (?:the )?(?:contract|agreement)|contract termination|reservation of rights|letter of demand|(?:demand|request) for payment|notice of)\b", re.IGNORECASE)
#: The only words that may stand before the number in the subject of a TQ or CFC.
_BEFORE_NUMBER = frozenset("new technical query queries conflict finding clarification request for transmittal submission of no number the our your revised response reply to urgent reminder please find attached external corrected attachment tq cfc ext re res".split())
NO_SENDER = "The administrator who switched this on is no longer one. Save the setting again to go on."
SAME_WORDS = "This is the app's own mailbox. An answer sent from it to itself cannot be confirmed, so choose the engineer's address."
OTHER_PAPER, REGISTER = "other paper", "register"


def left_out(conn, query_id: str) -> str | None:
    """Why this reply is never mailed, or None. When in doubt it stays in the app, and the administrator sees how many."""
    from .claude_approved import is_register_name
    from .technical_query_records import is_test
    from .technical_query_subject import _REPLY, REF

    row = conn.execute("SELECT upper(ref_type) AS kind, * FROM technical_queries WHERE id=?", (query_id,)).fetchone()
    if row is None or row["kind"] not in KINDS or is_test(dict(row)):  # a record someone made to try the app is no question of a contractor
        return OTHER_PAPER
    newest = conn.execute("SELECT subject FROM query_messages WHERE query_id=? AND is_inbound=1 ORDER BY COALESCE(sent_at,received_at) DESC LIMIT 1", (query_id,)).fetchone()
    subjects = [_REPLY.sub("", str(t or "")) for t in (row["subject"], newest["subject"] if newest else "")]
    if any(_OTHER_PAPER.search(re.sub(r"[_-]", " ", t)) for t in subjects):
        return OTHER_PAPER
    for text in subjects:
        if (found := REF.search(text)) and set(re.findall(r"[^\W\d_]+", text[: found.start()].lower())) - _BEFORE_NUMBER:
            return OTHER_PAPER
    draft = conn.execute("SELECT citations_json FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (query_id,)).fetchone()
    cited = {c.get("evidence_id") for c in json.loads((draft and draft[0]) or "[]") if isinstance(c, dict)}
    papers = conn.execute("SELECT e.id, d.filename FROM query_evidence e JOIN documents d ON d.id=e.document_id WHERE e.query_id=?", (query_id,)).fetchall()
    return REGISTER if any(p["id"] in cited and is_register_name(p["filename"]) for p in papers) else None


def _row() -> dict[str, Any]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM query_check_mail WHERE id=1").fetchone()
    return dict(row) if row else {"address": None, "own_engineer": 0, "is_on": 0, "per_day": PER_DAY, "on_since": None, "set_by": None, "set_at": None}


def address_refusal(address: str | None, own_engineer: bool) -> str | None:
    """Why no reply may go to this address, or None. A contractor's company is refused whatever was ticked; an address that stands in a query e-mail (COMPANY's
    engineer sends queries on from it) only without the administrator's word."""
    from . import technical_query_send as S

    if not address or not S._ONE_ADDRESS.fullmatch(address):
        return S.BAD_ADDRESS_WORDS
    if (why := S.domain_refusal(address)) is not None:
        return why
    if S._routed(address):
        return S.ROUTED_WORDS
    if not own_engineer:
        return SEEN_WORDS if S.seen_in_queries(address) else CONFIRM_WORDS
    if (box := mailbox()) is not None and S._same_box(address) == S._same_box(box["email"]):
        return SAME_WORDS
    return None


def address_now() -> str | None:
    """The one address a check may go to at this moment; None: off, not set, or refused by now."""
    if not allowed_here():
        return None
    row = _row()
    return row["address"] if row["is_on"] and address_refusal(row["address"], bool(row["own_engineer"])) is None else None


def mailbox() -> dict[str, Any] | None:
    """The connected mailbox the checks go out from and are answered to: the one that may send, else the one connected first."""
    from . import gmail_auth

    with connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT id,owner_user_id,email,granted_scopes FROM gmail_mailboxes WHERE connection_state IN ('active','needs_label') ORDER BY connected_at")]
    return next((r for r in rows if gmail_auth.may_send(r)), rows[0] if rows else None)


def setting(user_id: str | None) -> dict[str, Any]:
    """What the administrator sees (the route lets nobody else ask)."""
    from . import gmail_auth, letter_check_mail

    row, box = _row(), mailbox()
    may = box is not None and gmail_auth.may_send(box)
    problem = None
    if not allowed_here():
        problem = OFF_WORDS
    elif row["address"]:
        problem = address_refusal(row["address"], bool(row["own_engineer"])) or (NO_MAILBOX if box is None else NO_PERMISSION if not may else NO_SENDER if row["is_on"] and _sender() is None else None)
    with connect() as conn:
        today = conn.execute("SELECT COUNT(*) FROM query_check_mails WHERE state=? AND created_at>=?", (SENT, _day_start())).fetchone()[0]
        last = conn.execute("SELECT MAX(created_at) FROM query_check_mails WHERE state=?", (SENT,)).fetchone()[0]
        gave_up = conn.execute(f"SELECT COUNT(*) FROM (SELECT draft_id FROM query_check_mails WHERE state='{FAILED}' AND error<>? GROUP BY draft_id HAVING COUNT(*)>=?)", (OFFLINE, MOST_TRIES)).fetchone()[0]
        kept = sum(left_out(conn, r[0]) is not None for r in conn.execute("SELECT id FROM technical_queries WHERE status='awaiting_review' AND upper(ref_type) IN (?,?)", KINDS).fetchall())
        mailed, at = letter_check_mail.sent_since(conn, _day_start())
        gave_up, kept = gave_up + letter_check_mail.gave_up(conn), kept + letter_check_mail.left_out(conn)
    today, last = today + mailed, max(filter(None, (last, at)), default=None)
    return {"address": row["address"], "on": bool(row["is_on"]), "own_engineer": bool(row["own_engineer"]), "per_day": row["per_day"], "problem": problem,
            "mailbox_id": box["id"] if box else None, "needs_permission": box is not None and not may,
            "can_grant": bool(row["is_on"] and box and not may and user_id and box["owner_user_id"] == user_id), "sent_today": today, "last_at": last, "gave_up": gave_up, "left_out": kept}  # fmt: skip


def put(address: str | None, own_engineer: bool, on: bool, per_day: int, user_id: str) -> None:
    """An administrator's choice, audited without the address. Switching off always works."""
    from .admin import _audit
    from .technical_queries import now
    from .technical_query_send import _ONE_ADDRESS, BAD_ADDRESS_WORDS

    value = (address or "").strip() or None
    if on:
        if not allowed_here():
            raise Refused(OFF_WORDS)
        if (why := address_refusal(value, own_engineer)) is not None:
            raise Refused(why)
    elif value is not None and not _ONE_ADDRESS.fullmatch(value):
        raise Refused(BAD_ADDRESS_WORDS)
    before = _row()
    since = (before["on_since"] if before["is_on"] else now()) if on else None
    with connect() as conn:
        conn.execute(
            "INSERT INTO query_check_mail(id,address,own_engineer,is_on,per_day,on_since,set_by,set_at) VALUES (1,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "address=excluded.address,own_engineer=excluded.own_engineer,is_on=excluded.is_on,per_day=excluded.per_day,on_since=excluded.on_since,set_by=excluded.set_by,set_at=excluded.set_at",
            (value, int(own_engineer), int(on), per_day, since, user_id, now()))  # fmt: skip
        _audit("technical_query_check_mail", {"id": user_id, "email": None}, "setting", "technical_query_check_mail", detail=f"on={int(on)};per_day={per_day}", conn=conn)


def _day_start() -> str:
    from .technical_query_inbox import SAUDI

    return _z(datetime.now(SAUDI).replace(hour=0, minute=0, second=0, microsecond=0))


# --------------------------------------------------------------------------------------------------- what stands in the mail


_BULLET = re.compile(r"^[ \t]*[-*\u2022][ \t]+")
_DECIDE = re.compile(r"\bdecide(?: this)?[ ,-]{1,2}first\b", re.IGNORECASE)


def _plain(line: str) -> str:
    return " ".join(re.sub(r"(?<!\w)_|_(?!\w)", "", _BULLET.sub("", line).replace("*", "").replace("`", "")).split())


def _notes(draft: dict[str, Any]) -> list[str]:
    """COMPANY's own notes on the reply, without their heading."""
    from .technical_query_reply_format import notes_span

    lines = str(draft.get("answer") or "").replace("\r", "").split("\n")
    first, end = notes_span(lines)
    return [text for x in lines[first + 1 : end] if (text := _plain(x))]


#: The kinds of held sentence that are only a look.
_SMALL = frozenset({"cost", "clause", "abbreviation"})
#: Marks beside the reply that are a step inside the app, no question for the engineer.
IN_THE_APP = ("The AI suggested this question.", "An engineer changed this question.", "The AI wrote this reply from the sources it found.", "The revision of ", "These sources came from an older search.",
              "The question names ")  # the question itself stands in the mail


#: Opens a point that is a choice between two ready texts (`technical_query_choice`).
CHOOSE = "Choose text A or text B: "


def _by_note() -> dict[str, tuple[str, str]]:
    """An approval reason that a note explains: how that note begins, and the words where no such note stands."""
    from . import technical_query_auto as A
    from . import technical_query_decide as D
    from .technical_query_rule_fit import NOT_RUN, NOT_SHOWN
    from .technical_query_second_look import UNPROVEN as NOT_PROVEN

    return {A.DECIDED_REASON: (D.HELD, "The letter may leave out a decision or a condition, or say it another way than it was decided."),
            A.NOT_DECIDED_REASON: (D.NOT_DECIDED, "One request of the contractor is not decided yet."),
            A.EXCEPTION_REASON: (D.EXCEPTION_OPEN, "A clause this reply rests on has an exception that is not settled."),
            A.CONFLICT_REASON: (D.CONFLICT_OPEN, "Two papers contradict each other. Decide which one stands."),
            A.RULE_REASON: (NOT_SHOWN, "It is not shown that the rule this reply uses fits this case."),
            A.RULE_NOT_RUN_REASON: (NOT_RUN.split(". ")[0], "It was not checked whether the rules this reply uses fit this case."),
            A.UNPROVEN_REASON: (NOT_PROVEN, "The source may not prove a decision of this reply."),
            A.CHOICE_REASON: (CHOOSE, "The reply holds an open place that is COMPANY's to decide."),
            A.SETTLE_REASON: ("", "COMPANY has a point of its own to settle before this reply goes.")}  # fmt: skip


def _said(point: dict[str, Any]) -> str:
    return f"{point['why']} \u201c{point['sentence']}\u201d"


def _mark(mark: str) -> str:
    """A mark of the page in the mail: without the step that is done on the page."""
    said = re.sub(r", then approve(?=[.:])", "", _plain(mark))
    for words, plain in _PLAIN_WORDS:
        said = said.replace(words, plain)
    return said


_SOURCE_MARK = re.compile(r"\bS(\d{1,3})(?=[^\[\]\n]{0,200}\])")


def _sources(item: dict[str, Any], lines: list[str]) -> list[str]:
    """The papers behind the source marks that stand in these lines: the engineer has no page to press them on."""
    used = {f"S{n}" for x in lines for n in _SOURCE_MARK.findall(x)}
    named = {e.get("id"): e for e in item.get("evidence") or []}
    out = {}
    for c in json.loads(item["drafts"][-1].get("citations_json") or "[]"):
        if not isinstance(c, dict) or (mark := str(c.get("label") or "")) not in used:
            continue
        paper = named.get(c.get("evidence_id")) or {}
        name, place, page = str(paper.get("source_name") or ""), str(paper.get("locator") or ""), str(c.get("pages") or (f"page {c['page']}" if c.get("page") else ""))
        number = None if ">" in place else re.match(r"\d+(?:\.\d+)+(?=\s+[A-Z]|$)|\d+$", place)  # the clause's number alone, never its first words cut in the middle of a sentence
        short = textwrap.shorten(place, 60, placeholder=" \u2026")
        where = [x for x in (name, f"clause {number[0]}" if number else (f"clause {short}" if re.match(r"\d+(?:\.\d+)+", short) else short), "" if "unknown" in page else page) if x]
        if name:
            out[mark] = f"[{mark}] {_plain(', '.join(where))}"
    return [out[m] for m in sorted(out, key=lambda m: int(m[1:]))]


def _deciding_marks() -> tuple[str, ...]:
    """The marks of the page that leave something to a person: words missing, papers that disagree, a conclusion or a position without a source."""
    from . import technical_query_reply_checks as RC
    from .evidence_authority import CONFLICT_START

    return (RC.CUT_OFF_MARK, RC.MID_SENTENCE_MARK, RC.REMOVED_MARK, CONFLICT_START, RC.CONCLUSION_MARK, RC.UNSOURCED_MARK, "The AI ran out of room", "The reply's last line ends mid-sentence",
            "Sentences of the AI's reply were removed", "A conclusion in this reply cites no source", "A COMPANY position in this reply cites no source.")  # fmt: skip


def _decisions(draft: dict[str, Any]) -> list[str]:
    """The points the version itself leaves to a person: its notes that say so, its marks, and its held sentences."""
    from . import technical_query_auto as A
    from . import technical_query_checked, technical_query_choice

    starts = [" ".join(mark.split()).lower() for mark, _words in _by_note().values() if mark]
    notes = [n for n in _notes(draft) if not technical_query_choice.is_line(n) and (_DECIDE.search(n) or any(m in n.lower() for m in starts))]
    marks = [_mark(m) for m in A.stored_reply_marks(draft) if m.startswith(_deciding_marks())]
    chosen = [CHOOSE + _plain(c["question"]) for c in technical_query_choice.listed(draft)]
    return chosen + notes + marks + [_said(p) for p in technical_query_checked.points(draft) if not set(p["kinds"]) <= _SMALL]


def open_points(item: dict[str, Any]) -> tuple[list[str], list[str]]:
    """(what a person must still decide, the sentences to look at first), in plain words, from the reply's own approval checks. Only a cost position, an
    unchecked clause number and an abbreviation are a look; everything else that holds the approval is a decision, also a reason that is not known here. A step
    that is done in the app alone (a passage not yet kept) is no question for the engineer."""
    from . import technical_query_auto as A
    from . import technical_query_checked
    from . import technical_query_reply_checks as RC
    from .technical_query_checked import CHECKED, EDITED
    from .technical_query_position import SUSPECT_REASON
    from .technical_query_reply_checks import stored_first_person
    from .technical_query_second_look import DOUBT
    from .technical_query_unsupported import MARK_START as KEPT_OUT

    latest = item["drafts"][-1]
    by_note = _by_note()
    by_sentence = {A.QUOTE_REASON: ("quote", "Words quoted in this reply were not found in the source."), A.NO_SOURCE_REASON: ("no_source", "A figure, code or position in this reply has no source."),
                   A.UNCONFIRMED_REASON: ("unconfirmed", "A sentence of this reply was not confirmed in the sources."),
                   A.WORKING_NOTES_REASON: ("", "Working notes stand inside this letter."),
                   A.POSITION_LABEL_REASON: ("no_position", "This reply accepts a proposal without a source."), A.RECOMMENDATION_REASON: ("recommendation", "This reply holds a recommendation of the AI."),
                   A.MARKED_REASON: ("marked", "A sentence of this reply is marked to be checked."), A.PART_REASON: ("part", "A part of this reply has statements with no source of their own."),
                   A.CLAUSE_REASON: ("clause", "A clause number in this reply was not checked."), A.COST_REASON: ("cost", "This reply takes a position on cost or time."),
                   A.SOURCE_HOLD: ("source_missing", "This reply names a source the AI was not given."), A.BARE_HOLD: ("", "A question is answered with only Yes or No."),
                   SUSPECT_REASON: ("", "A position the app only proposed may stand in the letter as decided.")}  # fmt: skip

    def has(note: str, start: str) -> bool:
        return " ".join(start.split()).lower() in note.lower()

    #: these marks only count or repeat the sentences and notes that are said one by one below
    said_above = (RC.UNCONFIRMED_MARK, RC.COST_KEPT_MARK, RC.OLD_COST_KEPT_MARK, RC.FIRST_PERSON_MARK,
                  A.RECOMMENDATION_MARK, A.FALSE_QUOTE_MARK, A.BARE_MARK, A.QUOTE_CHECK_MARK_HEAD, KEPT_OUT, CHECKED, EDITED, *A._UNKNOWN_SOURCE_STARTS)  # fmt: skip
    decide = _decisions(latest)
    check = [note for note in _notes(latest) if note not in decide and has(note, DOUBT)]
    held = technical_query_checked.points(latest)
    check += [_said(p) for p in held if set(p["kinds"]) <= _SMALL]
    kinds = {k for p in held for k in p["kinds"]}
    hold = A.approval_hold(latest)
    for reason in [*A.approval_reasons(latest, item), *([hold] if hold else [])]:
        if reason in by_note:
            mark, words = by_note[reason]
            if not any(has(n, mark) if mark else _DECIDE.search(n) for n in decide):
                decide.append(words)
        elif reason in by_sentence:
            kind, words = by_sentence[reason]
            if kind not in kinds:
                decide.append(words)
        elif not (kinds & {"unsupported", "position", "abbreviation"} and re.search(r"\. Point \d+: \u201c", reason)):  # else said above, with its own sentence
            decide.append(reason)
    for mark in A.ready(item)["marks"]:
        if mark.startswith(_deciding_marks()):
            decide.append(_mark(mark))
        elif not mark.startswith((*IN_THE_APP, *said_above)) and mark not in by_note and mark not in by_sentence and mark not in (hold, *A.approval_reasons(latest, item)):
            check.append(_mark(mark))
    for state, words in (("conflicting", "Two sources of this query disagree. Decide which one stands."), ("ambiguous", "A source of this query can be read in two ways. Decide which reading stands."),
                         ("needs_review", "A source of this query is the contractor's own attachment. Decide whether it may be relied on.")):  # fmt: skip
        if any(e["evidence_state"] == state for e in item.get("evidence") or []):
            decide.append(words)
    if stored_first_person(latest):
        decide.append("The reply speaks as a person (\u201cI\u201d) and not as COMPANY.")
    cited = {c.get("evidence_id") for c in json.loads(latest.get("citations_json") or "[]") if isinstance(c, dict)}
    papers = [e for e in item.get("evidence") or [] if e["id"] in cited and e["evidence_state"] in ("verified", "proposed")]
    states = {e["supersession_state"] for e in papers}
    if not states & {"current", "unknown"}:
        decide.append("A source of this reply is replaced by a newer revision." if states else "The reply names no source that stands in the library.")
    elif states - {"current"}:
        check.append(REVISIONS)
    return list(dict.fromkeys(decide)), list(dict.fromkeys(check))


def _name(item: dict[str, Any]) -> str:
    return R._header(item.get("ref_display") or item.get("ref_key") or "Technical query", 80)


#: True of nearly every reply: in the drawn mail it stands once at the end, not among the sentences to check.
REVISIONS = "Look whether the papers this reply names are the revisions in use."
#: The app's own words, said for a person who does not know how it works.
_PLAIN_WORDS = (("The app only compares words and found no match.", "The app did not find the answer in the letter by itself."),
                ("code could not tell which contract parts these documents are; an engineer decides.", "The app cannot say which of these papers ranks higher. An engineer decides."),
                ("code could not read an order of precedence in the contract documents you may read; that is no proof that there is none.", "The app found no order of precedence in the contract papers; there may still be one."))  # fmt: skip
NOTES_FOR_YOU, PAPERS, TEXTS = "Notes for you, not for the contractor", "The papers behind the marks", "The two ready texts"


def _ai(lines: list[str]) -> list[str]:
    """The app's own lines name "the AI"; the question, the reply and the papers' names stay word for word."""
    return [ai_words.written(x) for x in lines]


def _two_texts(choice: dict[str, Any]) -> list[tuple[str, list[str]]]:
    """Text A and text B of one choice: what stands in the reply, what the contractor does then, and what speaks for it."""
    out = []
    for side in "AB":
        text = choice[side.lower()]
        lines = [f"Text {side}: {_plain(text['evaluation'])}", "The contractor then: " + (" ".join(map(_plain, text["instruction"])) or "nothing more for this point.")]
        if text["papers"]:
            lines.append("It also rests on: " + _plain("; ".join(text["papers"])))
        out.append((side, _ai([*lines, *([f"For text {side}: {_plain(why)}"] if (why := choice[f"for_{side.lower()}"]) else [])])))
    return out


def sections(item: dict[str, Any], made: dict[str, Any], points: list[str], check: list[str]) -> list[tuple[str, list[str], bool]]:
    """The mail in order: (heading, its lines, a numbered list?). One home for the text and the HTML of it."""
    from .technical_query_auto import working

    latest, out = item["drafts"][-1], []
    if points:
        out.append(("Decide these points", _ai(points), True))
    from . import technical_query_choice

    if choices := technical_query_choice.listed(latest):
        out.append((TEXTS, [x for k, c in enumerate(choices, 1) for x in (f"Point {k}: {_plain(c['question'])}", *(y for _side, lines in _two_texts(c) for y in lines))], False))
    if check:
        out.append(("Look at these sentences first", _ai(check), True))
    out.append(("How to answer", [
        "Answer this e-mail. " + ("Write what you decide on each point, and anything else that is wrong." + ((" For a point with two texts, write A or B." if len(choices) == 1 else " For the points with two texts, write their number and A or B, for example: 1A, 2B.") if choices else "") if points else "Write OK if everything is right, or write what is wrong."),
        "Your answer is shown beside this reply in the app. The contractor has not received anything: the app never writes to a contractor.",
    ], False))  # fmt: skip
    line = item.get("inbox") or {}
    if (due := line.get("deadline")) and line.get("deadline_state") in ("confirmed", "form"):  # a date the app itself is not sure of is no date to work to
        out.append(("Answer due", [datetime.fromisoformat(due).strftime("%d %B %Y")], False))
    question = str(latest.get("question") or working(item)[0] or "")
    out.append(("The question", [x.strip() for x in question.split("\n") if x.strip()] or ["See the attached form."], False))
    out.append((f"The reply (version {latest['version']})", [t for p in made["paras"] if (t := p.text().strip())], False))
    if notes := [n for n in _notes(latest) if n not in points and n not in check and not (choices and technical_query_choice.is_line(n))]:
        out.append((NOTES_FOR_YOU, _ai(notes), True))
    if papers := _sources(item, [x for _heading, lines, _numbered in out for x in lines]):
        out.append((PAPERS, papers, False))
    return out


HEAD = {READY: "READY FOR YOUR CHECK", DECIDE: "NEEDS YOUR DECISION"}
#: An approved reply that a person sends to COMPANY's own engineer, to pass on (owner, 25 Dec 2026). Such a mail is written down with this before its
#: letter's fingerprint, so it is told apart from the check of the same letter.
APPROVED, PASSED_ON = "approved", "approved:"
APPROVED_HEAD = "APPROVED REPLY. THE APP HAS NOT SENT IT TO THE CONTRACTOR"
ASK_FIRST = "Ask whether COMPANY has already answered this query outside the app: the contractor must not get two answers."
PASS_ON = "Check the decision, cost and time. If you agree, send the reply to the contractor from your own mail program, as a new e-mail with the attached form. This e-mail is for you only."
SAY_SO = "Answer this e-mail when it has gone out, or write what is wrong with it."
ON_HOLD = "This reply is on hold in the app. Do not send it before the open point there is settled."
OWN_TEXT = "COMPANY's own text already stands in the form of this query. Compare the two on decision, cost and time, and let an engineer settle them, before one of them goes out."
ON_RECORD = "A reply to this query is already on record. Look at that one first."
REPLACES = "This replaces version {version}, which came to you as approved. Do not send that one; if it has gone to the contractor already, say so before you send this one."
RECORD_UNREAD = "The app could not read its list of replies already on record. Look there first."


def as_text(kind: str, name: str, parts: list[tuple[str, list[str], bool]]) -> str:
    out = ["", f"--- {ABOVE} ---", "", HEAD[kind], name, ""]
    for heading, lines, numbered in parts:
        out += [heading.upper(), *(f"{n}. {x}" if numbered else x for n, x in enumerate(lines, 1)), ""]
    return "\n".join(out)


#: A point that leaves a choice to COMPANY; every other point is a sentence to confirm.
_ASKS_COMPANY = re.compile(_DECIDE.pattern + r"|^choose text A|^contract conflict|\bdecide (?:which|whether)\b|\bto settle before\b|\bnot (?:decided|settled)\b", re.IGNORECASE)


def _has_mark(point: str) -> bool:
    """The note begins as one of the notes on an open decision."""
    from . import technical_query_decide as D

    return any(" ".join(m.split()).lower() in point.lower() for m in (D.NOT_DECIDED, D.EXCEPTION_OPEN, D.CONFLICT_OPEN))


def as_html(kind: str, item: dict[str, Any], made: dict[str, Any], points: list[str], check: list[str]) -> str:
    """The same parts drawn (`technical_query_check_mail_page`)."""
    from . import technical_query_about, technical_query_check_mail_page, technical_query_choice

    mine = [x for x in points if _ASKS_COMPANY.search(x) or _has_mark(x)] or points  # what COMPANY decides, apart from what the app's own checks ask to look at
    said = {heading: lines for heading, lines, _numbered in sections(item, made, points, check)}
    latest, name = item["drafts"][-1], _name(item)
    about = technical_query_about.line(item) or str(item.get("title_short") or item.get("subject") or "")
    return technical_query_check_mail_page.page(
        above=ABOVE, kind=kind, name=name, ref_type=str(item.get("ref_type") or "").upper(), about=textwrap.shorten(R._header(about, 5000), 300, placeholder=" \u2026"), due=(said.get("Answer due") or [None])[0],
        how=[*said["How to answer"], *([REVISIONS] if REVISIONS in check else [])], points=_ai(mine), check=[x for x in _ai( [*(p for p in points if p not in mine), *check]) if x != REVISIONS], question=said["The question"], paras=made["paras"], version=latest["version"],
        notes=said.get(NOTES_FOR_YOU, []), papers=said.get(PAPERS, []), choices=[(_plain(c["question"]), _two_texts(c)) for c in technical_query_choice.listed(latest)])  # fmt: skip


def _approved_parts(item: dict[str, Any], made: dict[str, Any]) -> tuple[list[str], list[str]]:
    """What to do with an approved reply, step by step, and its letter. No note, open point, reason of a hold or source goes along: this mail is likely to be passed on."""
    from . import technical_query_hold, technical_query_records

    known = (technical_query_records.for_email(item) or {}).get("state")
    first = [ON_HOLD] if technical_query_hold.why(item) else []
    first += [REPLACES.format(version=v) for v in passed_on_before(item)]
    if known:
        first.append({technical_query_records.COMPANY_TEXT: OWN_TEXT, technical_query_records.UNREADABLE: RECORD_UNREAD}.get(known, ON_RECORD))
    return ([f"{n}. {x}" for n, x in enumerate([*first, ASK_FIRST, PASS_ON, SAY_SO], 1)], [t for p in made["paras"] if (t := p.text().strip())])


def _approved_subject(item: dict[str, Any]) -> str:
    from . import technical_query_hold

    return f"{'Approved, but on hold' if technical_query_hold.why(item) else 'Approved, for you to send'}: reply to {_name(item)}"


def _approved_text(item: dict[str, Any], made: dict[str, Any]) -> str:
    how, letter = _approved_parts(item, made)
    return "\n".join(["", f"--- {ABOVE} ---", "", APPROVED_HEAD, _name(item), "", *how, "", f"THE REPLY (VERSION {item['drafts'][-1]['version']})", *letter, ""])


def _approved_html(item: dict[str, Any], made: dict[str, Any]) -> str:
    how, letter = _approved_parts(item, made)
    lines = lambda xs: "".join(f'<p style="margin:0 0 10px">{html.escape(x)}</p>' for x in xs)  # noqa: E731
    return ('<!doctype html><html><head><meta charset="utf-8"></head><body style="margin:0;padding:20px;max-width:680px;font:16px/1.5 Arial,sans-serif;color:#1c2b36;background:#ffffff">'
            f'<p style="margin:0 0 14px;font-size:13px;color:#5b6b76">{ABOVE}</p>'
            f'<p style="margin:0 0 2px;font-size:19px;font-weight:700">{html.escape(_name(item))}</p><p style="margin:0 0 14px;font-weight:700;color:#0f6b4f">{html.escape(APPROVED_HEAD.capitalize().replace(". the app", ". The app"))}</p>'
            f'{lines(how)}<p style="margin:22px 0 8px;font-size:17px;font-weight:700">The reply (version {int(item["drafts"][-1]["version"])})</p>{lines(letter)}</body></html>')  # fmt: skip


def compose(item: dict[str, Any], made: dict[str, Any], *, to: str, code: str) -> tuple[bytes, str]:
    """The finished message and its kind."""
    passed_on = bool(made.get("approved"))
    points, check = ([], []) if passed_on else open_points(item)
    kind, name = DECIDE if points else READY, _name(item)
    message = EmailMessage()
    message["To"] = to
    said = _approved_subject(item) if passed_on else f"{'NEEDS YOUR DECISION' if points else 'Please check'}: reply to {name}"
    message["Subject"] = f"{said} [check {code}]".replace("=?", " ")
    message["Date"] = formatdate(localtime=True)
    message.set_content(_approved_text(item, made) if passed_on else as_text(kind, name, sections(item, made, points, check)))
    message.add_alternative(_approved_html(item, made) if passed_on else as_html(kind, item, made, points, check), subtype="html")
    message.add_attachment(Path(made["path"]).read_bytes(), maintype="application", subtype="pdf" if made["kind"] == "pdf" else R.WORD_MEDIA.split("/", 1)[1],
                           filename=R._header(made["filename"], 120))  # fmt: skip
    return message.as_bytes(policy=policy.EmailPolicy(max_line_length=998)), kind


_HEADERS = frozenset({"to", "subject", "date", "mime-version", "content-type"})


def check_bytes(raw: bytes) -> None:
    """The finished bytes read back: one To, the address stored NOW, no other header line, a code this app wrote down. Raises `NotSent`. Asked again in
    `GmailApiClient.send_check`, right before the request."""
    from .technical_query_send import NotSent

    now_to, msg = address_now(), BytesParser(policy=policy.default).parsebytes(raw)
    if now_to is None:
        raise NotSent("switched off, or the address is not allowed now")
    names, to = [str(n).lower() for n in msg], msg["To"]
    subject = str(msg["Subject"] or "")
    code = CODE.search(subject)
    if msg.defects or set(names) - _HEADERS or len(names) != len(set(names)) or to is None or to.defects or [a.addr_spec.lower() for a in to.addresses] != [now_to.lower()]:
        raise NotSent("the message carries an address or a line this lane never writes")
    with connect() as conn:
        if code is None or conn.execute("SELECT 1 FROM query_check_mails WHERE code=? AND state=?", (code.group(1).lower(), SENDING)).fetchone() is None:
            from . import letter_check_mail

            if code is None and letter_check_mail.written_down(conn, subject):
                return
            raise NotSent("the message is not one of the checks written down")


# ------------------------------------------------------------------------------------------------------- which replies go out


def ours(thread_id: str | None, subject_line: str | None, sender: str | None) -> bool:
    """A mail of this check, or the engineer's answer to it: the import never takes it for a query. A mail of anybody else is imported, whatever it quotes."""
    code, who = CODE.search(str(subject_line or "")), parseaddr(str(sender or ""))[1].lower()
    with connect() as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='query_check_mails'").fetchone() is None:
            return False  # a database this lane never ran on has no such mail
        rows = conn.execute("SELECT m.to_address, b.email FROM query_check_mails m LEFT JOIN gmail_mailboxes b ON b.id=m.mailbox_id WHERE (m.thread_id IS NOT NULL AND m.thread_id=?) OR m.code=?",
                            (thread_id, code.group(1).lower() if code else "")).fetchall()  # fmt: skip
    return bool(who) and any(_same_person(who, str(a or "")) for r in rows for a in r)


def _letter_sha(draft: dict[str, Any]) -> str:
    """The words the contractor would read: a sentence a person only ticked as checked leaves them as they are."""
    from .technical_query_checked import _without_labels
    from .technical_query_reply_format import letter_part

    return hashlib.sha256(" ".join(_without_labels(letter_part(draft.get("answer"))).split()).encode()).hexdigest()


def _passed_on(conn, draft: dict[str, Any]) -> bool:
    """This approved reply went to the engineer already, or it is not known whether it did."""
    return conn.execute("SELECT 1 FROM query_check_mails WHERE query_id=? AND state<>? AND (letter_sha=? OR (draft_id=? AND letter_sha LIKE ?))",
                        (draft["query_id"], FAILED, PASSED_ON + _letter_sha(draft), draft["id"], PASSED_ON + "%")).fetchone() is not None  # fmt: skip


def passed_on_before(item: dict[str, Any]) -> list[int]:
    """The versions with another letter that went to the engineer as approved, or may have: they must not go to the contractor beside the reply of now."""
    drafts = item.get("drafts") or [{}]
    with connect() as conn:
        now = conn.execute("SELECT * FROM query_drafts WHERE id=?", (drafts[-1].get("id"),)).fetchone()
        rows = conn.execute("SELECT DISTINCT d.version FROM query_check_mails m JOIN query_drafts d ON d.id=m.draft_id WHERE m.query_id=? AND m.state<>? AND m.letter_sha LIKE ? AND m.letter_sha<>? ORDER BY d.version",
                            (item["id"], FAILED, PASSED_ON + "%", PASSED_ON + _letter_sha(dict(now)) if now else "")).fetchall()  # fmt: skip
    return [r["version"] for r in rows]


def _spent(conn, draft: dict[str, Any], *, by_hand: bool = False) -> bool:
    """This version had its mail or may not be tried now. The same letter is mailed again only when it was called ready and now leaves a point to decide.
    `by_hand`: a person presses now, so neither the wait after an edit nor the one after a failed try holds it."""
    had = conn.execute("SELECT draft_id, kind FROM query_check_mails WHERE query_id=? AND state<>? AND COALESCE(letter_sha,'') NOT LIKE ? AND (draft_id=? OR letter_sha=?)", (draft["query_id"], FAILED, PASSED_ON + "%", draft["id"], _letter_sha(draft))).fetchall()
    if any(r["draft_id"] == draft["id"] or r["kind"] == DECIDE for r in had) or (had and not _decisions(draft)):
        return True
    if by_hand:
        return False
    now = datetime.now(UTC)
    if draft["version"] > 1 and str(draft["created_at"]) > _z(now - SETTLED_AFTER):
        return True
    failed = conn.execute("SELECT error, created_at FROM query_check_mails WHERE draft_id=? AND state=? AND COALESCE(letter_sha,'') NOT LIKE ? ORDER BY created_at", (draft["id"], FAILED, PASSED_ON + "%")).fetchall()
    return bool(failed) and (sum(r["error"] != OFFLINE for r in failed) >= MOST_TRIES or failed[-1]["created_at"] > _z(now - RETRY_AFTER))


def _today(conn, more: str = "") -> int:
    """Mails of today. The day's most counts queries and letters together; `more`: the queries only, of that kind."""
    from . import letter_check_mail

    mine = conn.execute("SELECT COUNT(*) FROM query_check_mails WHERE state<>? AND created_at>=?" + more, (FAILED, _day_start())).fetchone()[0]
    return mine if more else mine + letter_check_mail.today(conn)


def waiting() -> list[tuple[str, bool]]:
    """(query, one of the older ones?) in the order they go out now: new queries and corrected versions first, then as many of the older ones as today still takes, the nearest date first."""
    from . import technical_query_approval, technical_query_inbox, technical_query_jobs, technical_query_unfinished

    row = _row()
    since = row["on_since"] or "9999"
    new, older = [], []
    with connect() as conn:
        items = [dict(r) for r in conn.execute("SELECT * FROM technical_queries WHERE status='awaiting_review' AND upper(ref_type) IN (?,?)", KINDS)]
        lines = technical_query_inbox.describe(conn, items, read=False)
        for item in items:
            draft = conn.execute("SELECT * FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (item["id"],)).fetchone()
            line = lines.get(item["id"]) or {}
            if draft is None or left_out(conn, item["id"]) or line.get("on_record") or technical_query_jobs.is_drafting(item["id"]) or _spent(conn, dict(draft)):
                continue
            if technical_query_approval.old_reply(dict(draft)) or technical_query_unfinished.stored(dict(draft)):
                continue
            left = line.get("days_left")
            order = (0, left) if left is not None and left >= 0 else (1, -left) if left is not None else (2, 0)
            mailed = conn.execute("SELECT 1 FROM query_check_mails WHERE query_id=? AND state<>? LIMIT 1", (item["id"], FAILED)).fetchone()
            (new if mailed or item["created_at"] >= since else older).append((order, item["created_at"], item["id"]))
        total = _today(conn)
        old = _today(conn, " AND older=1")
    out = [(q, False) for *_o, q in sorted(new)] + [(q, True) for *_o, q in sorted(older)[: max(0, row["per_day"] - old)]]
    return out[: max(0, MOST_A_DAY - total)]


# ------------------------------------------------------------------------------------------------------------------ the send


def _sender():
    """The administrator who switched it on: only a reply this person may open goes out, in what they may open now."""
    from . import access

    user = _row()["set_by"]
    scope = access.scope_for_user(user) if user else None
    return scope if scope is not None and scope.is_admin else None


def made_for(query_id: str, scope) -> tuple[dict[str, Any], dict[str, Any]]:
    """The query as this person may see it and its filled form, through the page's own access checks."""
    from . import technical_query_inbox
    from .api import technical_queries as api

    item, made = api._returned(query_id, None, scope)
    with connect() as conn:
        line = technical_query_inbox.describe(conn, [item], api._may_open(scope), read=False).get(query_id)
    return {**item, "inbox": line}, {**made, "paras": made.get("paras") or R.reply_paragraphs(item, item["drafts"][-1])}


def _stands(query_id: str, draft_id: str, status: str = "awaiting_review") -> bool:
    """Right before the request: this reply is still the newest and still waits for approval (or is still approved, when an approved one is passed on)."""
    with connect() as conn:
        row = conn.execute("SELECT status, (SELECT id FROM query_drafts d WHERE d.query_id=q.id ORDER BY version DESC LIMIT 1) AS newest FROM technical_queries q WHERE q.id=?", (query_id,)).fetchone()
    return row is not None and row["status"] == status and row["newest"] == draft_id


GOOGLE, SETTING = "google", "setting"
NOT_SENT_YET = "Nothing was sent. Load the page again to see why."


def seen_right(item: dict[str, Any], approved: bool) -> bool:
    """The person who presses saw the reply as it stands: an approval given or taken back since makes another e-mail of it."""
    return approved == (item.get("status") == APPROVED)


def not_ready(user_id: str | None) -> tuple[str, str, str | None] | None:
    """What this computer still needs before a person can send a check by hand: (why, go, mailbox_id), or None. Asked for a query's reply and for a letter's."""
    from . import gmail_auth

    setting_now, box = _row(), mailbox()
    if not setting_now["is_on"] or address_now() is None:
        return "The e-mail to your engineer is not set up yet.", SETTING, None
    if box is None:
        return NO_MAILBOX, SETTING, None
    if not gmail_auth.may_send(box):
        return "Google has not yet allowed the app to send. This is asked once.", GOOGLE, box["id"] if user_id and box["owner_user_id"] == user_id else None
    return (NO_SENDER, SETTING, None) if _sender() is None else None


def by_hand(item: dict[str, Any], user_id: str | None, *, is_admin: bool = True) -> dict[str, Any]:
    """May a person send this reply to the engineer now? `why`: the one reason that it cannot go, in plain words; `go`: what the person can do about it
    (`google`: Google's permission is missing; `setting`: the setting in Administration); `mailbox_id`: this person may ask Google for it right here."""
    from . import technical_query_approval, technical_query_jobs, technical_query_unfinished

    def no(why: str, go: str | None = None, mailbox_id: str | None = None) -> dict[str, Any]:
        if go and not is_admin:  # the setting's page is an administrator's: nobody else is led there
            return {"can": False, "why": f"{why} An administrator can change this, on the page Administration.", "go": None, "mailbox_id": None}
        return {"can": False, "why": why, "go": go, "mailbox_id": mailbox_id}

    latest = (item.get("drafts") or [None])[-1]
    approved = item.get("status") == APPROVED and R.is_approved_version(item)
    if latest is None or not (approved or item.get("status") == "awaiting_review"):
        return no("Only a reply that waits for approval, or an approved one, goes to the engineer.")
    with connect() as conn:
        row = conn.execute("SELECT * FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (item["id"],)).fetchone()
        if row is None or row["id"] != latest["id"]:
            return no("The reply has changed since this page was opened. Load the page again.")
        draft, kept, spent, full = dict(row), left_out(conn, item["id"]), _passed_on(conn, dict(row)) if approved else _spent(conn, dict(row), by_hand=True), _today(conn) >= MOST_A_DAY
    if kept:
        return no("This one is not sent by e-mail: it rests on a paper that must stay on this computer." if kept == REGISTER else "This one is not sent by e-mail: it is a test record, or it reads like a claim or another letter.")
    if spent:
        return no("There is already an e-mail with this reply. It goes once only.")
    if technical_query_jobs.is_drafting(item["id"]):
        return no("A new reply is being written. Send that one.")
    if not approved and (technical_query_approval.old_reply(draft) or technical_query_unfinished.stored(draft)):
        return no("This is an older or unfinished reply. Write it again first.")
    if not allowed_here():
        return no(OFF_WORDS)
    if missing := not_ready(user_id):
        return no(*missing)
    if full:
        return no(f"{MOST_A_DAY} e-mails went out today. That is the most for one day.")
    return {"can": True, "why": None, "go": None, "mailbox_id": None}


def preview(item: dict[str, Any], made: dict[str, Any]) -> dict[str, str]:
    """The e-mail as the engineer gets it, for the person who sends it. No address, no code, nothing written down."""
    if made.get("approved"):
        return {"subject": _approved_subject(item), "html": _approved_html(item, made), "attachment": R._header(made["filename"], 120)}
    points, check = open_points(item)
    kind = DECIDE if points else READY
    return {"subject": f"{'NEEDS YOUR DECISION' if points else 'Please check'}: reply to {_name(item)}", "html": as_html(kind, item, made, points, check), "attachment": R._header(made["filename"], 120)}


def deliver(box: dict[str, Any], raw: bytes, still, client_for=None) -> tuple[str, str | None, str | None, str | None]:
    """The one request to Google for a mail that is written down already: (state, conversation, message, what went wrong). Never repeated here. A letter's
    reply (`letter_check_mail`) goes through here too."""
    from . import gmail_auth, technical_queries
    from .technical_query_send import NotSent, _gmail, _permission_gone

    state, thread, provider, error = FAILED, None, None, None
    try:
        check_bytes(raw)
        answer = (client_for or _gmail)(box["id"]).send_check(raw, mailbox_address=box["email"], still=still)
        thread, provider = str(answer.get("threadId") or "") or None, str(answer.get("id") or "") or None
        state = SENT if provider and thread else UNCERTAIN
    except (httpx.ConnectError, httpx.ConnectTimeout):
        error = OFFLINE
    except (NotSent, gmail_auth.GrantWithdrawn, technical_queries.FeatureOff) as exc:
        error = str(exc) if isinstance(exc, NotSent) else type(exc).__name__
    except httpx.HTTPStatusError as exc:
        said = exc.response.status_code
        state, error = (FAILED if 400 <= said < 500 and said != 408 else UNCERTAIN), f"Google answered {said}"
        if _permission_gone(exc.response):
            gmail_auth.forget_send_permission(box["id"])
    except Exception as exc:  # noqa: BLE001 - a cut line or an unreadable answer: Google may have the message, so it is never repeated by itself
        state, error = UNCERTAIN, type(exc).__name__
        log.warning("check mail: a send ended without a clear answer (%s)", type(exc).__name__)
    return state, thread, provider, error


def send(query_id: str, *, older: bool = False, client_for=None, pressed_by: str | None = None, draft_id: str | None = None, passes_on: bool = False) -> str:
    """One mail to the engineer. Returns its state, or "" when nothing was to be sent. `pressed_by`: the person who sends it by hand, `draft_id` the reply they saw,
    `passes_on`: they saw it as approved. Without that press an approved reply never goes, and one whose approval was taken back meanwhile does not go as a check."""
    from . import gmail_auth, technical_queries

    to, box, scope = address_now(), mailbox(), _sender()
    if to is None or box is None or scope is None or not gmail_auth.may_send(box):
        return ""
    check_id, code = str(uuid.uuid4()), secrets.token_hex(5)
    raw, kind, why, approved = b"", READY, None, passes_on and pressed_by is not None
    with connect() as conn:
        row = conn.execute("SELECT * FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (query_id,)).fetchone()
        kept_back = left_out(conn, query_id)
    if row is None or kept_back or (draft_id is not None and row["id"] != draft_id):
        return ""
    draft = dict(row)
    try:
        item, made = made_for(query_id, scope)
        if bool(made["approved"]) != approved or item["drafts"][-1]["id"] != draft["id"]:
            return ""
        raw, kind = compose(item, made, to=to, code=code)
    except Exception as exc:  # noqa: BLE001 - a paper this person may not open any more, a form that cannot be made: written down, tried again later, the next reply goes on
        why = f"the file could not be made ({type(exc).__name__})"
        log.warning("check mail: the file of a reply could not be made (%s)", type(exc).__name__)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if (_passed_on(conn, draft) if approved else _spent(conn, draft, by_hand=pressed_by is not None)) or _today(conn) >= MOST_A_DAY:
            return ""
        conn.execute("INSERT INTO query_check_mails(id,query_id,draft_id,letter_sha,code,kind,older,to_address,mailbox_id,state,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (check_id, query_id, draft["id"], (PASSED_ON if approved else "") + _letter_sha(draft), code, kind, int(older), to, box["id"], SENDING, technical_queries.now()))  # fmt: skip
    state, thread, provider, error = FAILED, None, None, why
    if why is None:
        state, thread, provider, error = deliver(box, raw, lambda: _stands(query_id, draft["id"], APPROVED if approved else "awaiting_review"), client_for)
    if state != SENT:
        log.warning("check mail: not sent (%s)", state)
    with connect() as conn:
        conn.execute("UPDATE query_check_mails SET state=?,thread_id=?,provider_message_id=?,error=?,finished_at=? WHERE id=?", (state, thread, provider, error, technical_queries.now(), check_id))
        technical_queries._event(conn, query_id, EVENT, pressed_by, f"draft={draft['id']}; kind={APPROVED if approved else kind}; outcome={state}")
    return state


# ------------------------------------------------------------------------------------------------------------- the answers


_HEADER = re.compile(r"\s*[*_]{0,2}(from|sent|date|to|cc|subject)\s?:", re.IGNORECASE)
_ADDRESS = re.compile(r"[^\s@<>]{1,64}@[^\s@<>]{1,190}\.[a-z]{2,24}", re.IGNORECASE)


class _Lines(HTMLParser):
    """The visible words of an HTML mail, a new line at each block."""

    _BLOCKS = frozenset({"p", "div", "br", "li", "tr", "blockquote", "h1", "h2", "h3", "hr", "table"})
    _CELLS = frozenset({"td", "th"})
    _SILENT = frozenset({"style", "script", "title"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._silent = 0

    def handle_starttag(self, tag, attrs):
        self._silent += tag in self._SILENT
        if tag in self._BLOCKS or tag in self._CELLS:
            self.parts.append("\n" if tag in self._BLOCKS else " ")

    def handle_endtag(self, tag):
        self._silent = max(0, self._silent - (tag in self._SILENT))
        if tag in self._BLOCKS and tag != "br":
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._silent:
            self.parts.append(" ".join(data.replace("\n", " ").split(" ")))


def _bare(lines: list[str]) -> list[str]:
    end = len(lines)
    while end and not lines[end - 1].strip(">_- \t"):
        end -= 1
    return lines[:end]


def _without_header(lines: list[str]) -> list[str]:
    """The lines without the ONE piece a mail program puts at their END about the earlier mail; a line the engineer wrote is never cut."""
    lines = _bare(lines)
    broken = next((n for n in range(1, min(4, len(lines) + 1)) if re.match(r"\s*on\b", lines[-n], re.IGNORECASE)), 0)
    if broken and lines[-1].rstrip().endswith(":") and _ADDRESS.search(" ".join(lines[-broken:])):
        return _bare(lines[:-broken])
    block = 0
    while block < len(lines) and _HEADER.match(lines[-1 - block]):
        block += 1
    names = {m.group(1).lower() for x in lines[len(lines) - block :] if (m := _HEADER.match(x))}
    if "from" in names and names & {"sent", "date"} and names & {"to", "subject"}:
        return _bare(lines[:-block])
    return lines


def _text_of(part) -> str:
    text = str(part.get_content())[:400_000]
    if part.get_content_type() == "text/html":
        page = _Lines()
        page.feed(text)
        page.close()
        text = re.sub(r"\n[ \t]*\n", "\n", "".join(page.parts))
    return text


def own_words(msg) -> str:
    """What the engineer wrote: the text above our line. Where a mail holds no such line any more, all of it but the quoted lines at its end."""
    parts = [p for kind in ("plain", "html") if (p := msg.get_body(preferencelist=(kind,))) is not None]
    text = next((t for p in parts if (t := _text_of(p)).strip()), "")
    lines = [" ".join(line.split()) for line in text.replace("\r", "").split("\n")]
    end = marker = next((n for n, line in enumerate(lines) if ABOVE.lower() in line.lower()), None)
    if end is None:
        end = len(lines)
        while end and (not lines[end - 1] or lines[end - 1].startswith(">")):
            end -= 1
    words = re.sub(r"\n{3,}", "\n\n", "\n".join(_without_header(lines[:end]))).strip()
    if marker is not None and any(line and not line.startswith(">") for line in lines[marker + 1 :]) and any(line.startswith(">") for line in lines[marker:]):
        words += "\n(There is also text below the line: open the mailbox to read it.)"
    return words if len(words) <= LONGEST_ANSWER else words[:LONGEST_ANSWER].rstrip() + "\n(Cut here: open the mailbox to read the rest.)"


def _same_person(one: str, other: str) -> bool:
    """The same address; Gmail alone reads one with other dots, a "+tag" or googlemail.com as the same."""
    from .technical_query_send import _same_box

    a, b = one.strip().lower(), other.strip().lower()
    return a == b or all(x.endswith(("@gmail.com", "@googlemail.com")) for x in (a, b)) and _same_box(a) == _same_box(b)


def from_engineer(msg, address: str) -> bool:
    """Google itself says that the mail came from this address: the topmost result line is Google's own, one From, and its domain passed. An automatic answer
    (out of office) is nobody's word."""
    senders = msg.get_all("From") or []
    results = [str(r) for r in msg.get_all("Authentication-Results") or []]
    who = [a.addr_spec.lower() for a in getattr(senders[0], "addresses", ())] if len(senders) == 1 else []
    if len(who) != 1 or not _same_person(who[0], address) or not results or "\\" in results[0]:
        return False
    if str(msg["Auto-Submitted"] or "no").strip().lower() != "no":
        return False
    said = re.sub(r"\([^()]{0,500}\)", " ", re.sub(r'"[^"]{0,500}"', " ", results[0]))  # what a sender may have written into it is no result
    parts = [" ".join(p.split()).lower() for p in said.split(";")]
    verdicts = [p for p in parts if p.startswith("dmarc=")]
    return not set('"()') & set(said) and parts[0] == "mx.google.com" and verdicts == [f"dmarc=pass header.from={who[0].rpartition('@')[2]}"]


def _answer_in(raw: bytes, address: str) -> tuple[str | None, str | None]:
    """(the engineer's words, when the mail was written); (None, None) for a mail of anybody else."""
    try:
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        if not from_engineer(msg, address):
            who = parseaddr(str(msg["From"] or ""))[1]
            automatic = str(msg["Auto-Submitted"] or "no").strip().lower() != "no"
            return (UNPROVEN if who and not automatic and _same_person(who, address) else None), None
    except Exception as exc:  # noqa: BLE001 - a header nobody can read is nobody's word
        log.info("check mail: a mail in a conversation could not be read (%s)", type(exc).__name__)
        return None, None
    at = None
    try:
        at = getattr(msg["Date"], "datetime", None)
        at = _z(at) if at is not None and at.tzinfo and at <= datetime.now(UTC) else None
        words = own_words(msg) or "(no text above the line)"
        files = sum(1 for p in msg.iter_attachments() if p.get_filename())
    except Exception as exc:  # noqa: BLE001 - it is the engineer's: said that it came
        log.info("check mail: an answer could not be read (%s)", type(exc).__name__)
        return UNREADABLE, at
    return words + (f"\n({files} file{'s' if files > 1 else ''} attached: open the mailbox to see {'them' if files > 1 else 'it'}.)" if files else ""), at


def read_answers(client) -> int:
    """New answers in the conversations of the checks sent from this client's mailbox, and in no other mail. Returns how many were stored. A conversation that
    cannot be read never keeps the others from being read."""
    from . import technical_queries

    box, found = mailbox(), 0
    if box is None:
        return 0
    with connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM query_check_mails WHERE state=? AND mailbox_id=? AND created_at>? ORDER BY COALESCE(looked_at,'') LIMIT ?",
                                              (SENT, box["id"], _z(datetime.now(UTC) - ANSWERS_FOR), LOOK_AT))]  # fmt: skip
    for row in rows:
        try:
            for message_id in client.thread_message_ids(row["thread_id"]):
                with connect() as conn:
                    if message_id == row["provider_message_id"] or conn.execute("SELECT 1 FROM query_check_answers WHERE message_id=?", (message_id,)).fetchone():
                        continue
                words, at = _answer_in(client.raw_message(message_id), row["to_address"])
                with connect() as conn:  # a mail of anybody else is remembered as seen, without a word of it
                    conn.execute("INSERT OR IGNORE INTO query_check_answers(message_id,check_id,words,at) VALUES (?,?,?,?)", (message_id, row["id"], words, at or technical_queries.now()))
                    if words is not None:
                        technical_queries._event(conn, row["query_id"], ANSWER_EVENT, None, f"draft={row['draft_id']}")
                        found += 1
        except httpx.TransportError:  # Google is away: the same conversations are looked at again
            raise
        except Exception as exc:  # noqa: BLE001 - this conversation only (deleted in the mailbox, or an unreadable answer of Google); named by its class
            log.warning("check mail: a conversation was not read (%s)", type(exc).__name__)
        with connect() as conn:
            conn.execute("UPDATE query_check_mails SET looked_at=? WHERE id=?", (_z(datetime.now(UTC)), row["id"]))
    return found


def shown(conn, query_id: str) -> list[dict[str, Any]]:
    """Every check of this query for its page, newest first: when it went out, for which version, and the answers. No address.
    `same_letter`: its letter reads as the one of now (a sentence ticked as checked makes a new version, not another letter); `passed_on`: an approved reply that a person sent to be passed on, not a check."""
    out: list[dict[str, Any]] = []
    latest = conn.execute("SELECT * FROM query_drafts WHERE query_id=? ORDER BY version DESC LIMIT 1", (query_id,)).fetchone()
    letter = _letter_sha(dict(latest)) if latest else None
    for row in conn.execute("SELECT m.*, d.version FROM query_check_mails m LEFT JOIN query_drafts d ON d.id=m.draft_id WHERE m.query_id=? ORDER BY m.created_at DESC, m.rowid DESC", (query_id,)):
        passed_on = str(row["letter_sha"] or "").startswith(PASSED_ON)
        if row["state"] == FAILED and any(m["passed_on"] == passed_on for m in out):
            continue  # only the newest try is said when it did not go out
        answers = [dict(a) for a in conn.execute("SELECT words, at FROM query_check_answers WHERE check_id=? AND words IS NOT NULL ORDER BY at", (row["id"],))]
        out.append({"at": row["finished_at"] or row["created_at"], "state": row["state"], "kind": row["kind"], "version": row["version"], "passed_on": passed_on, "same_letter": letter is not None and letter == str(row["letter_sha"] or "").removeprefix(PASSED_ON), "answers": answers})
    return out


# --------------------------------------------------------------------------------------------------------------- the line


POLL_SECONDS = 60
_stop = threading.Event()
_thread: threading.Thread | None = None


def run_once(client_for=None) -> int:
    """Look for answers, then send what is due. Returns how many mails went out."""
    from . import gmail_auth
    from .technical_query_send import _gmail

    with connect() as conn:  # a send cut off by a stop of the app: its outcome is not known, so it is not repeated
        conn.execute("UPDATE query_check_mails SET state=? WHERE state=? AND created_at<?", (UNCERTAIN, SENDING, _z(datetime.now(UTC) - STALE_AFTER)))
    box = mailbox()
    if address_now() is None or box is None or not gmail_auth.may_send(box):
        return 0
    try:  # one token for the round, before anything is written down: Google away costs no reply one of its tries
        client = (client_for or _gmail)(box["id"])
        client.profile()
        read_answers(client)
    except Exception as exc:  # noqa: BLE001 - Google away or the grant gone: looked at again in a minute; named by its class
        log.warning("check mail: Gmail is not reached now (%s)", type(exc).__name__)
        return 0
    sent = 0
    for query_id, older in waiting():
        if _stop.is_set():
            return sent
        state = send(query_id, older=older, client_for=lambda _id: client)
        sent += state == SENT
        if state == UNCERTAIN:  # the line is bad: the others wait for the next round
            return sent
    from . import letter_check_mail

    return sent + letter_check_mail.run(client, box)  # letters come after the queries, and take what the day still has


def _loop() -> None:
    while not _stop.wait(POLL_SECONDS):
        try:
            run_once()
        except Exception as exc:  # noqa: BLE001 - the line goes on; named by its class
            log.warning("check mail: the line failed (%s)", type(exc).__name__)


def start() -> None:
    global _thread
    if allowed_here() and (_thread is None or not _thread.is_alive()):
        _stop.clear()
        _thread = threading.Thread(target=_loop, daemon=True, name="technical-query-check-mail")
        _thread.start()


def stop() -> None:
    _stop.set()
