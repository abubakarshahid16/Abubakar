"""ONE COMMENT PER FINDING, EVERY BASIS KEPT, and ONE CARD FOR THE VALUES THE VENDOR LEFT BLANK (builder's comment-by-comment read of a
live datasheet review, 6 Dec 2026: W27, five findings said twice; W28, thirteen "value left blank, please state it" Questions).

  * `RULE_ONE_FINDING`: comments whose lines all speak about ONE field and quote the SAME stated value become one comment. One field
    is the SAME folded field name once a unit at its end, bracketed or not, is set aside (`field_of`; "(barg)" goes, "(P-101A)" stays);
    never one name inside another ("minimum design temperature" is not "design temperature"). The lines must also stand on the same page, unless the value carries
    a number (a generic cell such as "see note 4", "TBA" or "Later" on two pages is two findings). The line with the strongest class
    leads (`aim_review_card.SEVERITIES`; on a tie a held rule book before engineering knowledge, then the AI opinion as in
    `aim_review_merge.joined`); every other line follows with its own words, page, quote and basis, so the card's "Rule says" names
    every basis and its "We ask" every ask.
  * `RULE_BLANK_CARD`: the comments whose lines are all Questions on a value the vendor left open (the run's own deferred flag, ask
    "open") become one card that lists each field with its page; every line keeps its own words in the comment, and the card says
    that an edited text may cover fewer fields than its count. Above `CARD_FIELDS_AT_MOST` fields, one card per page.

Only a Question or an AI opinion that code compared nothing on may join: a Not met, a Fail or a Pass by code, a provisional figure and
a line code tried to compare stay their own comment, so nothing is weakened and no label changes (each point keeps its own on "All
points"). Lines join as one finding only with the editor's (S5) same mark, no mark included. The parts the second reviewer's cut
(`aim_review_merge.per_issue`: one decision per distinct ask) set apart never join as one finding; a part whose lines are all values
left blank may join the card of blanks, which asks one thing only (the parts left are counted again). Lossless: every sent line stays
in exactly one comment (page = database = rows).

WORDING. A comment whose lines make one finding or one card is worded from its lines alone (`recompose`), whichever pass grouped them.
Applied only under the card rules a review takes (`aim_review_signoff.card_rules`): a review SIGNED before them keeps its comments
and its file byte for byte. A review NOT signed yet takes them as it takes every other card rule: a group an engineer decided before
this update keeps its lines and its decision (it is never joined to another), but its words may change (an accepted pair said "the
same point at 1 more place", or three blank Questions accepted together, read as these rules word them). A group decided under
these rules keeps its words: it is made again from its lines (`_decided`). Pure code on the points of a run: no model, no call.
"""

from __future__ import annotations

import re

from .aim_review_card import (
    CLAUSE_SOURCES,
    KNOWLEDGE,
    OWN_WORDS,
    RULE_BLANK_CARD,
    RULE_ONE_FINDING,
    SEVERITIES,
    place_text,
    point_severity,
    stake_of,
)

#: The comment kinds this module makes, under `MARK`: one finding with every basis, or the card of blanks.
MARK = "one_finding"
BASES, BLANKS = "bases", "blanks"
_LABELS = ("Question", "AI opinion")
#: Before the other lines of one finding in the comment.
ALSO_BASES = "Also raised about the same field and value"
BLANK_TITLE = "Values left blank or to be confirmed"
#: The first words of the blank card's comment and of its ask ("We ask"), then each field with its page.
BLANK_HEAD = "{n} values are left blank or marked to be confirmed on the paper; each line's own words follow."
BLANK_ASK = "Please state each value the paper leaves blank or marks to be confirmed:"
#: Said on the card (the page and the Comments sheet, team copy): one decision covers every field listed.
EDITED_NOTE = "Edited text may cover fewer fields than the count: check that an edit still lists every field."
#: A card of blanks lists at most this many fields; above it, one card per page (a field's lowest page).
CARD_FIELDS_AT_MOST = 15


def _lines(c: dict) -> list[int]:
    return list(c.get("lines") or [c["n"]])


