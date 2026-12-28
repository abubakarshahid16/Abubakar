"""THE NUMBERS A QUERY REPLY COMPARES, WORKED OUT AGAIN BY CODE (goal 17: a company engineer's evaluation compares the value the
design allows with the value the contractor needs, and the difference must be right).

The reply prompt (`answer._QUERY_REPLY_LEAD`) asks the AI to put each comparison on its own line:

    Numbers compared: 3200 mm (free height on the drawing) against 3650 mm (vendor equipment height); difference 450 mm.

Code reads each such line and works the difference out again exactly (`chat_calc_check`, the same exact arithmetic and unit table as
Chat: rational numbers from the digits written, exact unit definitions, a unit with two meanings never guessed). The AI's words are
never changed and code NEVER says anything about the figures themselves (it checks the subtraction, not where the figures come
from): every label already on the line, the sentence check's included, stays exactly as it is and keeps its hold. Code only appends
its own arithmetic part (#2294 review A):
  * "(difference worked out by code)" when code gets the AI's difference (either order, as a positive or a signed value);
  * "(difference does not match: code gets N unit - to be checked)" when it does not: the reply is then held at approval like every
    other "to be checked" label until the engineer corrects it;
  * "(difference not checked by code: <reason>)" when code cannot work it out (a unit it holds no exact conversion for, ...).
A line that does not follow the form is left as it is (counted as not read in the log). Text handling on this computer only.
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

_VALUE = r"[-+]?\d[\d,]*(?:\.\d+)?"
_UNIT = r"[^\s()\[\];,]+"
LINE = re.compile(
    rf"(?im)^(?P<head>[ \t>*_-]*Numbers compared:\s*)(?P<a>{_VALUE})\s*(?P<ua>{_UNIT})\s*\((?P<wa>[^)\n]*)\)\s*against\s*"
    rf"(?P<b>{_VALUE})\s*(?P<ub>{_UNIT})\s*\((?P<wb>[^)\n]*)\)\s*[;,]\s*difference\s*(?:of\s*)?(?P<d>{_VALUE})\s*(?P<ud>[^\s()\[\];,.]*)"
    r"(?P<tail>[^\n]*)$"
)
CHECKED = "(difference worked out by code)"
MISMATCH = "(difference does not match: code gets {value} {unit} - to be checked)"
NOT_CHECKED = "(difference not checked by code: {reason})"
#: Said beside the reply when a difference does not match (the reply is held at approval by its "to be checked" label).
MISMATCH_MARK = "A difference written in this reply does not match code's arithmetic (labelled “difference does not match”)."
#: Code's own arithmetic labels only (an older wording included), removed when a line is labelled afresh; no other label is touched.
_LABELS = re.compile(r"[ \t]?\(difference (?:checked by code|worked out by code|does not match:[^)]*|not checked by code:[^)]*)\)")
#: Those of them that hold nothing: code got the same difference, or could not work it out.
WORKED_OUT = re.compile(r"\(difference (?:checked by code|worked out by code|not checked by code:[^)]*)\)")


def _num(text: str) -> str:
    return text.replace(",", "")


def _item(first: tuple[str, str], second: tuple[str, str], result: tuple[str, str]) -> dict:
    return {"label": "difference", "op": "difference", "assumed": [],
            "inputs": [{"name": "a", "value": _num(first[0]), "unit": first[1]}, {"name": "b", "value": _num(second[0]), "unit": second[1]}],
            "result": {"value": _num(result[0]), "unit": result[1]}}  # fmt: skip


def judge(a: tuple[str, str], b: tuple[str, str], d: tuple[str, str]) -> tuple[str, str]:
    """("agree" | "differ" | "not_checked", the label to add). Agrees when either order (b - a, a - b) gives the stated difference."""
    from .chat_calc_check import check_item

    unit = d[1] or a[1]
    records = [check_item(_item(x, y, (d[0], unit))) for x, y in ((b, a), (a, b))]
    if any(r["state"] == "agree" for r in records):
        return "agree", CHECKED
    differ = [r for r in records if r["state"] == "differ"]
    if differ:
        best = min(differ, key=lambda r: r["code_value"].startswith("-"))  # the positive difference, when there is one
        return "differ", MISMATCH.format(value=best["code_value"], unit=best["code_unit"] or unit)
    return "not_checked", NOT_CHECKED.format(reason=records[0]["reason"] or "code could not work it out")


def check(answer: str) -> tuple[str, dict[str, int]]:
    """(the reply with each "Numbers compared:" line labelled, counts by state). A line already labelled is labelled afresh."""
    counts = {"agree": 0, "differ": 0, "not_checked": 0}

    def one(m: re.Match) -> str:
        tail = _LABELS.sub("", m.group("tail")).rstrip()  # only code's own earlier part; every other label stays as it is
        try:
            state, label = judge((m.group("a"), m.group("ua")), (m.group("b"), m.group("ub")), (m.group("d"), m.group("ud")))
        except Exception as exc:  # noqa: BLE001 - a line code cannot read keeps its words, labelled as not checked
            log.info("technical query: a compared difference was not worked out (%s)", type(exc).__name__)
            state, label = "not_checked", NOT_CHECKED.format(reason="code could not read it")
        counts[state] += 1
        body = m.group(0)[: m.start("tail") - m.start(0)]
        return f"{body}{tail} {label}"

    return LINE.sub(one, answer or ""), counts


def marks(counts: dict[str, int]) -> list[str]:
    return [MISMATCH_MARK] if counts.get("differ") else []
