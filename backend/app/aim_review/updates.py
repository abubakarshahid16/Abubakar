"""The way back per live update (owner via the planner, 26 Nov 2026 03:25, item 1): updates 6b, 7b and 8 go live with their
review-changing parts OFF, so one credit top-up and one quick score can switch them on the same day. With all three off a
review sends the same prompts and reaches the same lines and comments as main 475adb91 (`tests/test_aim_updates_off.py`).
Code-only and screen-only parts stay on.

  * AIM_U6B_ENABLED: the whole-paper check's guard v3 (`answered`; off: `answered_v0`, main's, and its prompt).
  * AIM_U7B_ENABLED: the gas-group checklist item and its method version, a specification's scope rule, the judge's
    component and vendor-field rules, the pass-as-Question fix (converted figures, an unproven Met), one point one comment
    (the editor's groups in the merge keys) and the upload-time picture stage.
  * AIM_U8_ENABLED: the second-model rule approvals in the rule pool, the cross-document check.
  * AIM_FORMULA_CHECKS_ENABLED (update 9, ON by default): the formula checks, out of AIM_U8_ENABLED.
  * AIM_ALWAYS_BY_FIELD_ENABLED (ON by default, F 27 Nov 2026): one comment per field for the always-on items G1-G3, out of
    AIM_U7B_ENABLED's "one point one comment" (view code only; the editor's groups stay with 7b).
  * AIM_U13_ENABLED: the always-on items G2 and G3 read the app's own consistency pairs and form entries (planner, 26 Nov 2026).
    With it on, also the nine-role read record (`roles`: what each role sent and produced; lead-4 26 Nov: no new switch).
  * AIM_CONTRACT_PRECEDENCE_ENABLED (ON by default, owner 2 Dec 2026, corrective action 2): the contract's order of precedence
    decides a conflict between two parts (`contract_precedence`), out of AIM_U13_ENABLED (code only, contract papers only)."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

from app.config import settings

#: `forced`: AI-first numbers as given for code run inside it (this thread only), whatever the setting says.
_FORCED: ContextVar[bool | None] = ContextVar("aim_ai_first_forced", default=None)


def u6b() -> bool:
    return bool(settings.aim_u6b_enabled)


def u7b() -> bool:
    return bool(settings.aim_u7b_enabled)


def u8() -> bool:
    return bool(settings.aim_u8_enabled)


def u13() -> bool:
    """Update 13's method part, OFF until a quick score: G2 is given the app's consistency pairs and G3 the entries this kind of
    paper must state (`always.form_context`); off: G2 and G3 exactly as main."""
    return bool(settings.aim_u13_enabled)


def precedence() -> bool:
    """The contract's order of precedence decides a conflict between two parts (`contract_precedence.decide`), out of update 13's
    switch: code only, contract papers only, ON (owner, 2 Dec 2026, corrective action 2). Off: only with update 13, as before."""
    return bool(getattr(settings, "aim_contract_precedence_enabled", True)) or u13()


def challenge() -> bool:
    """Work package 004: the second reader's stronger challenge of the checklist (`prompts.ATTACK_CHALLENGE`). Off: main's."""
    return bool(getattr(settings, "aim_challenge_enabled", False))


def formula_checks() -> bool:
    """The formula checks (`formulas.add_lines`), their own switch, ON (lead-4, update 9: proven by the free code-only replay);
    off: no formula lines, as main."""
    return bool(settings.aim_formula_checks_enabled)


def always_by_field() -> bool:
    """The always-on items (G1-G3) give one comment per FIELD: each is a catch-all check whose findings are unrelated entries, so one
    comment per item titled one field and carried the others (a WRONG read on a live review, 27 Nov 2026). Off: as main, unless
    7b is on (its "one point one comment" includes this)."""
    return bool(settings.aim_always_by_field_enabled) or u7b()


def group_mark(p: dict) -> int | None:
    """The editor's (S5) group mark of a line for the merge keys (`aim_review_view.editor_group`); 7b off: None, as main."""
    group = p.get("same_point_as")
    if not u7b() or isinstance(group, bool) or not isinstance(group, int):
        return None
    return group


def s4b():
    """The whole-paper check to run: 6b's guard v3, or main's (`answered_v0`)."""
    from . import answered, answered_v0

    return (answered if u6b() else answered_v0).s4b_answered


def second_sql(conn, held, labels):
    """The second-model approvals' part of the rule pool's SQL (`rule_second_approval.review_sql`); update 8 off: None."""
    from app import rule_second_approval

    return rule_second_approval.review_sql(conn, held, labels) if u8() else None


def formula_lines(conn, paper, state) -> None:
    """The code-made lines after the AI stages: the formula checks (`formulas.add_lines`) while their switch is on; and, with update
    14's method part on (`u13`), the design code division check (`division_cites`, code only, a Question per other division)."""
    if formula_checks():
        from .formulas import add_lines

        add_lines(conn, paper, state)
    if u13():
        from .division_cites import add_lines as division_lines

        division_lines(paper, state)


