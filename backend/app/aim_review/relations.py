"""A4, THE ONE SHARED CHECK OF PHYSICAL RELATIONS BETWEEN VALUES THAT ONE PAPER STATES (6 Dec 2026: a live review found, as an AI
opinion and twice, that a stated differential head with its specific gravity does not give the stated differential pressure; code
can compute it: dP = SG x 1000 kg/m3 x g x H).

Table-driven (`reference/value_relations.json`): each FIELD is read by code from the paper's own rows by its label, each RELATION
names a fixed formula of this module, its inputs and the stated field it is computed against. A value feeds a relation only when
code read it itself from a row of the paper (the paper's own words, so a verified quote by construction) and the paper states it
ONCE (one reading, or the same figure each time it is printed): a label with two values in its row (rated and normal), two
different readings, a value left open (*, TBA, by vendor), a unit code cannot read or a pressure whose gauge or absolute basis does
not fit the formula is NOT computed, and the reason is said. Gauge and absolute pressures are never joined: a difference needs the
same basis on both sides, a ratio of test and design pressure needs both gauge, a pressure computed from a head is a difference
and is set only against a stated pressure with no basis.

THE RESULT IS A CALCULATION BY CODE, NEVER A PASS OR A FAIL: "computed X from the inputs (pages), stated Y (page), difference Z",
with "no tolerance is held". No acceptance tolerance is invented here.

Where it goes (`apply`): on every point whose field names two or more of the relation's fields on one of its pages, a code-note
part "calculation by code [<key>]: <words>" (the key is the same on every point resting on that one calculation: `calc_key`, so
the view can show them as ONE decision); when no point is about it, ONE added point for the engineer (a Question, never sent by
itself: `ENGINEER_QUESTION`) carrying the calculation in its comment and in `code_compare` (result "calculated"). A relation the
paper states at least two values of, but that code could not compute, says why on the points about it. Pure: no model, no
database, no network. General: nothing here names an equipment type, a standard or a paper.
"""

from __future__ import annotations

import json
import logging
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

log = logging.getLogger(__name__)
PATH = Path(__file__).resolve().parent.parent / "reference" / "value_relations.json"

#: Standard gravity and the water density a specific gravity is taken against (the engineering convention, said in the words).
G = 9.80665
WATER = 1000.0
#: The code-note part of a point resting on a calculation (`calc_key` reads its key back).
NOTE = "calculation by code"
NOT_MADE = "calculation by code not made"
NO_TOLERANCE = (
    "No tolerance is held, so this is a calculation by code, not a Pass or a Fail."
)
#: What `code_compare.result` holds for a calculation (never "pass" or "fail": `aim_review_store.shown_label` shows a Question).
CALCULATED = "calculated"
READ_FROM = "the paper's own rows"

_CELLS = re.compile(r"\s{2,}|\t|\s\|\s")
_NUM = r"[-+]?\d+(?:[.,]\d+)?"
_VALUE = re.compile(
    rf"^(?P<v>{_NUM})\s*(?:\(\s*(?P<alt>{_NUM})\s*\))?\s*(?P<unit>[A-Za-z%°º][A-Za-z0-9%°º/.\s]*?)?\s*(?P<rest>(?:[@\[(].*)?)$"
)
#: What may follow a value in its cell: a condition ("@ 170 F") or a note ("[Note 2]", "(Note 2)").
_TRAIL = re.compile(
    r"^(?:@.*|\[[^\]]*\]|\((?:note|ref|see)[^)]*\))?\s*(?:\[[^\]]*\]|\((?:note|ref|see)[^)]*\))?$",
    re.IGNORECASE,
)
_NOTE_CELL = re.compile(
    r"^(?:\[[^\]]*\]|\((?:note|ref|see)[^)]*\)|note\b.*)$", re.IGNORECASE
)


# ------------------------------------------------------------------ units (the app's unit code only)


def _fold(unit: str) -> str:
    return re.sub(r"[\s\u00b0\u00ba]", "", str(unit or "")).lower()


