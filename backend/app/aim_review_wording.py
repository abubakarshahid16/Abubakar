"""WORDS THE GENERAL REVIEW SHOWS THE SAME ON THE SCREEN AND IN THE EXCEL (one home, labels only, nothing is blocked or hidden).

Each function turns a stored state into one plain sentence: the paper's audience (a company-issued paper has no contractor), the
one wording for "no held rule book behind this point", a point with no page, a blank equipment type, a checklist item the papers
do not answer, and a call answered through the Claude app (no cost, no token count reported). No document text is read here: only
stored states (source, code note, kind, step name)."""

from __future__ import annotations

import logging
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


# ------------------------------------------------------------------ the view's words, in one call each (`aim_review_view`)


def line_words(row: dict, page, hidden: bool, named: list, listed_note: str) -> dict:
    """A point's cells that are never blank: the rule book (one wording), the page words and the source shown."""
    return {
        "rule_book": rule_book({**row, "named_books": named}, listed_note, hidden),
        "page_words": page_words(page),
        "source_shown": source_words(row.get("source")),
    }


def identity_words(conn, paper_id: str, identity: dict) -> dict:
    """The identity's added words: the equipment cell never blank, and the paper's one kind with its status
    (`aim_review_kind_label`)."""
    from . import aim_review_kind_label

    return _equipment(identity) | aim_review_kind_label.of(conn, paper_id, identity)


def _equipment(identity: dict) -> dict:
    return {
        "equipment_words": equipment_words(
            identity.get("equipment_type"), identity.get("kind")
        )
    }


def view_words(conn, run: dict, identity: dict, status, not_applied) -> dict:
    """The run's label words: checklist items not judged (a label on a finished run, never a step that did not run), the Claude
    app's cost words, and who the paper is for (a paper the COMPANY issued has no contractor)."""
    import json

    from . import paper_issuer

    try:
        calls = json.loads(run.get("calls_json") or "[]")
    except (TypeError, ValueError):
        calls = []
    calls = calls if isinstance(calls, list) else []
    n = not_judged_count(calls)
    try:
        issued = bool(paper_issuer.company_issued(conn, run["paper_document_id"]))
    except Exception as exc:  # noqa: BLE001 - an unread role leaves the default audience (a label)
        logging.getLogger(__name__).info("paper role not read (%s)", type(exc).__name__)
        issued = False
    who = audience_of((identity or {}).get("kind"), issued)
    read = read_calls(calls)  # an older run's not-judged row reads as the label it is
    blank = (None, "")
    return {
        "identity": {
            k: None if identity.get(k) in blank else identity.get(k)
            for k in ("kind", "equipment_type", "subject")
        }
        | identity_words(conn, run["paper_document_id"], identity),
        "calls": [c for c in read if isinstance(c, dict)],
        "steps_not_applied": not_applied(read),
        "items_not_judged": n,
        "status_line": status_words(status or "", n) if n else None,
        "items_not_judged_words": not_judged_code(n) if n else None,
        "app_cost_words": APP_COST,
        "audience": who,
        "audience_words": audience_words(who, paper_issuer.company()),
    }


# ------------------------------------------------------------------ the card's words (`aim_review_card`)

#: The AI's own stored severity words and the class each is shown as; "clarification" decides nothing (`aim_review_card.point_class`,
#: `aim_review_ai_first.severity_of`; only under card rule `aim_review_card.RULE_STORED_SEVERITY`).
STORED_CLASS = {"must fix": "Must fix", "should fix": "Should fix"}
#: The visible flag of a row shown in a class lower than the AI's own stored severity (`aim_review_ai_first`): never a silent drop.
LOWER_THAN_STORED = "the AI rated this {stored}; shown as {shown} because {reason}"
#: PAPER SAYS of a comment none of whose points quotes the paper (16 Dec 2026, all-kinds audit: issued rows had a blank cell): why.
NO_QUOTE_WORDS = "no quote: the point is about something the paper does not state"
#: ... and for points whose quote code could not use (not found on its page, or only the field's own label): never as the paper
#: saying nothing.
NO_USABLE_QUOTE_WORDS = "no quote shown: code did not find a usable quote on the page"


