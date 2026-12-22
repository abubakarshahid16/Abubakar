"""The merge passes of a general review's comments that run after the checklist-item and finding merges (`aim_review_view`): the same
PLACE (one field on the same page) sent under several rules, the editor's (S5) GROUPS, and (only in a run that recorded the marker
`SAME_ISSUE` when it started) a Question and an AI opinion raising the SAME ISSUE. All are lossless (`_same_point`: every rule's
own words, every page, every quote), per kind (a Not met / Fail never joins a Question, nor two compare kinds), and NO CHAIN (a comment
whose lines sit in different places or groups stays as it is). Pure code on the points of a run: no model, no call."""

from __future__ import annotations

import re
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar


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


def same_place(comments: list[dict], by_n: dict, keep_asks: bool = False) -> list[dict]:
    """The same point sent under several rules (the repeats a strict judge marks WEAK): comments whose lines ALL speak about ONE field
    on the SAME page become one comment that keeps every line's own words and lists every rule. With `keep_asks` (a marked run) the
    comment names its lead line, so the card and the contractor copy carry every line's own ask, not the first one only."""
    lead = _with_lead if keep_asks else None
    return _merge(comments, by_n, place_key, _by_place, lead)


def _with_lead(members: list[dict]) -> dict:
    from . import aim_review_view as V

    return {**V._same_point(members, keep_order=True), "joined_lead": members[0]["n"]}


def same_group(comments: list[dict], by_n: dict) -> list[dict]:
    """The comments the editor (S5) grouped as ONE point: those whose lines ALL carry the same group mark and the same kind."""
    return _merge(comments, by_n, group_key, lead_first)


# ---- THE EDITOR'S GROUPS HONOURED (2 Dec 2026, measured on 18 stored runs: 69 groups the editor judged ONE point were sent as two or
# more comments, because the item key holds the editor's mark only behind update 7b, so one item's comment kept lines of several
# groups and `same_group` could never join them). Only in a run that recorded `PER_ISSUE` when it started (`by_editor`, from
# `aim_review_signed_groups`): every key holds the mark (`editor_mark`), and the confirmations get the same join (`editor_groups`).
# Every other run, signed or not, is grouped exactly as before. Lossless: each line keeps its own words; distinct points stay apart.
_BY_EDITOR: ContextVar[bool] = ContextVar("aim_review_by_editor", default=False)


@contextmanager
def by_editor(on: bool):
    token = _BY_EDITOR.set(bool(on))
    try:
        yield
    finally:
        _BY_EDITOR.reset(token)


def editor_mark(p: dict) -> int | None:
    """The editor's group mark for the merge keys: in a `by_editor` grouping the line's own mark; else update 7b's (`group_mark`)."""
    from .aim_review.updates import group_mark

    if not _BY_EDITOR.get():
        return group_mark(p)
    mark = p.get("same_point_as")
    return mark if isinstance(mark, int) and not isinstance(mark, bool) else None


def editor_groups(comments: list[dict], by_n: dict) -> list[dict]:
    """The confirmations in a `by_editor` grouping: the editor's groups joined (`same_group`); else unchanged."""
    return same_group(comments, by_n) if _BY_EDITOR.get() else comments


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
_UNIT_WORD = re.compile(r"\s*([^\s\d.,;:()]{1,12})")
_ACTIONS = (
    ("inform", r"confirm|verify|clarify|state|indicate|specify|provide|submit|advise|explain|justify|show|identify|demonstrate"),
    ("change", r"revise|correct|change|update|amend|increase|reduce|replace|modify|add|remove|delete|align|select|upgrade"),
)  # fmt: skip


#: The comment rules a review records WHEN IT STARTS from the second reviewer's faults of 2 Dec 2026: the same-issue grouping, then ONE
#: accept/reject line per issue (`per_issue`), and on a paper the COMPANY issued its own wording (`paper_issuer`). A run with the earlier
#: marker (or none) keeps its comments and their words exactly as before, signed or not.
PER_ISSUE = "same-issue-2"


def clause_merge_for(run: dict | None) -> bool:
    """Does this run get the same-issue merge? Only by the marker it recorded when it started, never by a date."""
    return str((run or {}).get("grouping_version") or "") in (SAME_ISSUE, PER_ISSUE)