def to_si(value: float, unit: str, quantity: str) -> tuple[float, str | None] | str:
    """(value in SI, "gauge" | "absolute" | None) of `value unit` read as `quantity`, or the reason it cannot be: Pa, m, m3/s, W,
    kg/m3, m/s, a fraction for percent, the number itself for "none". Every conversion is the app's unit code's (`claims`); gauge
    and absolute are KEPT (returned), never converted into each other."""
    from app import claims, power_units

    unit = str(unit or "").strip()
    if quantity == "none":
        return (
            (value, None)
            if unit in ("", "-")
            else "a unit is printed for a value that has none"
        )
    if not unit:
        return "no unit is printed for the value"
    if quantity == "power":
        watts = power_units.in_watts(value, unit)
        return (
            (watts, None)
            if watts is not None
            else f"the unit {unit} is not a power unit code converts"
        )
    if quantity == "percent":
        return (
            (value / 100.0, None)
            if unit == "%"
            else f"the unit {unit} is not a percentage"
        )
    m = claims.normalise(str(value), unit)
    base = claims.normalise(
        "1", _SI[quantity]
    )  # the SI unit through the same unit code: no factor of this module's own
    if (
        m.normalized_value is None
        or m.normalized_unit != base.normalized_unit
        or not base.normalized_value
    ):
        return f"the unit {unit} is not a {quantity} unit code converts"
    return m.normalized_value / base.normalized_value, m.reference


#: The SI unit each quantity is computed in, spelled for the app's unit code.
_SI = {
    "pressure": "Pa",
    "length": "m",
    "flow": "m3/s",
    "density": "kg/m3",
    "velocity": "m/s",
}


def from_si(si: float, unit: str, quantity: str) -> float | None:
    """The SI value `si` written in `unit` (linear units only), or None."""
    one = to_si(1.0, unit, quantity)
    return si / one[0] if isinstance(one, tuple) and one[0] else None


# ------------------------------------------------------------------ the table


@dataclass(frozen=True)
class Field:
    role: str
    quantity: str
    rx: re.Pattern


@dataclass(frozen=True)
class Relation:
    id: str
    title: str
    formula: str
    inputs: tuple  # ((name, (role, ...)), ...)
    stated: str | None


@lru_cache(maxsize=2)
def _table(mtime: float) -> tuple[dict, tuple]:  # noqa: ARG001 - the cache key (re-read when the file changes)
    data = json.loads(PATH.read_text(encoding="utf-8"))
    fields = {
        role: Field(
            role,
            spec["quantity"],
            re.compile(
                r"^(?:\d{1,3}\s+)?(?:" + spec["label"] + r")\b\s*[:=]?", re.IGNORECASE
            ),
        )
        for role, spec in data["fields"].items()
    }
    rels = tuple(
        Relation(
            r["id"],
            r["title"],
            r["formula"],
            tuple((k, tuple(v)) for k, v in r["inputs"].items()),
            r.get("stated"),
        )
        for r in data["relations"]
    )
    for r in rels:
        if r.formula not in FORMULAS or any(
            x not in fields for _, roles in r.inputs for x in roles
        ):
            raise ValueError(f"relation {r.id}: unknown formula or field")
    return fields, rels


def table() -> tuple[dict, tuple]:
    """(fields by role, relations) of `reference/value_relations.json`; ({}, ()) when it cannot be read (the run says so)."""
    try:
        return _table(PATH.stat().st_mtime)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.info("value relations not read (%s)", type(exc).__name__)
        return {}, ()


# ------------------------------------------------------------------ reading the paper's rows


@dataclass(frozen=True)
class Reading:
    role: str
    page: int
    value: float
    printed: str  # the figure as printed
    unit: str
    si: float
    basis: str | None  # "gauge" | "absolute" | None
    row: str  # the row's own words, spacing folded (a quote of the paper)


@dataclass(frozen=True)
class Skip:
    role: str
    page: int
    why: str


def _unit_cell(cell: str) -> str | None:
    """The first unit system of a unit cell with no figure ("bar (psi)" -> "bar", "(USGPM)" -> "USGPM", "kW" -> "kW"), or None
    when the cell is not a unit."""
    from app import claims

    text = cell.strip()
    if not text or re.search(
        r"(?<![A-Za-z])\d", text
    ):  # a figure (the 3 of "m3/h" is part of a unit)
        return None
    inner = re.fullmatch(r"\(\s*([^()]+?)\s*\)", text)
    first = inner.group(1) if inner else re.split(r"\s*\(", text, maxsplit=1)[0].strip()
    first = first.strip()
    if not first:
        return None
    if first == "%" or claims.is_unit(first):
        return first
    return None


