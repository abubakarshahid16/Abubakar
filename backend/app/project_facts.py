"""PROJECT FACTS and DATE ARITHMETIC BY CODE (owner order W19 section 9).

A project fact is a date or note a PERSON confirmed (the owner, provisionally; an engineer; or taken from a named page). It is kept
APART from the contract's own words: a fact never overwrites a source date, a prompt that carries one says where it came from, and a
changed fact is superseded, never edited or deleted (the history stays).

SCOPE. The app has no project table; a collection is anchored by the id of its contract document. `scope_id` is that document id, and
whoever may read the document may read the facts (`AccessScope.may_read`: intersection, never union; classification is not access
control). A caller who may not read the scope gets an empty list: nothing is counted or named for them.

WRITING needs the admin capability (no separate project-engineer role exists in the grant tables yet; `api/project_facts.py`).

DATE ARITHMETIC is plain code, never the model. Every function returns a `DateResult` that carries the convention it used, so a
computed date can always say how it was computed. Nothing here assumes a weekend: `add_working_days` takes the weekend set as a
REQUIRED argument (`WEEKEND_FRI_SAT` and `WEEKEND_SAT_SUN` are offered as named choices, neither is a default).
"""

from __future__ import annotations

import calendar
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

KINDS = (
    "effective_date",
    "work_commencement_date",
    "notice_to_proceed",
    "contract_award_date",
    "bid_date",
    "baseline_date",
    "actual_date",
    "other",
)
DATE_KINDS = frozenset(KINDS) - {"other"}
BASIS_PROVISIONAL = "owner-provided provisional"
BASIS_ENGINEER = "engineer-confirmed"
BASIS_DOCUMENT = "from document"
BASES = (BASIS_PROVISIONAL, BASIS_ENGINEER, BASIS_DOCUMENT)

KIND_WORDS = {
    "effective_date": "effective date",
    "work_commencement_date": "work commencement date",
    "notice_to_proceed": "notice to proceed",
    "contract_award_date": "contract award date",
    "bid_date": "bid date",
    "baseline_date": "baseline date",
    "actual_date": "actual date",
    "other": "other fact",
}

_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class FactRefused(ValueError):
    """A fact that cannot be stored; the message is plain words for the person."""


@dataclass(frozen=True)
class Fact:
    id: int
    scope_id: str
    kind: str
    value: str
    basis: str
    basis_document_id: str | None
    basis_page: int | None
    note: str | None
    entered_by: str
    entered_at: str
    superseded_by: int | None

    @property
    def current(self) -> bool:
        return self.superseded_by is None

    def label_for(self, access_scope=None) -> str:
        """Where this fact comes from. A cited document the reader may not open is never named (no id, no page)."""
        if self.basis == BASIS_DOCUMENT:
            if (
                access_scope is None
                or not self.basis_document_id
                or not access_scope.may_read(self.basis_document_id)
            ):
                return "from a document you may not open"
            page = f", page {self.basis_page}" if self.basis_page else ""
            return f"from document {self.basis_document_id}{page}"
        return f"{self.basis}, not from the contract"

    def as_dict(self, access_scope=None) -> dict:
        """The fact for ONE reader: the cited document and page only if they may open it; the entering person's address only
        for an administrator (others see "an administrator")."""
        shows_doc = (
            self.basis == BASIS_DOCUMENT
            and access_scope is not None
            and bool(self.basis_document_id)
            and access_scope.may_read(self.basis_document_id)
        )
        is_admin = access_scope is not None and access_scope.is_admin
        return {
            "id": self.id,
            "scope_id": self.scope_id,
            "kind": self.kind,
            "kind_words": KIND_WORDS[self.kind],
            "value": self.value,
            "basis": self.basis,
            "basis_label": self.label_for(access_scope),
            "basis_document_id": self.basis_document_id if shows_doc else None,
            "basis_page": self.basis_page if shows_doc else None,
            "note": self.note,
            "entered_by": self.entered_by if is_admin else "an administrator",
            "entered_at": self.entered_at,
            "superseded_by": self.superseded_by,
            "current": self.current,
        }