def _plain(p: dict) -> bool:
    """A Question or an AI opinion (stored and shown) that code compared nothing on and that holds no provisional figure."""
    from .aim_review_view import _provisional_kind

    return (
        p.get("label") in _LABELS
        and p.get("shown_label") in _LABELS
        and not p.get("compare_kind")
        and not p.get("compared")
        and p.get("compare_result") not in ("pass", "fail")
        and not _provisional_kind(p.get("code_note"))
    )


def blank(p: dict) -> bool:
    """A Question on a value the vendor left open: the run's own deferred flag and the recorded ask "open"."""
    return (
        _plain(p)
        and p.get("label") == "Question"
        and p.get("ask") == "open"
        and bool(p.get("deferred"))
    )


def _value(p: dict) -> str:
    from .aim_review_view import _field_key

    return _field_key(place_text(p))


#: A bracket at the end of a field name ("Design pressure (barg)", "Rated flow [m3/h]"); its words are in the group "unit".
_END_BRACKET = re.compile(r"\s*[\(\[](?P<unit>[^\(\)\[\]]*)[\)\]]\s*$")


def field_of(p: dict) -> str:
    """The field a line speaks about, folded: its name without a bracket at its end that holds only a unit ("(barg)", "[m3/h]"; a
    bracket holding a tag or a sheet stays: "(P-101A)" is another item) and without a unit word at its end ("Design pressure barg";
    a unit after a number stays: "at 38 C" names another quantity). No containment: "minimum design temperature" is never "design
    temperature", nor "suction flange rating" "flange rating"."""
    from . import claims
    from .aim_review_view import _field_key

    name = str(p.get("field") or "")
    while (end := _END_BRACKET.search(name)) and claims.is_unit(
        end.group("unit").strip()
    ):
        name = name[: end.start()]
    words = _field_key(name).split()
    if len(words) > 1 and claims.is_unit(words[-1]) and not words[-2][:1].isdigit():
        words = words[:-1]
    return " ".join(words)


def one_finding(members: list[dict]) -> bool:
    """Do these lines make ONE finding: plain lines, ONE field (`field_of`), one stated value, the editor's same mark (no mark is a
    mark too), and the same page unless the value carries a number (a generic cell, "see note 4", "TBA", "Later", on two pages is
    not one finding)?"""
    values = {_value(m) for m in members}
    fields = {field_of(m) for m in members}
    pages = {m.get("page") for m in members}
    one_place = len(pages) == 1 and None not in pages
    return (
        all(map(_plain, members))
        and len(values) == 1
        and "" not in values
        and len(fields) == 1
        and "" not in fields
        and len({m.get("same_point_as") for m in members}) == 1
        and (one_place or _measured(members[0]))
    )


def _measured(p: dict) -> bool:
    """Does the stated value carry a number with its unit (the app's unit reader, `aim_review_card.stake_of`; "see note 4" does not)?"""
    return stake_of(None, "", place_text(p), None)


def _basis(m: dict) -> str:
    from .aim_review_view import _member

    return _member(m) + ("" if m.get("source") in CLAUSE_SOURCES else f" [{KNOWLEDGE}]")


def _bases(members: list[dict], rules: tuple[str, ...]) -> dict:
    """ONE comment for the lines of one finding: the strongest first, then every other line's own words and basis."""
    from .aim_review_view import _same_point

    # the strongest class first; on a tie a held rule book before engineering knowledge, then the AI opinion (the same-issue order)
    ordered = sorted(
        members,
        key=lambda m: (
            SEVERITIES.index(point_severity(m, rules)),
            m.get("source") not in CLAUSE_SOURCES,
            m.get("shown_label") != "AI opinion",
            m["n"],
        ),
    )
    lead, others = ordered[0], ordered[1:]
    out = _same_point(ordered, keep_order=True)
    out["comment"] = f"{lead['comment']}\n{ALSO_BASES}: " + "; ".join(
        map(_basis, others)
    )
    return {**out, "joined_lead": lead["n"], MARK: BASES}


def _pages(pages: list) -> str:
    got = sorted({p for p in pages if p is not None})
    if not got:
        return "no page"
    return ("page " if len(got) == 1 else "pages ") + ", ".join(map(str, got))


