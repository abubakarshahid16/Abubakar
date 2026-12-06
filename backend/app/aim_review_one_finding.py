"""ONE COMMENT PER FINDING, EVERY BASIS KEPT, and ONE CARD FOR THE VALUES THE VENDOR LEFT BLANK (builder's comment-by-comment read of a
live datasheet review, 6 Dec 2026: W27, five findings said twice; W28, thirteen "value left blank, please state it" Questions).

  * `RULE_ONE_FINDING`: comments whose lines all speak about ONE field (the same folded field, or one field's words inside the
    other's) and quote the SAME stated value become one comment. The line with the strongest class leads
    (`aim_review_card.SEVERITIES`; on a tie a held rule book before engineering knowledge, then the AI opinion as in
    `aim_review_merge.joined`); every other line follows with its own words, page, quote and basis (the held book and clause, or
    engineering knowledge), so the card's "Rule says" names every basis and its "We ask" every ask.
  * `RULE_BLANK_CARD`: the comments whose lines are all Questions on a value the vendor left open (the run's own deferred flag, ask
    "open") become one card that lists each field with its page; every line keeps its own words in the comment.

Only a Question or an AI opinion that code compared nothing on may join: a Not met, a Fail or a Pass by code, a provisional figure and
a line code tried to compare stay their own comment, so nothing is weakened and no label changes (each point keeps its own on "All
points"). Two lines the editor (S5) judged different points never join one finding. NO CHAIN: every member's field must sit inside
the group's widest field. A comment whose lines make one finding or one card is worded from its lines alone (`recompose`), whichever
pass grouped them, so the same lines always read the same. A comment an engineer has decided keeps its lines (it is never joined with
another) and is made again from them, so a decision never changes its words. The parts the second reviewer's cut
(`aim_review_merge.per_issue`: one decision per distinct ask) set apart never join as one finding; a part whose lines are all values
left blank may join the card of blanks, which asks one thing only (the parts left are counted again). Lossless: every sent line stays in exactly one
comment (page = database = rows). Applied only under the card rules a review takes (`aim_review_signoff.card_rules`): a review signed
before them keeps its comments and its file byte for byte. Pure code on the points of a run: no model, no call.
"""

from __future__ import annotations

from .aim_review_card import (
    CLAUSE_SOURCES,
    KNOWLEDGE,
    OWN_WORDS,
    RULE_BLANK_CARD,
    RULE_ONE_FINDING,
    SEVERITIES,
    place_text,
    point_severity,
)

#: The comment kinds this module makes (`MARK`): `aim_review_merge.per_issue` never cuts one into its asks.
MARK = "one_finding"
BASES, BLANKS = "bases", "blanks"
_LABELS = ("Question", "AI opinion")
#: Before the other lines of one finding in the comment.
ALSO_BASES = "Also raised about the same field and value"
BLANK_TITLE = "Values left blank or to be confirmed"
#: The first words of the blank card's comment and of its ask ("We ask"), then each field with its page.
BLANK_HEAD = "{n} values are left blank or marked to be confirmed on the paper; each line's own words follow."
BLANK_ASK = "Please state each value the paper leaves blank or marks to be confirmed:"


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


def _words(p: dict) -> frozenset[str]:
    from .aim_review_view import _field_key

    return frozenset(_field_key(p.get("field")).split())


def _one_field(members: list[dict]) -> bool:
    """Every member's field lies inside the widest one (equal, or one field's words inside the other's, the smaller of two words or
    more): one field, never a chain of different ones."""
    sets = {_words(m) for m in members}
    if not all(sets):
        return False
    widest = max(sets, key=len)
    return all(s <= widest for s in sets) and (
        len(sets) == 1 or min(map(len, sets)) >= 2
    )


def one_finding(members: list[dict]) -> bool:
    """Do these lines make ONE finding: plain lines, one stated value, one field, at most one editor's group?"""
    marks = {m.get("same_point_as") for m in members} - {None}
    values = {_value(m) for m in members}
    return (
        all(map(_plain, members))
        and len(values) == 1
        and "" not in values
        and len(marks) <= 1
        and _one_field(members)
    )


def _basis(m: dict) -> str:
    from .aim_review_view import _member

    return _member(m) + ("" if m.get("source") in CLAUSE_SOURCES else f" [{KNOWLEDGE}]")


def _bases(members: list[dict], rules: tuple[str, ...]) -> dict:
    """ONE comment for the lines of one finding: the strongest first, then every other line's own words and basis."""
    from .aim_review_view import _same_point

    ordered = sorted(
        members,
        key=lambda m: (
            SEVERITIES.index(point_severity(m, rules)),
            m.get("source")
            not in CLAUSE_SOURCES,  # a held rule book before engineering knowledge
            m.get("shown_label")
            != "AI opinion",  # then the same-issue order: the AI opinion carries the finding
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


def _blank_card(members: list[dict]) -> dict:
    """ONE card for the values the vendor left open: each field with its pages in the ask, each line's own words in the comment."""
    from .aim_review_view import _same_point

    ordered = sorted(members, key=lambda m: (m["page"] is None, m["page"] or 0, m["n"]))
    fields: dict[str, list] = {}
    for m in ordered:
        fields.setdefault(m.get("field") or "no field", []).append(m.get("page"))
    out = _same_point(ordered, keep_order=True)
    head = BLANK_HEAD.format(n=len(fields))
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
    out = [c for g in groups for c in _composed(g, by_n, rules)]
    return _parts_again(out + [x for c in fixed for x in _composed([c], by_n, rules)])


def _decided(comments: list[dict], by_n: dict, rules, held: list[set]) -> list[dict]:
    """Each decided group whose lines make one finding or one card, made again from its lines (`recompose`), whatever earlier pass
    rebuilt or cut it: the comments inside it become the one comment it was decided as, so its words never change with the decision."""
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
