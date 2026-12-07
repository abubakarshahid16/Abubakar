"""THE FOCUSED REVIEW (7 Dec 2026, measured on three papers against independent reference answers; way back
`AIM_FOCUSED_REVIEW_ENABLED`). It replaces the judge and the passes after it (`engine._judge`, `engine._after_judge`) with three
AI steps over the WHOLE paper, then code that only verifies:

1. WRITER (`aim_write`): the paper's full page text, never compacted (a paper over the window size is read in parts of
   consecutive pages with a small overlap, `paper.windows`: one call per part, each told it is part k of n and given the
   earlier parts' findings), the run's held rules (book alias, clause, page, the rule's words, when it applies) and the book
   reasons. It writes only real problems; all blank entries of one kind in ONE comment; no comment for compliance.
2. CHECKING ENGINEER (`aim_check`, one call per part): the comments, the rules, the checklist as a COVERAGE LIST (never one
   comment per item) and generic checks; it returns ADD (new comments) and CHALLENGE (remove / fix basis / merge).
3. RESOLUTION (`aim_resolve`, one call, the writer's model): each challenge accepted or rejected with a reason. A challenge not
   accepted keeps the comment and its team note says "checking engineer disagrees: <reason>" (never dropped silently, never in
   the contractor's text: the note is the code note).
4. CODE, verification only (`steps._decide`, unchanged): the quote is looked for on its page (an unfound quote is kept as
   `quote_unverified`, flagged, never dropped); a value left to the vendor is a Question; the clause is checked against the
   held book (`verify.keep_clause_if_found`); code's calculations are notes and flags (`calc_flags`). Labels: must fix / should
   fix -> "AI opinion", clarification -> "Question"; the AI never sets Met or Not met.

Every request goes through the run's model object (`mdl.ask`) and so through its gates (the list shown, `claude_approved.refusal`,
Local only, the MCP lane), declaring the paper and the listed books whose rules it carries: no new outbound path. A rule book not
on the list shown is never in a request (its items are counted as unlisted, as the judge counts them). No document text is logged.
"""

from __future__ import annotations

import json
import logging
import re

from . import focused_prompts as FP
from .engine import StepFailed

log = logging.getLogger(__name__)

STEP_WRITE, STEP_CHECK, STEP_RESOLVE = "aim_write", "aim_check", "aim_resolve"
WRITE_MAX_TOKENS, CHECK_MAX_TOKENS, RESOLVE_MAX_TOKENS = 16000, 12000, 6000
MUST, SHOULD, CLARIFY = "must fix", "should fix", "clarification"
SEVERITIES = (MUST, SHOULD, CLARIFY)
#: The team note of a comment the checking engineer challenged and the writer did not give up (or that was never resolved).
DISAGREES = "checking engineer disagrees"
#: The team note of every comment when the checking engineer's step failed: it was not checked (a failed step is disclosed).
NOT_CHECKED = "not checked by the checking engineer"
BASIS_FIXED = "basis fixed by the checking engineer"
MERGED = "merged with"
ADDED = "added by the checking engineer"
BASIS_NOT_FOUND = (
    "the basis named no rule of this review: read as engineering knowledge"
)
REMOVE, FIX_BASIS, MERGE = "remove", "fix basis", "merge"


def on() -> bool:
    from app.config import settings

    return bool(getattr(settings, "aim_focused_review_enabled", True))


def _dumps(o) -> str:
    return json.dumps(o, ensure_ascii=False)


# ------------------------------------------------------------------ the material (listed books only)


def material(state, checklist: dict, text, allowed_books, paper) -> dict:
    """The rules, coverage list and books this run may show, and what a request carries. An item whose book is not on the list
    shown is left out and its book counted unlisted; a company book the paper does not cite does not apply (as `engine._judge`)."""
    from . import library as L
    from . import steps as S

    books = {b["alias"]: b for b in checklist.get("books") or [] if isinstance(b, dict) and b.get("alias")}  # fmt: skip
    company = L.company_books_not_cited(text.conn, state.paper_id, books)
    items: dict[str, dict] = {}
    carries = {str(paper.paper_id)}
    for it in checklist.get("items") or []:
        if not isinstance(it, dict) or not it.get("id"):
            continue
        bid = S.item_book(it, books)
        if bid and bid in company:
            continue
        if bid and bid not in allowed_books:
            state.unlisted.add(bid)
            continue
        items[str(it["id"])] = it
        carries |= ({bid} if bid else set()) | {str(c) for c in it.get("carries") or ()}
    shown = {a: b for a, b in books.items() if str(b.get("book") or "") in carries}
    return {"items": items, "books": books, "shown": shown, "carries": carries}