def ai_first() -> bool:
    """The AI-first numbers' way-back switch (owner, 7 Dec 2026; `fail_words.by_ai`): on, no number changes what the AI wrote and
    code's own value readings give nothing; off: as before."""
    forced = _FORCED.get()
    if forced is not None:
        return forced
    return bool(getattr(settings, "aim_ai_first_numbers_enabled", True))


@contextmanager
def forced(on: bool):
    """AI-first numbers `on` inside the block, in this thread only: what code would have found with the switch off (`calc_flags`),
    and a signed review read with the facts it was signed with (`aim_review_view.build`)."""
    token = _FORCED.set(on)
    try:
        yield
    finally:
        _FORCED.reset(token)


def numeric_checks() -> bool:
    """A10/A4/A5's way-back switch (`numeric_lines`; `steps._compare`'s own read when the judge's numbers do not stand; `verify.value_in`'s
    converted figure). Off: as before."""
    return bool(getattr(settings, "aim_numeric_checks_enabled", True))


def numeric_lines(paper, state, checklist: dict, model=None, lead: str = "") -> None:
    """`code_lines`, then (with the run's `model`) the figures the paper derives, recomputed by code (`derived.add_lines`, its own
    way-back switch AIM_DERIVED_FIGURES_ENABLED): last, so no step after it rewrites what code wrote."""
    code_lines(paper, state, checklist)
    if model is not None:
        from .derived import add_lines

        add_lines(paper, state, model, lead)


def code_lines(paper, state, checklist: dict) -> None:
    """After every other step (so no AI step rewrites what code wrote): the calculations by code (`relations.apply`), the quote labels
    (`quote_checks.mark`), then on every point code did not decide, why (`not_compared.mark`). Each part that fails is a step that
    did not run (recorded on the run, shown on the sheet); the review goes on. Off: nothing."""
    if not numeric_checks():
        return
    from . import calc_flags, faults, not_compared, quote_checks, relations

    for step, what, run in (
        (
            "aim_value_relations",
            "the calculations by code",
            # AI-first: each relation is a flag for the checking engineer, no note on an AI line (`calc_flags`)
            lambda: (
                calc_flags.relation_flags(state.decided, paper.pages)
                if ai_first()
                else relations.apply(state.decided, paper.pages)
            ),
        ),
        (
            "aim_quote_checks",
            "the quote checks by code",
            lambda: quote_checks.mark(state.decided),
        ),
        (
            "aim_not_compared",
            "the reasons code did not compare",
            lambda: not_compared.mark(state.decided, _items(checklist)),
        ),
    ):
        try:
            run()
        except Exception as exc:  # noqa: BLE001 - never stops a finished review: recorded as a step that did not run
            faults.record(step, what, exc)


def _items(checklist: dict) -> dict[str, dict]:
    """The checklist's items by id."""
    found = (checklist or {}).get("items")
    return (
        {str(it["id"]): it for it in found if isinstance(it, dict) and it.get("id")}
        if isinstance(found, list)
        else {}
    )


#: The contract kind's checklist carries the contract-drafting checks (`prompts.CONTRACT_DRAFTING_ASK`, 16 Dec 2026): a contract
#: checklist saved before them is built again once; every other kind's method is unchanged.
CONTRACT_DRAFTING_METHOD = "+contract-drafting-1"


def checklist_method(kind=None) -> str:
    """The checklist method version a run builds and reuses with: 7b's, or main's (`checklist.CHECKLIST_METHOD_MAIN`); a contract
    paper's adds `CONTRACT_DRAFTING_METHOD`."""
    from . import checklist

    base = checklist.CHECKLIST_METHOD if u7b() else checklist.CHECKLIST_METHOD_MAIN
    from .prompts import contract_drafting

    if contract_drafting(kind):
        base += CONTRACT_DRAFTING_METHOD
    return (
        base + "+challenge" if challenge() else base
    )  # a checklist built without the challenge is built again, once


def nine_roles() -> bool:
    """The nine-role read record rides on update 13's switch (lead-4, 26 Nov 2026: no new switch)."""
    return u13()


def nine_wrap(model, run_id: str, paper_id: str):
    """The run's model with the nine-role record around it (`roles.wrap`); off: the model as given, nothing imported."""
    if not nine_roles():
        return model
    from . import roles

    return roles.wrap(model, run_id, paper_id)


def nine_end(run_id: str, result: dict) -> None:
    """Each role's row at the run's end (`roles.finish`); off: nothing."""
    if nine_roles():
        from . import roles

        roles.finish(run_id, result)


def nine_missed(
    model,
    paper,
    checklist: dict,
    text,
    items: list[dict],
    lines: list[dict],
    stop: str,
    **judge,
):
    """Role 5 of the nine roles (`missed.ask_again`): after the judge, the items it left "not judged" are asked once more as the
    checklist; off: `(lines, stop)` as given, nothing imported."""
    if not nine_roles():
        return lines, stop
    from . import missed

    return missed.ask_again(model, paper, checklist, text, items, lines, stop, **judge)
