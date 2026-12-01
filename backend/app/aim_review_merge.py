"""The merge passes of a general review's comments that run after the checklist-item and finding merges (`aim_review_view`): the same
PLACE (one field on the same page) sent under several rules, the editor's (S5) GROUPS, and (only in a run that recorded the marker
`SAME_ISSUE` when it started) a Question and an AI opinion raising the SAME ISSUE. All are lossless (`_same_point`: every rule's
own words, every page, every quote), per kind (a Not met / Fail never joins a Question, nor two compare kinds), and NO CHAIN (a comment
whose lines sit in different places or groups stays as it is). Pure code on the points of a run: no model, no call."""

from __future__ import annotations

import re
from collections.abc import Callable


def _key_of(p: dict, extra) -> tuple | None:
    """The merge key of one sent line: its shown label, compare kind and provisional kind with `extra`; None for a Not met or a Fail."""
    from . import aim_review_view as V

    shown = str(p.get("shown_label") or "").lower()
    if (
        p.get("label") == "Not met"
        or "not met" in shown
        or "fail" in shown
        or extra is None
    ):
        return None
    return (
        p["shown_label"],
        p.get("compare_kind") or "",
        V._provisional_kind(p.get("code_note")),
        *extra,
    )


def place_key(p: dict) -> tuple | None:
    """The PLACE a sent line speaks about: its field (folded) and its page; None without either."""
    from . import aim_review_view as V

    field, page = V._field_key(p.get("field")), p.get("page")
    extra = (
        (field, page, V.editor_group(p)) if field and isinstance(page, int) else None
    )
    return _key_of(
        p, extra
    )  # the editor's group too: two points it kept apart never join at one place


def group_key(p: dict) -> tuple | None:
    """The editor's GROUP of a sent line (`same_point_as`, the group's first line number); None without a mark."""
    group = p.get("same_point_as")
    return _key_of(p, (group,) if isinstance(group, int) else None)


#: Words of approval: a member that says the value is fine is put AFTER the members that raise a concern (an engineer reads the concern
#: first, and a strict reader does not drop the whole merged comment for one approving sentence).
_APPROVAL = re.compile(
    r"\b(acceptable|consistent|complies|compliant|satisfied|no action|adequate|is fine|are fine)\b",
    re.IGNORECASE,
)


def lead_first(members: list[dict]) -> list[dict]:
    """The members of a merged group, the concern first (the judge's "concern"), a member whose own words approve something after
    those that do not; line order inside each step. Nothing is dropped or rewritten."""
    return sorted(
        members,
        key=lambda m: (
            bool(_APPROVAL.search(str(m.get("comment") or ""))),
            m.get("ask") != "concern",
            m["n"],
        ),
    )


def _merge(
    comments: list[dict],
    by_n: dict,
    key: Callable[[dict], tuple | None],
    order: Callable[[list], list],
    compose: Callable[[list], dict] | None = None,
) -> list[dict]:
    from . import aim_review_view as V

    groups: dict[tuple, list[dict]] = {}
    out = []
    for c in comments:
        keys = {key(by_n[n]) for n in c["lines"]}
        if len(keys) == 1 and None not in keys:
            groups.setdefault(keys.pop(), []).append(c)
        else:
            out.append(c)
    for cs in groups.values():
        if len(cs) == 1:
            out.append(cs[0])
            continue
        members = order([by_n[n] for c in cs for n in c["lines"]])
        out.append(
            compose(members) if compose else V._same_point(members, keep_order=True)
        )
    return sorted(out, key=lambda g: g["n"])


def _by_place(members: list[dict]) -> list[dict]:
    return sorted(members, key=lambda m: (m["page"] is None, m["page"] or 0, m["n"]))


def same_place(comments: list[dict], by_n: dict) -> list[dict]:
    """The same point sent under several rules (the repeats a strict judge marks WEAK): comments whose lines ALL speak about ONE field
    on the SAME page become one comment that keeps every line's own words and lists every rule."""
    return _merge(comments, by_n, place_key, _by_place)


def same_group(comments: list[dict], by_n: dict) -> list[dict]:
    """The comments the editor (S5) grouped as ONE point: those whose lines ALL carry the same group mark and the same kind."""
    return _merge(comments, by_n, group_key, lead_first)


# ---- the SAME ISSUE raised twice at one clause, page and quoted place (Milestone 2; owner direction, 2 Dec 2026) ----------------------

