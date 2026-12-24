"""A STANDARD HELD IN TWO EDITIONS (24 Dec 2026: 118 company standards are held twice, 77 of them in two editions, and nothing told the reply which one it read).

Neither copy is "the newest, so use it": which edition applies is the contract's to say, and it can differ from one use to the next (one date for a standard the
earlier design names, another date for the rest). So nothing is left out, moved or marked as replaced. Said here, from the papers alone: the edition a source
is, that another one is held, and, beside a reply, that the two read differently at the cited words. The date is the one printed on page 1 with no label of
an earlier or a later issue; a page that shows none, or two, gives no date and no note. Read at use; nothing is stored, and no other part of the app reads it."""

from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime
from typing import Any

from . import technical_query_revisions as R

log = logging.getLogger(__name__)

_DAY = r"\d{1,2}[ \t\u00a0]{1,3}(?:January|February|March|April|May|June|July|August|September|October|November|December),?[ \t\u00a0]{1,3}(?:19|20)\d{2}(?!\d)"
#: The label of an earlier or a later issue, and the date (or "none yet") it has to stand right before: "Previous Issue: 9 May 2001", "Next Planned Update: TBD".
_LABEL = re.compile(r"\b(?:previous|next|last)[ \t]{1,3}(?:planned[ \t]{1,3})?(?:issue|revision|update|edition)\b(?:[ \t]{1,3}date)?[ \t]{0,3}:?", re.IGNORECASE)
_ITS_DATE = re.compile(rf"[ \t\u00a0]{{0,9}}\n?[ \t\u00a0]{{0,9}}(?:{_DAY}|(?:TBD|N/?A|none|nil)\b)", re.IGNORECASE)
_OWN = re.compile(rf"(?<!\d){_DAY}", re.IGNORECASE)
NOTE = "edition of {own}; another edition is held too ({others}): the contract's clause on the edition of codes and standards says which one applies"
_KEPT: dict[frozenset[str], tuple[float, dict[str, tuple[date, dict[str, date]]]]] = {}


def edition_of(first_page: str) -> date | None:
    """The one date page 1 prints as this paper's own; None when it prints none or more than one, or when a label of another issue does not stand right before
    its own date (then no date on the page can be told apart)."""
    rest, at = [], 0
    for label in _LABEL.finditer(first_page or ""):
        its = _ITS_DATE.match(first_page, label.end())
        if its is None:
            return None
        rest.append(first_page[at : label.start()])
        at = its.end()
    own = {tuple(" ".join(m.group(0).replace(",", " ").split()).title().split(" ")) for m in _OWN.finditer("\n".join([*rest, (first_page or "")[at:]]))}
    try:
        days = {datetime.strptime(" ".join(d), "%d %B %Y").date() for d in own}
    except ValueError:
        return None
    return days.pop() if len(days) == 1 else None


def shown(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def held(conn, allowed) -> dict[str, tuple[date, dict[str, date]]]:
    """{document id: (its edition, {id of the same standard's other copy: its edition})}, of the papers the person may read, where the editions differ."""
    from . import document_register_shown as N

    among = frozenset(str(d) for d in allowed or () if d)
    kept = _KEPT.get(among)
    if kept and time.monotonic() - kept[0] < R.FRESH:
        return kept[1]
    ids, copies = sorted(among), {}
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        for r in conn.execute("SELECT d.id, d.filename FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id WHERE COALESCE(c.document_role, '') "
                              f"IN ('', 'COMPANY_STANDARD') AND d.id IN ({','.join('?' for _ in chunk)})", chunk):  # fmt: skip
            number = N.standard_number(r["filename"])
            if number:
                copies.setdefault(number, []).append(str(r["id"]))
    out: dict[str, tuple[date, dict[str, date]]] = {}
    for group in (g for g in copies.values() if len(g) > 1):
        dated = {d: day for d in group if (day := R._once(conn, "edition", d, lambda texts: edition_of(texts[0] if texts else "")))}
        for d, day in dated.items():
            if others := {o: other for o, other in dated.items() if other != day}:
                out[d] = (day, others)
    if len(_KEPT) > 20:
        _KEPT.clear()
    _KEPT[among] = (time.monotonic(), out)
    return out


def note(conn, document_id: str, allowed) -> str:
    """What stands beside a source of a standard held in two editions; "" for every other source."""
    try:
        found = held(conn, allowed).get(str(document_id))
    except Exception as exc:  # noqa: BLE001 - a help: the source stands without it
        log.info("technical query: the editions of a source were not read (%s)", type(exc).__name__)
        return ""
    return NOTE.format(own=shown(found[0]), others=", ".join(shown(d) for d in sorted(set(found[1].values())))) if found else ""


def doubts(conn, passages: list[dict[str, Any]], cited: list[int], allowed) -> list[str]:
    """The mark beside a reply for each cited standard whose other edition, also held, reads differently at the cited words."""
    pairs, out = held(conn, allowed), []
    for n in dict.fromkeys(c for c in cited if isinstance(c, int) and 1 <= c <= len(passages)):
        found = pairs.get(str(passages[n - 1].get("document_id") or ""))
        differ = sorted({day for o, day in found[1].items() if R._reads_otherwise(str(passages[n - 1].get("text") or ""), R._once(conn, "said", o, R._said))}) if found else []
        if differ:
            out.append(f"{R.MARK_START}source {n} is the edition of {shown(found[0])}; the edition of {', '.join(shown(d) for d in differ)}, also held, reads differently there. "
                       "Check in the contract which edition applies before approval.")  # fmt: skip
    return out
