"""THE APP'S REPLY TO A CONTRACTOR'S LETTER GOES BY ITSELF TO COMPANY'S OWN REVIEWER (owner, 25 Dec 2026: "same thing for letters", and of the address: the
one that is set up). The same way as a finished reply to a TQ or CFC (`technical_query_check_mail`): its one stored address, its mailbox, its request to
Google, its proof of who answered. Nothing here ever writes to a contractor.

  * WHAT: the newest text the app wrote as the reply to a contractor's letter that has no reply on record and is not approved yet; never the check of a letter
    of COMPANY's own. A reply that rests on the client's register stays in the app. What COMPANY decides stands on top; a letter on contract, money or law
    always says that COMPANY's Representative decides it.
  * WHEN: only while the check mail is switched on, after the queries of the same round. A letter that came since goes at once, of the older ones at most as
    many a day as the administrator set, in the order of `letters.first_order`; never past the day's most for queries and letters together.
  * ONCE: a row is written before Google is called. An outcome that is not known is never repeated by itself.
  * BY HAND (owner, 25 Dec 2026): an administrator may press for it on the letter's page, also again. The same address, the same day's most, the same refusals;
    only the waits and the "once" are the person's.
  * WHO SEES IT: the page of the letter, for administrators only, as the letters themselves. An answer changes nothing by itself.
Way back: LETTER_CHECK_MAIL_ENABLED=false. No socket here, no AI step, no address or text in a log."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import textwrap
import uuid
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage
from email.utils import formatdate, parseaddr
from typing import Any

import httpx

from . import (
    ai_words,
    letter_asks,
    letter_choices,
    letter_reply,
    letter_reply_docx,
    letters,
    technical_query_check_mail_page,
    technical_query_inbox,
)
from . import technical_query_check_mail as Q
from . import technical_query_return as R
from .config import settings
from .db import connect
from .letter_reply_checks import CLAIM_WAY, clean

log = logging.getLogger(__name__)

#: Never read as the code of a query's check, nor that one as this.
CODE = re.compile(r"\[letter check ([0-9a-f]{10})\]", re.IGNORECASE)
MARKED = "This letter speaks of contract, money or law. COMPANY's Representative decides it, whatever this draft says."
AGREE = "The letter already says so: nothing to do if you agree."
ATTACHED = "The reply is attached as a Word file. It is an AI draft, to be checked by a person and signed by COMPANY's Representative."
_SCHEMA = """
CREATE TABLE IF NOT EXISTS letter_check_mails (
    id TEXT PRIMARY KEY, letter TEXT NOT NULL, reply_id INTEGER NOT NULL, version INTEGER NOT NULL, words_sha TEXT NOT NULL, code TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('ready','decide')), older INTEGER NOT NULL DEFAULT 0, to_address TEXT NOT NULL, mailbox_id TEXT NOT NULL,
    thread_id TEXT, provider_message_id TEXT, state TEXT NOT NULL, error TEXT, created_at TEXT NOT NULL, finished_at TEXT, looked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_letter_check_mails_letter ON letter_check_mails(letter, created_at);
CREATE TABLE IF NOT EXISTS letter_check_answers (
    message_id TEXT PRIMARY KEY, check_id TEXT NOT NULL REFERENCES letter_check_mails(id) ON DELETE CASCADE, words TEXT, at TEXT NOT NULL
);
"""


def _there(conn) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='letter_check_mails'").fetchone() is not None


def ensure(conn) -> None:
    if not _there(conn):
        conn.executescript(_SCHEMA)


# ----------------------------------------------------------------------------------------------------- what the shared lane asks


def written_down(conn, subject: str) -> bool:
    """This message is one of the letters' checks, written down and on its way now."""
    code = CODE.search(subject)
    return code is not None and _there(conn) and conn.execute("SELECT 1 FROM letter_check_mails WHERE code=? AND state=?", (code.group(1).lower(), Q.SENDING)).fetchone() is not None