#: The grouping a review records WHEN IT STARTS (`aim_review_store.start_run`, column `grouping_version`). Only a run that carries this
#: marker gets the same-issue merge; a run without it (every run made before) is grouped exactly as before, and so is its signed sheet.
SAME_ISSUE = "same-issue-1"
#: Only these may join: a Question and an AI opinion. A Not met, a Fail and anything code compared (a verified number) stay their own.
_CLAUSE_LABELS = ("Question", "AI opinion")
_COMPARED = ("pass", "fail")
#: The words that join the other lines' own words to the lead finding in the merged comment.
ALSO_RAISED = "Also raised about the same clause, page and quoted words"
#: An equipment tag ("PSV-901A", "99-HX-9001"), a number with the word after it, and the action a line asks of the contractor.
_TAG = re.compile(r"\b(?:\d{1,3}-)?[A-Z]{1,5}-?\d{2,6}[A-Z]?\b")
_NUMBER = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)?)\s*([^\s\d.,;:()]{1,12})?")
_ACTIONS = (
    ("inform", r"confirm|verify|clarify|state|indicate|specify|provide|submit|advise|explain|justify|show|identify|demonstrate"),
    ("change", r"revise|correct|change|update|amend|increase|reduce|replace|modify|add|remove|delete|align|select|upgrade"),
)  # fmt: skip


def clause_merge_for(run: dict | None) -> bool:
    """Does this run get the same-issue merge? Only by the marker it recorded when it started, never by a date."""
    return str((run or {}).get("grouping_version") or "") == SAME_ISSUE


def substance(p: dict) -> tuple[frozenset, frozenset, frozenset, frozenset]:
    """What a line says beyond its place, from its field and its own words (the book's name and clause taken out): the equipment tags,
    the numbers, the units and the actions it asks. Two lines join only when all four are the same."""
    from . import claims

    text = f"{p.get('field') or ''} {p.get('comment') or ''}"
    for name in (p.get("standard"), p.get("clause")):
        text = text.replace(str(name), " ") if name else text
    values, units = set(), set()
    for m in _NUMBER.finditer(text):
        values.add(m.group(1).replace(",", "."))
        word = (m.group(2) or "").strip()
        if word and claims.is_unit(word):
            units.add(word.lower())
    low = text.lower()
    acts = {k for k, rx in _ACTIONS if re.search(rf"\b(?:{rx})\w*", low)}
    return (
        frozenset(_TAG.findall(text)),
        frozenset(values),
        frozenset(units),
        frozenset(acts),
    )


def issue_key(p: dict) -> tuple | None:
    """The ISSUE a sent Question or AI opinion raises: one checklist item (the requirement), one clause of one book, one page, one
    verified specific quote, one field, the same compare kind, the judge's same numbers and the same `substance` (tags, values, units,
    actions). None for any other label, a Not met, a Fail, a line code compared, or a line missing any of these."""
    from . import aim_review_view as V

    if (
        p.get("label") == "Not met"
        or p.get("shown_label") not in _CLAUSE_LABELS
        or p.get("compare_result") in _COMPARED
    ):
        return None
    standard, clause = V._field_key(p.get("standard")), V._field_key(p.get("clause"))
    quote = "" if p.get("quote_unverified") else V._field_key(p.get("quote"))
    page, item = p.get("page"), str(p.get("item_id") or "")
    if not (
        standard
        and clause
        and quote
        and item
        and isinstance(page, int)
        and V._specific(quote)
    ):
        return None  # fmt: skip
    nums = p.get("numbers") if isinstance(p.get("numbers"), dict) else {}
    values = tuple(str(nums.get(x) or "").strip().lower()
                   for x in ("paper_value", "paper_unit", "operator", "rule_value", "rule_unit"))  # fmt: skip
    return ("issue", item, standard, clause, page, quote, V._field_key(p.get("field")), p.get("compare_kind") or "", values,
            V._provisional_kind(p.get("code_note")), V.editor_group(p), substance(p))  # fmt: skip


def _opinion_first(members: list[dict]) -> list[dict]:
    """The AI opinion leads (it carries the finding); the Questions follow in the concern-first order of `lead_first`."""
    return sorted(
        lead_first(members), key=lambda m: m.get("shown_label") != "AI opinion"
    )


def joined(members: list[dict]) -> dict:
    """ONE comment for the lines of one issue, LOSSLESS (`_same_point`): the lead finding's words, then every other line's field, page,
    rule, own words and quote. `joined_lead` names the lead line, so the card (`aim_review_card.card`) and the contractor copy carry the
    lead's words AND each other line's own ask. The same for any order the members come in."""
    from . import aim_review_view as V

    ordered = _opinion_first(members)
    lead, others = ordered[0], ordered[1:]
    out = V._same_point(ordered, keep_order=True)
    out["comment"] = f"{lead['comment']}\n{ALSO_RAISED}: " + "; ".join(
        V._member(m) for m in others
    )
    out["joined_lead"] = lead["n"]
    return out


def same_issue(comments: list[dict], by_n: dict) -> list[dict]:
    """A Question and an AI opinion raising the SAME issue (`issue_key`) become one comment (`joined`); no chain, like the passes above."""
    return _merge(comments, by_n, issue_key, _opinion_first, joined)


def after_finding(
    comments: list[dict], by_n: dict, by_clause: bool = False
) -> list[dict]:
    """The passes after the finding merge, in order: the same place, the editor's groups, then (a run with the marker) the same issue."""
    merged = same_group(same_place(comments, by_n), by_n)
    return same_issue(merged, by_n) if by_clause else merged