def per_issue_for(run: dict | None) -> bool:
    """Does this run get one accept/reject line per issue, and the company's wording on a company-issued paper? Only by its marker."""
    return str((run or {}).get("grouping_version") or "") == PER_ISSUE


# ---- ONE ACCEPT/REJECT LINE PER ISSUE (second reviewer, 2 Dec 2026: a comment that says "... Also: ..." bundled several issues under
# one decision). A grouped comment whose lines ask DIFFERENT things is cut into one comment per distinct ask (the lead's first; a line
# with the lead's ask, or none, stays with the lead). Each part is its own row with its own decision; the parts of one group stay side
# by side and carry `issue_group` ({"n", "index", "of"}: the group's first line, the part's place, how many parts) so the page and the
# file show them grouped for reading. Lossless: every line is in exactly one part (page = database = rows holds).


def _part_of(members: list[dict]) -> dict:
    from . import aim_review_view as V

    if len(members) == 1:
        m = members[0]
        return {
            **m,
            "lines": [m["n"]],
            "pages": [m["page"]] if m.get("page") is not None else [],
        }
    return {**V._same_point(members, keep_order=True), "joined_lead": members[0]["n"]}


def _issues(c: dict, by_n: dict) -> list[dict]:
    """The comment `c` as one comment per distinct ask; [c] when it asks one thing."""
    from .aim_review_card import _ask_of

    lines = c.get("lines") or [c["n"]]
    if c.get("joined_lead") is None or len(lines) < 2:
        return [c]
    members = [by_n[n] for n in lines if n in by_n]
    lead = next((m for m in members if m["n"] == c["joined_lead"]), members[0])
    first = _ask_of(lead).strip()
    parts: dict[str, list[dict]] = {first: [lead]}
    for m in members:
        if m is not lead:
            parts.setdefault(_ask_of(m).strip() or first, []).append(m)
    return [c] if len(parts) < 2 else [_part_of(ms) for ms in parts.values()]


def per_issue(comments: list[dict], by_n: dict, grouped: list[dict]) -> list[dict]:
    """Every comment of `comments` that bundles several asks, cut into one comment per ask (`_issues`), and every comment marked with
    the reading group it belongs to: a comment of `grouped` (the same run grouped WITHOUT the cut) whose lines it shares. Parts of one
    group are put side by side, in the group's place."""
    cut = [part for c in comments for part in _issues(c, by_n)]
    group_of = {
        n: g for g in grouped if len(g.get("lines") or []) > 1 for n in g["lines"]
    }
    members: dict[int, list[dict]] = {}
    for c in cut:
        g = group_of.get((c.get("lines") or [c["n"]])[0])
        if g is not None and set(c.get("lines") or [c["n"]]) < set(g["lines"]):
            members.setdefault(g["n"], []).append(c)
    for n, parts in members.items():
        for i, c in enumerate(sorted(parts, key=lambda p: p["n"]), 1):
            c["issue_group"] = {"n": n, "index": i, "of": len(parts)}
    return sorted(
        cut,
        key=lambda c: (
            (c.get("issue_group") or {}).get("n", c["n"]),
            (c.get("issue_group") or {}).get("index", 0),
        ),
    )


def substance(p: dict) -> tuple[frozenset, frozenset, frozenset, frozenset]:
    """What a line says beyond its place, from its field and its own words (the book's name and clause taken out): the equipment tags,
    the numbers, the units and the actions it asks. Two lines join only when all four are the same."""
    from . import claims, numparse

    text = f"{p.get('field') or ''} {p.get('comment') or ''}"
    for name in (p.get("standard"), p.get("clause")):
        text = text.replace(str(name), " ") if name else text
    values, units = set(), set()
    for n in numparse.find_numbers(text):  # the app's one number reader
        values.add(numparse.canonical(n))
        after = _UNIT_WORD.match(text, n.end)
        word = (after.group(1) if after else "").strip()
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
    merged = same_group(same_place(comments, by_n, keep_asks=by_clause), by_n)
    return (
        same_field(repeated(same_issue(merged, by_n), by_n), by_n)
        if by_clause
        else merged
    )


