"""THE FOCUSED REVIEW (7 Dec 2026, measured on three papers against independent reference answers; way back
`AIM_FOCUSED_REVIEW_ENABLED`). It replaces the judge and the passes after it (`engine._judge`, `engine._after_judge`) with three
AI steps over the WHOLE paper, then code that only verifies:

1. WRITER (`aim_write`): the paper's full page text, never compacted (a paper over the window size is read in parts of
   consecutive pages with a small overlap, `paper.windows`: one call per part, each told it is part k of n and given the
   earlier parts' findings), the run's held rules (book alias, clause, page, the rule's words, when it applies) and the book
   reasons. It writes only real problems; all blank entries of one kind in ONE comment; no comment for compliance.
2. CHECKING ENGINEER (`aim_check`, one call per part): the comments, the rules, the checklist as a COVERAGE LIST (never one
   comment per item) and generic checks; it returns ADD (new comments) and CHALLENGE (remove / fix basis / merge), and a status
   for EVERY checklist item by id. The items no answer accounted for are asked once more (`focused_items.sweep`); an item still
   not judged is a "not judged" line on All points, never sent (8 Dec 2026: every point lost to the focused review was "not asked").
3. RESOLUTION (`aim_resolve`, one call, the writer's model): each challenge accepted or rejected with a reason. A challenge not
   accepted keeps the comment and its team note says "checking engineer disagrees: <reason>" (never dropped silently, never in
   the contractor's text: the note is the code note). An accepted remove or merge keeps the comment on All points, not sent
   (`aim_review.EDITED`: "edited: removed after the checking engineer's challenge" / "edited: merged into W00n").
4. CODE, verification only (`steps._decide`, unchanged): the quote is looked for on its page (an unfound quote is kept as
   `quote_unverified`, flagged, never dropped); a value left to the vendor is a Question; the clause is checked against the
   held book (`verify.keep_clause_if_found`); code's calculations are notes and flags (`calc_flags`); the quote support reader
   with its one correction retry (`support.s4d_support`, the connected app lane) runs as after the judge. Labels: must fix /
   should fix -> "AI opinion", clarification -> "Question"; the AI never sets Met or Not met.

AI words never become STATE: every AI reason put in a code note goes through `safe` (no ";", no underscore code, every state
phrase a reader of code notes looks for broken up), and starts after one of this module's own fixed prefixes.

Every request goes through the run's model object (`mdl.ask`) and so through its gates (the list shown, `claude_approved.refusal`,
Local only, the MCP lane), declaring the paper and the listed books whose rules it carries: no new outbound path. A rule book not
on the list shown, and a company book the paper does not cite, are never in a request (the first counted as unlisted, as the judge
counts it). A book marked "reference practice only" (`book_owner`) is sent with that mark on the book and on each of its rules.
No document text is logged.
"""

from __future__ import annotations

import json
import logging
import re

from . import EDITED
from . import comment_bar as CB
from . import focused_basis as FB
from . import focused_items as FI
from . import focused_prompts as FP
from .engine import StepFailed

log = logging.getLogger(__name__)

STEP_WRITE, STEP_CHECK, STEP_RESOLVE = "aim_write", "aim_check", "aim_resolve"
#: The checking engineer has the writer's room (8 Dec 2026: on live it answered in about 1k tokens).
WRITE_MAX_TOKENS, CHECK_MAX_TOKENS, RESOLVE_MAX_TOKENS = 16000, 16000, 6000
MUST, SHOULD, CLARIFY = "must fix", "should fix", "clarification"
SEVERITIES = (MUST, SHOULD, CLARIFY)
#: The team note of a comment the checking engineer challenged and the writer did not give up (or that was never resolved).
DISAGREES = "checking engineer disagrees"
#: The team note of every comment the checking engineer did not check (its step failed, or the run stopped first).
NOT_CHECKED = "not checked by the checking engineer"
BASIS_FIXED = "basis fixed by the checking engineer"
MERGED = "merged with"
ADDED = "added by the checking engineer"
BASIS_NOT_FOUND = (
    "the basis named no rule of this review: read as engineering knowledge"
)
#: The not-sent notes of an accepted remove or merge (after `EDITED`: kept on All points, never sent).
REMOVED = "removed after the checking engineer's challenge"
MERGED_INTO = "merged into"
#: The note of a remove that was not applied because the comment holds another one merged into it (nothing is lost).
KEPT_HOLDS_MERGE = "removal not applied: it holds merged"
REMOVE, FIX_BASIS, MERGE = "remove", "fix basis", "merge"
BASIS_KEYS = ("type", "rule", "book", "clause", "see_also")