def _cell_value(text: str):
    """(printed figure, unit printed in the cell or "", rest, the bracketed second figure or None) of a value cell, or None when the cell does not start with a figure."""
    m = _VALUE.match(text.strip())
    if not m:
        return None
    return m["v"], (m["unit"] or "").strip(), (m["rest"] or "").strip(), m["alt"]


def _read_row(f: Field, page: int, cells: list[str], i: int, after: str, line: str):
    """A Reading of field `f` from the cells after its label (`after`: the label cell's own remainder), or a Skip with the reason."""
    from app import blank_markers, numparse

    tail = ([after] if after else []) + cells[i + 1 :]
    if not tail:
        return Skip(f.role, page, "no value beside the label")
    unit, two_systems = "", False
    if _unit_cell(tail[0]) is not None and _cell_value(tail[0]) is None:
        two_systems = (
            "(" in tail[0].strip()[1:]
        )  # "bar (psi)": the figure's bracket is the second system
        unit, tail = _unit_cell(tail[0]) or "", tail[1:]
    if not tail:
        return Skip(f.role, page, "no value beside the label")
    head = tail[0]
    if blank_markers.value_left_open(head):
        return Skip(f.role, page, "the value is left open")
    got = _cell_value(head)
    if got is None:
        why = (
            "the cell holds more than one value or a form code does not read"
            if re.match(_NUM, head)
            else "no value beside the label"
        )
        return Skip(f.role, page, why)
    printed, cell_unit, rest, alt = got
    if alt and not two_systems:
        return Skip(
            f.role, page, "a second figure in brackets that is not a second unit system"
        )
    if rest and not _TRAIL.match(rest):
        return Skip(f.role, page, "the cell holds more than one value")
    if cell_unit:
        if unit and _fold(cell_unit) != _fold(unit):
            return Skip(f.role, page, "the row prints two different units")
        unit = cell_unit
    nxt = tail[1] if len(tail) > 1 else ""
    if nxt and re.match(_NUM, nxt) and not _NOTE_CELL.match(nxt):
        return Skip(
            f.role,
            page,
            "the row holds more than one value (for example rated and normal)",
        )
    value = numparse.parse_value(printed)
    if value is None:
        return Skip(f.role, page, "the figure cannot be read")
    si = to_si(value, unit, f.quantity)
    if isinstance(si, str):
        return Skip(f.role, page, si)
    return Reading(
        f.role, page, value, printed, unit, si[0], si[1], " ".join(line.split())
    )


def read(
    pages: dict[int, str], fields: dict
) -> tuple[dict[str, list[Reading]], dict[str, list[Skip]]]:
    """Every reading and every skip of each field, page by page and row by row (a row is a line; cells are two or more spaces
    apart). A field's label must START a cell (`Field.rx`): a qualified label is another field."""
    got: dict[str, list[Reading]] = {}
    skipped: dict[str, list[Skip]] = {}
    for page in sorted(pages):
        for line in str(pages[page] or "").splitlines():
            cells = [c.strip() for c in _CELLS.split(line.strip()) if c.strip()]
            for i, cell in enumerate(cells):
                for f in fields.values():
                    m = f.rx.match(cell)
                    if not m:
                        continue
                    r = _read_row(f, page, cells, i, cell[m.end() :].strip(), line)
                    (got if isinstance(r, Reading) else skipped).setdefault(
                        f.role, []
                    ).append(r)
    return got, skipped


def once(readings: list[Reading]) -> Reading | str:
    """The field's one value: one reading, or the same figure and unit each time it is printed; else the reason."""
    if not readings:
        return "not stated"
    first = readings[0]
    if all(
        r.printed == first.printed and _fold(r.unit) == _fold(first.unit)
        for r in readings
    ):
        return first
    return "stated with different values in more than one place"


# ------------------------------------------------------------------ the formulas (SI in, SI out)


