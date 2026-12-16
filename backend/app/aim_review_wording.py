"""WORDS THE GENERAL REVIEW SHOWS THE SAME ON THE SCREEN AND IN THE EXCEL (one home, labels only, nothing is blocked or hidden).

Each function turns a stored state into one plain sentence: the paper's audience (a company-issued paper has no contractor), the
one wording for "no held rule book behind this point", a point with no page, a blank equipment type, a checklist item the papers
do not answer, and a call answered through the Claude app (no cost, no token count reported). No document text is read here: only
stored states (source, code note, kind, step name)."""

from __future__ import annotations

import re

CONTRACT_KIND = "contract"
CONTRACTOR, COMPANY_AUDIENCE = "contractor", "company"

#: One wording for "no held rule book is behind this point" (the stored sources `not from a held standard` and
#: `engineering knowledge (book not held)` say the same thing).
NO_BOOK = "engineering knowledge, no held rule book"
_NO_BOOK_SOURCES = frozenset(
    {"not from a held standard", "engineering knowledge (book not held)"}
)
NO_PAGE = "no page (checklist item)"
EQUIPMENT_CONTRACT = "not applicable (contract paper)"
EQUIPMENT_BLANK = "not named"

#: The step name and the code of a checklist item the papers do not answer (`aim_review.focused_items.record`).
ITEM_STEP = "aim_item_coverage"
OLD_FAILED_PREFIX = "checklist account not applied:"
NOT_JUDGED_TAIL = "the papers given do not answer them"
_OLD_RE = re.compile(
    re.escape(OLD_FAILED_PREFIX) + r"\s*(\d+) of \d+ checklist items? not judged"
)
_NEW_RE = re.compile(r"(\d+) checklist items? could not be judged")

#: The Claude app lane (MCP): usd 0 and no token count.
APP_ENGINE = "claude_mcp"
APP_COST = "USD 0 (Claude app, subscription); tokens not reported by the app"


def audience_of(kind, company_issued: bool) -> str:
    """ "company" for a paper the COMPANY issued (its identity kind is a contract, or `paper_issuer.company_issued`), else "contractor"."""
    return (
        COMPANY_AUDIENCE
        if company_issued or str(kind or "").strip().lower() == CONTRACT_KIND
        else CONTRACTOR
    )


def audience_words(audience: str, company: str) -> dict:
    """The words the sentences use: who is asked to confirm, who the comments are for, and what the rows are called."""
    if audience == COMPANY_AUDIENCE:
        return {
            "asked": f"the paper's author ({company})",
            "for": company,
            "rows": f"contract gaps for {company}",
        }
    return {
        "asked": "the vendor",
        "for": "the contractor",
        "rows": "comments for the contractor",
    }


def rule_book(row: dict, listed_note: str, hidden: bool = False) -> str:
    """What the Standard cell says: the rule book's name; with none, the paper named by a listed-paper point (its name only when
    the viewer may read it: `hidden` False), else the one wording for no held rule book. Never blank."""
    standard = str(row.get("standard") or "").strip()
    if standard:
        return standard
    names = [
        str(b.get("name") or "").strip()
        for b in row.get("named_books") or []
        if isinstance(b, dict)
    ]
    if listed_note in str(row.get("code_note") or "") and not hidden and any(names):
        return "contract paper: " + "; ".join(dict.fromkeys(n for n in names if n))
    return NO_BOOK


def source_words(source) -> str:
    """The source column: the two stored wordings for no held rule book become one; any other source is unchanged."""
    text = str(source or "")
    return NO_BOOK if text in _NO_BOOK_SOURCES else text


def page_words(page) -> object:
    """The page cell: the page number, or the plain note that this point (a checklist item no paper answers) has none."""
    return page if isinstance(page, int) else NO_PAGE


def equipment_words(equipment, kind) -> str:
    """The equipment-type cell: its value, else "not applicable (contract paper)" for a contract, else "not named"."""
    if equipment:
        return str(equipment)
    return (
        EQUIPMENT_CONTRACT
        if str(kind or "").strip().lower() == CONTRACT_KIND
        else EQUIPMENT_BLANK
    )


def not_judged_code(n: int) -> str:
    return f"{n} checklist item{'' if n == 1 else 's'} could not be judged: {NOT_JUDGED_TAIL}"


def read_calls(calls) -> list[dict]:
    """The run's calls as served: the old FAILED row of an unjudged checklist item ("checklist account not applied: N of M ...")
    reads as the new note (ok, the new sentence), so an old run reads like a new one."""
    out = []
    for c in calls if isinstance(calls, list) else []:
        found = (
            _OLD_RE.match(str(c.get("code") or ""))
            if isinstance(c, dict)
            and c.get("step") == ITEM_STEP
            and c.get("ok") is False
            else None
        )
        out.append(
            {**c, "ok": True, "code": not_judged_code(int(found.group(1)))}
            if found
            else c
        )
    return out


def not_judged_count(calls) -> int:
    """How many checklist items the run could not judge (the sum over its not-judged rows, as `read_calls` serves them)."""
    total = 0
    for c in read_calls(calls):
        if (
            isinstance(c, dict)
            and c.get("step") == ITEM_STEP
            and c.get("ok") is not False
        ):
            found = _NEW_RE.match(str(c.get("code") or ""))
            total += int(found.group(1)) if found else 0
    return total


def status_words(status: str, n_not_judged: int) -> str:
    """The run status line: "complete, N checklist item(s) not judged" for a finished run with unjudged items (label only)."""
    if status in ("completed", "done", "complete") and n_not_judged > 0:
        return f"complete, {n_not_judged} checklist item{'' if n_not_judged == 1 else 's'} not judged"
    return status


def is_app_call(call: dict) -> bool:
    """A call answered through the connected Claude app (engine `claude_mcp`): no cost, and no token count is reported."""
    return call.get("engine") == APP_ENGINE or call.get("model") == APP_ENGINE