def _fields(members: list[dict]) -> dict[str, list]:
    """{field as named: the pages of its lines}, in the members' order."""
    fields: dict[str, list] = {}
    for m in members:
        fields.setdefault(m.get("field") or "no field", []).append(m.get("page"))
    return fields


def _blank_card(members: list[dict]) -> dict:
    """ONE card for the values the vendor left open: each field with its pages in the ask, each line's own words in the comment."""
    from .aim_review_view import _same_point

    ordered = sorted(members, key=lambda m: (m["page"] is None, m["page"] or 0, m["n"]))
    fields = _fields(ordered)
    out = _same_point(ordered, keep_order=True)
    head = f"{BLANK_HEAD.format(n=len(fields))} {EDITED_NOTE}"
    out["comment"] = (
        head + "\n" + "\n".join(f"{i}. {_basis(m)}" for i, m in enumerate(ordered, 1))
    )
    ask = (
        BLANK_ASK
        + " "
        + "; ".join(f"{f} ({_pages(p)})" for f, p in fields.items())
        + "."
    )
    return {
        **out,
        "joined_lead": ordered[0]["n"],
        MARK: BLANKS,
        OWN_WORDS: {"title": BLANK_TITLE, "we_ask": ask},
    }


def recompose(members: list[dict], rules: tuple[str, ...]) -> dict | None:
    """THE comment these lines make under the rules, from the lines alone (so a decided group keeps its words), or None when they make
    neither a blank card nor one finding (then the comment stays as it is)."""
    if len(members) < 2:
        return None
    if RULE_BLANK_CARD in rules and all(map(blank, members)):
        return _blank_card(members)
    if RULE_ONE_FINDING in rules and one_finding(members):
        return _bases(members, rules)
    return None


def _join(comments: list[dict], by_n: dict, fits) -> list[list[dict]]:
    """The comments in groups: each joins the first group it `fits` with (checked against the whole group, never a chain)."""
    groups: list[list[dict]] = []
    for c in sorted(comments, key=lambda c: c["n"]):
        mine = [by_n[n] for n in _lines(c)]
        home = next(
            (g for g in groups if fits([by_n[n] for x in g for n in _lines(x)], mine)),
            None,
        )
        (home.append(c) if home is not None else groups.append([c]))
    return groups


def _same_finding(old: list[dict], new: list[dict]) -> bool:
    return one_finding(old + new)


def _all_blank(old: list[dict], new: list[dict]) -> bool:
    return all(map(blank, old + new))


def _composed(group: list[dict], by_n: dict, rules: tuple[str, ...]) -> list[dict]:
    """The one comment a group's lines make (`recompose`), else the group's comments unchanged (never a line lost). One part of a cut
    group, worded again, stays in its reading group."""
    got = recompose([by_n[n] for c in group for n in _lines(c)], rules)
    return [_as_part(got, group)] if got is not None else group


def _as_part(got: dict, inside: list[dict]) -> dict:
    """`got` keeps the reading group (`issue_group`) of the one comment it is made from."""
    mark = inside[0].get("issue_group") if len(inside) == 1 else None
    return {**got, "issue_group": mark} if mark else got


#: The passes, in order: (card rule, which lines join, whether a part of a cut group may join). The second reviewer's cut
#: (`aim_review_merge.per_issue`, one decision per distinct ask) stands for one finding; a card of blanks asks one thing only.
_PASSES = (
    (RULE_ONE_FINDING, _same_finding, False),
    (RULE_BLANK_CARD, _all_blank, True),
)


def apply(
    comments: list[dict], by_n: dict, rules: tuple[str, ...], decided=()
) -> list[dict]:
    """The comments with one comment per finding (`RULE_ONE_FINDING`) and one card for the blanks (`RULE_BLANK_CARD`), under the card
    `rules` a review takes; unchanged without them. Every comment whose lines make one finding or one card is worded by `recompose`
    (from its lines alone). `decided`: the line groups an engineer decided (`aim_review_signed_groups`): such a group is made again
    from its lines whatever an earlier pass rebuilt or cut (`_decided`), and a comment that shares a line with one is never joined to
    another. The parts of one cut group (`issue_group`) keep their reading group, counted again (`_parts_again`)."""
    if RULE_ONE_FINDING not in rules and RULE_BLANK_CARD not in rules:
        return comments
    held = [set(d) for d in decided]
    comments = _decided(comments, by_n, rules, held)
    fixed = [c for c in comments if any(set(_lines(c)) & d for d in held)]
    groups = [[c] for c in comments if not any(c is f for f in fixed)]
    for rule, fits, parts in _PASSES:
        if rule in rules:
            groups = _regroup(groups, by_n, rules, fits, parts)
    groups = [part for g in groups for part in _per_page(g, by_n)]
    out = [c for g in groups for c in _composed(g, by_n, rules)]
    return _parts_again(out + [x for c in fixed for x in _composed([c], by_n, rules)])