# ---- the same POINT raised again (Milestone 2, measured on the scored sheets, 2 Dec 2026) -----------------------------------------
# What the repeats on a sheet actually are (independent count over 21 scored sheets, 91 repeated rows): the same field raised under
# several rules across the same places, and a general row restating a specific one. Neither shares a clause, so `same_issue` never
# saw them. One more pass, LOSSLESS (every line keeps its own words, page, quote, rule and ask), both only in a marked run:
#   (a pass joining comments on the same places under DIFFERENT rules was measured and dropped: it joined different obligations);
#   * `repeated`: a comment that adds NOTHING to a lead comment on the same fields (its tags, values and units all already in the lead,
#     the same label family, an overlapping page, and the same ask in other words) joins that lead. Matched to the lead directly,
#     never through a chain. A Fail, a Not met and anything code compared never joins.

_WORD = re.compile(r"[a-z][a-z0-9]+")
_STOP = frozenset(
    [
        "the",
        "a",
        "an",
        "and",
        "or",
        "of",
        "to",
        "in",
        "on",
        "for",
        "is",
        "are",
        "be",
        "by",
        "with",
        "as",
        "at",
        "this",
        "that",
        "from",
        "it",
        "its",
        "not",
        "no",
        "shall",
        "should",
    ]
)
REPEAT_SIMILARITY = 0.45  # the asks must say the same thing in other words (bag-of-words cosine; tuned on the scored valve sheets)
ALSO_REPEATED = "Also raised in other words"


def _places(c: dict, by_n: dict) -> frozenset | None:
    from . import aim_review_view as V

    out = set()
    for n in c["lines"]:
        p = by_n[n]
        if _key_of(p, ()) is None or p.get("compare_result") in _COMPARED:
            return None  # a Fail, a Not met or a number code compared stays as it is
        out.add((V._field_key(p.get("field")), p.get("page")))
    return frozenset(out)


def _bag(text: str) -> dict[str, int]:
    bag: dict[str, int] = {}
    for w in _WORD.findall(text.lower()):
        if w not in _STOP:
            bag[w] = bag.get(w, 0) + 1
    return bag


def similarity(a: str, b: str) -> float:
    """Bag-of-words cosine of two asks (0..1)."""
    x, y = _bag(a), _bag(b)
    dot = sum(v * y.get(k, 0) for k, v in x.items())
    norm = (sum(v * v for v in x.values()) * sum(v * v for v in y.values())) ** 0.5
    return dot / norm if norm else 0.0


def _profile(c: dict, by_n: dict) -> dict | None:
    from .aim_review_store import (
        asks,
    )  # a calculation flag asks like a Question (review B of #2334)

    places = _places(c, by_n)
    if not places:
        return None
    lines = [by_n[n] for n in c["lines"]]
    tags, values, units, acts = set(), set(), set(), set()
    for p in lines:
        t, v, u, a = substance(p)
        tags |= t
        values |= v
        units |= u
        acts |= a
    return {
        "fields": frozenset(f for f, _ in places),
        "pages": frozenset(pg for _, pg in places if isinstance(pg, int)),
        "family": frozenset("question" if asks(p.get("shown_label")) else "finding" for p in lines),
        "tags": tags, "acts": acts, "values": values, "units": units,
        "text": " ".join(str(p.get("comment") or "") for p in lines),
    }  # fmt: skip


def adds_nothing(lead: dict, other: dict) -> bool:
    """Does `other` repeat `lead` without adding anything (no new tag, value or unit; same fields; an overlapping page or neither
    has one; the same label family; the same ask in other words)?"""
    if lead["fields"] != other["fields"] or lead["family"] != other["family"]:
        return False
    if lead["pages"] and other["pages"] and not (lead["pages"] & other["pages"]):
        return False
    if not (
        other["tags"] <= lead["tags"]
        and other["values"] <= lead["values"]
        and other["units"] <= lead["units"]
        and other["acts"] <= lead["acts"]
    ):
        return False
    return similarity(lead["text"], other["text"]) >= REPEAT_SIMILARITY