def on() -> bool:
    from app.config import settings

    return bool(getattr(settings, "aim_focused_review_enabled", True))


def _dumps(o) -> str:
    return json.dumps(o, ensure_ascii=False)


# ------------------------------------------------------------------ AI words in a code note: never state


def _state_phrases() -> list[str]:
    """Every phrase a reader of code notes looks for (whole note, part, prefix or substring), longest first."""
    from app import aim_review as A

    from . import calc_flags, quote_checks
    from .references import NOTE_CHECKED

    words = {v for k, v in vars(A).items() if k.isupper() and isinstance(v, str)}
    words |= {
        *A.NOT_SENT_NOTES,
        *A.HELD_MARKS,
        *calc_flags.STATE_WORDS,
        quote_checks.CONTRADICTS,
        NOTE_CHECKED,
    }
    words |= {"same point as line", "readers differ", "two readers agree", "not judged", "edited"}  # fmt: skip
    found = {
        " ".join(w.replace("_", " ").split()).lower()
        for w in words
        if isinstance(w, str)
    }
    return sorted((w for w in found if len(w) >= 4), key=len, reverse=True)


def safe(text) -> str:
    """AI words as a code note may carry them: one line, no ";" (a reader splits parts on it), no underscore (state codes use
    one), no ":" (a reader takes a part's prefix before it), and every state phrase broken with "-" so no reader matches it."""
    s = (
        " ".join(str(text or "").split())
        .replace(";", ",")
        .replace("_", " ")
        .replace(":", " -")
    )
    for phrase in _state_phrases():
        s = re.sub(
            re.escape(phrase).replace(r"\ ", r"\s+"),
            lambda m: "-".join(m.group(0).split()),
            s,
            flags=re.IGNORECASE,
        )
    return (
        re.sub(r"\b(line)\s+(\d)", r"\1 no. \2", s, flags=re.IGNORECASE)
        or "no reason given"
    )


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
    m = {"items": items, "books": books, "shown": shown, "carries": carries}
    listed = getattr(
        state, "listed", None
    )  # the other papers on the list shown, given to the AI (`listed_papers`)
    if listed is not None and listed.papers:
        m["listed"] = listed
        carries |= (
            listed.ids()
        )  # each request declares them: the send gate is asked again at send time
    return m


def _mark(book: dict | None) -> dict:
    from .book_owner import BY, words

    return (
        {"mark": words((book or {}).get(BY))} if (book or {}).get("other_owner") else {}
    )


def _rules_text(m: dict) -> str:
    rows = []
    for it in m["items"].values():
        rows.append(_dumps({
            "rule": it["id"], "book": it.get("book") or "", "clause": it.get("clause") or "", "page": it.get("page"),
            "words": it.get("rule_quote") or "", "applies_when": it.get("applies_when") or "",
            "source": _kind_of_item(it), "topic": it.get("topic") or "", "what_to_check": it.get("what_to_check") or "",
        } | _mark(m["books"].get(it.get("book") or ""))))  # fmt: skip
    return "\n".join(rows) or "(none held)"


def _books_text(m: dict) -> str:
    """The listed books: alias, name, why chosen, and the "reference practice only" mark of a company book nobody cites (`book_owner`)."""
    rows = [
        _dumps({"alias": a, "name": b.get("identifier") or "", "why": b.get("why") or ""} | _mark(b))
        for a, b in m["shown"].items()
    ]  # fmt: skip
    return "\n".join(rows) or "(none)"


def _listed_in(m: dict) -> str:
    """The other papers given to the AI, after the paper in the CACHED part of a writer or checking-engineer request, each such
    request counted in the run's record (`Listed.carried`: what was really sent). "" when none: the request as before."""
    from .listed_papers import block

    text = block(m.get("listed"))
    if text:
        m["listed"].carried(len(text))
    return text


