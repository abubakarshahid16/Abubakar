"""CRS Round 2's step (`app.aim_round2`): after the general review of a NEW revision, each comment of the EARLIER revision's
sheet is asked, in batches, whether this revision addresses it. Code decides every status from the answer:
  closed      the AI names the page and a quote of this revision that shows it, and code finds that quote on the page (else on
              any page): "Closed (AI, to be checked)". When the earlier comment carries a limit CODE read from a rule's
              verified words (its line's own code comparison, `code_limit`; never the judge's numbers, which may be a limit
              the AI read or computed) and the AI gives the new value that code finds in the quote, code compares the figure of
              the quote's ONE row read by round 1's row whitelist against the rule's stored subject names (`_whitelisted`): pass ->
              "Closed, compared by code"; fail -> "Still open, compared by code". Otherwise the new value is shown as the AI's
              reading, to be checked. A quote code cannot find: "not checked", with that reason.
  still open  the AI says the revision does not address it: "Still open (AI, to be checked)", with the quote of what it still
              says when code finds it, else said as not found.
  not checked anything else (the AI cannot tell, no answer for the comment, a failed or refused call), with the reason.
No Pass or Fail without code's comparison (honesty rule), and code compares only when the quote is about the SAME quantity: the
earlier comment's field words stand in the quote or on its line of the page (`_same_quantity`); otherwise the AI's word stands, to be
checked. The prompt carries THIS paper and the earlier comments, which were written from rule books, so each call is declared as
carrying both papers AND every rule book its comments rest on: the send gate allows it only for documents on the list shown before
the start. A comment whose rule book the gate would refuse is never put in a prompt: "not checked", with that reason (`_held_back`).
At most `aim_round2.MAX_CHECKED` earlier comments are asked; the rest are "not checked" with that limit.
"""

from __future__ import annotations

import json
import logging

from .engine import StepFailed

log = logging.getLogger(__name__)

STEP = "aim_round2"
CHUNK = 15
MAX_TOKENS = 6000
TASK = """THE PAPER above is a NEW REVISION that the contractor sent after COMPANY's comments on the EARLIER revision. Below, one
per line as JSON, are COMPANY's earlier comments: n, the field, the earlier page, what the earlier revision said, the comment, what
was asked, the rule. For EACH earlier comment decide whether THIS revision addresses it:
- "closed": this revision now states or changes what the comment asked. Give the page of this revision and a quote copied word for
  word from that page that shows it. When the comment is about a number, also give the new value and its unit as printed.
- "open": this revision does not address it. Give the page and a word-for-word quote of what it still says, or page null and
  quote "" when the field is not found.
- "cannot tell": you cannot decide from this paper; say why.
Judge only from the paper above. Answer with JSON only:
{"checks": [{"n": 1, "status": "closed", "page": 2, "quote": "...", "new_value": "", "new_unit": "", "reason": "..."}]}

THE EARLIER COMMENTS:
%(comments)s"""

QUOTE_NOT_FOUND = "the AI said closed, but code did not find its quote in this revision"
OPEN_NOT_FOUND = "what it still says was not found in this revision by code"
CANNOT_TELL = "the AI could not tell from this revision"
NO_ANSWER = "no answer for this comment"
NOT_RUN = "the Round 2 step did not run ({why})"
BOOK_NOT_SENT = (
    "not checked: its rule book is not on the list of documents sent ({why})"
)
OVER_LIMIT = "not checked: over the limit of {n} earlier comments checked in one review"


def _row(r: dict) -> str:
    return json.dumps(
        {"n": r["n"], "field": r.get("field") or "", "earlier_page": r.get("earlier_page"),
         "earlier_said": r.get("paper_says") or "", "comment": r.get("comment") or "", "asked": r.get("we_ask") or "",
         "rule": " ".join(x for x in (r.get("standard"), r.get("clause") and f"clause {r['clause']}") if x)},
        ensure_ascii=False,
    )  # fmt: skip


def _found(quote: str, page, paper) -> int | None:
    """The page of this revision that holds `quote` (the named page first), or None. A quote with "..." proves nothing here."""
    from .verify import find_page

    quote = str(quote or "")
    if not quote.strip() or "..." in quote or "…" in quote:
        return None
    hint = page if isinstance(page, int) and not isinstance(page, bool) else None
    return find_page(quote, paper.pages, hint)


#: `code_compare.read_from` of code's own comparison with a limit it read from verified words (`code_numbers.decide_quoted`).
VERIFIED = "verified quotes"
NOT_CODE_LIMIT = "not compared by code: the earlier comment's limit was not read by code from the rule's verified words"
NEW_VALUE = "new value as the AI read it, to be checked: {value}"