def _rules_text(m: dict) -> str:
    rows = []
    for it in m["items"].values():
        rows.append(_dumps({
            "rule": it["id"], "book": it.get("book") or "", "clause": it.get("clause") or "", "page": it.get("page"),
            "words": it.get("rule_quote") or "", "applies_when": it.get("applies_when") or "",
            "source": _kind_of_item(it), "topic": it.get("topic") or "", "what_to_check": it.get("what_to_check") or "",
        }))  # fmt: skip
    return "\n".join(rows) or "(none held)"


def _books_text(m: dict) -> str:
    """The listed books: alias, name, why chosen, and the "reference practice only" mark of a company book nobody cites (`book_owner`)."""
    from .book_owner import REFERENCE_WORDS

    rows = [
        _dumps({"alias": a, "name": b.get("identifier") or "", "why": b.get("why") or ""}
               | ({"mark": REFERENCE_WORDS} if b.get("other_owner") else {}))
        for a, b in m["shown"].items()
    ]  # fmt: skip
    return "\n".join(rows) or "(none)"


def _coverage_text(m: dict) -> str:
    rows = [_dumps({"topic": it.get("topic") or "", "what_to_check": it.get("what_to_check") or ""}) for it in m["items"].values()]  # fmt: skip
    return "\n".join(rows) or "(none)"


def _kind_of_item(it: dict) -> str:
    from . import contract_reqs as CR
    from . import steps as S

    if CR._ITEM_ID.match(str(it.get("id") or "")):
        return "contract"
    return "held rule" if it.get("source") == S.HELD else "engineering knowledge"


def _identity(state) -> str:
    ident = state.identity or {}
    return _dumps(
        {k: ident.get(k) for k in ("kind", "equipment_type", "subject", "service")}
    )


# ------------------------------------------------------------------ comments


def comment_of(raw, cid: str) -> dict | None:
    """One AI comment in the run's own shape, or None (no finding). Unknown severity: a clarification (never a firmer label)."""
    if not isinstance(raw, dict):
        return None
    finding = str(raw.get("finding") or raw.get("comment") or "").strip()
    if not finding:
        return None
    sev = str(raw.get("severity") or "").strip().lower()
    basis = (
        raw.get("basis")
        if isinstance(raw.get("basis"), dict)
        else {"type": str(raw.get("basis") or "")}
    )
    page = raw.get("page")
    return {
        "id": cid,
        "severity": sev if sev in SEVERITIES else CLARIFY,
        "finding": finding,
        "field": str(raw.get("field") or ""),
        "page": page if isinstance(page, int) and not isinstance(page, bool) else None,
        "quote": str(raw.get("quote") or ""),
        "basis": {
            k: str(basis.get(k) or "") for k in ("type", "rule", "book", "clause")
        },
        "action": str(raw.get("action") or "").strip(),
        "numbers": raw.get("numbers") if isinstance(raw.get("numbers"), dict) else None,
        "notes": [],
    }


def _comments(out, prefix: str, start: int, key: str) -> list[dict]:
    rows = (out or {}).get(key) if isinstance(out, dict) else None
    got = []
    for raw in rows if isinstance(rows, list) else []:
        c = comment_of(raw, f"{prefix}{start + len(got) + 1:03d}")
        if c is not None:
            got.append(c)
    return got


def _shown_comment(c: dict) -> dict:
    return {
        k: c[k]
        for k in (
            "id",
            "severity",
            "finding",
            "field",
            "page",
            "quote",
            "basis",
            "action",
        )
    }


