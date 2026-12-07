"""CALCULATION FLAGS (owner decision of 7 Dec 2026, "AI-first engineering review"; second reviewer of #2183: nothing disappears).

With AI-first numbers on (`updates.ai_first`), a calculation code makes from values it READ ITSELF is never a comment, a verdict or a
question to the contractor, and it never changes a line the AI wrote. It is ONE stored line of its own, a FLAG for the checking
engineer (`as_flag`):

  * its code note ends with `aim_review.CALC_FLAG` and what made it (`FORMULA`, `CONTRACT`, `RELATION`, `CROSS_DOCUMENT`,
    `CODE_READ`): a not-sent note, so `aim_review.sendable` is False and `aim_review_to_confirm.kind` None: never in Please confirm,
    never sent; it stays on All points;
  * its label a Question, its comparison a calculation (result "calculated", what code got in `compared`): never a Pass or a Fail;
  * its comment `CALC_FLAG` and code's own words;
  * the contractor's first sheet counts it under its own reason (`aim_review_contractor.REASON_CALC_FLAG`), so M + K = N.

The flags: the formula rows (`formulas.add_lines`, the join into an AI line does not run), the contract's own figures
(`contract_code.lines`), the relations between a paper's rows (`relation_flags`; no note is put on an AI line), the cross-document
compare by tag (`aim_review_jobs._cross_document`), and what code would have read itself on a judged line (`code_read`: the value
printed beside a quoted label, the local own-read, a direction read from a limit word heading the rule). `of` lists them for the
checking-engineer step. With the switch off nothing here runs. No model, no network, no write.
"""

from __future__ import annotations

import functools
from contextvars import ContextVar

from . import CALC_FLAG
from .fail_words import AMBIGUOUS, CALCULATION, DISCREPANCY, LINE_FLAGS, ambiguous

FORMULA = "formula rows"
CONTRACT = "contract figures"
RELATION = "relation between the paper's rows"
CROSS_DOCUMENT = "cross-document compare"
CODE_READ = "a value code read itself"
CALCULATED = "calculated"
#: A flag whose figures may be a thousand or a decimal ("1.500", "1,500"; `fail_words.ambiguous`): its comment, with no figure.
AMBIGUOUS_FLAG = "ambiguous figure, not calculated"

#: The words of a line's code note that every viewer sees (`aim_review_view._STATE_WORDS`): that code made a calculation, that it
#: disagrees with the AI, and the flags on an AI line (`fail_words.LINE_FLAGS`); never the figures (a rule book the viewer may not
#: open keeps its numbers) and never a flag's sentence.
STATE_WORDS = frozenset({CALCULATION, DISCREPANCY, *LINE_FLAGS})

#: The code-read flags of the review running in this thread, kept until every AI step is done (`start`, `take`).
_PENDING: ContextVar[list | None] = ContextVar("aim_calc_flags", default=None)


def on() -> bool:
    from .updates import ai_first

    return ai_first()


def as_flag(line: dict, kind: str) -> dict:
    """`line` (a code-made line, the run's own or a stored row) as a flag for the checking engineer (see the module); a new dict."""
    from .fail_words import PROVEN_FAIL

    out = dict(line)
    cmp_ = line.get("code_compare")
    if isinstance(cmp_, dict) and cmp_.get("result") in ("pass", "fail"):
        out["code_compare"] = {**cmp_, "result": CALCULATED, "compared": cmp_["result"]}
    said = str(cmp_.get("why") or "") if isinstance(cmp_, dict) else ""
    said = said or str(line.get("comment") or "").removeprefix(f"{PROVEN_FAIL}: ")
    keys = [k for k in ("code", "code_note") if k in line] or ["code"]
    unsure = ambiguous(said, line.get("quote"), *(line.get(k) for k in keys))
    if unsure:  # a figure that may be a thousand or a decimal: no calculation and no figure, only that it was not calculated
        said, out["code_compare"], out["numbers"] = (
            AMBIGUOUS_FLAG,
            {"result": "cannot", "why": AMBIGUOUS},
            None,
        )
    out.update(
        label="Question", ask="", deferred=False, comment=f"{CALC_FLAG}: {said}".strip()
    )
    # the line's own notes first (a cross-document note leads, so a reader who may not open the other paper never sees its value)
    for key in keys:
        own = str(line.get(key) or "")
        own = (
            "; ".join(x.split(":", 1)[0].strip() for x in own.split(";"))
            if unsure and own
            else own
        )
        out[key] = "; ".join(x for x in (own, f"{CALC_FLAG}: {kind}") if x)
    return out


def flagged(lines: list[dict], kind: str) -> list[dict]:
    return [as_flag(x, kind) for x in lines]


def is_flag(line: dict) -> bool:
    note = line.get("code_note") if "code_note" in line else line.get("code")
    return any(
        p.split(":", 1)[0].strip() == CALC_FLAG for p in str(note or "").split(";")
    )