def ours(thread_id: str | None, subject: str | None, sender: str | None) -> bool:
    """A mail of this check, or the answer to it: the import never takes it for a query or a letter."""
    code, who = CODE.search(str(subject or "")), parseaddr(str(sender or ""))[1].lower()
    with connect() as conn:
        if not _there(conn):
            return False
        rows = conn.execute("SELECT m.to_address, b.email FROM letter_check_mails m LEFT JOIN gmail_mailboxes b ON b.id=m.mailbox_id WHERE (m.thread_id IS NOT NULL AND m.thread_id=?) OR m.code=?",
                            (thread_id, code.group(1).lower() if code else "")).fetchall()  # fmt: skip
    return bool(who) and any(Q._same_person(who, str(a or "")) for r in rows for a in r)


def sent_since(conn, since: str) -> tuple[int, str | None]:
    """(how many went out since then, when the last one of all did)."""
    if not _there(conn):
        return 0, None
    return tuple(conn.execute("SELECT COALESCE(SUM(created_at>=?),0), MAX(created_at) FROM letter_check_mails WHERE state=?", (since, Q.SENT)).fetchone())


# ------------------------------------------------------------------------------------------------------------ what stands in it


def marked(row: dict[str, Any], made: dict[str, Any]) -> bool:
    """A letter on contract, money or law: COMPANY's Representative decides it, and the mail says so at once."""
    return row["kind"] == "contract" or bool(row["signs"]) or any(f.startswith(CLAIM_WAY) for f in made["faults"])


def _checks(made: dict[str, Any]) -> list[str]:
    """What is no decision of its own: a fault the code found, and the open places, which take the decisions."""
    places = made["blanks"]
    return [f"Look at this before it goes: {f}" for f in made["faults"]] + ([f"Fill in or confirm {'this place' if len(places) == 1 else f'these {len(places)} places'} of the letter: {'; '.join(places)}"] if places else [])


def _said(choice: letter_choices.Choice) -> str:
    """The point in at most three lines: the question, yes, no."""
    return "\n".join([choice["question"] + (f" {AGREE}" if choice["agree"] else ""), *(f"{name}: {choice[side]}" for name, side in (("Yes", "yes"), ("No", "no")) if choice[side])])


def _behind(n: int, choice: letter_choices.Choice) -> str:
    return f"Point {n}. " + " ".join(f"{label}: {words}" if label else words for label, words in choice["more"])


def _paras(text: str) -> list[R.Para]:
    return R.reply_paragraphs({}, {"letter": {"lines": [[{"t": line}] for line in clean(text).split("\n")]}})


def _papers(made: dict[str, Any], lines: list[str]) -> list[str]:
    used = {m for x in lines for m in re.findall(r"\bS\d{1,3}\b", x)}
    return [f"[S{s['n']}] " + ", ".join(x for x in (s["name"], f"clause {s['clause']}" if s["clause"] else "", f"page {s['page']}" if s["page"] else "") if x)
            for s in made["sources"] if f"S{s['n']}" in used]  # fmt: skip