def _coverage_text(m: dict) -> str:
    rows = [_dumps({"item": i, "topic": it.get("topic") or "", "what_to_check": it.get("what_to_check") or ""}) for i, it in m["items"].items()]  # fmt: skip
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


def _page(page) -> int | None:
    if isinstance(page, str) and page.strip().isdigit():
        return int(page.strip())
    return page if isinstance(page, int) and not isinstance(page, bool) else None


def comment_of(raw, cid: str) -> dict | None:
    """One AI comment in the run's own shape, or None (not readable: not an object, or no finding). Unknown severity: a
    clarification (never a firmer label). A page given as a digit string is read as its number."""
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
    return {
        "id": cid, "severity": sev if sev in SEVERITIES else CLARIFY, "finding": finding, "field": str(raw.get("field") or ""),
        "page": _page(raw.get("page")), "quote": str(raw.get("quote") or ""),
        "basis": {k: str(basis.get(k) or "") for k in BASIS_KEYS},
        "action": str(raw.get("action") or "").strip(),
        "numbers": raw.get("numbers") if isinstance(raw.get("numbers"), dict) else None,
        "notes": [], "absorbed": [], "off": "",
        **({"bar": CB.bar_of(raw.get("bar"))} if CB.on() else {}),
    } | _other(raw)  # fmt: skip


def _other(raw) -> dict:
    """The listed paper a comment rests on (`listed_papers.other_of`): {"other": ...} only when the AI named one."""
    from .listed_papers import other_of

    got = other_of(raw)
    return {"other": got} if got else {}


def _rows(out, key: str) -> tuple[list, int]:
    """(the answer's rows under `key`, rows that could not be read as a list): a present non-list answer is one unread row."""
    got = out.get(key) if isinstance(out, dict) else None
    if got is None or got == "" or isinstance(got, list):
        return list(got or []), 0
    return [], 1


def _comments(out, prefix: str, start: int, key: str) -> tuple[list[dict], int]:
    """(the readable comments, how many rows could not be read)."""
    rows, bad = _rows(out, key)
    got = []
    for raw in rows:
        c = comment_of(raw, f"{prefix}{start + len(got) + 1:03d}")
        if c is None:
            bad += 1
        else:
            got.append(c)
    return got, bad


def _unread(step: str, what: str, n: int) -> None:
    """Rows of an answer code could not read: a failed step in the run record, never a clean-looking paper."""
    if n:
        from . import faults

        faults.record(step, what, f"{n} rows of the {what} could not be read")