def _per_page(group: list[dict], by_n: dict) -> list[list[dict]]:
    """A card of blanks that would list more than `CARD_FIELDS_AT_MOST` fields, as one card per page (a comment goes with its lowest
    page; no page last); any other group as it is."""
    members = [by_n[n] for c in group for n in _lines(c)]
    if (
        len(group) < 2
        or not all(map(blank, members))
        or len(_fields(members)) <= CARD_FIELDS_AT_MOST
    ):
        return [group]
    pages: dict = {}
    for c in group:
        got = [
            by_n[n].get("page") for n in _lines(c) if by_n[n].get("page") is not None
        ]
        pages.setdefault(min(got) if got else None, []).append(c)
    return [pages[k] for k in sorted(pages, key=lambda p: (p is None, p or 0))]


def _decided(comments: list[dict], by_n: dict, rules, held: list[set]) -> list[dict]:
    """Each decided group whose lines make one finding or one card, made again from its lines (`recompose`), whatever earlier pass
    rebuilt or cut it: the comments inside it become one comment again, worded by these rules (a group decided under them keeps the
    words it was decided with; one decided before this update keeps its lines and decision, its words as these rules give them)."""
    out = list(comments)
    for d in held:
        inside = [c for c in out if set(_lines(c)) <= d]
        got = recompose([by_n[n] for n in sorted(d) if n in by_n], rules)
        if got is not None and {n for c in inside for n in _lines(c)} == d:
            out = [c for c in out if not any(c is x for x in inside)] + [
                _as_part(got, inside)
            ]
    return out


def _regroup(
    groups: list[list[dict]], by_n: dict, rules, fits, parts: bool
) -> list[list[dict]]:
    """One pass: the comment of each group joins others by `fits`; a comment whose lines do not fit alone stays alone, and so does a
    part of a cut group unless the pass lets `parts` join."""
    comments = [c for g in groups for c in _composed(g, by_n, rules)]
    ok = [
        (parts or not c.get("issue_group")) and fits([], [by_n[n] for n in _lines(c)])
        for c in comments
    ]
    alone = [[c] for c, f in zip(comments, ok, strict=True) if not f]
    return alone + _join(
        [c for c, f in zip(comments, ok, strict=True) if f], by_n, fits
    )


def _parts_again(comments: list[dict]) -> list[dict]:
    """The parts of one cut group (`aim_review_merge.per_issue`) still standing, numbered again ({"n", "index", "of"}); a part left
    alone is a plain comment. In the page's order: the parts of one group side by side, in the group's place."""
    parts: dict[int, list[dict]] = {}
    for c in comments:
        if c.get("issue_group"):
            parts.setdefault(c["issue_group"]["n"], []).append(c)
    again: dict[int, dict | None] = {}
    for n, cs in parts.items():
        for i, c in enumerate(sorted(cs, key=lambda p: p["n"]), 1):
            again[id(c)] = {"n": n, "index": i, "of": len(cs)} if len(cs) > 1 else None
    out = [_numbered(c, again[id(c)]) if id(c) in again else c for c in comments]
    return sorted(out, key=_order)


def _numbered(c: dict, mark: dict | None) -> dict:
    if mark is None:
        return {k: v for k, v in c.items() if k != "issue_group"}
    return c if c["issue_group"] == mark else {**c, "issue_group": mark}


def _order(c: dict) -> tuple[int, int]:
    """`aim_review_merge.per_issue`'s order: a part in its group's place, by its index; any other comment by its number."""
    mark = c.get("issue_group") or {}
    return mark.get("n", c["n"]), mark.get("index", 0)