def compose(row: dict[str, Any], kept: dict[str, Any], *, to: str, code: str) -> tuple[bytes, str]:
    """The finished message and its kind."""
    made, name = kept["made"], R._header(row["reference"], 80)
    cut = letter_choices.cut_all([ai_words.written(x) for x in made["decide"]], by_person=bool(kept["by_person"]))
    decide, behind = [_said(c) for c in cut], [_behind(n, c) for n, c in enumerate(cut, 1) if c["more"]]
    check = [ai_words.written(x) for x in _checks(made)]
    notes = [ai_words.written(x) for x in [*made["notes"], *(f"The AI was sent back to this point and wrote the letter again: {x}" for x in made.get("sent_back") or [])]]
    kind = Q.DECIDE if decide or check or marked(row, made) else Q.READY  # what holds the approval in the app is never called ready here
    how = [(f"{MARKED} " if marked(row, made) else "") + "Answer this e-mail. " + ("Write what you decide on each point, and anything else that is wrong." if decide else "Write OK if you agree with everything, or write what is different." if check else "Write OK if everything is right, or write what is wrong."),
           "Your answer is shown beside this letter in the app. The contractor has not received anything: the app never writes to a contractor."]  # fmt: skip
    asks = ((row.get("asks") or {}).get("asks") or {}) if row.get("asks") else {}
    question = [x for x in (asks.get("text") or asks.get("words"), f"The whole letter is {name}, in the app under Letters.") if x]
    due = datetime.fromisoformat(row["due"]).strftime("%d %B %Y") if row["due"] and not row["due_doubt"] else None
    paras, subject = _paras(made["letter"]), made["subject"]
    references = [f"Reference: {clean(x)}" for x in made["references"]]
    papers = _papers(made, [*decide, *check, *behind, *notes])
    parts = [("Who decides", [MARKED] if marked(row, made) else [], False), (f"The reply (version {kept['version']})", [subject, *(p.text() for p in paras), *references], False), ("What KJO decides", decide, True), ("Check these in the reply", check, True),
             ("How to answer", how, False), ("Answer due", [due] if due else [], False), ("What the contractor asked", question, False), ("Behind the points", behind, False),
             (Q.NOTES_FOR_YOU, notes, True), (Q.PAPERS, papers, False)]  # fmt: skip
    drawn = technical_query_check_mail_page.page(
        above=Q.ABOVE, kind=kind, name=name, ref_type="LETTER", about=textwrap.shorten(R._header(row["subject"] or "", 5000), 300, placeholder=" \u2026"), due=due, how=how, points=decide, check=check,
        question=question, paras=[*_paras(f"**{subject}**"), *paras, *_paras("\n".join(references))], version=kept["version"], notes=notes, papers=papers, attached=ATTACHED, behind=behind)  # fmt: skip
    message = EmailMessage()
    message["To"] = to
    message["Subject"] = f"{'NEEDS YOUR DECISION' if kind == Q.DECIDE else 'Please check'}: reply to letter {name} [letter check {code}]".replace("=?", " ")
    message["Date"] = formatdate(localtime=True)
    message.set_content(Q.as_text(kind, f"Letter {name}", [p for p in parts if p[1]]))
    message.add_alternative(drawn, subtype="html")
    message.add_attachment(letter_reply_docx.letter(row, kept, technical_query_inbox.today()), maintype="application", subtype=R.WORD_MEDIA.split("/", 1)[1], filename=f"Reply to {name}{letter_reply_docx.NOT_APPROVED}.docx")
    return message.as_bytes(policy=policy.EmailPolicy(max_line_length=998)), kind


# ------------------------------------------------------------------------------------------------------------ which ones go out


def _sha(made: dict[str, Any]) -> str:
    """The words the contractor would read."""
    return hashlib.sha256(" ".join(clean("\n".join([made["subject"], *made["references"], made["letter"]])).split()).encode()).hexdigest()


def _on_register(conn, made: dict[str, Any]) -> bool:
    """Every paper the text rests on, also one it does not name as its source."""
    from .claude_approved import is_register_name

    ids = json.dumps(sorted({s["document_id"] for s in made["sources"] if s["document_id"]} | set(made.get("rests") or ())))
    return any(is_register_name(n) for (n,) in conn.execute("SELECT filename FROM documents WHERE id IN (SELECT value FROM json_each(?))", (ids,)))


def _spent(conn, kept: dict[str, Any], *, by_hand: bool = False) -> bool:
    """These words had their mail, or may not be tried now. A person who presses may send them again, only not while a mail is on its way."""
    if by_hand:
        return conn.execute("SELECT 1 FROM letter_check_mails WHERE letter=? AND state=?", (kept["letter"], Q.SENDING)).fetchone() is not None
    if conn.execute("SELECT 1 FROM letter_check_mails WHERE letter=? AND state<>? AND (reply_id=? OR words_sha=?)", (kept["letter"], Q.FAILED, kept["id"], _sha(kept["made"]))).fetchone():
        return True
    now = datetime.now(UTC)
    if kept["version"] > 1 and str(kept["made_at"]) > Q._z(now - Q.SETTLED_AFTER):
        return True
    failed = conn.execute("SELECT error, created_at FROM letter_check_mails WHERE reply_id=? AND state=? ORDER BY created_at", (kept["id"], Q.FAILED)).fetchall()
    return bool(failed) and (sum(r["error"] != Q.OFFLINE for r in failed) >= Q.MOST_TRIES or failed[-1]["created_at"] > Q._z(now - Q.RETRY_AFTER))


def _today(conn, more: str = "") -> int:
    return conn.execute("SELECT COUNT(*) FROM letter_check_mails WHERE state<>? AND created_at>=?" + more, (Q.FAILED, Q._day_start())).fetchone()[0]