def stored_word(parts) -> str:
    """The point's stored severity word when it names a fix ("must fix" or "should fix", from "severity: ..." in its code note),
    else ""."""
    for x in parts:
        head, _, tail = str(x).partition(":")
        if head.strip() == "severity" and tail.strip().lower() in STORED_CLASS:
            return tail.strip().lower()
    return ""


def stored_of(p: dict) -> str:
    """A point's stored severity word (`stored_word`), read from the STORED line (`aim_review_card.class_facts`, the same for every
    viewer) when it has it, else from its code note."""
    if "stored_severity" in p:
        return str(p["stored_severity"] or "")
    return stored_word(x.strip() for x in str(p.get("code_note") or "").split(";"))


def stored_class(parts) -> str:
    """The class of the point's stored severity (`stored_word`) when it names a fix, else ""."""
    return STORED_CLASS.get(stored_word(parts), "")


def no_quote(members: list[dict], place_text) -> str:
    """Why PAPER SAYS is empty for these points ("" when one of them quotes the paper, or there is no point)."""
    if not members or any(place_text(m) for m in members):
        return ""
    quoted = any(str(m.get("quote") or "").strip() for m in members)
    return NO_USABLE_QUOTE_WORDS if quoted else NO_QUOTE_WORDS


def paper_says(members: list[dict], place_text) -> str:
    """PAPER SAYS: each distinct text once, with every page it stands on ("page 1, 2: <text>"), in first-seen order; for points none
    of which quotes the paper, why (`aim_review_wording.no_quote`): never a blank cell."""
    if empty := no_quote(members, place_text):
        return empty
    seen: dict[str, list] = {}
    for m in members:
        text = place_text(m)
        if not text:
            continue
        pages = seen.setdefault(text, [])
        if m.get("page") is not None and m["page"] not in pages:
            pages.append(m["page"])
    if len(seen) == 1 and len(next(iter(seen.values()))) <= 1:
        return next(
            iter(seen)
        )  # one text at one place: the card header already says the page
    out = []
    for text, pages in seen.items():
        where = (
            ""
            if not pages
            else ("page " if len(pages) == 1 else "pages ")
            + ", ".join(map(str, pages))
            + ": "
        )
        out.append(where + text)
    return " | ".join(out)


# ------------------------------------------------------------------ the Excel's cells (`aim_review_sheet`)


def of_model(model: dict) -> dict:
    """The audience's words of a view; a view without them says "the vendor" / "the contractor"."""
    return model.get("audience_words") or audience_words(CONTRACTOR, "")


def pages_cell(pages: list) -> object:
    """The page cell of a comment row: its one page, its pages, or `NO_PAGE` (never blank)."""
    return pages[0] if len(pages) == 1 else (", ".join(map(str, pages)) or NO_PAGE)


def equipment_cell(identity: dict) -> str:
    kind = identity.get("kind")
    return identity.get("equipment_words") or equipment_words(
        identity.get("equipment_type"), kind
    )


def cost_cell(calls, usd):
    """The run's cost as the Summary says it, from the same source as the How sheet's step rows: a run whose every AI call went
    through the connected Claude app is `APP_COST` (USD 0, whatever number was stored); any other run its stored USD (null stays
    empty, never 0)."""
    ai = [
        c
        for c in calls or []
        if isinstance(c, dict) and c.get("model") not in (None, "", "code")
    ]
    if ai and all(is_app_call(c) for c in ai):
        return APP_COST
    return None if usd is None else round(float(usd), 4)


def removed_words(p: dict) -> list[str]:
    """The team note's sentences of the checker's reasons on a row held as `aim_review_to_confirm.CHECKER`."""
    return [f"{x[:1].upper()}{x[1:]}." for x in p.get("removed") or ()]