def _ask(
    mdl, step: str, lead: str, cached: str | None, prompt: str, carries, max_tokens: int
):
    return mdl.ask(
        step=step,
        model=lead,
        system="",
        cached=cached,
        prompt=prompt,
        carries=set(carries),
        max_tokens=max_tokens,
    )


def parts_of(paper, kind) -> list[list[int]]:
    """The paper's parts: every page, in parts of consecutive pages with a small overlap when it is over the window size."""
    from .paper import windows

    return windows(paper, kind) or [sorted(paper.pages)]


def _part_line(paper, parts, k: int) -> str:
    if len(parts) <= 1:
        return ""
    win = parts[k]
    return FP.PART_LINE % {
        "k": k + 1,
        "n": len(parts),
        "first": win[0],
        "last": win[-1],
        "count": len(paper.pages),
    }


def _cached(paper, parts, k: int) -> str:
    from .steps import paper_block

    return paper_block(paper, parts[k] if len(parts) > 1 else None)


# ------------------------------------------------------------------ 1 the writer


def write(state, mdl, paper, m: dict, parts, lead: str, cancelled=None) -> list[dict]:
    """The writer's comments, part by part (each part sees the earlier parts' findings). A failed part stops the run and keeps the
    comments already written (`state.stop`)."""
    found: list[dict] = []
    for k in range(len(parts)):
        if cancelled is not None and cancelled():
            state.stop("cancelled")
            break
        earlier = FP.EARLIER % {"found": "\n".join(_dumps({"id": c["id"], "page": c["page"], "finding": c["finding"]}) for c in found)} if found else ""  # fmt: skip
        prompt = FP.WRITE_TASK % {
            "part": _part_line(paper, parts, k), "identity": _identity(state), "books": _books_text(m),
            "rules": _rules_text(m), "earlier": earlier, "shape": FP.COMMENT_SHAPE,
        }  # fmt: skip
        try:
            out = _ask(
                mdl,
                STEP_WRITE,
                lead,
                _cached(paper, parts, k),
                prompt,
                m["carries"],
                WRITE_MAX_TOKENS,
            )
        except StepFailed as exc:
            state.stop(str(exc))
            break
        found += _comments(out, "W", len(found), "comments")
    return found


# ------------------------------------------------------------------ 2 the checking engineer


def check(
    state, mdl, paper, m: dict, parts, comments: list[dict], lead: str
) -> tuple[list[dict], list[dict]]:
    """(additions, challenges), one call per part. A failed call: every comment says it was not checked (the run goes on, unless
    the failure stops every later call)."""
    adds: list[dict] = []
    challenges: list[dict] = []
    for k in range(len(parts)):
        prompt = FP.CHECK_TASK % {
            "part": _part_line(paper, parts, k), "identity": _identity(state), "books": _books_text(m), "rules": _rules_text(m),
            "coverage": _coverage_text(m), "generic": FP.GENERIC_CHECKS, "shape": FP.COMMENT_SHAPE,
            "comments": "\n".join(_dumps(_shown_comment(c)) for c in comments + adds) or "(none)",
        }  # fmt: skip
        try:
            out = _ask(
                mdl,
                STEP_CHECK,
                lead,
                _cached(paper, parts, k),
                prompt,
                m["carries"],
                CHECK_MAX_TOKENS,
            )
        except StepFailed as exc:
            if exc.stops_run:
                state.stop(str(exc))
            for c in comments + adds:
                c["notes"].append(f"{NOT_CHECKED} ({_code(exc)})")
            return adds, challenges
        new = _comments(out, "E", len(adds), "add")
        for c in new:
            c["notes"].append(ADDED)
        adds += new
        known = {c["id"] for c in comments + adds}
        challenges += [
            ch
            for ch in (_challenge(x) for x in _list(out, "challenge"))
            if ch and ch["id"] in known
        ]
    return adds, challenges


def _code(exc: StepFailed) -> str:
    return str(exc).split(":", 1)[-1].strip().split(" (", 1)[0][:80]


def _list(out, key: str) -> list:
    got = out.get(key) if isinstance(out, dict) else None
    return got if isinstance(got, list) else []