def _room(conn) -> int:
    """What the day still takes, queries and letters together."""
    return Q.MOST_A_DAY - Q._today(conn)


def today(conn) -> int:
    """The letters' part of the day's most."""
    return _today(conn) if _there(conn) else 0


def gave_up(conn) -> int:
    """Texts that Google refused as often as they are tried."""
    if not _there(conn):
        return 0
    return conn.execute("SELECT COUNT(*) FROM (SELECT reply_id FROM letter_check_mails WHERE state=? AND error<>? GROUP BY reply_id HAVING COUNT(*)>=?)", (Q.FAILED, Q.OFFLINE, Q.MOST_TRIES)).fetchone()[0]


def left_out(conn) -> int:
    """Newest replies, not approved, that stay in the app because they rest on the register."""
    if not settings.letter_check_mail_enabled or not letter_reply._has_table(conn):
        return 0
    rows = conn.execute("SELECT made FROM letter_replies WHERE id IN (SELECT MAX(id) FROM letter_replies GROUP BY letter) AND kind=? AND approved_at IS NULL", (letter_reply.REPLY,))
    total = 0
    for (made,) in rows.fetchall():
        try:
            total += _on_register(conn, json.loads(made))
        except (KeyError, TypeError, ValueError) as exc:  # a stored text that cannot be read never closes the administrator's card
            log.warning("letter check mail: a stored reply was not read (%s)", type(exc).__name__)
    return total


def _finished(conn, row: dict[str, Any]) -> dict[str, Any] | None:
    """The app's newest reply to this letter, when it is one that goes for a check."""
    if row["side"] == letters.OUT or row["state"] != letters.OPEN or not row["document_id"] or letter_reply.step(row["letter"]) or not letter_reply._has_table(conn):
        return None
    kept = letter_reply._newest(conn, row["letter"])
    fits = kept and kept["kind"] == letter_reply.REPLY and kept["document_id"] == row["document_id"] and not kept["approved_at"]
    return kept if fits and not _on_register(conn, kept["made"]) else None


def _any_new() -> bool:
    """Is the newest text of any letter a reply that had no mail yet? Asked each minute, so that the whole list is read only when it may be needed."""
    with connect() as conn:
        return letter_reply._has_table(conn) and conn.execute(
            "SELECT 1 FROM letter_replies WHERE id IN (SELECT MAX(id) FROM letter_replies GROUP BY letter) AND kind=? AND approved_at IS NULL"
            " AND id NOT IN (SELECT reply_id FROM letter_check_mails WHERE state<>?)", (letter_reply.REPLY, Q.FAILED)).fetchone() is not None  # fmt: skip


def _rows(scope) -> list[dict[str, Any]]:
    return letter_asks.add(letters.overview(scope, technical_query_inbox.today()), scope)["rows"]


def waiting(rows: list[dict[str, Any]]) -> list[tuple[dict[str, Any], bool]]:
    """(letter, one of the older ones?) in the order they go out now."""
    setting = Q._row()
    since, new, older = setting["on_since"] or "9999", [], []
    with connect() as conn:
        came = dict(conn.execute("SELECT letter, MIN(received_at) FROM letter_mail GROUP BY letter").fetchall())
        for row in letters.first_order(rows):
            try:
                kept = _finished(conn, row)
                if kept is None or _spent(conn, kept):
                    continue
            except (KeyError, TypeError, ValueError) as exc:  # one stored text that cannot be read: the others go on
                log.warning("letter check mail: a stored reply was not read (%s)", type(exc).__name__)
                continue
            mailed = conn.execute("SELECT 1 FROM letter_check_mails WHERE letter=? AND state<>?", (row["letter"], Q.FAILED)).fetchone()
            fresh = came[row["letter"]] >= since if came.get(row["letter"]) else (row["dated"] or "") >= since[:10]
            (new if mailed or fresh else older).append(row)
        room, old = _room(conn), _today(conn, " AND older=1")
    out = [(r, False) for r in new] + [(r, True) for r in older[: max(0, setting["per_day"] - old)]]
    return out[: max(0, room)]


# ------------------------------------------------------------------------------------------------------------------ the send