def _formula(line: dict) -> bool:
    """A formula check's line (`formulas`): its limit is computed from ANOTHER value of the earlier revision."""
    return str(line.get("item_id") or "").startswith("F-") or str(
        line.get("code_note") or ""
    ).startswith("formula check")


def _plain(value: float) -> str:
    return (
        str(int(value))
        if float(value).is_integer() and abs(value) < 1e15
        else repr(float(value))
    )


def _limit_of(line) -> tuple[str, str, str] | None:
    """(operator, limit, unit) when the earlier line's OWN code comparison read its limit from a rule's verified words and gave a
    pass or a fail; None otherwise: the judge's numbers alone (a limit the AI read or computed), a comparison of two paper values
    (the AI chose the limit), a calculation, a "cannot", a mismatch between papers, and a limit code computed from another value of
    the earlier revision (a relative limit or a formula check: the new revision may change that value). And only a verdict code
    reached under both whitelists of `rule_form` (`code_compare["plain"] == rule_form.PLAIN_FORM`): a Pass or a Fail stored before
    them (an inverted direction, a "shall be" limit, a "(min)" read as a unit) is never reused as a limit."""
    import math

    from .rule_form import PLAIN_FORM
    from .verify import OPS

    cmp_ = line.get("code_compare") if isinstance(line, dict) else None
    if (
        not isinstance(cmp_, dict)
        or cmp_.get("read_from") != VERIFIED
        or cmp_.get("plain")
        != PLAIN_FORM  # decided under both whitelists (#2176); an older stored verdict is not reused
        or cmp_.get("result") not in ("pass", "fail")
        or "relative" in cmp_
        or _formula(line)
    ):
        return None
    op, rule, names = cmp_.get("op"), cmp_.get("rule"), _names(cmp_.get("names"))
    if (
        op not in OPS
        or not isinstance(rule, (list, tuple))
        or len(rule) != 2
        or not names
    ):
        return None
    value, unit = rule
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not isinstance(unit, str)
    ):
        return None
    return str(op), _plain(value), unit.strip(), names


def _names(got) -> tuple[str, ...]:
    """The rule's plain-form subject names stored with the limit (`rule_form.decide_plain`): a non-empty list of non-empty folded
    names, else ()."""
    if not isinstance(got, (list, tuple)) or not got:
        return ()
    if not all(isinstance(x, str) and x.strip() for x in got):
        return ()
    return tuple(sorted(set(got)))


def code_limit(lines: list[dict]) -> dict | None:
    """The limit Round 2 may compare a new value with BY CODE for one earlier comment made of `lines` (its stored lines): every line
    carries code's own comparison with a limit read from verified words (`_limit_of`) and all give the same one. None otherwise:
    Round 2 then gives the AI's status, never "by code"."""
    got = [_limit_of(x) for x in lines]
    if not got or any(g is None for g in got) or len(set(got)) != 1:
        return None
    op, value, unit, names = got[0]
    return {"op": op, "value": value, "unit": unit, "names": list(names)}


def _stored_limit(r: dict) -> tuple[str, str, str, tuple[str, ...]] | None:
    """The code-read limit stored with the earlier comment's Round 2 row at the start (its own stored field, `code_limit`; never a key of
    the judge's numbers) and the rule's subject names stored beside it, or None (a limit stored without names is never used)."""
    from .verify import OPS

    lim = r.get("code_limit")
    if not isinstance(lim, dict):
        return None
    op, value, unit = lim.get("op"), lim.get("value"), lim.get("unit")
    names = _names(lim.get("names"))
    if (
        op not in OPS
        or not isinstance(value, str)
        or not value.strip()
        or not isinstance(unit, str)
        or not names
    ):
        return None
    return op, value, unit, names


def _code_compare(r: dict, a: dict, quote: str, paper, page) -> dict | None:
    """Code's comparison of the new value against the earlier comment's limit, or None when there is nothing code can compare. The
    limit is the one CODE read from verified words under both whitelists (`code_limit`, stored at the start with the rule's subject
    names), never the judge's numbers; and code compares only the new revision's ONE row that holds the quote, read by the same row
    whitelist as round 1 (`page_rows.quoted_row`: the plain row form, a proven start, a closed label, its whole label folding to one
    of those names, printed on one row only), its own printed figure (review of #2176, eighth round: containment matched "Minimum
    design temperature", "Design temperature (min)" and one of two rows). Numeric checks off (`updates.numeric_checks`): the judge's
    numbers and the quote's words, as before."""
    from .updates import numeric_checks
    from .verify import compare, value_in

    value, unit = (
        str(a.get("new_value") or "").strip(),
        str(a.get("new_unit") or "").strip(),
    )
    if numeric_checks():
        return _whitelisted(_stored_limit(r), value, unit, quote, paper, page)
    nums = r.get("numbers") if isinstance(r.get("numbers"), dict) else None
    if not (nums and nums.get("operator") and nums.get("rule_value") not in (None, "")):
        return None
    limit = (
        str(nums["operator"]),
        str(nums["rule_value"]),
        str(nums.get("rule_unit") or ""),
    )
    page_text = paper.pages.get(page, "") if paper is not None else ""
    found = value_in(value, unit, quote) if value else None
    if found is None or not _same_quantity(r, quote, page_text):
        return None
    # the AI converted the figure: code compares the figure the quote PRINTS, never the AI's own
    if found.get("converted"):
        value, unit = str(found["value"]), str(found.get("unit") or "")
    got = compare(value, unit, *limit)
    return got if got.get("result") in ("pass", "fail") else None