def _rho(r: Reading) -> float:
    return r.si * WATER if r.role == "specific_gravity" else r.si


FORMULAS = {
    "rho_g_h": lambda x: _rho(x["rho"]) * G * x["head"].si,
    "difference": lambda x: x["high"].si - x["low"].si,
    "rho_g_q_h": lambda x: _rho(x["rho"]) * G * x["flow"].si * x["head"].si,
    "rho_g_q_h_eta": lambda x: (
        _rho(x["rho"]) * G * x["flow"].si * x["head"].si / x["eta"].si
    ),
    "q_over_area": lambda x: x["flow"].si / (math.pi * x["diameter"].si ** 2 / 4.0),
    "ratio": lambda x: x["num"].si / x["den"].si,
}
#: How each formula is written for a person (SI symbols; the figures and pages follow).
_SHOWN = {
    "rho_g_h": "rho x g x H",
    "difference": "discharge - suction",
    "rho_g_q_h": "rho x g x Q x H",
    "rho_g_q_h_eta": "rho x g x Q x H / efficiency",
    "q_over_area": "Q / (pi x D2 / 4)",
    "ratio": "test / design",
}


def _basis_problem(
    rel: Relation, x: dict[str, Reading], stated: Reading | None
) -> str | None:
    """Why the gauge or absolute basis of the pressures does not fit this formula, or None. Never joined, never guessed."""
    if rel.formula == "difference":
        a, b = x["high"].basis, x["low"].basis
        if a is None or b is None:
            return "a pressure does not state gauge or absolute"
        if a != b:
            return "one pressure is gauge and the other absolute"
    if rel.formula == "ratio" and (
        x["num"].basis != "gauge" or x["den"].basis != "gauge"
    ):
        return "the test and design pressures are not both stated as gauge"
    if (
        stated is not None
        and stated.role == "differential_pressure"
        and stated.basis is not None
    ):
        return "the stated differential pressure is marked gauge or absolute (a difference has no basis)"
    return None


# ------------------------------------------------------------------ the result


@dataclass
class Result:
    relation: Relation
    key: str
    inputs: dict[str, Reading] = field(default_factory=dict)
    stated: Reading | None = None
    computed: float | None = None  # in the stated unit (or the ratio)
    unit: str = ""
    why_not: str = ""  # the reason it was not computed
    page: int = 0  # the one page every input and the stated value are read from

    @property
    def roles(self) -> set[str]:
        return {r.role for r in self.inputs.values()} | (
            {self.stated.role} if self.stated else set()
        )

    @property
    def pages(self) -> set[int]:
        return {self.page}


def _n(v: float) -> str:
    """A figure for a person: 3 significant digits, no exponent ("7.45", "0.15", "1250")."""
    if v == 0 or not math.isfinite(v):
        return "0"
    digits = max(0, 2 - math.floor(math.log10(abs(v))))
    return (
        f"{round(v, digits):.{digits}f}".rstrip("0").rstrip(".")
        if digits
        else f"{round(v):.0f}"
    )


def _input_words(r: Reading) -> str:
    unit = (
        f" {r.unit}" if r.unit else ""
    )  # a gauge or absolute basis is part of the unit as printed ("bar g", "psia")
    return f"{r.role.replace('_', ' ')} {r.printed}{unit} (page {r.page})"


def words(res: Result) -> str:
    """The calculation in plain words, with no ";" (a code note is split on it): inputs with pages, computed, stated, difference."""
    rel = res.relation
    given = ", ".join(_input_words(r) for _, r in sorted(res.inputs.items()))
    rho = (
        " (rho = specific gravity x 1000 kg/m3, g = 9.80665 m/s2)"
        if any(r.role == "specific_gravity" for r in res.inputs.values())
        else " (g = 9.80665 m/s2)"
        if "g" in _SHOWN[rel.formula]
        else ""
    )
    unit = f" {res.unit}" if res.unit else ""
    head = f"Calculation by code, {rel.title}: {_SHOWN[rel.formula]}{rho} from {given} gives {_n(res.computed)}{unit}"
    if res.stated is None:
        return f"{head}. No tolerance is held, so this is a calculation by code, not a Pass or a Fail."
    diff = res.stated.value - res.computed
    share = (
        f" ({_n(abs(diff) / abs(res.computed) * 100)} % of the computed value)"
        if res.computed
        else ""
    )
    return (
        f"{head}. The paper states {res.stated.printed}{unit} (page {res.stated.page}). Difference {_n(diff)}{unit}{share}. "
        + NO_TOLERANCE
    )