def _stands(letter: str, reply_id: int) -> bool:
    """Right before the request: this text is still the newest, the letter still has no reply, the lane is on and its administrator still is one. What
    cannot be asked is a no: nothing went to Google, so it is tried again."""
    try:
        if not settings.letter_check_mail_enabled or (scope := Q._sender()) is None:
            return False
        row = next((r for r in letters.overview(scope, technical_query_inbox.today())["rows"] if r["letter"] == letter), None)
        with connect() as conn:
            kept = _finished(conn, row) if row else None
    except Exception as exc:  # noqa: BLE001 - named by its class
        log.warning("letter check mail: the letter was not read again (%s)", type(exc).__name__)
        return False
    return kept is not None and kept["id"] == reply_id


def _mailed(conn, reply_id: int) -> bool:
    return conn.execute("SELECT 1 FROM letter_check_mails WHERE reply_id=? AND state<>?", (reply_id, Q.FAILED)).fetchone() is not None


def by_hand(row: dict[str, Any], user_id: str | None) -> dict[str, Any]:
    """May an administrator send the reply to the one stored address now? `why`: the one reason that it cannot go, in plain words."""

    def no(why: str) -> dict[str, Any]:
        return {"can": False, "why": why, "to": None}

    if not settings.letter_check_mail_enabled or not Q.allowed_here():
        return no(Q.OFF_WORDS)
    if row["state"] != letters.OPEN:
        return no("This letter has a reply already, so its text is not sent for a check.")
    if letter_reply.step(row["letter"]):
        return no("A new text is being written. Send that one.")
    with connect() as conn:
        ensure(conn)
        kept = _finished(conn, row)
        going, full = kept is not None and _spent(conn, kept, by_hand=True), _room(conn) <= 0
    if kept is None:
        return no("This text is approved, or it rests on a paper that must stay on this computer. It is not sent for a check.")
    if going:
        return no("The e-mail is on its way.")
    if missing := Q.not_ready(user_id):
        return no(f"{missing[0]} This is done on the page Administration.")
    if full:
        return no(f"{Q.MOST_A_DAY} e-mails went out today. That is the most for one day.")
    return {"can": True, "why": None, "to": Q.address_now()}


def press(row: dict[str, Any], version: int, again: bool, user_id: str | None) -> None:
    """A person sends the text they see. `again`: they saw that it was mailed before, so a second click never makes a second mail."""
    now = by_hand(row, user_id)
    if not now["can"]:
        raise letter_reply.NotNow(now["why"])
    with connect() as conn:
        kept = _finished(conn, row)
        had = kept is not None and _mailed(conn, kept["id"])
    if kept is None or kept["version"] != version:
        raise letter_reply.NotNow("The text has changed since this page was opened. Read it again first.")
    if had and not again:
        raise letter_reply.NotNow("This text was sent by e-mail already.")
    box = Q.mailbox()
    if box is None or not send(row, False, None, box, pressed_by=user_id or "", reply_id=kept["id"], again=again):
        raise letter_reply.NotNow(Q.NOT_SENT_YET)


