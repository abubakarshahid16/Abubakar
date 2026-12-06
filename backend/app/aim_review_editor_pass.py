"""THE CRS EDITOR PASS, the app's side (owner's acceptance targets for the client comment sheet, 7 Dec 2026). The model's side and
every check of a proposal are `aim_review.crs_editor`.

  * WHEN: at the end of a general review that finished (`aim_review_jobs._done`), on the review's OWN engine: the connected Claude
    app (MCP, under the run's API bar and its own send gate) or the Claude API (the run's lane, its consent and what is left of its
    meter). A Local only run does not run it and says so; a review that stopped early, or with the way-back switch off
    (CRS_EDITOR_PASS_ENABLED), neither. A failed or refused call changes nothing, is shown in the run's calls ("not applied") and
    never makes a row more confident.
  * WHAT IT SEES: the draft client rows only (the rows the contractor would get, `aim_review_contractor._issued`), never a row an
    engineer has decided; their ids, part, class, fields, pages, request and basis, and for a row of several points each point's
    own words. The documents those words come from are declared (`carries`), so the send gate decides as for every step.
  * WHAT IS STORED: the accepted changes with the run (`aim_runs.editor_json`): joins and splits as the points they cover, and the
    new request of each row; counts of what code refused (reasons only, no text). The run's calls get one line with the counts.
  * HOW IT IS SHOWN (card rule `aim_review_card.RULE_EDITOR_PASS`; a review signed before it keeps its files byte for byte): the
    joins and splits are applied to the comments after every other grouping (`regroup`, each row rebuilt from its points exactly as
    a signed group is), then each row's request replaces the drafted one (`reword`), checked again for its form (the contractor
    copy's internal-word guard of now). A group an engineer decided is never regrouped, and one decided before the pass never reworded. A row resting on
    a rule book the viewer may not open keeps the drafted (masked) words. The team file says on each changed row what the pass did
    and keeps the drafted request (`team_words`); "How it was reviewed" lists the pass's line of the run's calls.
  * COUNTS: every point stays in exactly one row (a join is a union, a split a partition), so N, M and K are unchanged and the rows
    are the decisions; the completeness check and the client sheet's read-back run on the edited rows as on any other.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import nullcontext
from datetime import UTC, datetime

from .aim_review import crs_editor as E

log = logging.getLogger(__name__)

STEP = E.STEP
VERSION = 1
APPLIED, FAILED, SKIPPED = "applied", "failed", "skipped"
DECIDED = "decided by an engineer while the editor was asked"
LOCAL_WORDS = "a Local only review: the editor pass needs Claude"
STOPPED_WORDS = "the review stopped before its end"
OFF_WORDS = "switched off"
EDITED = "Edited by the review's editor pass"


def on() -> bool:
    from .config import settings

    return bool(getattr(settings, "crs_editor_pass_enabled", True))


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _key(c: dict) -> tuple[int, ...]:
    return tuple(sorted(c.get("lines") or [c["n"]]))


# ------------------------------------------------------------------ the stored record and what it may change


def record_of(conn, run: dict, rules) -> dict | None:
    """The run's applied record when the card rule applies to this review (a signed review: only one it recorded, and only a record
    made before that sign-off); else None."""
    from .aim_review_card import RULE_EDITOR_PASS

    rec = run.get("editor")
    if rec is None and run.get("editor_json"):
        try:
            rec = json.loads(run["editor_json"])
        except (TypeError, ValueError):
            rec = None
    if (
        RULE_EDITOR_PASS not in (rules or ())
        or not isinstance(rec, dict)
        or rec.get("status") != APPLIED
    ):
        return None
    from . import aim_review_signoff

    signed = (
        aim_review_signoff.latest(conn, run["run_id"])
        if aim_review_signoff._has(conn)
        else None
    )
    if signed is not None and str(rec.get("at") or "") > str(signed["signed_at"]):
        return None
    return rec


def _decided(conn, run_id: str, at: str | None = None) -> dict[str, list[set[int]]]:
    """{part: [the points of each group an engineer decided]} (with `at`: first decided at or before it). A decided group is never
    regrouped; one decided before the pass is never reworded either (one decided after it was decided on the editor's words)."""
    from .aim_review_store import DECISIONS

    out: dict[str, list[set[int]]] = {}
    sql = f"SELECT part, comment_key FROM {DECISIONS} WHERE run_id = ? GROUP BY part, comment_key"
    try:
        rows = conn.execute(
            sql + (" HAVING MIN(decided_at) <= ?" if at is not None else ""),
            (run_id, at) if at is not None else (run_id,),
        ).fetchall()
    except sqlite3.Error:  # no decision table yet: nothing was decided
        return out
    for r in rows:
        lines = {
            int(n) for n in str(r["comment_key"]).split(",") if n.strip().isdigit()
        }
        out.setdefault(r["part"], []).append(lines)
    return out


def regroup(
    conn,
    run: dict,
    rules,
    comments: list[dict],
    confirmations: list[dict],
    points: list[dict],
    build,
):
    """The record's joins and splits applied after every other grouping. A change applies only when every row it names is still a row
    of exactly those points and none of them is in a group an engineer decided; each new row is `build(members)` (the signed
    groups' own rebuild). Returns (comments, confirmations)."""
    rec = record_of(conn, run, rules)
    if rec is None:
        return comments, confirmations
    frozen = _decided(conn, run["run_id"])
    by_n = {p["n"]: p for p in points}
    out = {"comment": list(comments), "confirmation": list(confirmations)}
    for ch in rec.get("changes") or []:
        rows, kind = out.get(ch.get("part")), ch.get("kind")
        if rows is None or kind not in ("join", "split"):
            continue
        keys = [tuple(k) for k in ch["from"]] if kind == "join" else [tuple(ch["from"])]
        groups = [ch["lines"]] if kind == "join" else [p["lines"] for p in ch["parts"]]
        index = {_key(r): i for i, r in enumerate(rows)}
        if not all(k in index for k in keys) or not all(
            n in by_n for g in groups for n in g
        ):
            continue
        if any(set(k) & d for k in keys for d in frozen.get(ch["part"], [])):
            continue
        drop = {index[k] for k in keys}
        made = [build([by_n[n] for n in g]) for g in groups]
        for r in made:
            r["editor"] = {"kind": kind, "from": [list(k) for k in keys]}
        rows[:] = sorted(
            [r for i, r in enumerate(rows) if i not in drop] + made,
            key=lambda g: g["n"],
        )
    return out["comment"], out["confirmation"]


def _requests(rec: dict) -> dict[tuple[str, tuple[int, ...]], str]:
    out = {}
    for ch in rec.get("changes") or []:
        if ch.get("kind") == "split":
            for p in ch.get("parts") or []:
                out[(ch["part"], tuple(p["lines"]))] = p["request"]
        elif ch.get("kind") in ("join", "rewrite"):
            out[(ch["part"], tuple(ch["lines"]))] = ch["request"]
    return out


def reword(
    conn,
    run: dict,
    rules,
    comments: list[dict],
    confirmations: list[dict],
    points: list[dict],
) -> None:
    """Each row's request from the record in place of the drafted one (`we_ask`; the draft kept as `we_ask_drafted`), after the
    request's form is checked again (`crs_editor.form_refusal`: the internal-word guard of now). Never a row sharing a point with a
    group decided before the pass, whatever its shape (one decided after the pass was decided on the editor's words, which it keeps);
    a row resting on a rule book this viewer may not open keeps the drafted (masked) words."""
    from .aim_review_decisions import key_of
    from .aim_review_view import HIDDEN_BOOK_WORDS

    rec = record_of(conn, run, rules)
    if rec is None:
        return
    asked = _requests(rec)
    frozen = _decided(conn, run["run_id"], str(rec.get("at") or ""))
    by_n = {p["n"]: p for p in points}
    for part, rows in (("comment", comments), ("confirmation", confirmations)):
        for c in rows:
            text = asked.get((part, _key(c)))
            if text is None or any(set(_key(c)) & d for d in frozen.get(part, [])):
                continue
            members = [by_n[n] for n in _key(c) if n in by_n] or [c]
            facts = c.setdefault("editor", {"kind": "rewrite"})
            if any(m.get("standard") == HIDDEN_BOOK_WORDS for m in members):
                facts["kept"] = "it names a rule book you may not open"
                continue
            from .aim_review_client_crs import contract_established

            own = [m.get("field") or "" for m in members]
            contract = _contract(members, contract_established)
            why = E.form_refusal(" ".join(text.split()), contract, own)
            if why:
                facts["kept"] = why
                continue
            c["we_ask_drafted"] = c.get("we_ask") or c.get("title") or ""
            c["we_ask"] = text
            facts["key"] = key_of(c)


def _contract(members: list[dict], established) -> bool:
    """Every basis of the row is a contract requirement (a point with a standard that is not engineering advice)."""
    from .aim_review_card import ADVICE_SOURCES

    cited = [
        m
        for m in members
        if str(m.get("standard") or "").strip()
        and m.get("source") not in ADVICE_SOURCES
    ]
    return bool(cited) and all(established(m) for m in cited)


def edit_marks(
    comments: list[dict], conn=None, run=None, rules=(), confirmations=(), points=()
) -> None:
    """`aim_review_one_finding.edit_marks`, then the record's requests (`reword`) when the page's run is given."""
    from .aim_review_one_finding import edit_marks as blank_marks

    blank_marks(comments)
    if conn is not None and run is not None:
        reword(conn, run, rules, comments, list(confirmations), list(points))


def team_words(p: dict) -> str | None:
    """The team file's note on a row the pass changed: what it did and the drafted request, or why its wording was not used."""
    facts = p.get("editor")
    if not isinstance(facts, dict):
        return None
    did = {
        "join": "rows covering points {f} were joined into this one decision",
        "split": "split out of the row covering points {f}",
        "rewrite": "the request was rewritten",
    }.get(str(facts.get("kind")), "the request was rewritten")
    froms = facts.get("from") or []
    did = did.format(f="; ".join(", ".join(map(str, k)) for k in froms))
    if facts.get("kept"):
        return f"{EDITED}: {did}; its wording was not used ({facts['kept']}), the request is as drafted."
    before = p.get("we_ask_drafted")
    tail = f' Request before: "{before}"' if before is not None else ""
    return (
        f"{EDITED}: {did}"
        + (
            "; request rewritten."
            if facts.get("kind") != "rewrite" and before is not None
            else "."
        )
        + tail
    )


# ------------------------------------------------------------------ the rows the editor sees


def rows_for(
    view: dict, decided: dict | None = None
) -> tuple[list[dict], dict, set[str]]:
    """(the draft client rows, the run's universe of field and standard names, the documents their words come from). Only rows the
    contractor would get that no engineer has decided: a row with a decision, or sharing a point with any group an engineer decided
    (`decided`, `_decided`: whatever shape it was decided in), is never offered."""
    from . import aim_review_client_crs as X
    from . import aim_review_contractor as C
    from .aim_review_view import HIDDEN_BOOK_WORDS

    by_n = {p["n"]: p for p in view.get("points") or []}
    rows, carries = [], {str(view["paper_document_id"])}
    for part, c in C._issued(view)[0]:
        if c.get("decision") or any(
            set(_key(c)) & d for d in (decided or {}).get(part, [])
        ):
            continue
        members = [by_n[n] for n in _key(c) if n in by_n] or [c]
        request = "\n".join(
            x
            for x in (" ".join(ln.split()) for ln in str(C._ask(c) or "").splitlines())
            if x
        )
        rows.append({
            "id": f"R{len(rows) + 1}", "part": part, "key": list(_key(c)),
            "class": X.honest_class(c, members, part == "confirmation")[0], "compared": any(X.compared(m) for m in members),
            "contract": _contract(members, X.contract_established), "basis": X.basis_line(members),
            "fields": list(dict.fromkeys(m.get("field") or "" for m in members if m.get("field"))),
            "pages": sorted({m["page"] for m in members if m.get("page") is not None}),
            "cites": sorted({(E.fold(m.get("standard")), E.fold(m.get("clause"))) for m in members if m.get("standard") and m.get("clause")}),
            "request": request or " ".join(str(c.get("title") or "").split()),
            "lines": [{"n": m["n"], "field": m.get("field") or "", "page": m.get("page"), "ask": m.get("comment") or ""} for m in members],
        })  # fmt: skip
        for m in members:
            carries |= (
                {str(m["book_document_id"])} if m.get("book_document_id") else set()
            )
            carries |= {
                str(b.get("id"))
                for b in m.get("named_books") or []
                if isinstance(b, dict) and b.get("id")
            }
    points = view.get("points") or []
    universe = {
        "fields": {E.fold(p.get("field")) for p in points if p.get("field")},
        "standards": {
            E.fold(p.get("standard"))
            for p in points
            if p.get("standard") and p.get("standard") != HIDDEN_BOOK_WORDS
        },
    }
    return rows, universe, carries


def rows_after(rows_before: int, changes: list[dict]) -> int:
    joined = sum(len(ch["from"]) - 1 for ch in changes if ch["kind"] == "join")
    split = sum(len(ch["parts"]) - 1 for ch in changes if ch["kind"] == "split")
    return rows_before - joined + split


# ------------------------------------------------------------------ the pass


def _store(conn, run_id: str, rec: dict, calls: list[dict], usd=None) -> None:
    from .aim_review_store import RUNS

    row = conn.execute(
        f"SELECT calls_json FROM {RUNS} WHERE run_id = ?", (run_id,)
    ).fetchone()
    try:
        before = json.loads(row["calls_json"] or "[]") if row else []
    except (TypeError, ValueError):
        before = []
    sql = (
        f"UPDATE {RUNS} SET editor_json = ?, calls_json = ?"
        + (", usd = ?" if usd is not None else "")
        + " WHERE run_id = ?"
    )
    args = (
        [json.dumps(rec), json.dumps([*before, *calls])]
        + ([usd] if usd is not None else [])
        + [run_id]
    )
    with conn:
        conn.execute(sql, args)


def _note(words: str, ok: bool) -> dict:
    """A line of the run's calls with no model and no cost: what the pass did, or why it did not run ("<step> not applied: why")."""
    from .aim_review.engine import CallRecord

    code = words if ok else f"{STEP} not applied: {words}"
    return CallRecord(
        step=STEP, model="code", prompt_chars=0, ok=ok, code=code
    ).as_dict()


def _skip(conn, run_id: str, why: str) -> dict:
    rec = {"version": VERSION, "at": _now(), "status": SKIPPED, "why": why}
    _store(conn, run_id, rec, [_note(why, False)])
    return rec


def _model(model, run: dict):
    """(the model, its engine's name, whether it is the connected app). None: the Claude API with what is left of the run's meter."""
    from . import aim_review_gate
    from .aim_review import engine

    if model is None:
        left = max(0.0, aim_review_gate.max_usd() - float(run.get("usd") or 0.0))
        model = engine.ClaudeModel(engine.Meter(cap=left))
    name = str(getattr(model, "engine", "") or "claude_api")
    return model, name, name == "claude_mcp"


def viewer(scope):
    """The starter's read set as a viewer of the page: the job holds it as a set of document ids (`review_jobs._scope_of`)."""
    if isinstance(scope, (set, frozenset)):
        from .access import AccessScope

        return AccessScope(user_id=None, allowed_document_ids=frozenset(scope))
    return scope


def run_pass(conn, run_id: str, model=None, scope=None, *, local: bool = False) -> dict:
    """The pass on one finished run; returns its record (stored with the run). Never raises for a model failure."""
    from . import aim_review_store, aim_review_view, review_engine
    from .aim_review import engine, faults, host_model

    run = aim_review_store.run(conn, run_id)
    if run is None:
        raise LookupError("no such general run")
    from .aim_review_signoff import _has, latest

    # a signed review is never edited: nothing is written
    if _has(conn) and latest(conn, run_id) is not None:
        return {"version": VERSION, "status": SKIPPED, "why": "the review is signed"}
    if not on():
        return _skip(conn, run_id, OFF_WORDS)
    if local:
        return _skip(conn, run_id, LOCAL_WORDS)
    if run.get("status") != "done":
        return _skip(conn, run_id, STOPPED_WORDS)
    rows, universe, carries = rows_for(
        aim_review_view.build(conn, run, viewer(scope)), _decided(conn, run_id)
    )
    rec = {
        "version": VERSION,
        "at": _now(),
        "status": APPLIED,
        "rows_before": len(rows),
        "changes": [],
        "refused": {},
    }
    if not rows:
        rec["rows_after"] = 0
        _store(conn, run_id, rec, [])
        return rec
    model, rec["engine"], host = _model(model, run)
    meter = getattr(model, "meter", None)
    start, calls = len(getattr(meter, "calls", []) or []), []
    with (
        review_engine.barring() if host else nullcontext(),
        host_model.host_run() if host else nullcontext(),
        faults.during_run(run_id, calls),
    ):
        try:
            answer = E.ask(model, rows, carries, engine._models()[1])
        except E.StepFailed as exc:
            answer, why = None, str(exc).split(":", 1)[-1].strip() or "failed"
    made = [c.as_dict() for c in (getattr(meter, "calls", []) or [])[start:]]
    made += [c.as_dict() if hasattr(c, "as_dict") else c for c in calls]
    if answer is None:
        rec.update(status=FAILED, why=why[:120])
        _store(conn, run_id, rec, [*made, _note(why[:120], False)])
        return rec
    rec["changes"], rec["refused"] = E.checked(answer, rows, universe)
    _drop_decided(conn, run_id, rec)
    rec["rows_after"] = rows_after(len(rows), rec["changes"])
    kinds = [ch["kind"] for ch in rec["changes"]]
    said = (f"editor pass applied: {kinds.count('join')} joins, {kinds.count('split')} splits, {kinds.count('rewrite')} rewrites; "
            f"{sum(rec['refused'].values())} proposals refused by code; rows {len(rows)} -> {rec['rows_after']}")  # fmt: skip
    usd = None
    if any(float(c.get("usd") or 0) > 0 for c in made) and run.get("usd") is not None:
        usd = engine._ledger_cost(run_id, [*(run.get("calls") or []), *made])
    _store(conn, run_id, rec, [*made, _note(said, True)], usd)
    return rec


def _drop_decided(conn, run_id: str, rec: dict) -> None:
    """The changes touching a group an engineer decided while the editor was asked (on the drafted rows) are dropped and counted,
    and the record's time becomes now: a decision after it was made on the editor's rows and words."""
    decided = _decided(conn, run_id)
    kept = []
    for ch in rec["changes"]:
        lines = (
            {n for k in ch["from"] for n in k}
            if ch["kind"] == "join"
            else set(ch["lines"] if ch["kind"] == "rewrite" else ch["from"])
        )
        if any(lines & d for d in decided.get(ch["part"], [])):
            rec["refused"][DECIDED] = rec["refused"].get(DECIDED, 0) + 1
        else:
            kept.append(ch)
    rec["changes"], rec["at"] = kept, _now()


def at_end(conn, run_id: str, model, local: bool, scope) -> None:
    """`run_pass` from the review's job: a fault of the pass never changes the review's end; the run's calls say it did not run."""
    try:
        run_pass(conn, run_id, model, scope, local=local)
    except Exception as exc:  # noqa: BLE001 - the review stands without the pass, and its calls say so
        log.warning(
            "general review %s: the editor pass did not run (%s)",
            run_id,
            type(exc).__name__,
        )
        try:
            _skip(conn, run_id, f"fault: {type(exc).__name__}")
        except Exception:  # noqa: BLE001 - the run row could not be updated; the log above says why
            log.warning(
                "general review %s: the editor pass's note was not stored", run_id
            )