def _key(
    rel: Relation, x: dict[str, Reading], stated: Reading | None, page: int
) -> str:
    parts = [f"{r.role}@{r.page}" for _, r in sorted(x.items())] + (
        [f"{stated.role}@{stated.page}"] if stated else []
    )
    return f"{rel.id}:" + ("+".join(parts) or f"page@{page}")


def compute(pages: dict[int, str]) -> list[Result]:
    """Every relation one PAGE states at least two values of: computed (`Result.computed`) or with the reason it was not
    (`Result.why_not`). Only values code read once from that page's own rows (`read`, `once`): every input and the stated value
    come from the same page, so two items on two pages (or a driver's section on another page) are never mixed."""
    fields, rels = table()
    if not rels:
        return []
    got_all, skipped_all = read(pages, fields)
    out: list[Result] = []
    for page in sorted(pages):
        got = {k: [r for r in v if r.page == page] for k, v in got_all.items()}
        skipped = {k: [r for r in v if r.page == page] for k, v in skipped_all.items()}
        got = {k: v for k, v in got.items() if v}
        skipped = {k: v for k, v in skipped.items() if v}
        out += [
            r
            for rel in rels
            if (r := _compute_one(rel, page, got, skipped, fields)) is not None
        ]
    return out


def _compute_one(
    rel: Relation,
    page: int,
    got: dict[str, list[Reading]],
    skipped: dict[str, list[Skip]],
    fields: dict,
) -> Result | None:
    """One relation on one page: the result, or None when the page states at most one of its values."""
    chosen: dict[str, Reading] = {}
    missing: list[str] = []
    present = 0
    for name, roles in rel.inputs:
        pick = None
        why = ""
        for role in roles:
            one = once(got.get(role, []))
            if isinstance(one, Reading):
                pick = one
                break
            if got.get(role) or skipped.get(role):
                why = one if got.get(role) else skipped[role][0].why
        if pick is None:
            missing.append(
                f"{' or '.join(r.replace('_', ' ') for r in roles)}: {why or f'not stated on page {page}'}"
            )
            present += 1 if why else 0
        else:
            chosen[name] = pick
            present += 1
    stated = None
    if rel.stated:
        one = once(got.get(rel.stated, []))
        if isinstance(one, Reading):
            stated, present = one, present + 1
        elif got.get(rel.stated) or skipped.get(rel.stated):
            why = one if got.get(rel.stated) else skipped[rel.stated][0].why
            missing.append(f"{rel.stated.replace('_', ' ')}: {why}")
            present += 1
        else:
            return None  # the page does not state the value this relation is computed against: nothing to say
    if present < 2:
        return (
            None  # the page states at most one value of this relation: nothing to say
        )
    res = Result(rel, _key(rel, chosen, stated, page), chosen, stated, page=page)
    if missing:
        res.why_not = "; ".join(missing)
        return res
    problem = _basis_problem(rel, chosen, stated)
    if problem:
        res.why_not = problem
        return res
    try:
        si = FORMULAS[rel.formula](chosen)
    except ZeroDivisionError:
        res.why_not = "an input is zero"
        return res
    if stated is None:
        res.computed, res.unit = si, ""
    else:
        fields_ = fields[stated.role]
        value = (
            from_si(si, stated.unit, fields_.quantity)
            if fields_.quantity != "none"
            else si
        )
        if value is None:
            res.why_not = f"the stated unit {stated.unit} cannot be converted"
            return res
        res.computed, res.unit = value, stated.unit
    return res


# ------------------------------------------------------------------ onto the points


