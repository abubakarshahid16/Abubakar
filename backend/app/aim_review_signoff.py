"""The engineer's SIGN-OFF of a general review, and the contractor copy issued with it (order 14; lead's design, approved 18 Nov 2026).

SIGNER: the earlier engine's own rule: a signed-in user who may read the paper (`api_utils.require_named_user` in the route); the
signer is the server's user, never the body's. Append-only: a re-sign is a new row, the older ones stay.

BEFORE SIGNING (every refusal says what is wrong, in words and comment numbers): the run finished (not stopped early); its three counts
agree (page = database = file); EVERY comment and confirmation is decided (the undecided ones are listed; `accept_rest` accepts them, each
as its own decision row); the review code is the engineer's own choice of the four configured labels (nothing is proposed by the machine);
and the contractor copy can be built with no internal text (`aim_review_contractor`).

AFTER SIGNING: the contractor copy built from that moment is KEPT with its sha256 (`aim_issued_copies`) and is what a download returns,
byte for byte. A decision made after the sign-off changes the run's digest: the state reads "changed since sign-off" and the contractor
copy is refused until the run is signed again. Ids, counts and words in the audit; never document text. No model, no socket.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime

from . import aim_review_decisions
from .aim_review_gate import NO_CONTRACTOR_COPY_WORDS
from .aim_review_store import DECISIONS, ISSUED, SIGNOFFS

AUDIT = "general_review_signed"
AUDIT_ACCEPT_REST = "general_comments_accepted_rest"
NOT_SIGNED, SIGNED, CHANGED = "not_signed", "signed", "changed"
SUPER_USER_WORDS = "Only a super user can sign this review for now."
#: A ROUGH DRAFT IS DECIDED ONE BY ONE (lead-4, 26 Nov 2026: a 9B draft held a line asking for a set pressure above the MAWP): a
#: review made on the local model offers no "Accept the rest", and the server refuses it.
ROUGH_DRAFT_NO_BULK = "This review is a rough draft from the local model: decide each comment one by one. There is no Accept the rest."
#: The sign-off record of a review made on the local model says so (the page, the audit and the team file).
ROUGH_DRAFT_SIGNED = "made from a rough draft (local model)"
NOT_SIGNED_WORDS = NO_CONTRACTOR_COPY_WORDS
CHANGED_WORDS = (
    "No contractor copy: a decision changed after the sign-off. Sign the review again."
)


class Refused(ValueError):
    """The sign-off cannot be recorded; `blockers` lists each comment (part, number, title or why) in words."""

    def __init__(self, message: str, blockers: list[dict] | None = None) -> None:
        super().__init__(message)
        self.blockers = blockers or []


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _has(conn) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name = ?", (SIGNOFFS,)
        ).fetchone()
        is not None
    )


def _latest_ids(conn, run_id: str) -> dict[tuple[str, str], str]:
    """{(part, comment key): the id of its LATEST decision row} for the run, in the same order the page reads them."""
    latest: dict[tuple[str, str], str] = {}
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name = ?", (DECISIONS,)
    ).fetchone():
        for r in conn.execute(
            f"SELECT id, part, comment_key FROM {DECISIONS} WHERE run_id = ? ORDER BY decided_at, rowid",
            (run_id,),
        ):
            latest[(r["part"], r["comment_key"])] = r["id"]
    return latest


def digest(conn, run_id: str) -> str:
    """A fingerprint of every comment's LATEST decision: it changes when any decision is made after it was taken."""
    raw = "|".join(
        f"{p}:{k}:{i}" for (p, k), i in sorted(_latest_ids(conn, run_id).items())
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def _stale(conn, run_id: str, view: dict) -> list[dict]:
    """The comments whose latest decision in the database is not the one the view (the contractor copy's source) holds."""
    ids = _latest_ids(conn, run_id)
    out = []
    for part, group in (
        ("comment", view["comments"]),
        ("confirmation", view.get("confirmations") or []),
    ):
        out += [
            {"part": part, "n": c["n"], "title": c.get("title") or ""}
            for c in group
            if (c.get("decision") or {}).get("id")
            != ids.get((part, aim_review_decisions.key_of(c)))
        ]
    return out


def undecided(view: dict) -> list[dict]:
    """The comments and confirmations with no decision, by number and title (a title is the card's one line, never the paper's text)."""
    out = []
    for part, group in (
        ("comment", view["comments"]),
        ("confirmation", view.get("confirmations") or []),
    ):
        out += [
            {"part": part, "n": c["n"], "title": c.get("title") or ""}
            for c in group
            if not c.get("decision")
        ]
    return out


def _name(conn, user_id: str) -> str:
    row = conn.execute(
        "SELECT display_name FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    return (
        str(row["display_name"])
        if row and row["display_name"]
        else "the reviewing engineer"
    )


def latest(conn, run_id: str):
    if not _has(conn):
        return None
    return conn.execute(
        f"SELECT * FROM {SIGNOFFS} WHERE run_id = ? ORDER BY signed_at DESC, rowid DESC LIMIT 1",
        (run_id,),
    ).fetchone()


def card_rules(conn, run_id: str) -> tuple[str, ...]:
    """The card rules that apply to this review: every rule in force (`aim_review_card.rules_in_force`) while it is unsigned; once
    signed, only the rules its latest sign-off recorded, so a later update never changes a signed review's wording or classes. A
    sign-off made before rules were recorded recorded none."""
    from .aim_review_card import RECORDED_RULES, rules_in_force

    signed = latest(conn, run_id)
    if signed is None:
        return rules_in_force() + _company_rule(conn, run_id)
    try:
        recorded = json.loads(signed["counts_json"] or "{}").get("card_rules") or []
    except (TypeError, ValueError):
        recorded = []
    return tuple(r for r in RECORDED_RULES if r in recorded)


def _company_rule(conn, run_id: str) -> tuple[str, ...]:
    """(`RULE_COMPANY_WORDS`,) for a run that recorded the marker when it started (`aim_review_merge.per_issue_for`) on a paper the
    COMPANY issued (`paper_issuer.company_issued`); () otherwise: an older run keeps its stored words."""
    from . import aim_review_merge, aim_review_store, paper_issuer
    from .aim_review_card import RULE_COMPANY_WORDS

    run = aim_review_store.run(conn, run_id)
    marked = run is not None and aim_review_merge.per_issue_for(run)
    return (
        (RULE_COMPANY_WORDS,)
        if marked and paper_issuer.company_issued(conn, run["paper_document_id"])
        else ()
    )


def no_contractor_copy(conn, run: dict) -> str | None:
    """The sentence that refuses a contractor copy of a paper the COMPANY issued (`paper_issuer`, any run, signed or not), else None."""
    from . import paper_issuer

    return (
        paper_issuer.no_contractor_copy()
        if paper_issuer.company_issued(conn, run["paper_document_id"])
        else None
    )


def _copy(
    conn, run: dict, view: dict, name: str, at: str, code: str
) -> tuple[bytes | None, dict]:
    """(the contractor copy, its counts) for the sign-off; (None, the counts) for a paper the COMPANY issued: no copy is made. Raises
    `Refused` naming each comment when the copy cannot be issued."""
    from . import aim_review_contractor

    if no_contractor_copy(conn, run):
        return None, {
            **aim_review_contractor.counts_of(view),
            "no_contractor_copy": True,
        }
    try:
        return aim_review_contractor.build(
            view, signed_by=name, signed_at=at, code=code
        )
    except aim_review_contractor.NotIssuable as exc:
        raise Refused(
            "the contractor copy cannot be issued yet: " + str(exc), exc.blockers
        ) from exc


def _keep_copy(
    conn, run: dict, signoff_id: str, sheet: bytes | None, actor: str, at: str
) -> None:
    """Keep the contractor copy with its sign-off (`ISSUED`); nothing for a paper the COMPANY issued (no copy)."""
    if sheet is None:
        return
    conn.execute(
        f"INSERT INTO {ISSUED} (id, run_id, signoff_id, filename, sha256, content, issued_by, issued_at) VALUES (?,?,?,?,?,?,?,?)",
        (
            str(uuid.uuid4()),
            run["run_id"],
            signoff_id,
            "contractor-copy.xlsx",
            hashlib.sha256(sheet).hexdigest(),
            sheet,
            actor,
            at,
        ),
    )


def rough_draft(view: dict) -> bool:
    """True for a review made on the local model (`aim_review_view`'s engine, from the run's own calls)."""
    return bool((view.get("engine") or {}).get("local"))


def status(conn, run: dict, view: dict, may_sign: bool = False) -> dict:
    """What the page's sign bar says: not signed / signed / changed since sign-off, the undecided list, and the four code labels."""
    from . import comparison

    row = latest(conn, run["run_id"])
    state = NOT_SIGNED
    if row is not None:
        state = (
            SIGNED
            if row["decisions_digest"] == digest(conn, run["run_id"])
            else CHANGED
        )
    todo = undecided(view)
    out = {
        "state": state, "undecided": todo, "undecided_count": len(todo), "codes": list(comparison.review_codes()),
        "can_sign": run.get("status") == "done" and not todo, "signed": None, "may_sign": may_sign,
        "may_sign_words": None if may_sign else SUPER_USER_WORDS,
        "bulk_accept": not rough_draft(view), "rough_draft_words": ROUGH_DRAFT_NO_BULK if rough_draft(view) else None,
        "no_contractor_copy": no_contractor_copy(conn, run),  # a paper the COMPANY issued: no copy is offered, in this sentence
    }  # fmt: skip
    from .aim_review import calc_flags
    from .aim_review_ai_first import discrepancies

    # AI-first numbers: each calculation flag too, counted
    found = discrepancies(view) + calc_flags.signer_list(view)
    if found:  # AI-first: the readers differ, for the signer
        out["discrepancies"] = found
    if n := sum(1 for x in found if x["part"] == "point"):
        out["calculation_flags"] = n
    if row is not None:
        from . import aim_review_contractor

        counts = json.loads(row["counts_json"])
        out["signed"] = {
            "by": _name(conn, row["signed_by"]),
            "at": row["signed_at"],
            "code": row["review_code"],
            "statement": row["statement"],
            "counts": counts,
            # a sign-off under the one definition of issued keeps its rows in its counts and says them (CRS output audit A9); an
            # older one keeps its sentence
            "copy_statement": aim_review_contractor.issued_statement(counts)
            if aim_review_contractor.issued_on(counts) and "rows" in counts
            else aim_review_contractor.statement(counts),
            "rough_draft": ROUGH_DRAFT_SIGNED if counts.get("rough_draft") else None,
        }
    return out


def accept_rest(conn, run: dict, view: dict, actor: str) -> int:
    """Accept every undecided comment and confirmation, each as its own decision row (the history shows it). Returns how many.
    Refused for a rough draft from the local model (`ROUGH_DRAFT_NO_BULK`): nothing is written."""
    if rough_draft(view):
        raise Refused(ROUGH_DRAFT_NO_BULK)
    by_n = {
        "comment": {c["n"]: c for c in view["comments"]},
        "confirmation": {c["n"]: c for c in view.get("confirmations") or []},
    }
    todo = undecided(view)
    with conn:
        for t in todo:
            aim_review_decisions.record(
                conn, run["run_id"], run["paper_document_id"], by_n[t["part"]][t["n"]], t["part"], aim_review_decisions.ACCEPT,
                actor=actor, text=None, reason=None,
            )  # fmt: skip
        if todo:
            aim_review_decisions.audit(
                conn,
                actor,
                AUDIT_ACCEPT_REST,
                run["paper_document_id"],
                {"run": run["run_id"], "count": len(todo)},
            )
    return len(todo)


def sign(
    conn, run: dict, view: dict, actor: str, code: str, statement: str | None = None
) -> dict:
    """Record the sign-off and keep the contractor copy. Raises `Refused` (the reason in words, the comments named) and writes nothing."""
    from . import aim_review_completeness, comparison

    if run.get("status") != "done":
        raise Refused("a review that stopped early cannot be signed off")
    _data, rep = aim_review_completeness.checked(conn, run, view)
    if not rep["ok"]:
        raise Refused(
            rep.get("sentence") or "the file is not complete: it cannot be signed off"
        )
    todo = undecided(view)
    if todo:
        raise Refused(
            f"{len(todo)} comment(s) are not decided yet: decide each, or accept the rest",
            todo,
        )
    if code not in comparison.review_codes():
        raise Refused(
            "the review code is one of: " + ", ".join(comparison.review_codes())
        )
    statement = " ".join((statement or "").split())[:300] or None
    at = _now()
    name = _name(conn, actor)
    sheet, counts = _copy(conn, run, view, name, at, code)
    # the record says what the sign-off was made from (the contractor copy itself is unchanged)
    # with the card wording rules the SIGNED VIEW was built with (`card_rules`: every rule for a first sign-off, the earlier
    # sign-off's for a re-sign, so a re-sign never rewrites the wording the engineer read), and whether it is a local rough draft
    counts = {**counts, "card_rules": list(card_rules(conn, run["run_id"])), **({"rough_draft": True} if rough_draft(view) else {})}  # fmt: skip
    signoff_id = str(uuid.uuid4())
    with conn:
        if not conn.in_transaction:
            conn.execute(
                "BEGIN IMMEDIATE"
            )  # no decision can land between the check below and the sign-off row
        moved = _stale(conn, run["run_id"], view)
        if moved:
            raise Refused(
                "a decision changed while you were signing: look at the comments again, then sign",
                moved,
            )
        conn.execute(
            f"INSERT INTO {SIGNOFFS} (id, run_id, paper_document_id, signed_by, signed_at, review_code, statement, counts_json, decisions_digest, team_sha256)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (signoff_id, run["run_id"], run["paper_document_id"], actor, at, code, statement, json.dumps(counts, sort_keys=True),
             digest(conn, run["run_id"]), hashlib.sha256(_data).hexdigest()),
        )  # fmt: skip
        _keep_copy(conn, run, signoff_id, sheet, actor, at)
        aim_review_decisions.audit(
            conn,
            actor,
            AUDIT,
            run["paper_document_id"],
            {"run": run["run_id"], "code": code, **counts},
            at=at,
        )
    return status(
        conn, run, view, may_sign=True
    )  # only a super user reaches this point


def issued_copy(conn, run: dict, view: dict) -> bytes:
    """The contractor copy kept at the latest sign-off, byte for byte. Raises `Refused` when the run is not signed or changed since, and
    for a paper the COMPANY issued (no contractor to send it to; a copy kept before this rule is not given out either)."""
    if no_contractor_copy(conn, run):
        raise Refused(no_contractor_copy(conn, run))
    st = status(conn, run, view)
    if st["state"] == NOT_SIGNED:
        raise Refused(NOT_SIGNED_WORDS)
    if st["state"] == CHANGED:
        raise Refused(CHANGED_WORDS)
    row = latest(conn, run["run_id"])
    copy = conn.execute(
        f"SELECT content FROM {ISSUED} WHERE signoff_id = ? ORDER BY issued_at DESC, rowid DESC LIMIT 1",
        (row["id"],),
    ).fetchone()
    if copy is None:
        raise Refused(NOT_SIGNED_WORDS)
    return bytes(copy["content"])
