"""THE FOCUSED REVIEW'S BASIS AND COVERAGE CHECKS (8 Dec 2026, first live measurement of `focused`: rows whose only basis was a
company standard of a family neither the paper nor its contract cites; a checking engineer that answered in a few hundred
tokens). Code only checks and asks; it never writes a finding.

  * REFERENCE-PRACTICE BASIS (`book_owner`: a book marked "other_owner"): a comment whose ONLY basis is such a book is flagged in
    its team note (`REFERENCE_ONLY`; on a must fix also `ON_MUST_FIX`), and, when a governing rule is held, the resolution is
    asked to re-base it on the governing clause (`rebase_requests`: a "fix basis" challenge made by code). An accepted re-base is
    applied only when the new basis is a governing rule of this run (`apply_rebase`). A reference-practice book given as
    "see_also" beside a governing basis is said in the team note only.
  * THE CHECKING ENGINEER'S SWEEP: every generic check (`focused_prompts.GENERIC_CHECKS`) must be reported as covered, added or
    not applicable (`coverage_of`); a check it does not report is a failed step in the run record (`record_coverage`), and the
    coverage itself is kept in the run record as ids only (never in a CRS).
No model, no network, no document text in a note or a log.
"""

from __future__ import annotations

import re

from . import focused_prompts as FP

REFERENCE_ONLY = "basis is reference practice only"
ON_MUST_FIX = "on a must fix"
REBASED = "re-based on a governing rule"
SEE_ALSO = "see also (reference practice only)"
#: The reason of a re-base request made by code (no AI words).
REBASE_REASON = "the only basis is a book marked reference practice only: re-base it on a governing clause if one is held"
COVERAGE_STEP = "aim_check_coverage"
STATUSES = ("covered", "added", "not applicable")
_ID = re.compile(r"^[WE]\d{3}$")


def _alias_of(basis: dict, m: dict) -> str:
    rule = m["items"].get(basis.get("rule") or "")
    if rule is not None:
        return str(rule.get("book") or "")
    return str(basis.get("book") or "") if basis.get("book") in m["shown"] else ""


def reference_book(alias: str, m: dict) -> bool:
    return bool((m["books"].get(alias) or {}).get("other_owner"))


def reference_only(c: dict, m: dict) -> bool:
    """The comment's ONLY basis is a book marked reference practice only."""
    return reference_book(_alias_of(c["basis"], m), m)


def governing_rules(m: dict) -> dict[str, dict]:
    """The held rules of this run whose book is not marked reference practice only."""
    return {
        i: it
        for i, it in m["items"].items()
        if it.get("book") and not reference_book(str(it["book"]), m)
    }


def rebase_requests(comments: list[dict], m: dict) -> list[dict]:
    """A "fix basis" challenge by code for each live comment whose only basis is a reference-practice book, when a governing rule
    is held (none held: nothing to ask; the line is flagged)."""
    if not governing_rules(m):
        return []
    return [
        {"id": c["id"], "action": "fix basis", "basis": {}, "merge_with": "", "reason": REBASE_REASON, "by_code": True}
        for c in comments
        if not c["off"] and reference_only(c, m)
    ]  # fmt: skip


def apply_rebase(c: dict, d: dict | None, m: dict) -> None:
    """An accepted re-base whose new basis is a governing rule of this run; anything else changes nothing (the flag stays)."""
    basis = (d or {}).get("basis") if isinstance((d or {}).get("basis"), dict) else {}
    rule = str(basis.get("rule") or "")
    if (d or {}).get("decision") == "accept" and rule in governing_rules(m):
        old = _alias_of(c["basis"], m)
        c["basis"] = {
            "type": "held rule",
            "rule": rule,
            "book": "",
            "clause": "",
            "see_also": old,
        }
        c["notes"].append(REBASED)


def notes_of(c: dict, m: dict) -> list[str]:
    """The team-note flags of a comment's basis (ids and fixed words only)."""
    if reference_only(c, m):
        return [
            REFERENCE_ONLY
            + (f" ({ON_MUST_FIX})" if c["severity"] == "must fix" else "")
        ]
    see = str(c["basis"].get("see_also") or "")
    if see and reference_book(see, m):
        return [f"{SEE_ALSO}: {see}"]
    return []


def rebase_block(challenges: list[dict], m: dict, rules_text) -> str:
    """The resolution's re-base instruction with the governing rules, when code asked for a re-base; else ""."""
    if not any(ch.get("by_code") for ch in challenges):
        return ""
    return FP.REBASE % {"rules": rules_text({**m, "items": governing_rules(m)})}


# ------------------------------------------------------------------ the checking engineer's sweep


def generic_text() -> str:
    return "\n".join(f"{k}: {words}" for k, words in FP.GENERIC_CHECKS)


def coverage_of(out, seen: dict[str, str]) -> None:
    """The coverage rows of one checking-engineer answer into `seen` ({check id: "status by id"}; ids and fixed words only)."""
    rows = out.get("coverage") if isinstance(out, dict) else None
    known = {k for k, _w in FP.GENERIC_CHECKS}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        k, status = (
            str(row.get("check") or "").strip().upper(),
            str(row.get("status") or "").strip().lower(),
        )
        by = str(row.get("by") or "").strip()
        if (
            k in known
            and status in STATUSES
            and (seen.get(k, "").startswith("not applicable") or k not in seen)
        ):
            seen[k] = status + (f" by {by}" if _ID.match(by) else "")


_REPORTED = re.compile(r"(?:^|; )(K\d+) (?:covered|added|not applicable)\b")


def reported(calls) -> dict | None:
    """{"always_items": generic checks the checking engineer reported, "always_of": generic checks asked} from a run's calls (the
    coverage row `record_coverage` writes: ids and fixed words only); None for a run with no such row (a run of the judge, or one
    stopped before the check). The screen and the team file read it: the focused review's generic checks are "the items every
    review checks besides the checklist" (8 Dec 2026: they read only the judge's always-items, so every focused run said 0)."""
    rows = [c for c in calls if isinstance(c, dict) and c.get("step") == COVERAGE_STEP and c.get("ok") is not False] if isinstance(calls, list) else []  # fmt: skip
    if not rows:
        return None
    known = {k for k, _w in FP.GENERIC_CHECKS}
    got = {k for r in rows for k in _REPORTED.findall(str(r.get("note") or "")) if k in known}  # fmt: skip
    return {"always_items": len(got), "always_of": len(known)}


def record_coverage(meter, seen: dict[str, str]) -> list[str]:
    """The coverage in the run record (one row of the run's calls, ids only) and, for each generic check not reported, a failed
    step. Returns the missing check ids."""
    from . import faults
    from .engine import CallRecord

    missing = [k for k, _w in FP.GENERIC_CHECKS if k not in seen]
    note = "; ".join(f"{k} {seen[k]}" for k, _w in FP.GENERIC_CHECKS if k in seen)
    meter.calls.append(
        CallRecord(
            step=COVERAGE_STEP,
            model="code",
            prompt_chars=0,
            code="coverage",
            note=note or "none",
        )
    )
    if missing:
        faults.record(
            COVERAGE_STEP,
            "checking engineer's sweep",
            f"{len(missing)} generic checks not reported: {', '.join(missing)}",
        )
    return missing
