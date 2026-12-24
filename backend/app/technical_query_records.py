"""WHAT IS KNOWN OF A QUERY OUTSIDE THE APP (24 Dec 2026): a reply that a register or an e-mail records although the app never sent one,
and COMPANY's text already standing in the form without a signature. Without it the app called 47 answered queries "waiting".

THE LIST is a file on this computer, `<data_dir>/query_records.json` (outside git, made by `scripts/query_records_from_list.py` from a
list that was checked against the papers). No file: nothing is known, and nothing changes. Taking the file away is the way back.

ONE RULE, one place: `technical_query_inbox.describe` asks here, so the list, the Dashboard, the report and the assistant say the same.
A record never closes a query (a person does, `technical_queries.decide`) and never says which text governs: a person looks at the reply and closes it.
"""

from __future__ import annotations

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
_REFERENCE = re.compile(r"^\s*(TQ|CFC|IQ)\s*-?\s*0*(\d+)\s*$", re.IGNORECASE)
_TEST = re.compile(
    r"^\W*(?:(?:fw|fwd|re)\s*:\s*)*test(?:ing)?(?:\s+(?:record|query|e?\W?mail|tq|cfc))?\s*\d*\W*(?:please\s+)?(?:ignore\W*)?$|^\s*[\[(]\s*test\s*[\])]",
    re.IGNORECASE,
)
_read: tuple[tuple[str, int, int] | None, dict[str, dict]] = (None, {})


def is_test(row: dict[str, Any]) -> bool:
    """A record someone made to try the app: nobody waits for it, so no figure counts it. Only a subject that says nothing but "test"."""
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
    global _read
    path = Path(settings.data_dir) / FILE_NAME
    try:
        s = path.stat()
        stamp = (str(path), s.st_mtime_ns, s.st_size)
        if _read[0] != stamp:
            found = [x for one in json.loads(path.read_text("utf-8"))["records"] if (x := _line(one))]
            _read = (stamp, dict(found))
        return _read[1]
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError):
        log.warning("%s could not be read: no outside reply is shown", FILE_NAME)
        return {}


def of(row: dict[str, Any], last_mail: date | None) -> dict | None:
    """What is recorded of this query. A reply older than a later e-mail of the contractor answered an earlier question: it is not said."""
    found = records().get(key_of(f"{row.get('ref_type')}-{row.get('ref_number')}") or "")
    if found and found["replied_on"] and last_mail and last_mail > date.fromisoformat(found["replied_on"]):
        return None
    return found