def _challenge(raw) -> dict | None:
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    action = re.sub(r"[\s_]+", " ", str(raw.get("action") or "").strip().lower())
    if action not in (REMOVE, FIX_BASIS, MERGE):
        return None
    basis = raw.get("basis") if isinstance(raw.get("basis"), dict) else {}
    return {
        "id": str(raw["id"]),
        "action": action,
        "basis": {
            k: str(basis.get(k) or "") for k in ("type", "rule", "book", "clause")
        },
        "merge_with": str(raw.get("merge_with") or ""),
        "reason": str(raw.get("reason") or "").strip() or "no reason given",
    }


# ------------------------------------------------------------------ 3 the resolution


def resolve(
    state, mdl, paper, m: dict, comments: list[dict], challenges: list[dict], lead: str
) -> dict[int, dict]:
    """{challenge number: decision}. No challenge: no call. A failed call: no decision (every challenge stays unresolved)."""
    if not challenges:
        return {}
    from .steps import paper_block

    by_id = {c["id"]: c for c in comments}
    named = {
        by_id[x]["page"]
        for ch in challenges
        for x in (ch["id"], ch["merge_with"])
        if x in by_id and by_id[x]["page"]
    }
    pages = sorted(p for p in named if p in paper.pages)
    shown = [
        c
        for c in comments
        if c["id"] in {x for ch in challenges for x in (ch["id"], ch["merge_with"])}
    ]
    prompt = FP.RESOLVE_TASK % {
        "identity": _identity(state),
        "comments": "\n".join(_dumps(_shown_comment(c)) for c in shown),
        "challenges": "\n".join(_dumps({"n": n, **{k: ch[k] for k in ("id", "action", "basis", "merge_with", "reason")}})
                                for n, ch in enumerate(challenges, 1)),
    }  # fmt: skip
    try:
        out = _ask(
            mdl,
            STEP_RESOLVE,
            lead,
            paper_block(paper, pages) if pages else None,
            prompt,
            m["carries"],
            RESOLVE_MAX_TOKENS,
        )
    except StepFailed as exc:
        if exc.stops_run:
            state.stop(str(exc))
        return {}
    got: dict[int, dict] = {}
    for d in _list(out, "decisions"):
        if (
            isinstance(d, dict)
            and isinstance(d.get("n"), int)
            and str(d.get("decision")).lower() in ("accept", "reject")
        ):
            got.setdefault(d["n"], {**d, "decision": str(d["decision"]).lower()})
    return got


def apply(
    comments: list[dict], challenges: list[dict], decisions: dict[int, dict]
) -> list[dict]:
    """The comments after the resolution, in order. An accepted challenge is applied (removed, basis fixed, merged); any other keeps
    the comment and records the disagreement in its team note."""
    by_id = {c["id"]: c for c in comments}
    gone: set[str] = set()
    for n, ch in enumerate(challenges, 1):
        c = by_id.get(ch["id"])
        if c is None or c["id"] in gone:
            continue
        d = decisions.get(n)
        target = by_id.get(ch["merge_with"])
        bad_merge = ch["action"] == MERGE and (
            target is None or target is c or target["id"] in gone
        )
        if d is None or d["decision"] != "accept" or bad_merge:
            why = f"{DISAGREES}: {ch['action']}: {ch['reason']}"
            kept = str((d or {}).get("reason") or "").strip()
            c["notes"].append(
                why
                + (
                    f" (writer kept it: {kept})"
                    if d and kept
                    else " (not resolved)"
                    if d is None
                    else ""
                )
            )
            continue
        if ch["action"] == REMOVE:
            gone.add(c["id"])
        elif ch["action"] == FIX_BASIS:
            c["basis"] = {**c["basis"], **{k: v for k, v in ch["basis"].items() if v}}
            c["notes"].append(BASIS_FIXED)
        else:
            gone.add(c["id"])
            merged = str(d.get("comment") or "").strip()
            if merged:
                target["finding"], target["action"] = merged, ""
            target["notes"].append(f"{MERGED} {c['id']}")
    return [c for c in comments if c["id"] not in gone]


# ------------------------------------------------------------------ 4 code: verification only


