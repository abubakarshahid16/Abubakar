"""ONE Review button, three choices: Automatic, Claude, Local only (owner decision, 12 Nov 2026, #1584 comment 6820183348).

THE RESOLVER IS HERE AND NOWHERE ELSE. `decide(choice, facts)` turns the choice, the paper's kind, role and approvals and the installed
switches into a PLAN: which parts run (the rule check, the AI review), on which engine, with one plain reason per decision. It is
pure (no database, no network, no model) so a brute force can walk every combination. `read_facts` reads the facts; `plan_for`
joins them; the pre-start route and the start route both call `plan_for`, so the screen shows exactly what will be enforced.

THE CHOICE ONLY NARROWS OR SELECTS (CLAUDE.md rule 1). It never opens a lane the installed switches keep closed: Claude needs
`REASONING_PROVIDER` claude, or per_task with the step's OWN engine setting (`agent_review_engine`, `REVIEW_ENGINE_SETTINGS`),
both egress flags and a key; every call still passes `claude_approved.refusal` and the USD caps in `claude_spend`.

  Local only   nothing leaves the machine, guaranteed: the run is barred (`barring`, a context variable honoured by
               `reasoning_provider._lane_unavailable`, `claude_approved.refusal` and `agent_claude.gate_open`, before any
               transport). The AI review needs Claude, so it does not run; the rule check runs on this computer.
  Automatic    the best engine the rules allow for THIS paper: Claude where the lane, the kind, the approvals and the caps allow
               it, else the local model, with the reason. A part the plan puts on the local model is barred from Claude too.
  Claude       the same checks; any that fails is a refusal with a plain reason. Never a silent fallback to local.

THE AI REVIEW HAS NO LOCAL READER ON THE JOB PATH (`agent_review_jobs` is Claude-only; `agent_local_lead` is used only by the
experiment loop). So "Local only" means: rule check on the local model, AI review not run, and the plan says so.

WHAT IS RECORDED. `review_engine_choice` holds, per run, the choice, the plan, who asked and whether the AI review follows the rule
check. The worker reads it to raise the bar and to start the follow-up job. Words only: no document text, no file name.

This module opens no socket and reads no document text.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from . import review_cost, review_leaving
from .db import connect

log = logging.getLogger(__name__)

AUTOMATIC, CLAUDE, LOCAL = "automatic", "claude", "local"
CHOICES = (AUTOMATIC, CLAUDE, LOCAL)
RULE_CHECK, AI_REVIEW = "rule_check", "ai_review"
ON_CLAUDE, ON_LOCAL, NOT_RUN = "claude", "local", "not_run"
#: A run barred from Claude: the id of its choice, for the log. None = not barred.
_BARRED: ContextVar[bool] = ContextVar("review_engine_barred", default=False)
BARRED_CODE = "RUN_LOCAL_ONLY"
BARRED_WORDS = (
    "this part of the review was set to run on this computer only, so nothing is sent"
)

# Plain sentences. One home: the screen and the refusal read these.
AI_NEEDS_CLAUDE_LOCAL = (
    "The AI review needs Claude and will not run; the rule check runs on this computer"
)
AI_ON_LOCAL = "the AI review runs on the local model: nothing leaves this computer"
AI_ON_LOCAL_RULES_ONLY = (
    "the AI review asks the rules of this kind on the local model: nothing leaves this computer; the general review (the paper against "
    "itself, the checklist) does not run on the local model yet"
)
AI_NEEDS_GENERAL_LOCAL = "the AI review of this kind of paper is the general review, which does not run on the local model yet; it will not run"

NEEDS_YES = "this is a contract: choose Claude to send this contract to Claude"
CHECKLISTS_EMPTY = (
    ("contract checklist", "empty; an engineer must write it"),
    ("calculation checklist", "empty; an engineer must write it"),
)


# ----------------------------------------------------------------------------------------------- the bar


def claude_barred() -> bool:
    """True inside a run whose plan keeps it on this computer."""
    return _BARRED.get()


@contextmanager
def barring() -> Iterator[None]:
    token = _BARRED.set(True)
    try:
        yield
    finally:
        _BARRED.reset(token)


# ----------------------------------------------------------------------------------------------- the facts


def _mcp_host_on() -> bool:
    from . import aim_review_gate

    return aim_review_gate.mcp_host_on()


def _local_reasoning_on() -> bool:
    from . import claude_only

    return claude_only.local_allowed()


@dataclass(frozen=True)
class Facts:
    """Everything the resolver may look at. All plain values."""

    kind: str | None = None  # "datasheet", "procedure", "contract", ... None = unknown
    kind_guess: bool = False
    agent_enabled: bool = True  # AGENT_REVIEW_ENABLED
    local_enabled: bool = True  # GENERAL_REVIEW_LOCAL_ENABLED
    provider: str = "ollama"  # REASONING_PROVIDER: ollama | claude | per_task | other
    agent_engine_claude: bool = False  # AGENT_REVIEW_ENGINE says claude
    step_engine_claude: bool = False  # any normal-review step's OWN engine says claude
    lane_open: bool = False  # both egress flags and a key
    blocked: bool = False  # the paper's hash or name is on the block list
    paper_approved: bool = (
        False  # the paper may go to Claude (list, or the automatic route for its role)
    )
    is_contract: bool = False
    contract_yes: bool = False  # the owner's yes for THIS file
    scored_allowed: bool = True  # kind scored, or the setting offers unscored kinds
    kind_scored: bool = True
    caps_ok: bool = True  # the USD caps leave room
    #: AIM_MCP_HOST_ENABLED: a general review on Claude is answered by the Claude app connected through MCP, not by the Claude API
    #: (no API setting, key or cap is needed for it; every other question of the plan stands)
    mcp_host: bool = field(default_factory=lambda: _mcp_host_on())
    books_ok: bool = (
        True  # the rule books may go (approved or joining by the automatic route)
    )
    local_ai: bool = False  # AGENT_REVIEW_LOCAL_ENGINE_ENABLED (and the AI reviewer is on): the AI review may run on the local model
    rules_for_kind: bool = False  # the reviewer asks the held rules of this paper's kind (a datasheet always; a procedure or contract only with its switch)
    #: LOCAL_REASONING_ENABLED (the way back of Claude-only reasoning, owner 16 Dec 2026): off, the local model does not reason, so
    #: Local only is refused and the rule check's AI steps go to the connected Claude app (`claude_only`)
    local_reasoning: bool = field(default_factory=lambda: _local_reasoning_on())


@dataclass
class Part:
    name: str
    engine: str  # claude | local | not_run
    why: str


@dataclass
class Plan:
    choice: str
    parts: list[Part] = field(default_factory=list)
    refused: str | None = None  # a plain sentence; set only when the start is refused
    refused_code: str | None = None
    needs_yes: bool = False
    unscored: bool = False
    wont_run: list[dict] = field(default_factory=list)

    def part(self, name: str) -> Part:
        return next(p for p in self.parts if p.name == name)

    @property
    def text_leaves(self) -> bool:
        return any(p.engine == ON_CLAUDE for p in self.parts)

    @property
    def runs(self) -> list[str]:
        return [p.name for p in self.parts if p.engine != NOT_RUN]

    def as_dict(self) -> dict:
        return {
            "choice": self.choice,
            "parts": [p.__dict__ for p in self.parts],
            "text_leaves": self.text_leaves,
            "refused": self.refused,
            "refused_code": self.refused_code,
            "needs_yes": self.needs_yes,
            "unscored": self.unscored,
            "wont_run": list(self.wont_run),
        }


# ----------------------------------------------------------------------------------------------- the resolver


def _ai_blocker(f: Facts) -> tuple[str, str] | None:
    """The first reason the AI review cannot go to Claude for this paper: (code, one plain sentence), else None."""
    if not f.agent_enabled:
        return "AI_OFF", "the AI review is switched off on this install"
    if f.is_contract and not f.contract_yes:
        # by ROLE or by kind, asked before the kind: a contract is never "unknown"
        return "NEEDS_YES", NEEDS_YES
    if f.kind is None:
        return (
            "KIND_UNKNOWN",
            "the kind of this paper is not known; an engineer names it first",
        )
    if f.kind not in ("datasheet", "procedure", "contract"):
        word = f.kind.replace("_", " ")
        return "KIND_NOT_OFFERED", f"the AI review does not take a {word} yet"
    if not (
        f.provider == "claude" or (f.provider == "per_task" and f.agent_engine_claude)
    ):
        return (
            "CLAUDE_NOT_SET",
            "Claude is not switched on for the AI review on this install",
        )
    if not f.lane_open:
        return (
            "LANE_CLOSED",
            "the connection to Claude is closed on this install (flags or key)",
        )
    if f.blocked:
        return "BLOCKED", "this file is blocked for Claude by name or checksum"
    if not f.paper_approved:
        return "NOT_APPROVED", "this paper is not approved for Claude"
    if not f.books_ok:
        return "BOOKS_NOT_APPROVED", "the rule books are not approved for Claude"
    if not f.scored_allowed:
        return "UNSCORED", unscored_choose_words()
    if not f.caps_ok:
        return "CAPS", "the spending cap leaves no room today"
    return None


def _rule_check_on_claude(f: Facts) -> tuple[bool, str]:
    """Would the rule check's own AI steps be allowed on Claude? (They follow each step's OWN engine setting.) (yes, reason when not)
    Under Claude-only reasoning (owner, 16 Dec 2026) every step goes to the connected Claude app, so the API's own settings (provider,
    flags, key) are not asked; every question about the paper stands."""
    app = f.mcp_host and not f.local_reasoning
    if not app and not (
        f.provider == "claude" or (f.provider == "per_task" and f.step_engine_claude)
    ):
        return False, "no step of the rule check is set to Claude on this install"
    if not app and not f.lane_open:
        return (
            False,
            "the connection to Claude is closed on this install (flags or key)",
        )
    if f.blocked:
        return False, "this file is blocked for Claude by name or checksum"
    if f.is_contract and not f.contract_yes:
        return False, NEEDS_YES
    if not f.paper_approved:
        return False, "this paper is not approved for Claude"
    if not f.scored_allowed:
        return False, UNKNOWN_CHOOSE if f.kind is None else unscored_choose_words()
    if not app and not f.caps_ok:
        return False, "the spending cap leaves no room today"
    if app:
        return True, "its AI steps use the Claude app connected to this computer (Claude-only reasoning; no Claude API cost)"
    return True, "its AI steps use Claude where this install sets them to"


UNKNOWN_CHOOSE = "the kind of this paper is not known, so Automatic keeps it on this computer; choose Claude to send it"


def unscored_choose_words() -> str:
    return (
        f"{gate_unscored_words()}; choose Claude to send it, and every line is a draft"
    )


def _local_ai(f: Facts) -> tuple[bool, str]:
    """(may the AI review run on the LOCAL model for this paper, the plain sentence). Needs the local switch and a kind the reviewer offers.
    Everything that only bars CLAUDE (no yes for a contract, not approved, blocked, lane closed, caps, not scored) does not bar the local
    model: nothing leaves this computer. A procedure or a contract is the GENERAL review, which the local model does not run yet
    (`agent_review_local.GENERAL_REFUSED`): only the rules of its kind can run, and only with their own switch; the sentence says what runs
    and what does not. A kind not scored against a key still carries its draft sentence on the sheet."""
    from . import agent_review_local

    if not (
        f.local_ai
        and f.agent_enabled
        and f.kind in ("datasheet", "procedure", "contract")
    ):
        return False, AI_NEEDS_CLAUDE_LOCAL
    if f.kind == "datasheet" or getattr(agent_review_local, "GENERAL_ON_LOCAL", False):
        return True, AI_ON_LOCAL
    if f.rules_for_kind:
        return True, AI_ON_LOCAL_RULES_ONLY
    return False, AI_NEEDS_GENERAL_LOCAL


def gate_unscored_words() -> str:
    from . import agent_review_gate

    return agent_review_gate.UNSCORED_WORDS


def decide(choice: str, f: Facts) -> Plan:
    """THE resolver. See the module docstring. Pure given the installed switches (the way-back switch picks the method)."""
    from . import aim_review_gate

    choice = (choice or "").strip().lower()
    if choice not in CHOICES:
        raise ValueError(f"engine must be one of {', '.join(CHOICES)}")
    from .review_engine_general import decide_general, narrowed

    if aim_review_gate.general_on():
        return decide_general(choice, narrowed(choice, f))
    plan = Plan(choice=choice)
    plan.unscored = bool(f.kind) and not f.kind_scored
    f = narrowed(choice, f)
    plan.needs_yes = bool(f.is_contract and not f.contract_yes)
    if f.is_contract:
        plan.wont_run = [{"part": p, "why": w} for p, w in CHECKLISTS_EMPTY]
    blocker = _ai_blocker(f)
    rc_claude, rc_why = _rule_check_on_claude(f)
    local_ok, local_why = _local_ai(f)

    if choice == LOCAL and not f.local_reasoning:
        # CLAUDE-ONLY REASONING (owner, 16 Dec 2026): Local only is the way back and it is off: refused before the start, said plainly
        from . import claude_only

        plan.refused, plan.refused_code = claude_only.LOCAL_CHOICE_OFF_WORDS, "LOCAL_REASONING_OFF"
        plan.parts = [Part(RULE_CHECK, NOT_RUN, "refused"), Part(AI_REVIEW, NOT_RUN, claude_only.LOCAL_CHOICE_OFF_WORDS)]
        return plan
    if choice == LOCAL:
        plan.parts = [
            Part(
                RULE_CHECK,
                ON_LOCAL,
                "you chose Local only: nothing leaves this computer",
            ),
            Part(AI_REVIEW, ON_LOCAL if local_ok else NOT_RUN, local_why),
        ]
        return plan

    ai_ok = blocker is None
    if choice == CLAUDE and not ai_ok and not rc_claude:
        plan.refused = f"Claude cannot be used for this paper: {blocker[1]}"
        plan.refused_code = blocker[0]
        plan.parts = [
            Part(RULE_CHECK, NOT_RUN, "refused"),
            Part(AI_REVIEW, NOT_RUN, blocker[1]),
        ]
        return plan

    if rc_claude:
        rc = Part(RULE_CHECK, ON_CLAUDE, rc_why)
    elif choice == CLAUDE:
        # Claude was asked for and the AI review is allowed: the rule check keeps the local model, and says so.
        rc = Part(RULE_CHECK, ON_LOCAL, f"runs on this computer: {rc_why}")
    else:
        rc = Part(RULE_CHECK, ON_LOCAL, f"runs on this computer: {rc_why}")
    if ai_ok:
        ai = Part(AI_REVIEW, ON_CLAUDE, "the AI review reads the paper on Claude")
    elif choice == AUTOMATIC and local_ok:
        # Claude is not allowed for this paper: the local model reads it (said with the reason), never a silent Claude call
        ai = Part(
            AI_REVIEW, ON_LOCAL, f"{local_why} (Claude is not used: {blocker[1]})"
        )
    else:
        ai = Part(AI_REVIEW, NOT_RUN, blocker[1])
    plan.parts = [rc, ai]
    return plan


# ----------------------------------------------------------------------------------------------- reading the facts


def _is_contract(conn, document_id: str, kind: str | None, role: str | None) -> bool:
    """A contract by its decided kind, by its role, or by a kind STORED for it in any state (suggested or confirmed) that says
    contract (order 14 lane E, review R99, rule 1: a contract whose role was later set to a submittal and whose cover reads as a
    datasheet is still a contract). Only narrows what may leave."""
    from . import claude_auto_approve

    return (
        kind == "contract"
        or role == "CONTRACT_DOCUMENT"
        or claude_auto_approve.stored_kind_is_contract(conn, document_id)
    )


def read_facts(conn, document_id: str, allowed: frozenset[str]) -> tuple[Facts, object]:
    """The facts for one paper from the app and the installed switches. Reads only. Also returns the PaperReading."""
    from . import (
        agent_review_gate,
        agent_review_kind,
        agent_review_local,
        aim_review_gate,
        claude_approved,
        claude_spend,
        contract_yes,
        local_engine_bar,
        reasoning_provider,
    )
    from .config import settings

    reading = agent_review_kind.decide(document_id, allowed)
    kind = reading.kind if reading.known else None
    provider = reasoning_provider._provider_setting()
    row = conn.execute(
        "SELECT d.filename, d.sha256, c.document_role FROM documents d"
        " LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id = ?",
        (document_id,),
    ).fetchone()
    sha = ((row["sha256"] if row else "") or "").strip().lower()
    role = row["document_role"] if row else None
    try:
        blocked_hashes = claude_approved.blocked_hashes()
        blocked = sha in blocked_hashes or claude_approved.name_is_blocked(
            row["filename"] if row else None, claude_approved.marked_name_keys()
        )
    except claude_approved.BlockListUnreadable:
        blocked = True  # fail closed
    is_contract = _is_contract(conn, document_id, kind, role)
    yes = is_contract and contract_yes.has_yes(document_id)
    approved = _paper_approved(sha, role, is_contract, yes, claude_approved, settings)
    lane_open = reasoning_provider.claude_lane_open()
    scored = agent_review_gate.kind_scored(kind)
    steps_claude = any(
        str(getattr(settings, name, "") or "").strip().lower()
        == reasoning_provider.CLAUDE
        for name in local_engine_bar.REVIEW_ENGINE_SETTINGS
    )
    try:
        room = claude_spend.spent() < claude_spend.total_cap()
    except Exception as exc:  # noqa: BLE001 - an unreadable ledger leaves no room: the safe side
        log.warning(
            "review plan: spend ledger unreadable (%s); no room is claimed",
            type(exc).__name__,
        )
        room = False
    facts = Facts(
        kind=kind,
        kind_guess=bool(reading.guess),
        agent_enabled=agent_review_gate.enabled(),
        local_enabled=aim_review_gate.local_on(),
        provider=provider,
        agent_engine_claude=str(settings.agent_review_engine or "").strip().lower()
        == "claude",
        step_engine_claude=steps_claude,
        lane_open=lane_open,
        blocked=blocked,
        paper_approved=approved,
        is_contract=is_contract,
        contract_yes=yes,
        # An unknown kind is not a kind that went live: nothing new is offered for it, and what ran before runs as before (the
        # AI review refuses it on its own: KIND_UNKNOWN). A KNOWN kind not scored against a key is held unless the setting says so.
        scored_allowed=kind is None
        or scored
        or bool(settings.review_unscored_kinds_for_claude_enabled),
        kind_scored=scored,
        caps_ok=room,
        local_ai=agent_review_local.switch_on(),
        rules_for_kind=agent_review_gate.rules_kind_enabled(kind),
        books_ok=bool(
            settings.claude_auto_approve_reviews_enabled
            or not settings.claude_approved_list_enforced
            or _any_book_approved(conn, document_id, claude_approved)
        ),
    )
    return facts, reading


def _paper_approved(sha, role, is_contract, yes, claude_approved, settings) -> bool:
    if is_contract:
        return bool(yes)
    if not settings.claude_approved_list_enforced:
        return True
    if sha and sha in claude_approved.approved_hashes():
        return True
    qualifies = role in (None, *claude_approved.REVIEW_ROLES)
    return bool(qualifies and settings.claude_auto_approve_reviews_enabled)


def _any_book_approved(conn, document_id: str, claude_approved) -> bool:
    """Without the automatic route the books must already be on the list: true when the paper's earlier run chose books and
    every one is. No earlier run: not known, so not claimed."""
    try:
        books = _earlier_books(conn, document_id)
    except sqlite3.Error:
        return False
    if not books:
        return False
    hashes = {b["sha256"] for b in books if b["sha256"]}
    return bool(hashes) and hashes <= claude_approved.approved_hashes()


def _earlier_books(conn, document_id: str) -> list[dict]:
    from . import aim_review_store

    run = conn.execute(  # a general review run (order 14) is not a rule check
        "SELECT r.id FROM review_runs r WHERE r.submittal_document_id = ? AND r.status = 'complete'"
        + aim_review_store.exclude(conn)
        + " ORDER BY r.started_at DESC LIMIT 1",
        (document_id,),
    ).fetchone()
    if run is None:
        return []
    return [
        {
            "id": r["standard_document_id"],
            "filename": r["filename"],
            "sha256": (r["sha256"] or "").strip().lower(),
        }
        for r in conn.execute(
            "SELECT s.standard_document_id, d.filename, d.sha256 FROM review_applicable_standards s"
            " JOIN documents d ON d.id = s.standard_document_id"
            " WHERE s.review_run_id = ? AND COALESCE(s.included, 1) = 1",
            (run["id"],),
        )
    ]


# ----------------------------------------------------------------------------------------------- the pre-start answer


def plan_for(
    conn, document_id: str, allowed: frozenset[str], choice: str, project_ids=()
) -> dict:
    """The pre-start answer. No side effect: nothing is written, no call is made, no model is loaded. A dict of plain facts:
    the engine of each part, whether text leaves this computer and which documents, the estimated cost, what will not run."""
    from . import aim_review_gate
    from .config import settings

    facts, reading = read_facts(conn, document_id, allowed)
    plan = decide(choice, facts)
    out = plan.as_dict()
    out["method"] = aim_review_gate.method()
    out["kind"] = facts.kind
    out["kind_guess"] = facts.kind_guess
    if aim_review_gate.general_on():
        from .review_engine_general import general_plan

        return general_plan(
            conn, document_id, allowed, plan, facts, reading, out, project_ids
        )
    if plan.unscored:
        from . import agent_review_gate

        out["unscored_note"] = agent_review_gate.UNSCORED_WORDS
    ctx = (conn, document_id, allowed, facts, reading)
    out["documents"] = review_leaving.documents_block(ctx, plan, project_ids)
    leaves = plan.text_leaves
    out["boundary"] = "documents you may read"
    per_run = float(settings.claude_budget_usd_per_run)
    last = review_cost.last_cost(conn, document_id)
    rc_on = plan.part(RULE_CHECK).engine == ON_CLAUDE
    ai_on = plan.part(AI_REVIEW).engine == ON_CLAUDE
    each = {
        "rule_check": per_run if rc_on else None,
        "ai_review": per_run if ai_on else None,
    }
    total = sum(v for v in each.values() if v is not None)
    out["cost"] = {
        "at_most_usd": total if leaves else None,
        "by_part_at_most_usd": each,
        "basis": review_cost.cost_words(each, total, per_run) if leaves else None,
        "last_review_usd": last if leaves else None,
        "last_review_note": "the measured cost of the last AI review of this paper"
        if (leaves and last is not None)
        else None,
        "exact": False,
    }
    from . import agent_review_gate

    if plan.part(AI_REVIEW).engine == ON_LOCAL:
        out["cost"]["local_usd"] = 0.0
        out["cost"]["local_basis"] = (
            "the AI review on the local model costs USD 0: no Claude call, no spend line"
        )
        from .agent_review_local import local_time
        from .agent_review_local import window_plan_words as local_window_words

        out["time"] = local_time(
            conn, document_id, agent_review_gate.two_reader_enabled()
        )
    out["notes"] = _notes(plan, settings)
    if plan.part(AI_REVIEW).engine == ON_LOCAL:
        out["notes"] += [
            out["time"]["basis"],
            local_window_words(),
        ]  # before the start: the time, that others wait, the window
    out["sentence"] = sentence_of(out)
    return out


def sentence_of(plan: dict) -> str:
    """The plan in plain words, for the panel and for the refusal. Never a code."""
    ai = next(p for p in plan["parts"] if p["name"] == AI_REVIEW)
    rc = next(p for p in plan["parts"] if p["name"] == RULE_CHECK)
    bits = []
    if plan["refused"]:
        return plan["refused"] + "."
    if ai["engine"] == ON_LOCAL:
        bits.append(ai["why"][:1].upper() + ai["why"][1:] + ".")
    elif plan["choice"] == LOCAL:
        bits.append(AI_NEEDS_CLAUDE_LOCAL + ".")
    elif ai["engine"] == ON_CLAUDE:
        bits.append("The AI review runs on Claude.")
    else:
        bits.append(f"The AI review will not run: {ai['why']}.")
    bits.append(
        "The rule check runs on Claude for its AI steps."
        if rc["engine"] == ON_CLAUDE
        else "The rule check runs on this computer."
    )
    bits.append(
        "Text of this paper leaves this computer."
        if plan["text_leaves"]
        else "No text leaves this computer."
    )
    return " ".join(bits)


# ----------------------------------------------------------------------------------------------- the stored choice

TABLE = "review_engine_choice"


def ensure_schema(conn=None) -> None:
    conn = conn or connect()
    conn.execute(
        f"""CREATE TABLE IF NOT EXISTS {TABLE} (
            run_id        TEXT PRIMARY KEY,
            choice        TEXT NOT NULL,
            plan_json     TEXT NOT NULL,
            requested_by  TEXT,
            bar_claude    INTEGER NOT NULL DEFAULT 0,
            then_ai       INTEGER NOT NULL DEFAULT 0,
            followed_by   TEXT,
            decided_at    TEXT NOT NULL
        )"""
    )


#: The id of a job made by the ONE Review button starts with this (not a hex digit, so no older job id can look like it): a job
#: that carries it MUST have a choice row; a job without it (the older routes) behaves exactly as before.
JOB_MARK = "job_x"
UNREADABLE_WORDS = "the engine choice of this review could not be read, so the review was kept on this computer"
MISSING_WORDS = "the engine choice of this review was not found, so the review was kept on this computer"


def new_job_id(marked: bool) -> str:
    import uuid

    return (
        JOB_MARK + uuid.uuid4().hex[:11] if marked else "job_" + uuid.uuid4().hex[:12]
    )


def record_in(
    conn,
    run_id: str,
    plan: dict,
    requested_by: str | None,
    *,
    then_ai: bool,
    bar_claude: bool,
    now: str,
) -> None:
    """Write the choice WITHOUT committing: for the transaction that makes the run and its job (`review_jobs.enqueue(
    in_transaction=...)`), so a worker can never claim the job before its choice exists."""
    ensure_schema(conn)
    conn.execute(
        f"INSERT OR REPLACE INTO {TABLE} (run_id, choice, plan_json, requested_by, bar_claude, then_ai, decided_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (
            run_id,
            plan["choice"],
            json.dumps(plan, sort_keys=True),
            requested_by,
            int(bar_claude),
            int(then_ai),
            now,
        ),
    )


def record(
    conn,
    run_id: str,
    plan: dict,
    requested_by: str | None,
    *,
    then_ai: bool,
    bar_claude: bool,
    now: str,
) -> None:
    with conn:
        record_in(
            conn,
            run_id,
            plan,
            requested_by,
            then_ai=then_ai,
            bar_claude=bar_claude,
            now=now,
        )


def _has_table(conn) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (TABLE,)
        ).fetchone()
        is not None
    )


def stored(conn, run_id: str | None) -> dict | None:
    """The stored choice of a run, or None when there is none (no table yet, or no row). A database error is NOT None: it
    propagates, so no caller can read "could not look" as "nothing chosen"."""
    if not run_id or not _has_table(conn):
        return None
    row = conn.execute(f"SELECT * FROM {TABLE} WHERE run_id = ?", (run_id,)).fetchone()
    if row is None:
        return None
    got = dict(row)
    try:
        got["plan"] = json.loads(got.pop("plan_json"))
    except ValueError:
        got["plan"] = {}
    return got


def ai_review_engine(conn, run_id: str | None) -> str | None:
    """The engine the stored plan of this run gave the AI review ("claude", "local", "not_run"), or None when the run has no stored plan
    (the older routes). A database error propagates (never read as "no plan")."""
    got = stored(conn, run_id)
    for part in ((got or {}).get("plan") or {}).get("parts") or []:
        if isinstance(part, dict) and part.get("name") == AI_REVIEW:
            return part.get("engine")
    return None


def bar_state(conn, job_id) -> tuple[bool, str | None]:
    """(barred, why): must the run of this job stay on this computer? FAILS CLOSED, like `local_engine_bar._is_agent_job`.
    * the stored choice says so: barred;
    * the choice cannot be read (a database error, no job row): barred, and `why` says so in plain words;
    * a job of the new route (id carries `JOB_MARK`) with no choice row: barred, and `why` says so;
    * a job of the older routes (no mark, no row): not barred here, the installed switches decide as before."""
    try:
        row = conn.execute(
            "SELECT review_run_id FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if row is None:
            return True, UNREADABLE_WORDS
        got = stored(conn, row["review_run_id"])
    except sqlite3.Error as exc:
        log.warning(
            "review engine: choice unreadable (%s); the run is kept on this computer",
            type(exc).__name__,
        )
        return True, UNREADABLE_WORDS
    if got is None:
        return (
            (True, MISSING_WORDS) if str(job_id).startswith(JOB_MARK) else (False, None)
        )
    return bool(got["bar_claude"]), None


def bar_for_job(conn, job_id) -> bool:
    return bar_state(conn, job_id)[0]


def note_on_run(job_id, why: str) -> None:
    """Say in the run's record why it was kept on this computer when its choice could not be read. Best effort; never raises."""
    try:
        conn = connect()
        row = conn.execute(
            "SELECT review_run_id FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if row is None:
            return
        run_id = row["review_run_id"]
        got = conn.execute(
            "SELECT outcome_json FROM review_runs WHERE id = ?", (run_id,)
        ).fetchone()
        outcome = json.loads((got["outcome_json"] if got else None) or "{}")
        outcome["engine_choice_note"] = why
        with conn:
            conn.execute(
                "UPDATE review_runs SET outcome_json = ? WHERE id = ?",
                (json.dumps(outcome), run_id),
            )
    except (sqlite3.Error, ValueError) as exc:
        log.warning("review engine: the note was not written (%s)", type(exc).__name__)


from .review_engine_general import GENERAL_NOT_ON_LOCAL  # noqa: E402,F401,I001 - order 14, re-exported
from .review_engine_ran import (  # noqa: E402,F401 - moved unchanged, re-exported
    _cost_words,
    _last_cost,
    _notes,
    _usd,
    claude_steps_from_ledger,
    note_web_check_skipped,
    ran_steps,
    save_ran,
)


def honouring_choice(job):
    """The review job, with the run's bar up when its plan keeps it on this computer (or when the plan cannot be read)."""
    import functools

    from .db import connect

    @functools.wraps(job)
    def wrapper(job_id, *args, **kwargs):
        barred, why = bar_state(connect(), job_id)
        if barred:
            with barring():
                state = job(job_id, *args, **kwargs)
            if why:
                note_on_run(job_id, why)
        else:
            state = job(job_id, *args, **kwargs)
        # Outside the bar: the AI review that follows a finished rule check is its own run with its own plan.
        from . import review_engine_start

        review_engine_start.follow_up(job_id, state)
        return state

    return wrapper