def masked(row: dict) -> str:
    """The comment of a line on a rule book the viewer may not open (`aim_review_view.line_view`): a flag's comment holds code's
    figures from that book, so it is `CALC_FLAG` alone; any other line's comment as stored."""
    return CALC_FLAG if is_flag(row) else str(row.get("comment") or "")


def signer_list(view: dict) -> list[dict]:
    """The sign bar's entries (`aim_review_signoff.status`, beside the readers' discrepancies): {"part": "point", "n", "kind"} for each
    calculation flag on the page's points, so the engineer sees and counts them before signing."""
    return [
        {"part": "point", "n": p["n"], "kind": CALC_FLAG}
        for p in view.get("points") or []
        if is_flag(p)
    ]


def of(lines: list[dict]) -> list[dict]:
    """The flags among `lines` (stored rows or the run's own), in line order. No checking-engineer step reads them yet; the sign bar
    lists them (`aim_review_signoff.status`) and the team file shows them on All points."""
    return [x for x in lines if is_flag(x)]


def start():
    """Keep this thread's code-read flags from now (`engine`); returns the token `take` needs."""
    return _PENDING.set([])


def take(token) -> list[dict]:
    """The code-read flags kept since `start`, and stop keeping."""
    got = _PENDING.get() or []
    _PENDING.reset(token)
    return list(got)


def code_read(it: dict, js: list[dict], paper, books: dict, decide) -> None:
    """AI-first: for each judged answer of item `it`, what code would have found with the switch off (`updates.forced`) when that is
    a Pass or a Fail and the AI-first line has no comparison at all (so code read a value itself: beside a label, its own read, a
    direction from a limit word), kept as a flag (`start` / `take`): never the AI's line. A figure that may be a thousand or a decimal
    gives none. Switch off, or no review keeping flags: nothing."""
    from .steps import item_book
    from .updates import forced

    if not on() or _PENDING.get() is None:
        return
    for j in js:
        if decide(it, j, paper, books, "").get("code_compare") is not None:
            continue  # the AI-first line has its own calculation, or code could not compare: nothing read by code alone
        with forced(False):
            before = decide(it, j, paper, books, "")
        cmp_ = before.get("code_compare")
        if not (isinstance(cmp_, dict) and cmp_.get("result") in ("pass", "fail")):
            continue
        if ambiguous(str(cmp_.get("why") or "").split(":", 1)[0]):
            continue
        # the item's rule book id, as the engine gives the AI's line (`engine._judge`): a reader who may not open it sees no figure
        book = item_book(it, books)
        flag = {
            **before,
            "field": str(j.get("field") or "")[:100],
            "book_document_id": book,
        }
        _PENDING.get().append(as_flag(flag, CODE_READ))


def relation_flags(decided: list[dict], pages: dict[int, str]) -> int:
    """AI-first `relations.apply`: each relation code computed is ONE flag (`relations.line_of`); no note on any AI line."""
    from . import relations

    new = [
        as_flag(relations.line_of(res), RELATION)
        for res in relations.compute(pages)
        if res.computed is not None
    ]
    decided.extend(new)
    return len(new)


def calculated(row: dict) -> bool:
    """AI-first only (`on`): is the line's comparison a calculation (never a comparison of the line, `aim_review_view.line_view`)?
    With the switch off, or for a signed review (`viewed`), False: a line stored as "calculated" (main's relations) shows as on main."""
    import json

    if not on():
        return False
    cmp_ = row.get("code_compare")
    if cmp_ is None and row.get("code_compare_json"):
        try:
            cmp_ = json.loads(row["code_compare_json"])
        except (TypeError, ValueError):
            cmp_ = None
    return isinstance(cmp_, dict) and cmp_.get("result") == CALCULATED


def recorded(build):
    """`aim_review_view.build` with AI-first numbers as the review's card rules say (`aim_review_signoff.card_rules`,
    `aim_review_card.RULE_AI_FIRST_NUMBERS`): an unsigned review as the switch is now, a signed one as its sign-off recorded (nothing
    recorded: off), so a signed review keeps the classes, asks and words it was signed with."""

    @functools.wraps(build)
    def viewed(conn, run: dict, *args, **kw):
        from app import aim_review_signoff
        from app.aim_review_card import RULE_AI_FIRST_NUMBERS

        from .updates import forced

        rules = aim_review_signoff.card_rules(conn, run["run_id"])
        with forced(RULE_AI_FIRST_NUMBERS in rules):
            return build(conn, run, *args, **kw)

    return viewed


def readable(p: dict) -> bool:
    """A point (`aim_review_view.line_view`) whose comparison is a calculation the viewer may read: AI-first blanks its `compared`
    words, but Round 2's limit (`aim_round2._code_limit`) and the joins that never take a compared value
    (`aim_review_one_finding._plain`) still know code compared it. A rule book the viewer may not open: False."""
    from app.aim_review_view import HIDDEN_BOOK_WORDS

    return (
        p.get("compare_result") == CALCULATED and p.get("standard") != HIDDEN_BOOK_WORDS
    )