def _item_for(c: dict, m: dict) -> tuple[dict, list[str]]:
    """The checklist item the comment's basis names (a rule id, else a listed book and clause), else a knowledge item."""
    from . import steps as S

    b = c["basis"]
    base = {"what_to_check": "", "book": "", "clause": "", "page": None, "rule_quote": "", "applies_when": "",
            "paper_fields": [], "paper_pages": [], "kind": "presence", "source": S.KNOWLEDGE, "named_books": []}  # fmt: skip
    if b["rule"] in m["items"]:
        it = dict(m["items"][b["rule"]])
        return {**base, **it, "clause": it.get("clause") or b["clause"]}, []
    if b["book"] in m["shown"]:
        book = m["shown"][b["book"]]
        return {
            **base,
            "book": b["book"],
            "clause": b["clause"],
            "source": S.HELD,
            "book_id": str(book.get("book") or ""),
        }, []
    if b["type"] == "engineering knowledge" or not (b["rule"] or b["book"]):
        return base, []
    return base, [BASIS_NOT_FOUND]


def line_of(c: dict, m: dict, paper, text) -> dict:
    """The decided line of one comment, by `steps._decide` (the quote verified on its page, a value left open a Question, code's
    calculations as notes) and the clause checked in its book. The AI's label is only AI opinion or Question."""
    from . import calc_flags
    from . import contract_reqs as CR
    from . import steps as S
    from . import verify as V

    it, notes = _item_for(c, m)
    contract = _kind_of_item(it) == "contract" if it.get("id") else False
    it = {**it, "id": c["id"], "topic": it.get("topic") or c["field"]}
    words = c["finding"] + (
        " " + c["action"] if c["action"] and c["action"] not in c["finding"] else ""
    )
    j = {
        "label": "Question" if c["severity"] == CLARIFY else "AI opinion",
        "ask": "confirm" if c["severity"] == CLARIFY else "concern",
        "quote": c["quote"], "page": c["page"], "field": c["field"], "comment": words, "numbers": c["numbers"],
    }  # fmt: skip
    line = S._decide(it, j, paper, m["books"], "")
    calc_flags.code_read(
        it, [j], paper, m["books"], S._decide
    )  # what code read itself: a flag, never this line
    line["book_document_id"] = S.item_book(it, m["books"])
    if contract:
        line["source"] = CR.SOURCE
    line["finding_no"] = 1
    line["code"] = "; ".join(
        x
        for x in (f"severity: {c['severity']}", *c["notes"], *notes, line.get("code"))
        if x
    )
    V.keep_clause_if_found(line, text)
    return line


# ------------------------------------------------------------------ the run's part


def review(
    conn,
    state,
    mdl,
    paper,
    checklist: dict,
    text,
    allowed_books,
    lead: str,
    say,
    cancelled=None,
) -> None:
    """Writer, checking engineer, resolution, then code's verification; the lines into `state.decided` (the store, the CRS files,
    completeness and sign-off read them unchanged). Then the no-ask mark and the contract's code lines, as after the judge."""
    from . import asks, contract_code

    m = material(state, checklist, text, frozenset(allowed_books), paper)
    parts = parts_of(paper, (state.identity or {}).get("kind"))
    say(30, "write the comments")
    comments = write(state, mdl, paper, m, parts, lead, cancelled)
    adds, challenges, decisions = [], [], {}
    if not state.stop_reason:
        say(60, "checking engineer")
        adds, challenges = check(state, mdl, paper, m, parts, comments, lead)
    if challenges and not state.stop_reason:
        say(80, "resolve the challenges")
        decisions = resolve(state, mdl, paper, m, comments + adds, challenges, lead)
    kept = apply(comments + adds, challenges, decisions)
    say(90, "verify quotes and clauses")
    state.decided += [line_of(c, m, paper, text) for c in kept]
    log.info("general review %s: focused review wrote %d, added %d, challenged %d, kept %d", state.run_id, len(comments),
             len(adds), len(challenges), len(kept))  # fmt: skip
    if not state.stop_reason:  # as after the judge: only a run that was not stopped
        asks.mark(state.decided)
        contract_code.add_lines(conn, state, paper, allowed_books)