def _shown_comment(c: dict) -> dict:
    shown = {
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
    if (
        "bar" in c
    ):  # the comment bar is on: the checking engineer sees each comment's class
        shown["bar"] = c["bar"]
    return shown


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


def _stopped(state, cancelled) -> bool:
    """True when the run is stopped, or its Stop was pressed now (then the run stops, "cancelled")."""
    if not state.stop_reason and cancelled is not None and cancelled():
        state.stop("cancelled")
    return bool(state.stop_reason)


def _not_checked(comments: list[dict], why: str) -> None:
    for c in comments:
        c["notes"].append(f"{NOT_CHECKED} ({why})")


# ------------------------------------------------------------------ 1 the writer


def write(state, mdl, paper, m: dict, parts, lead: str, cancelled=None) -> list[dict]:
    """The writer's comments, part by part (each part sees the earlier parts' findings). A failed part stops the run and keeps the
    comments already written (`state.stop`); rows code could not read are a failed step in the run record."""
    found: list[dict] = []
    bad = 0
    for k in range(len(parts)):
        if _stopped(state, cancelled):
            break
        earlier = FP.EARLIER % {"found": "\n".join(_dumps({"id": c["id"], "page": c["page"], "finding": c["finding"]}) for c in found)} if found else ""  # fmt: skip
        prompt = FP.write_task() % {
            "part": _part_line(paper, parts, k), "identity": _identity(state), "books": _books_text(m),
            "rules": _rules_text(m), "earlier": earlier, "shape": FP.shape(), "basis_rule": FP.BASIS_RULE,
        }  # fmt: skip
        try:
            out = _ask(
                mdl,
                STEP_WRITE,
                lead,
                _cached(paper, parts, k) + _listed_in(m),
                prompt,
                m["carries"],
                WRITE_MAX_TOKENS,
            )
        except StepFailed as exc:
            state.stop(str(exc))
            break
        new, n = _comments(out, "W", len(found), "comments")
        found, bad = found + new, bad + n
    _unread(STEP_WRITE, "writer", bad)
    return found


# ------------------------------------------------------------------ 2 the checking engineer


def check(
    state,
    mdl,
    paper,
    m: dict,
    parts,
    comments: list[dict],
    lead: str,
    cancelled=None,
    seen=None,
    items_seen=None,
) -> tuple[list[dict], list[dict]]:
    """(additions, challenges), one call per part. A failed call or a Stop: every comment says it was not checked (the run goes
    on after a failed call, unless the failure stops every later call)."""
    adds: list[dict] = []
    challenges: list[dict] = []
    bad = 0
    # the writer's observations: answered once each (none: the request as before)
    held = _held_observations(comments, "W")
    for k in range(len(parts)):
        if _stopped(state, cancelled):
            _not_checked(comments + adds, "the review was stopped")
            break
        prompt = FP.with_observations(FP.check_task(), [c["id"] for c in held]) % {
            "part": _part_line(paper, parts, k), "identity": _identity(state), "books": _books_text(m), "rules": _rules_text(m),
            "coverage": _coverage_text(m), "generic": FB.generic_text(), "shape": FP.shape(), "basis_rule": FP.BASIS_RULE,
            "item_row": FP.ITEM_ROW,
            "comments": "\n".join(_dumps(_shown_comment(c)) for c in comments + adds) or "(none)",
        }  # fmt: skip
        try:
            out = _ask(
                mdl,
                STEP_CHECK,
                lead,
                _cached(paper, parts, k) + _listed_in(m),
                prompt,
                m["carries"],
                CHECK_MAX_TOKENS,
            )
        except StepFailed as exc:
            if exc.stops_run:
                state.stop(str(exc))
            _not_checked(comments + adds, _code(exc))
            break
        new, n = _comments(out, "E", len(adds), "add")
        for c in new:
            c["notes"].append(ADDED)
        adds += new
        got, n2 = _challenges(out, {c["id"] for c in comments + adds})
        if CB.check_on():  # the checker's bar challenge, in this same request: labels only; its answer on each observation routes it
            n2 += _obs_answers(out, held, "checker")
            n2 += _bar_checks(out, comments)
        FB.coverage_of(out, seen if seen is not None else {})
        n2 += FI.items_of(
            out, m, items_seen if items_seen is not None else {}
        )  # every checklist item accounted for
        challenges, bad = challenges + got, bad + n + n2
    _unread(STEP_CHECK, "checking engineer", bad)
    return adds, challenges


def _bar_checks(out, comments: list[dict]) -> int:
    """The checking engineer's disagreements with the writer's bar (`comment_bar.check_on`): each named writer's comment whose class
    it holds otherwise gets the label (`comment_bar.checker_label`) and its reason in the team note, once (the first part that names
    it). Nothing is moved, removed or relabelled: the writer's bar still decides where the point stands. Returns the unreadable rows."""
    rows, bad = _rows(out, "bar_check")
    by_id = {c["id"]: c for c in comments}
    for raw in rows:
        if not isinstance(raw, dict) or not raw.get("id"):
            bad += 1
            continue
        c = by_id.get(str(raw["id"]))
        if c is None or c.get("bar_checked"):
            continue
        label = CB.checker_label(c.get("bar"), raw.get("bar"))
        if label:
            c["bar_checked"] = True
            c["notes"].append(
                f"{label} - {safe(raw.get('reason') or 'no reason given')}"
            )
            if label == CB.CHECKER_MAY_BE_DEFECT and CB.is_held(c):
                # the checker holds a writer's observation to be a defect or a needed question: that is its answer, unless it
                # answered the observation itself
                c.setdefault("obs_answer", {"answer": CB.bar_of(raw.get("bar")), "reason": safe(raw.get("reason") or "no reason given"), "by": "checker"})  # fmt: skip
    return bad


def _held_observations(comments: list[dict], prefix: str) -> list[dict]:
    """The live comments of one author (W the writer, E the checking engineer) its own bar holds as observations, when the checker's
    bar challenge is on (`comment_bar.check_on`); otherwise none (nothing is asked, nothing routes)."""
    if not CB.check_on():
        return []
    return [c for c in comments if str(c["id"]).startswith(prefix) and CB.is_held(c)]


def _obs_answers(out, held: list[dict], by: str) -> int:
    """The other engineer's answer on each observation (`comment_bar.route` routes it later): the first readable answer per comment
    is kept, its reason made safe. Returns the unreadable rows."""
    rows, bad = _rows(out, "observations")
    by_id = {c["id"]: c for c in held}
    for raw in rows:
        if not isinstance(raw, dict) or not raw.get("id"):
            bad += 1
            continue
        c = by_id.get(str(raw["id"]))
        answer = CB.answer_of(raw.get("answer"))
        if c is None or "obs_answer" in c:
            continue
        if not answer:
            bad += 1
            continue
        c["obs_answer"] = {
            "answer": answer,
            "reason": safe(raw.get("reason") or "no reason given"),
            "by": by,
        }
    return bad


def _code(exc: StepFailed) -> str:
    return safe(str(exc).split(":", 1)[-1].strip().split(" (", 1)[0][:80])


def _challenges(out, known: set[str]) -> tuple[list[dict], int]:
    """(the readable challenges of known comments, rows that could not be read)."""
    rows, bad = _rows(out, "challenge")
    got = []
    for raw in rows:
        ch = _challenge(raw)
        if ch is None:
            bad += 1
        elif ch["id"] in known:
            got.append(ch)
    return got, bad


def _challenge(raw) -> dict | None:
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    action = re.sub(r"[\s_]+", " ", str(raw.get("action") or "").strip().lower())
    if action not in (REMOVE, FIX_BASIS, MERGE):
        return None
    basis = raw.get("basis") if isinstance(raw.get("basis"), dict) else {}
    return {
        "id": str(raw["id"]), "action": action, "basis": {k: str(basis.get(k) or "") for k in BASIS_KEYS},
        "merge_with": str(raw.get("merge_with") or ""), "reason": str(raw.get("reason") or "").strip() or "no reason given",
    }  # fmt: skip


# ------------------------------------------------------------------ 3 the resolution


def resolve(state, mdl, paper, m: dict, comments: list[dict], challenges: list[dict], lead: str, cancelled=None) -> dict[int, dict]:  # fmt: skip
    """{challenge number: decision}. No challenge, a Stop or a failed call: no decision (every challenge stays unresolved). The
    paper is given only by the pages the challenged comments (and their merge targets) name."""
    # the checking engineer's own observations: the writer answers each once
    held = _held_observations(comments, "E")
    if not (challenges or held) or _stopped(state, cancelled):
        return {}
    from .steps import paper_block

    named_ids = {x for ch in challenges for x in (ch["id"], ch["merge_with"]) if x} | {
        c["id"] for c in held
    }
    shown = [c for c in comments if c["id"] in named_ids]
    pages = sorted({c["page"] for c in shown if c["page"] in paper.pages})
    prompt = FP.resolve_task([c["id"] for c in held]) % {
        "identity": _identity(state),
        "comments": "\n".join(_dumps(_shown_comment(c)) for c in shown),
        "challenges": "\n".join(_dumps({"n": n, **{k: ch[k] for k in ("id", "action", "basis", "merge_with", "reason")}})
                                for n, ch in enumerate(challenges, 1)) or "(none)",
        "rebase": FB.rebase_block(challenges, m, _rules_text),
    }  # fmt: skip
    try:
        out = _ask(mdl, STEP_RESOLVE, lead, paper_block(paper, pages) if pages else None, prompt, m["carries"], RESOLVE_MAX_TOKENS)  # fmt: skip
    except StepFailed as exc:
        if exc.stops_run:
            state.stop(str(exc))
        return {}
    got: dict[int, dict] = {}
    rows, bad = _rows(out, "decisions")
    bad += _obs_answers(out, held, "writer")
    for d in rows:
        n = _page(d.get("n")) if isinstance(d, dict) else None
        if n is None or str(d.get("decision")).lower() not in ("accept", "reject"):
            bad += 1
            continue
        got.setdefault(n, {**d, "decision": str(d["decision"]).lower()})
    _unread(STEP_RESOLVE, "resolution", bad)
    return got


def apply(
    comments: list[dict],
    challenges: list[dict],
    decisions: dict[int, dict],
    m: dict | None = None,
) -> list[dict]:
    """Every comment, in order, after the resolution. An accepted challenge is applied: a removed or merged comment stays, marked
    `off` (kept on All points, never sent); a basis is fixed. Any other challenge keeps the comment and records the disagreement in
    its team note. A remove of a comment that holds another one merged into it is not applied (nothing is lost)."""
    by_id = {c["id"]: c for c in comments}
    for n, ch in enumerate(challenges, 1):
        c = by_id.get(ch["id"])
        if c is None or c["off"]:
            continue
        if ch.get(
            "by_code"
        ):  # code's re-base request (`focused_basis`): applied only onto a governing rule
            FB.apply_rebase(c, decisions.get(n), m or {"items": {}, "books": {}})
            continue
        d = decisions.get(n)
        target = by_id.get(ch["merge_with"])
        bad_merge = ch["action"] == MERGE and (
            target is None or target is c or bool(target["off"])
        )
        if d is None or d["decision"] != "accept" or bad_merge:
            _disagree(c, ch, d)
        elif ch["action"] == REMOVE and c["absorbed"]:
            c["notes"].append(
                f"{KEPT_HOLDS_MERGE} {', '.join(c['absorbed'])} (checking engineer - {safe(ch['reason'])})"
            )
        elif ch["action"] == REMOVE:
            c["off"] = f"{REMOVED} - {safe(ch['reason'])}"
        elif ch["action"] == FIX_BASIS:
            c["basis"] = {**c["basis"], **{k: v for k, v in ch["basis"].items() if v}}
            c["notes"].append(BASIS_FIXED)
        else:
            _merge(c, target, d)
    return comments


def _disagree(c: dict, ch: dict, d: dict | None) -> None:
    kept = (
        safe((d or {}).get("reason"))
        if d and str(d.get("reason") or "").strip()
        else ""
    )
    tail = (
        " (not resolved)"
        if d is None
        else f" (writer kept it - {kept})"
        if kept
        else ""
    )
    c["notes"].append(f"{DISAGREES} - {ch['action']} - {safe(ch['reason'])}{tail}")


def _merge(c: dict, target: dict, d: dict) -> None:
    c["off"] = f"{MERGED_INTO} {target['id']}"
    target["absorbed"] += [c["id"], *c["absorbed"]]
    merged = str(d.get("comment") or "").strip()
    if merged:
        target["finding"], target["action"] = merged, ""
    target["notes"].append(f"{MERGED} {c['id']}")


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
    calculations as notes) and the clause checked in its book. The AI's label is only AI opinion or Question. A comment removed or
    merged after the checking engineer's challenge is kept, its note `EDITED` (All points only, never sent)."""
    from . import calc_flags
    from . import contract_reqs as CR
    from . import steps as S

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
    if not c["off"]:
        calc_flags.code_read(
            it, [j], paper, m["books"], S._decide
        )  # what code read itself: a flag, never this line
    line["book_document_id"] = S.item_book(it, m["books"])
    if contract:
        line["source"] = CR.SOURCE
    line["finding_no"] = 1
    if c.get(
        "bar"
    ):  # the comment bar (on): the AI's class of this comment, read by `comment_bar.mark`
        line["bar"] = c["bar"]
    off = f"{EDITED}: {c['off']}" if c["off"] else ""
    notes += FB.notes_of(c, m)  # a reference-practice basis said in the team note
    line["code"] = "; ".join(x for x in (off, f"severity: {c['severity']}", *c["notes"], *notes, line.get("code")) if x)  # fmt: skip
    if c.get(
        "other"
    ):  # a listed paper the comment rests on: code finds its quote, then cites it (`listed_papers.cite`)
        from .listed_papers import cite

        cite(line, c["other"], m.get("listed"), c["numbers"])
    _clause(line, str(it.get("rule_quote") or ""), text)
    return line