def send(row: dict[str, Any], older: bool, client, box: dict[str, Any], *, pressed_by: str | None = None, reply_id: int | None = None, again: bool = False) -> str:
    """One mail. Returns its state, or "" when nothing was to be sent. `pressed_by`: the person who sends it by hand, `reply_id` the text they saw, `again`: they saw that it was mailed before."""
    to = Q.address_now()
    with connect() as conn:
        kept = _finished(conn, row)
    if to is None or kept is None or (reply_id is not None and kept["id"] != reply_id):
        return ""
    check_id, code, raw, kind, why = str(uuid.uuid4()), secrets.token_hex(5), b"", Q.READY, None
    try:
        raw, kind = compose(row, kept, to=to, code=code)
    except Exception as exc:  # noqa: BLE001 - written down, tried again later; the next letter goes on
        why = f"the file could not be made ({type(exc).__name__})"
        log.warning("letter check mail: %s", why)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if pressed_by is not None and not again and _mailed(conn, kept["id"]):  # asked again under the lock: the round of the minute may have sent it since
            return ""
        if _spent(conn, kept, by_hand=pressed_by is not None) or _room(conn) <= 0:
            return ""
        conn.execute("INSERT INTO letter_check_mails(id,letter,reply_id,version,words_sha,code,kind,older,to_address,mailbox_id,state,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (check_id, row["letter"], kept["id"], kept["version"], _sha(kept["made"]), code, kind, int(older), to, box["id"], Q.SENDING, Q._z(datetime.now(UTC))))  # fmt: skip
    state, thread, provider, error = Q.FAILED, None, None, why
    if why is None:
        state, thread, provider, error = Q.deliver(box, raw, lambda: _stands(row["letter"], kept["id"]), (lambda _id: client) if client is not None else None)
    if state != Q.SENT:
        log.warning("letter check mail: not sent (%s)", state)
    with connect() as conn:
        conn.execute("UPDATE letter_check_mails SET state=?,thread_id=?,provider_message_id=?,error=?,finished_at=? WHERE id=?", (state, thread, provider, error, Q._z(datetime.now(UTC)), check_id))
        letters._note(conn, row["letter"], f"text {kept['version']} mailed for a check: {state}", pressed_by or None)
    return state


def read_answers(client, box: dict[str, Any]) -> None:
    """New answers in the conversations of these mails, and in no other mail."""
    with connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM letter_check_mails WHERE state=? AND mailbox_id=? AND created_at>? ORDER BY COALESCE(looked_at,'') LIMIT ?",
                                              (Q.SENT, box["id"], Q._z(datetime.now(UTC) - Q.ANSWERS_FOR), Q.LOOK_AT))]  # fmt: skip
    for row in rows:
        try:
            for message_id in client.thread_message_ids(row["thread_id"]):
                with connect() as conn:
                    if message_id == row["provider_message_id"] or conn.execute("SELECT 1 FROM letter_check_answers WHERE message_id=?", (message_id,)).fetchone():
                        continue
                words, at = Q._answer_in(client.raw_message(message_id), row["to_address"])
                with connect() as conn:  # a mail of anybody else is remembered as seen, without a word of it
                    conn.execute("INSERT OR IGNORE INTO letter_check_answers(message_id,check_id,words,at) VALUES (?,?,?,?)", (message_id, row["id"], words, at or Q._z(datetime.now(UTC))))
        except httpx.TransportError:
            raise
        except Exception as exc:  # noqa: BLE001 - this conversation only; named by its class
            log.warning("letter check mail: a conversation was not read (%s)", type(exc).__name__)
        with connect() as conn:
            conn.execute("UPDATE letter_check_mails SET looked_at=? WHERE id=?", (Q._z(datetime.now(UTC)), row["id"]))


def run(client, box: dict[str, Any]) -> int:
    """After the queries of a round (`technical_query_check_mail.run_once`), with the same client. Returns how many went out. A fault here never stops them."""
    if not settings.letter_check_mail_enabled:
        return 0
    sent = 0
    try:
        with connect() as conn:
            letters.ensure(conn)
            ensure(conn)
            conn.execute("UPDATE letter_check_mails SET state=? WHERE state=? AND created_at<?", (Q.UNCERTAIN, Q.SENDING, Q._z(datetime.now(UTC) - Q.STALE_AFTER)))
        read_answers(client, box)
        scope = Q._sender() if _any_new() else None
        for row, older in waiting(_rows(scope)) if scope else []:
            if Q._stop.is_set():
                break
            state = send(row, older, client, box)
            sent += state == Q.SENT
            if state == Q.UNCERTAIN:
                break
    except Exception as exc:  # noqa: BLE001 - looked at again in a minute; named by its class
        log.warning("letter check mail: the round ended early (%s)", type(exc).__name__)
    return sent


def shown(conn, letter: str) -> list[dict[str, Any]]:
    """Every check of this letter's reply for its page, the newest first, where it went and the answers. For administrators only, who set the address."""
    out: list[dict[str, Any]] = []
    if not _there(conn):
        return out
    for r in conn.execute("SELECT * FROM letter_check_mails WHERE letter=? ORDER BY created_at DESC, rowid DESC", (letter,)).fetchall():
        if r["state"] == Q.FAILED and out:
            continue
        answers = [dict(a) for a in conn.execute("SELECT words, at FROM letter_check_answers WHERE check_id=? AND words IS NOT NULL ORDER BY at", (r["id"],))]
        out.append({"at": r["finished_at"] or r["created_at"], "state": r["state"], "kind": r["kind"], "version": r["version"], "to": r["to_address"], "answers": answers})
    return out