def _whitelisted(limit, value: str, unit: str, quote: str, paper, page) -> dict | None:
    """Numeric checks on: compare the figure of the ONE whitelisted row holding the quote (`_code_compare`) with the stored limit."""
    from . import page_rows as PR
    from .verify import compare, value_in

    if limit is None or not value or value_in(value, unit, quote) is None:
        return None
    op, lim, lim_unit, names = limit
    pages = getattr(paper, "pages", None) or {}
    row = PR.quoted_row(
        pages.get(page) or "", quote, set(names), pages, **PR.around(pages, page)
    )
    printed = PR.figure_unit(row.value) if row is not None else None
    if printed is None:
        return None
    got = compare(printed[0], printed[1], op, lim, lim_unit)
    return got if got.get("result") in ("pass", "fail") else None


def _ai_value(r: dict, a: dict) -> list[str]:
    """When code did not compare: the new value the AI gave, shown as its reading, and why code did not compare it when the earlier
    comment carries only the judge's limit. Numeric checks off: nothing (as before)."""
    from .updates import numeric_checks

    value = " ".join(f"{a.get('new_value') or ''} {a.get('new_unit') or ''}".split())
    if not numeric_checks() or not str(a.get("new_value") or "").strip():
        return []
    nums = r.get("numbers") if isinstance(r.get("numbers"), dict) else {}
    judged = bool(nums.get("operator")) and nums.get("rule_value") not in (None, "")
    return [NEW_VALUE.format(value=value[:80])] + (
        [NOT_CODE_LIMIT] if judged and _stored_limit(r) is None else []
    )


def _words(text) -> set[str]:
    import re

    from .verify import norm

    return set(re.findall(r"[^\W\d_]{3,}", norm(str(text or ""))))


def _same_quantity(r: dict, quote: str, page_text: str = "") -> bool:
    """True when the quote (or its line on the page) names the earlier comment's quantity: every word of at least one of its
    fields (3 letters or more) stands there. No field words: False (code never compares a value it cannot tie to the comment)."""
    from .verify import norm

    q = norm(quote)
    lines = [
        ln
        for ln in str(page_text or "").splitlines()
        if q and (q in norm(ln) or (len(norm(ln)) >= 8 and norm(ln) in q))
    ]
    near = _words(" ".join([quote, *lines]))
    fields = [_words(f) for f in str(r.get("field") or "").split(";")]
    return any(f and f <= near for f in fields)


def decide(r: dict, a: dict | None, paper) -> dict:
    """One earlier comment's status, decided by code from the AI's answer `a` (None: no answer)."""
    from app import aim_round2_store as S

    if not isinstance(a, dict):
        return {"n": r["n"], "status": S.NOT_CHECKED, "reason": NO_ANSWER}
    said = str(a.get("status") or "").strip().casefold()
    why = " ".join(str(a.get("reason") or "").split())[:400]
    quote = str(a.get("quote") or "")
    page = _found(quote, a.get("page"), paper) if quote else None
    if said == "closed":
        if page is None:
            return {"n": r["n"], "status": S.NOT_CHECKED, "reason": QUOTE_NOT_FOUND}
        cmp = _code_compare(r, a, quote, paper, page)
        status = (
            S.CLOSED_AI
            if cmp is None
            else (S.CLOSED_CODE if cmp["result"] == "pass" else S.OPEN_CODE)
        )
        if cmp is None:
            why = "; ".join(x for x in (why, *_ai_value(r, a)) if x)
        return {"n": r["n"], "status": status, "page": page, "quote": quote, "reason": why,
                "compared": cmp["why"] if cmp else ""}  # fmt: skip
    if said == "open":
        if page is None:
            return {
                "n": r["n"],
                "status": S.OPEN_AI,
                "reason": "; ".join(x for x in (why, OPEN_NOT_FOUND) if x),
            }
        return {
            "n": r["n"],
            "status": S.OPEN_AI,
            "page": page,
            "quote": quote,
            "reason": why,
        }
    return {"n": r["n"], "status": S.NOT_CHECKED, "reason": why or CANNOT_TELL}