_COLS = "id, scope_id, kind, value, basis, basis_document_id, basis_page, note, entered_by, entered_at, superseded_by"


def _fact(row) -> Fact:
    return Fact(*[row[i] for i in range(11)])


def may_read_scope(access_scope, scope_id: str) -> bool:
    """True when this caller may read the scope's anchor document. Intersection only: no shortcut for an unrestricted scope,
    which already leaves out held-out papers and unfiled query attachments."""
    return access_scope is not None and access_scope.may_read(scope_id)


def facts_for(
    conn: sqlite3.Connection,
    access_scope,
    scope_id: str,
    *,
    include_history: bool = False,
) -> list[Fact]:
    """The labelled facts of one collection the caller may read; current ones only unless `include_history`.
    A caller without access to the scope gets an empty list: no count, no name, no hint that anything exists."""
    if not may_read_scope(access_scope, scope_id):
        return []
    where = "" if include_history else " AND superseded_by IS NULL"
    rows = conn.execute(
        f"SELECT {_COLS} FROM project_facts WHERE scope_id = ?{where} ORDER BY kind, id",
        (scope_id,),
    ).fetchall()
    return [_fact(r) for r in rows]


def _check(
    kind: str,
    value: str,
    basis: str,
    basis_document_id: str | None,
    basis_page: int | None,
) -> str:
    if kind not in KINDS:
        raise FactRefused("That kind of fact is not one of the listed kinds.")
    if basis not in BASES:
        raise FactRefused(
            "Say where the fact comes from: owner-provided provisional, engineer-confirmed or from a document."
        )
    value = (value or "").strip()
    if not value:
        raise FactRefused("A fact needs a value.")
    if kind in DATE_KINDS:
        if not _ISO.match(value):
            raise FactRefused(
                "A date is written year-month-day, for example 2031-03-01."
            )
        try:
            date.fromisoformat(value)
        except ValueError:
            raise FactRefused("That date does not exist on the calendar.") from None
    if basis == BASIS_DOCUMENT and (
        not basis_document_id or not basis_page or basis_page < 1
    ):
        raise FactRefused(
            "A fact taken from a document needs the document and the page it stands on."
        )
    return value


def add_fact(
    conn: sqlite3.Connection,
    *,
    scope_id: str,
    kind: str,
    value: str,
    basis: str,
    entered_by: str,
    basis_document_id: str | None = None,
    basis_page: int | None = None,
    note: str | None = None,
    supersedes: int | None = None,
    now: str | None = None,
) -> Fact:
    """Store a new fact; with `supersedes`, the older fact stays and points at the new one. Never overwrites, never deletes.
    The caller has already decided who may write (admin) and that they may read `scope_id`."""
    value = _check(kind, value, basis, basis_document_id, basis_page)
    stamp = now or datetime.now(UTC).isoformat(timespec="seconds")
    with conn:
        if supersedes is not None:
            old = conn.execute(
                "SELECT scope_id, kind, superseded_by FROM project_facts WHERE id = ?",
                (supersedes,),
            ).fetchone()
            if old is None or old["scope_id"] != scope_id:
                raise FactRefused(
                    "The fact to replace was not found in this collection."
                )
            if old["superseded_by"] is not None:
                raise FactRefused(
                    "That fact was already replaced; replace the newer one."
                )
            if old["kind"] != kind:
                raise FactRefused("A replacement must be the same kind of fact.")
        cur = conn.execute(
            "INSERT INTO project_facts (scope_id, kind, value, basis, basis_document_id, basis_page, note, entered_by, entered_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                scope_id,
                kind,
                value,
                basis,
                basis_document_id if basis == BASIS_DOCUMENT else None,
                basis_page if basis == BASIS_DOCUMENT else None,
                (note or "").strip() or None,
                entered_by,
                stamp,
            ),
        )
        new_id = cur.lastrowid
        if supersedes is not None:
            conn.execute(
                "UPDATE project_facts SET superseded_by = ? WHERE id = ? AND superseded_by IS NULL",
                (new_id, supersedes),
            )
    row = conn.execute(
        f"SELECT {_COLS} FROM project_facts WHERE id = ?", (new_id,)
    ).fetchone()
    return _fact(row)


