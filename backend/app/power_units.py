"""Power in watts, for a power code COMPUTES (the value relations of the general review, `aim_review.relations`).

`claims` is the app's unit home and deliberately leaves W, kW and MW unconverted (`claims._UNCONVERTED_UNITS` does not list them,
`normalise` returns them unchanged), so no comparison of a paper value with a rule's limit ever converts a power; that stays as it
is. A relation that computes a power (flow x head x density x g) needs the stated power on the same scale: only the exact SI
prefixes of the watt, read through `claims`' own unit spelling fold. Horsepower is not one (mechanical and metric horsepower
differ, and no choice is guessed)."""

from __future__ import annotations

from . import claims

#: The SI prefixes of the watt, exact by definition.
_WATTS = {"w": 1.0, "kw": 1000.0, "mw": 1_000_000.0}


def in_watts(value: float, unit_str: str | None) -> float | None:
    """`value` in watts when `unit_str` is W, kW or MW (any case or spacing, as `claims` folds a unit); None for any other unit."""
    factor = _WATTS.get(claims._fold_unit(unit_str or ""))
    return None if factor is None else value * factor