def repeated(comments: list[dict], by_n: dict) -> list[dict]:
    """A comment that adds nothing to an earlier, fuller one on the same fields joins it (`joined`): the lead keeps its words and the
    repeat's own words, page, quote and rule follow. Each repeat is matched to its lead DIRECTLY (no chain); the lead is the comment
    that carries the most (tags + values), the earlier on a tie."""
    profiles = {id(c): _profile(c, by_n) for c in comments}
    order = sorted(comments, key=lambda c: (-(len((profiles[id(c)] or {}).get("tags", ())) + len((profiles[id(c)] or {}).get("values", ()))), c["n"]))  # fmt: skip
    leads: list[dict] = []
    joins: dict[int, list[dict]] = {}
    for c in order:
        me = profiles[id(c)]
        lead = next(
            (
                x
                for x in leads
                if me and profiles[id(x)] and adds_nothing(profiles[id(x)], me)
            ),
            None,
        )
        if lead is None:
            leads.append(c)
        else:
            joins.setdefault(id(lead), []).append(c)
    out = []
    for c in leads:
        extra = joins.get(id(c))
        if not extra:
            out.append(c)
            continue
        members = [by_n[n] for n in c["lines"]] + [
            by_n[n] for e in extra for n in e["lines"]
        ]
        merged = joined_repeat(members, len(c["lines"]))
        out.append(merged)
    return sorted(out, key=lambda g: g["n"])


def joined_repeat(members: list[dict], lead_lines: int) -> dict:
    """The lead comment's lines first, then the repeats' (lossless `_same_point`); the comment text says which words were repeated."""
    from . import aim_review_view as V

    out = V._same_point(members, keep_order=True)
    lead, others = members[:lead_lines], members[lead_lines:]
    out["comment"] = (
        "\n".join(str(m.get("comment") or "") for m in lead)
        + f"\n{ALSO_REPEATED}: "
        + "; ".join(V._member(m) for m in others)
    )
    out["joined_lead"] = lead[0]["n"]
    return out


# ---- ONE CARD PER FIELD (owner, 2 Dec 2026: "group comments on the same field or item into one card with sub-points (each rule,
# value and request kept), instead of separate rows. Nothing removed.") Marked runs only. Comments whose lines ALL speak about ONE
# field, with one shown label, become one card; each former comment is a numbered sub-point with its own rule, page, words, quote,
# value and ask. A Fail, a Not met and anything code compared keep their own row (a verified number stands alone).

FIELD_CARD = "points about this field"


def _field_card_key(c: dict, by_n: dict) -> tuple | None:
    """The card a comment belongs to: its LEAD line's field (folded), its shown label and compare kind. None when any of its lines is
    a Fail, a Not met, code compared or in an editor's group, or the lead has no field."""
    from . import aim_review_view as V

    lines = [by_n[n] for n in c["lines"]]
    if any(
        _key_of(p, ()) is None
        or p.get("compare_result") in _COMPARED
        or V.editor_group(p)
        for p in lines
    ):
        return None
    lead = lead_first(lines)[0]
    field = V._field_key(lead.get("field"))
    labels = {(p.get("shown_label"), p.get("compare_kind") or "") for p in lines}
    return (field, *labels.pop()) if field and len(labels) == 1 else None


def field_card(parts: list[list[dict]]) -> dict:
    """One card for several comments on one field: the first comment's lines lead; every sub-point keeps its own words (lossless)."""
    from . import aim_review_view as V

    members = [m for part in parts for m in part]
    out = V._same_point(members, keep_order=True)
    subs = [
        f"{i}. " + "; ".join(V._member(m) for m in part)
        for i, part in enumerate(parts, 1)
    ]  # each rule, value, ask
    out["comment"] = f"{len(parts)} {FIELD_CARD}:\n" + "\n".join(subs)
    out["joined_lead"] = members[0]["n"]
    out["field_card"] = len(parts)
    return out


def same_field(comments: list[dict], by_n: dict) -> list[dict]:
    """Comments on one field with one label: one card with a numbered sub-point per comment (`field_card`); others unchanged."""
    groups: dict[tuple, list[dict]] = {}
    out = []
    for c in comments:
        key = _field_card_key(c, by_n)
        (groups.setdefault(key, []) if key else out).append(c)
    for cs in groups.values():
        if len(cs) == 1:
            out.append(cs[0])
            continue
        parts = [
            lead_first([by_n[n] for n in c["lines"]])
            for c in sorted(cs, key=lambda c: c["n"])
        ]
        out.append(field_card(parts))
    return sorted(out, key=lambda g: g["n"])