def prompt_block(facts: list[Fact], access_scope=None) -> str:
    """A short text block for a model prompt: each current fact with its basis, apart from the contract's own text.
    `access_scope` is the reader the answer is for: a cited document they may not open is not named (without it, none is).
    Empty string when there is none (null renders as nothing)."""
    lines = [
        f"- {KIND_WORDS[f.kind]}: {f.value} ({f.label_for(access_scope)})"
        for f in facts
        if f.current
    ]
    if not lines:
        return ""
    return (
        "PROJECT FACTS entered by people (kept apart from the contract; use them only with their stated basis, "
        "never as if the contract said them):\n" + "\n".join(lines)
    )


# ------------------------------------------------------------------ date arithmetic

WEEKEND_FRI_SAT = frozenset({4, 5})  # Python weekday(): Monday 0 ... Sunday 6
WEEKEND_SAT_SUN = frozenset({5, 6})
_DAY = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


@dataclass(frozen=True)
class DateResult:
    """A computed date and the rule that produced it, so the sheet or the answer can say how it was worked out."""

    value: date
    convention: str

    def sentence(self) -> str:
        return f"{self.value.isoformat()} ({self.convention})"


def _weekend_words(weekend: frozenset[int]) -> str:
    return "+".join(_DAY[d] for d in sorted(weekend))


def add_days(start: date, days: int) -> DateResult:
    """Calendar days: every day counts, the start day is day 0. Negative moves back."""
    return DateResult(
        start + timedelta(days=days),
        f"{days:+d} calendar days from {start.isoformat()}; every day counts",
    )


def add_working_days(
    start: date,
    days: int,
    *,
    weekend: frozenset[int],
    holidays: frozenset[date] = frozenset(),
) -> DateResult:
    """Working days. `weekend` is REQUIRED (Python weekday numbers, Monday 0): the contract's own convention must be chosen by
    the caller; nothing is assumed. The start day is day 0 and is never counted; each later (or, if negative, earlier) day
    counts only if it is neither a weekend day nor in `holidays` (none are excluded unless listed). 0 days returns the start."""
    weekend = frozenset(weekend)
    if (
        not weekend
        or len(weekend) >= 7
        or any(type(d) is not int or d < 0 or d > 6 for d in weekend)
    ):
        raise ValueError(
            "weekend must be a non-empty set of weekday numbers 0-6, fewer than seven"
        )
    step = 1 if days >= 0 else -1
    left, cur, skipped = abs(days), start, 0
    while left:
        cur += timedelta(days=step)
        if cur.weekday() in weekend:
            continue
        if cur in holidays:
            skipped += 1
            continue
        left -= 1
    hol = (
        f"{skipped} listed holiday(s) skipped"
        if skipped
        else "no listed holiday fell in the range"
    )
    return DateResult(
        cur,
        f"{days:+d} working days from {start.isoformat()}; weekend {_weekend_words(weekend)}; {hol}; start day not counted",
    )


def add_months(start: date, months: int) -> DateResult:
    """Calendar months. Same day number in the target month; where the target month is shorter, the LAST day of that month
    (31 Jan + 1 month = 28 or 29 Feb). Negative moves back."""
    index = start.year * 12 + (start.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    last = calendar.monthrange(year, month)[1]
    clamped = start.day > last
    out = date(year, month, min(start.day, last))
    note = (
        "; day number kept"
        if not clamped
        else f"; day {start.day} does not exist there, so the last day of the month is used"
    )
    return DateResult(
        out, f"{months:+d} calendar months from {start.isoformat()}{note}"
    )


@dataclass(frozen=True)
class DaysResult:
    days: int
    convention: str

    def sentence(self) -> str:
        return f"{self.days} days ({self.convention})"


def days_between(first: date, second: date) -> DaysResult:
    """Signed calendar days from `first` to `second` (second minus first), with its convention."""
    return DaysResult(
        (second - first).days,
        f"calendar days from {first.isoformat()} to {second.isoformat()}, second minus first, every day counts",
    )