def _held_back(part: list[dict], gate_ok) -> tuple[list[dict], list[dict]]:
    """(the comments that may go, the "not checked" rows of those whose rule book the send gate would refuse)."""
    go, held = [], []
    for r in part:
        why = next((w for b in r.get("books") or [] if (w := gate_ok(str(b)))), None)
        if why:
            held.append(
                {
                    "n": r["n"],
                    "status": "not_checked",
                    "reason": BOOK_NOT_SENT.format(why=why),
                }
            )
        else:
            go.append(r)
    return go, held


def _ask(model, paper, part: list[dict], earlier_id: str, lead: str) -> dict:
    from .steps import paper_block

    books = {str(b) for r in part for b in r.get("books") or []}
    return model.ask(
        step=STEP,
        model=lead,
        system="",
        cached=paper_block(paper),
        prompt=TASK % {"comments": "\n".join(_row(r) for r in part)},
        carries={paper.paper_id, earlier_id} | books,
        max_tokens=MAX_TOKENS,
    )


def check(model, paper, pending: list[dict], earlier_id: str, lead: str) -> list[dict]:
    """Every pending earlier comment's status, in batches of `CHUNK`. A comment whose rule book the gate would refuse, and every
    comment past `aim_round2.MAX_CHECKED`, is "not checked" with the reason and never asked. A batch whose call fails or is refused
    leaves its comments "not checked" with the code; the run goes on with the next batch, unless the code stops every later call."""
    from app import aim_round2

    from .budget import cap
    from .engine import gate_checker

    limit = int(aim_round2.MAX_CHECKED)
    out = [
        {"n": r["n"], "status": "not_checked", "reason": OVER_LIMIT.format(n=limit)}
        for r in pending[limit:]
    ]
    pending, held = _held_back(pending[:limit], gate_checker())
    out += held
    size = cap(CHUNK, "line_chunk")
    stopped = ""
    for part in (pending[i : i + size] for i in range(0, len(pending), size)):
        if stopped:
            out += [
                {
                    "n": r["n"],
                    "status": "not_checked",
                    "reason": NOT_RUN.format(why=stopped),
                }
                for r in part
            ]
            continue
        try:
            got = _ask(model, paper, part, earlier_id, lead)
        except StepFailed as exc:
            code = str(exc).split(":", 1)[-1].strip()[:120]
            out += [
                {
                    "n": r["n"],
                    "status": "not_checked",
                    "reason": NOT_RUN.format(why=code),
                }
                for r in part
            ]
            stopped = code if exc.stops_run else ""
            continue
        answers = {
            a.get("n"): a
            for a in (got or {}).get("checks") or []
            if isinstance(a, dict)
        }
        out += [decide(r, answers.get(r["n"]), paper) for r in part]
    return sorted(out, key=lambda x: x["n"])


def after_run(conn, run_id: str, paper_id: str, model, result) -> dict:
    """The Round 2 step after the general review of `paper_id` ({} for a run that is no Round 2): {"rows": [...]} or {"why": ...}
    when it did not run. Its calls join the run's calls, and the run's cost is read again from the ledger afterwards."""
    from app import aim_review_gate
    from app import aim_round2_store as S

    rec = S.run_record(conn, run_id)
    pending = (
        [r for r in S.rows(conn, run_id) if r["status"] == S.PENDING] if rec else []
    )
    if not pending:
        return {}
    if result.status != "done":
        return {
            "why": S.STOPPED_BEFORE.format(
                why=str(result.stop_reason or result.status).split(":", 1)[0][:80]
            )
        }
    from . import budget, engine
    from .paper import load_paper

    paper = load_paper(conn, paper_id)
    if not paper.pages:
        return {"why": NOT_RUN.format(why="no stored page text")}
    if model is None:  # the Claude API: what is left of the run's own meter
        model = engine.ClaudeModel(
            engine.Meter(
                cap=max(0.0, aim_review_gate.max_usd() - float(result.usd or 0.0))
            )
        )
    meter = getattr(model, "meter", None)
    before = len(getattr(meter, "calls", []) or [])
    with budget.of(model):  # the local model's own sizes, as in the run
        rows = check(
            model, paper, pending, rec["earlier_document_id"], engine._models()[0]
        )
    result.calls += [c.as_dict() for c in (getattr(meter, "calls", []) or [])[before:]]
    if result.usd is not None:
        result.usd = engine._ledger_cost(run_id, result.calls)
    return {"rows": rows}
