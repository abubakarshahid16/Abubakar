"""WHAT IS KNOWN OF A QUERY OUTSIDE THE APP (24 Dec 2026): a reply that a register or an e-mail records although the app never sent one,
and COMPANY's text already standing in the form without a signature. Without it the app called 47 answered queries "waiting".

THE LIST is a file on this computer, `<data_dir>/query_records.json` (outside git, made by `scripts/query_records_from_list.py` from a
list that was checked against the papers). No file: nothing is known, and nothing changes. Taking the file away is the way back.

ONE RULE, one place: `technical_query_inbox.describe` asks here, so the list, the Dashboard, the report and the assistant say the same.
A record never closes a query (a person does, `technical_queries.decide`) and never says which text governs: a person looks at the reply and closes it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import date
from pathlib import Path
from typing import Any

from .config import settings

log = logging.getLogger(__name__)

FILE_NAME = "query_records.json"
#: replied: a register or an e-mail records a reply; company_text: COMPANY's text is typed in the form, with no signature or record.
REPLIED, COMPANY_TEXT = "replied", "company_text"
#: How the reason of a closed query begins when a reply of KJO outside the app closed it: a person's closing (`technical_queries.decide`),
#: or the reply held in the library (`correspondence_queue`).
RECORDED, HELD = "a reply is on record: ", "an approved COMPANY reply to this number is held in the library"
CLOSED_BY = (RECORDED, HELD)
_REFERENCE = re.compile(r"^\s*(TQ|CFC|IQ)\s*-?\s*0*(\d+)\s*$", re.IGNORECASE)
_TEST = re.compile(
    r"^\W*(?:(?:fw|fwd|re)\s*:\s*)*test(?:\s+(?:record|query|e?\W?mail|tq|cfc))?\s*\d*\W*(?:please\s+)?(?:ignore\W*)?$",
    re.IGNORECASE,
)
_readable = True
_damaged: set[str] = set()
#: "tests" of the same file: numbers someone made to try the app with a question already answered (the exam of 25 Dec 2026).
_tests: set[str] = set()
_read: tuple[tuple[str, int, int] | None, dict[str, dict]] = (None, {})


def is_test(row: dict[str, Any]) -> bool:
    """A record someone made to try the app: nobody waits for it, so no figure counts it: a subject that says nothing but
    "test", or a number the list on this computer names as a test."""
    records()  # the list as it stands now
    if key_of(f"{row.get('ref_type')}-{row.get('ref_number')}") in _tests:
        return True
    return str(row.get("discipline_code") or "").upper() == "TEST" or bool(_TEST.search(str(row.get("title_short") or row.get("subject") or "")))


def key_of(number: Any) -> str | None:
    """"TQ-00046", "tq 46" and "TQ-46" are one number."""
    m = _REFERENCE.match(str(number or ""))
    return f"{m.group(1).upper()}-{int(m.group(2))}" if m else None


def _line(one: Any) -> tuple[str, dict] | None:
    """One entry of the file; None when any part of it cannot be trusted (it is then not known, never guessed)."""
    if not isinstance(one, dict) or one.get("state") not in (REPLIED, COMPANY_TEXT) or not (key := key_of(one.get("number"))):
        return None
    try:
        on = date.fromisoformat(str(one["replied_on"])) if one.get("replied_on") else None
    except ValueError:
        return None
    source = str(one.get("source") or "").strip()
    if not source or (one["state"] == REPLIED and on is None):
        return None
    return key, {"state": one["state"], "replied_on": on.isoformat() if on else None, "held": bool(one.get("held")), "source": source}


def records() -> dict[str, dict]:
    """{"TQ-46": what is recorded of it}, read again only when the file changed. A file that cannot be read says nothing."""
    global _read, _readable
    path = Path(settings.data_dir) / FILE_NAME
    try:
        s = path.stat()
        stamp = (str(path), s.st_mtime_ns, s.st_size)
        if _read[0] != stamp:
            whole = json.loads(path.read_text("utf-8"))
            listed = whole["records"]
            if not isinstance(listed, list):
                raise ValueError("no list of records")
            found = [x for one in listed if (x := _line(one))]
            _damaged.clear()  # a line that cannot be trusted is not shown as a reply, but it holds the e-mail of its query
            _damaged.update(key for one in listed if isinstance(one, dict) and not _line(one) and (key := key_of(one.get("number"))))
            _tests.clear()
            _tests.update(key for x in (whole.get("tests") if isinstance(whole.get("tests"), list) else ()) if (key := key_of(x)))
            _read = (stamp, dict(found))
        _readable = True
        return _read[1]
    except FileNotFoundError:
        _readable = True  # no list: nothing is known, the documented way back
        _read = (None, {})
        _damaged.clear()
        _tests.clear()
        return {}
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        _readable = False
        log.warning("%s could not be read: no outside reply is shown", FILE_NAME)
        return {}


#: A person looked at the reply on record and asked for an e-mail to the contractor all the same (`query_events`; the detail names the record).
LOOKED_EVENT = "reply_on_record_looked_at"
UNREADABLE = "unreadable"
HOLD = {
    REPLIED: "A reply to this question is already on record outside the app. Look at that reply first; if the contractor still needs this one, press the button below.",
    COMPANY_TEXT: "COMPANY's own text already stands in the form. Say which text the contractor gets; if it is this reply, press the button below.",
    UNREADABLE: "The app's list of replies already on record cannot be read just now. Check that the contractor has no reply yet; if this one is needed, press the button below.",
}


def for_email(row: dict[str, Any]) -> dict | None:
    """The record that holds the e-mail: whatever the query's status (one marked as answered was answered by THAT reply) and whatever mail
    came later (a reminder is no new question): a person looks. A list that is there and cannot be read holds too."""
    key = key_of(f"{row.get('ref_type')}-{row.get('ref_number')}") or ""
    found = records().get(key)
    if found is None and (not _readable or key in _damaged):
        return {"state": UNREADABLE, "replied_on": None, "source": ""}
    return found


def replied(row: dict[str, Any]) -> bool:
    """COMPANY's own reply to the query is on record: none of the query's papers may be given to a writer, any may be that reply."""
    return (for_email(row) or {}).get("state") == REPLIED


def mark(known: dict, row: dict[str, Any]) -> str:
    """The record a person looked at and the reply they want sent beside it: with another record or a newer reply they look again."""
    drafts = row.get("drafts") or [{}]
    source = hashlib.sha256(known["source"].encode()).hexdigest()[:12]
    return f"{known['state']} {known['replied_on'] or '-'} {source} draft={drafts[-1].get('id')}"


def email_hold(row: dict[str, Any]) -> str | None:
    """Why no e-mail to the contractor is prepared yet: a second, different answer could go out by a tired press (24 Dec 2026)."""
    known = for_email(row)
    if known is None or any(e.get("event") == LOOKED_EVENT and e.get("detail") == mark(known, row) for e in row.get("events") or []):
        return None
    return HOLD[known["state"]]


def of(row: dict[str, Any], last_mail: date | None) -> dict | None:
    """What is recorded of this query. A reply older than a later e-mail of the contractor answered an earlier question: it is not said."""
    found = records().get(key_of(f"{row.get('ref_type')}-{row.get('ref_number')}") or "")
    if found and found["replied_on"] and last_mail and last_mail > date.fromisoformat(found["replied_on"]):
        return None
    return found