def compare_of(res: Result) -> dict:
    """The `code_compare` of a calculation: result "calculated", never "pass" or "fail"."""
    return {
        "result": CALCULATED,
        "relation": res.relation.id,
        "key": res.key,
        "computed": [round(res.computed, 6), res.unit],
        "stated": [res.stated.value, res.stated.unit, res.stated.page]
        if res.stated
        else None,
        "difference": round(res.stated.value - res.computed, 6) if res.stated else None,
        "inputs": [
            {"field": r.role, "value": r.value, "unit": r.unit, "page": r.page}
            for _, r in sorted(res.inputs.items())
        ],
        "tolerance": None,
        "read_from": READ_FROM,
        "why": words(res),
    }


def calc_key(code_note) -> str | None:
    """The key of the calculation a point rests on ("calculation by code [<key>]: ..."), or None: two points with the same key rest
    on ONE calculation by code (the view may show them as one decision)."""
    for part in str(code_note or "").split(";"):
        m = re.match(r"\s*" + re.escape(NOTE) + r" \[([^\]]+)\]:", part)
        if m:
            return m.group(1)
    return None


def _names(text: str, fields: dict) -> set[str]:
    """The fields a point's field text names: each part (split at "/", ",", "&", " and ") that IS a field's label, whole."""
    out = set()
    for part in re.split(
        r"\s*(?:/|,|&|\band\b|\bvs\.?\b|\bversus\b)\s*",
        str(text or ""),
        flags=re.IGNORECASE,
    ):
        part = part.strip(" :.-")
        for f in fields.values():
            m = f.rx.match(part)
            if m and not part[m.end() :].strip(" :.-()"):
                out.add(f.role)
    return out


def _about(d: dict, res: Result, fields: dict) -> bool:
    """A point rests on this calculation: it is on one of its pages and its field names two or more of its fields."""
    if d.get("page") not in res.pages:
        return False
    return len(_names(str(d.get("field") or ""), fields) & res.roles) >= 2


def _note_key(d: dict) -> str:
    return "code" if "code" in d or "code_note" not in d else "code_note"


def _add_note(d: dict, part: str) -> None:
    k = _note_key(d)
    if part not in str(d.get(k) or ""):
        d[k] = "; ".join(x for x in (str(d.get(k) or ""), part) if x)


def line_of(res: Result) -> dict:
    """The point added for a calculation no point is about: a Question for the engineer (never sent by itself)."""
    from . import ENGINEER_QUESTION

    where = res.stated or next(iter(res.inputs.values()))
    return {
        "item_id": f"R-{res.relation.id}",
        "finding_no": 1,
        "label": "Question",
        "field": res.relation.title,
        "page": where.page,
        "quote": where.row,
        "comment": words(res),
        "standard": "",
        "clause": "",
        "source": "not from a held standard",
        "topic": res.relation.title,
        "code": f"{ENGINEER_QUESTION}; {NOTE} [{res.key}]: {words(res)}",
        "numbers": None,
        "code_compare": compare_of(res),
        "deferred": False,
        "ask": "",
    }


def apply(decided: list[dict], pages: dict[int, str]) -> dict[str, int]:
    """Put each relation's result on the points about it, or add one point for it (`line_of`); a relation code could not compute
    says why on the points about it. Returns counts {"calculations", "points_noted", "points_added", "not_made"}."""
    fields, _ = table()
    counts = {"calculations": 0, "points_noted": 0, "points_added": 0, "not_made": 0}
    for res in compute(pages):
        about = [d for d in decided if not _decided(d) and _about(d, res, fields)]
        if res.computed is None:
            counts["not_made"] += 1
            for d in about:
                _add_note(
                    d,
                    f"{NOT_MADE} [{res.key}]: {res.relation.title}, {_plain(res.why_not)}",
                )
            continue
        counts["calculations"] += 1
        part = f"{NOTE} [{res.key}]: {words(res)}"
        for d in about:
            _add_note(d, part)
        counts["points_noted"] += len(about)
        if not about:
            decided.append(line_of(res))
            counts["points_added"] += 1
    return counts


def _decided(d: dict) -> bool:
    """A point code already decided (a Pass or Fail it compared): its own comparison stands, no calculation is added to it."""
    cmp_ = d.get("code_compare")
    return isinstance(cmp_, dict) and str(cmp_.get("result") or "") in (
        "pass",
        "fail",
        CALCULATED,
    )


def _plain(text: str) -> str:
    return str(text or "").replace(";", ",")