def _clause(line: dict, rule_quote: str, text) -> None:
    """A clause is shown only when the library's rule record confirms it (`clause_place`: never from page text) AND the held
    book prints it; otherwise the clause is not shown and the team note says why (the finding stays)."""
    from . import clause_place
    from . import verify as V

    clause_place.check(line, rule_quote, getattr(text, "conn", None))
    V.keep_clause_if_found(line, text)
    if V.CLAUSE_NOT_FOUND in str(line.get("code") or ""):
        line["clause"] = ""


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
    completeness and sign-off read them unchanged). Then, as after the judge: the quote support reader with its one retry, the
    no-ask mark and the contract's code lines."""
    from . import asks, contract_code
    from . import support as SUP
    from .listed_papers import gather

    # the other papers on the list shown (not rule books): read, gate-checked, given to the writer and checking engineer (switch off: None)
    state.listed = gather(conn, state.paper_id, state.identity, allowed_books, text)
    if (
        state.listed is not None
    ):  # not rule books: never in the run's books (as the contract parts, `reference_ids`)
        state.reference_ids = set(state.reference_ids) | state.listed.ids()
    m = material(state, checklist, text, frozenset(allowed_books), paper)
    parts = parts_of(paper, (state.identity or {}).get("kind"))
    say(30, "write the comments")
    comments = write(state, mdl, paper, m, parts, lead, cancelled)
    adds, challenges, decisions, seen, items_seen = [], [], {}, {}, {}
    if state.stop_reason:
        _not_checked(comments, "the review stopped before the check")
    else:
        say(60, "checking engineer")
        adds, challenges = check(
            state, mdl, paper, m, parts, comments, lead, cancelled, seen, items_seen
        )
        FB.record_coverage(
            mdl.meter, seen
        )  # every generic check reported, or a failed step
    FI.by_basis(
        comments + adds, m, items_seen
    )  # a comment that cites an item's rule accounts for it
    if FI.missing(m, items_seen, FI.live_of(comments + adds)) and not state.stop_reason:
        say(70, "checklist items not yet judged")
        adds += FI.sweep(state, mdl, paper, m, parts, comments + adds, lead, len(adds), cancelled, items_seen)  # fmt: skip
    challenges += FB.rebase_requests(comments + adds, m)
    if challenges or _held_observations(
        comments + adds, "E"
    ):  # the checker's own observations are answered here too
        say(80, "resolve the challenges")
        decisions = resolve(
            state, mdl, paper, m, comments + adds, challenges, lead, cancelled
        )
    every = apply(comments + adds, challenges, decisions, m)
    if CB.check_on():  # each observation routed by the other engineer's answer, before any line is decided (`comment_bar.route`)
        for c in every:
            CB.route(c)
    FI.by_basis(
        every, m, items_seen
    )  # again after the resolution: a re-based comment accounts for its new rule
    live = FI.live_of(
        every
    )  # a comment taken off, or re-based onto another item, no longer accounts for an item
    say(90, "verify quotes and clauses")
    state.decided += [line_of(c, m, paper, text) for c in every]
    # every checklist item judged, or on All points as "not judged (<why>)": never a judgement that silently disappears
    state.decided += FI.not_judged_lines(
        m, items_seen, paper, bool(state.stop_reason), live
    )
    FI.record(mdl.meter, m, items_seen, live)
    log.info("general review %s: focused review wrote %d, added %d, challenged %d, taken off %d", state.run_id, len(comments),
             len(adds), len(challenges), sum(1 for c in every if c["off"]))  # fmt: skip
    if not state.stop_reason:  # as after the judge: only a run that was not stopped
        SUP.s4d_support(
            mdl, paper, state.decided, lead
        )  # app lane only: marks or holds, one correction retry
        asks.mark(state.decided)
        contract_code.add_lines(conn, state, paper, allowed_books)
