"""ONE COMMENT PER FINDING, EVERY BASIS KEPT, and ONE CARD FOR THE VALUES THE VENDOR LEFT BLANK (builder's comment-by-comment read of a
live datasheet review, 6 Dec 2026: W27, five findings said twice; W28, thirteen "value left blank, please state it" Questions).

  * `RULE_ONE_FINDING`: comments whose lines all speak about ONE field and quote the SAME stated value become one comment. One field
    is the SAME field name as written, only its case, its runs of spaces and one trailing ":" or "." folded (`field_of`); nothing
    else is folded or set aside, not a sign, a mark, a letter or a unit ("head tolerance (+)" is not "(-)", "Pressure (barg)" is not
    "Pressure (bara)", "Speed (rpm)" is not "Speed": a missed join is a weak comment, a false join a wrong one), and never one name
    inside another ("minimum design temperature" is not "design temperature"). The value is compared the same way but with its
    case KEPT ("+3 %" is not "-3 %", "5 MW" is not "5 mW", "1 MPa" is not "1 mPa"). The lines must also stand on the same page,
    unless the value carries a number with a unit (a generic cell such as "see note 4", "TBA" or "Later" on two pages is two
    findings). The line with the strongest class leads (`aim_review_card.SEVERITIES`; on a tie a held rule book before engineering
    knowledge, then the AI opinion as in `aim_review_merge.joined`); every other line follows with its own words, page, quote and basis, so the card's "Rule says" names
    every basis and its "We ask" every ask.
  * `RULE_BLANK_CARD`: the comments whose lines are all Questions on a value the vendor left open (the run's own deferred flag, ask
    "open") become one card PER PAGE (a comment goes with its lowest page) that lists each field with its page; every line keeps its
    own words in the comment, and the card says that an edited text may cover fewer fields than its count. One page may list many
    fields. Per page whatever the count, so a decision on one page's card never reshapes another page's card (its lines and its
    comment number stay).
  * `RULE_SAME_FIGURES` (W36, a live pump review, 6 Dec 2026: one sum said on three cards, one pair of document numbers on two): ONE
    finding the AI wrote under different checklist items, which the rules above do not join because its quotes or its editor marks
    differ. Comments become one card only when the EVIDENCE is the same (`same_figures`): every line on ONE page, the SAME figures in
    its own words (`figures`: each number with a unit the app's unit reader knows, and each document or standard number, at least two,
    compared as a SET by exact equality: "7.6 bar" is "7.60 bar", but "bar" is not "barg" nor "bar(g)", "-3 °C" is not "3 °C", "< 5
    bar" is not "5 bar", and one more or one fewer figure is another set), AND one field (`field_of`) or one quoted value (`_value`)
    across every line, and never two different editor marks. One shared figure, another page, or the same figures under another
    field and another quote: not joined (a missed join is a weak comment, a false join a wrong one). A line whose rule book the viewer
    may not open never joins by its words (its words are not served). Parts of a cut group may join: the same figures on the same
    place are one ask, worded twice.
  * `RULE_EDITOR_SAME_POINT` (W36: the editor step's accepted same-point groups, `aim_review.editor._accept_groups`, were only
    recorded, "same point as line N"): two lines the editor put in ONE accepted group are linked, whatever their pages (the owner's
    "one comment per point, listing every sheet and page"), when both show the same label and the same compare kind (the editor's
    own check, read again from the stored lines). Read from the STORED mark only, never from a decision.
  ONE LINK, NEVER A CHAIN (`same_point`): a card joins another only when EVERY line of the one is linked DIRECTLY (by the same
  figures or by the editor's group) to every line of the other, and a joined card's lines are linked pairwise; lines that are only
  linked through a third line stay apart (A and B the same figures, B and C the editor's group, A and C nothing: A with B, C alone).
  So a card that already holds an unrelated point (one checklist item's lines) is never glued to another by one of its lines.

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
    RULE_EDITOR_SAME_POINT,
    RULE_ONE_FINDING,
    RULE_SAME_FIGURES,
    SEVERITIES,
    place_text,
    point_severity,
    stake_of,
)

#: The comment kinds this module makes, under `MARK`: one finding with every basis, or the card of blanks.
MARK = "one_finding"
BASES, BLANKS, FIGURES, EDITOR = "bases", "blanks", "figures", "editor"
_LABELS = ("Question", "AI opinion")
#: Before the other lines of one finding in the comment.
ALSO_BASES = "Also raised about the same field and value"
#: Before the other lines of one finding said with the same figures (`RULE_SAME_FIGURES`).
ALSO_FIGURES = "Also raised with the same figures on the same page"
#: Before the other lines of one point the editor grouped (`RULE_EDITOR_SAME_POINT`), alone or with the same figures.
ALSO_SAME_POINT = "Also raised as the same point"
#: At least this many figures make a set specific enough to name ONE finding (one shared figure names many).
FIGURES_MIN = 2
BLANK_TITLE = "Values left blank or to be confirmed"
#: The first words of the blank card's comment and of its ask ("We ask"), then each field with its page.
BLANK_HEAD = "{n} values are left blank or marked to be confirmed on the paper; each line's own words follow."
BLANK_ASK = "Please state each value the paper leaves blank or marks to be confirmed:"
#: Said on the card (the page and the Comments sheet, team copy): one decision covers every field listed.
EDITED_NOTE = "Edited text may cover fewer fields than the count: check that an edit still lists every field."
#: On a card of blanks whose edited text leaves out fields it lists: a label on its decision (page) and in its sentence (team file).
EDIT_GAP = "Edited text does not name {n} of the {m} listed fields"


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
    """The stated value as quoted, its case KEPT (`_spaced`): "+3 %" is not "-3 %", "5 MW" is not "5 mW", "1 MPa" is not "1 mPa"."""
    return _spaced(place_text(p))


def _spaced(text) -> str:
    """Text as written: each run of spaces one space, stripped, ONE trailing ":" or "." removed; NOTHING else folded or removed, its
    case included."""
    got = " ".join(str(text or "").split())
    return got[:-1].rstrip() if got.endswith((":", ".")) else got


def _exact(text) -> str:
    """A NAME as written (`_spaced`), casefolded (`str.casefold`); nothing else folded or removed: a sign, a comparison mark, a
    non-English letter, a unit and a punctuation mark inside stay ("(+)" is not "(-)", "> 100" is not "< 100", "ΔP" is not "P", "2.5"
    is not "2-5", "Class 150" is not "Class-150")."""
    return _spaced(str(text or "").casefold())


def _named(text: str, names: list[str]) -> set[str]:
    """Which of `names` (`_exact`) the text (`_exact`) names, each as a WHOLE name ("field 10" does not name "field 1"). A name counts
    when at least one of its matches does not lie wholly inside a match of a LONGER listed name ("Minimum design pressure" does not
    also name "Design pressure"); names that only overlap all count. Independent of order (the same card, the same count)."""
    spans = {
        n: [m.span() for m in re.finditer(rf"(?<!\w){re.escape(n)}(?!\w)", text)]
        for n in dict.fromkeys(names)
    }

    def free(n: str, s: int, e: int) -> bool:
        return not any(
            a <= s and e <= b
            for o, got in spans.items()
            if len(o) > len(n)
            for a, b in got
        )

    return {n for n, got in spans.items() if any(free(n, s, e) for s, e in got)}


def field_of(p: dict) -> str:
    """The field a line speaks about, as written (`_exact`): "Seal type" is "SEAL TYPE:", but "Pressure (barg)" is not "Pressure
    (bara)" nor "Pressure", "Pump type A" is not "Pump type", and no name inside another counts ("minimum design temperature" is not
    "design temperature"). A missed join is a weak comment; a false join a wrong one."""
    return _exact(p.get("field"))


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


#: The unit written right after a number: a word of up to 12 characters (digits inside it: "m3/h"), and a bracketed reference glued to
#: it ("bar(g)", "bar (g)", "dB(A)"); the bracket is dropped only when the unit reader does not know the unit with it ("m (ft)").
_UNIT_AFTER = re.compile(
    r"[ \t]?(?P<unit>[^\s\d.,;:()\[\]'\"][^\s.,;:()\[\]'\"]{0,11})(?P<ref>[ \t]?\([A-Za-z]{1,3}\))?"
)
_COMPARATORS = "<>≤≥"
_WORD_NEXT = re.compile(r"\s*([A-Za-z]\w*)")


def figures(text) -> frozenset[str]:
    """The FIGURES a text states, as a set compared by exact equality (`RULE_SAME_FIGURES`): each number with a unit the app's unit
    reader knows (`claims.is_unit`), its signed value (`numparse`: "7.6" is "7.60", "-3" is not "3"), a comparison mark written just
    before it, and the unit AS WRITTEN (only spaces dropped: "bar (g)" is "bar(g)", but "bar" is not "barg" nor "bar(g)", "MW" is not
    "mW"); and each document or standard number (`fts_index.IDENTIFIER` with a letter: "API 610", "AB-001"). "in" followed by a word is
    the preposition, not inches."""
    from . import claims, fts_index, numparse

    text = str(text or "")
    out: set[str] = set()
    for n in numparse.find_numbers(text):
        if n.value is None or n.sign == "?":
            continue  # a compound ("5.3.2") or a dash that may be a range: not one figure
        got = _UNIT_AFTER.match(text, n.end)
        if got is None:
            continue
        unit = got.group("unit") + "".join((got.group("ref") or "").split())
        if not claims.is_unit(unit):
            unit = got.group("unit")
            if not claims.is_unit(unit):
                continue
        after = _WORD_NEXT.match(text, got.end("unit"))
        if unit.casefold() == "in" and after and after.group(1) not in ("x", "X"):
            continue
        before = text[: n.start].rstrip()
        mark = before[-1] if before and before[-1] in _COMPARATORS else ""
        out.add(f"{mark}{n.key!r} {unit}")
    out |= {
        "#" + " ".join(t.split())
        for t in fts_index.IDENTIFIER.findall(text)
        if any(ch.isalpha() for ch in t)
    }
    return frozenset(out)


def _joinable(p: dict) -> bool:
    """May this line join another by a link (`same_point`)? A plain Question or AI opinion (`_plain`), not a value left blank
    (`blank`: the card of blanks), and not from a rule book the viewer may not open (its words are not served: they never decide
    what this viewer sees)."""
    from .aim_review_view import HIDDEN_BOOK_WORDS

    return _plain(p) and not blank(p) and p.get("standard") != HIDDEN_BOOK_WORDS


def _figures_of(p: dict) -> frozenset[str] | None:
    """The figures of one line's own words, or None when the line may not join by them: not `_joinable`, or no page."""
    if not _joinable(p) or not isinstance(p.get("page"), int):
        return None
    return figures(p.get("comment"))


def _mark(p: dict) -> int | None:
    got = p.get("same_point_as")
    return got if isinstance(got, int) and not isinstance(got, bool) else None


def editor_linked(a: dict, b: dict) -> bool:
    """Did the editor put both lines in ONE accepted group (the same stored mark), with the same shown label and compare kind?"""
    return (
        _mark(a) is not None
        and _mark(a) == _mark(b)
        and a.get("shown_label") == b.get("shown_label")
        and (a.get("compare_kind") or "") == (b.get("compare_kind") or "")
    )


def linked(a: dict, b: dict, rules: tuple[str, ...]) -> bool:
    """Are two lines DIRECTLY one point under the card `rules`: the same figures (`same_figures`) or the editor's group?"""
    return (RULE_SAME_FIGURES in rules and same_figures([a, b])) or (
        RULE_EDITOR_SAME_POINT in rules and editor_linked(a, b)
    )


def same_point(members: list[dict], rules: tuple[str, ...]) -> bool:
    """Do these lines make ONE point by their links: each `_joinable`, and EVERY pair linked directly (`linked`), never a chain?"""
    return all(map(_joinable, members)) and all(
        linked(a, b, rules) for i, a in enumerate(members) for b in members[i + 1 :]
    )


def same_figures(members: list[dict]) -> bool:
    """Do these lines make ONE finding by their evidence (`RULE_SAME_FIGURES`): each joinable (`_figures_of`), ONE page, the SAME set
    of at least `FIGURES_MIN` figures, one field (`field_of`) or one quoted value (`_value`) across every line, and at most one
    editor mark (no mark joins a mark; two different marks are two points)?"""
    sets = [_figures_of(m) for m in members]
    if (
        any(s is None for s in sets)
        or len(set(sets)) != 1
        or len(sets[0]) < FIGURES_MIN
    ):
        return False
    fields = {field_of(m) for m in members}
    values = {_value(m) for m in members}
    marks = {m.get("same_point_as") for m in members} - {None}
    return (
        len({m.get("page") for m in members}) == 1
        and len(marks) <= 1
        and (
            (len(fields) == 1 and "" not in fields)
            or (len(values) == 1 and "" not in values)
        )
    )


def _basis(m: dict) -> str:
    from .aim_review_view import _member

    return _member(m) + ("" if m.get("source") in CLAUSE_SOURCES else f" [{KNOWLEDGE}]")


def _bases(
    members: list[dict],
    rules: tuple[str, ...],
    also: str = ALSO_BASES,
    kind: str = BASES,
) -> dict:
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
    out["comment"] = f"{lead['comment']}\n{also}: " + "; ".join(map(_basis, others))
    return {**out, "joined_lead": lead["n"], MARK: kind}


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


def recompose(
    members: list[dict], rules: tuple[str, ...], links: bool = True
) -> dict | None:
    """THE comment these lines make under the rules, from the lines alone (so a decided group keeps its words), or None when they make
    neither a blank card nor one finding (then the comment stays as it is)."""
    if len(members) < 2:
        return None
    if RULE_BLANK_CARD in rules and all(map(blank, members)):
        return _blank_card(members)
    if RULE_ONE_FINDING in rules and one_finding(members):
        return _bases(members, rules)
    # the links word only a card they JOINED (`links`: made from two comments or more); a comment an older pass already joined
    # (the editor's group at one place, say) keeps its own words
    if links and same_point(members, rules):
        if RULE_SAME_FIGURES in rules and same_figures(members):
            return _bases(members, rules, ALSO_FIGURES, FIGURES)
        return _bases(members, rules, ALSO_SAME_POINT, EDITOR)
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


def _linked_all(rules: tuple[str, ...]):
    def fits(old: list[dict], new: list[dict]) -> bool:
        return same_point(old + new, rules)

    return fits


def _all_blank(old: list[dict], new: list[dict]) -> bool:
    return all(map(blank, old + new))


def _composed(group: list[dict], by_n: dict, rules: tuple[str, ...]) -> list[dict]:
    """The one comment a group's lines make (`recompose`), else the group's comments unchanged (never a line lost). One part of a cut
    group, worded again, stays in its reading group."""
    got = recompose(
        [by_n[n] for c in group for n in _lines(c)], rules, links=len(group) > 1
    )
    return [_as_part(got, group)] if got is not None else group


def _as_part(got: dict, inside: list[dict]) -> dict:
    """`got` keeps the reading group (`issue_group`) of the one comment it is made from."""
    mark = inside[0].get("issue_group") if len(inside) == 1 else None
    return {**got, "issue_group": mark} if mark else got


#: The passes, in order: (card rule, which lines join, whether a part of a cut group may join). The second reviewer's cut
#: (`aim_review_merge.per_issue`, one decision per distinct ask) stands for one finding; a card of blanks asks one thing only.
#: The links (`same_point`) run between them: a part of a cut group may join by the same figures or the editor's group.
_PASSES = (
    ((RULE_ONE_FINDING,), lambda _: _same_finding, False),
    ((RULE_SAME_FIGURES, RULE_EDITOR_SAME_POINT), _linked_all, True),
    ((RULE_BLANK_CARD,), lambda _: _all_blank, True),
)


def apply(
    comments: list[dict], by_n: dict, rules: tuple[str, ...], decided=()
) -> list[dict]:
    """The comments with one comment per finding (`RULE_ONE_FINDING`) and one card for the blanks (`RULE_BLANK_CARD`), under the card
    `rules` a review takes; unchanged without them. Every comment whose lines make one finding or one card is worded by `recompose`
    (from its lines alone). `decided`: the line groups an engineer decided (`aim_review_signed_groups`): such a group is made again
    from its lines whatever an earlier pass rebuilt or cut (`_decided`), and a comment that shares a line with one is never joined to
    another. The parts of one cut group (`issue_group`) keep their reading group, counted again (`_parts_again`)."""
    if not set(rules) & {
        RULE_ONE_FINDING,
        RULE_BLANK_CARD,
        RULE_SAME_FIGURES,
        RULE_EDITOR_SAME_POINT,
    }:
        return comments
    held: list[set] = []
    for d in map(
        set, decided
    ):  # the latest decided first: a group sharing a line with a newer one is passed over, as in
        if not any(d & h for h in held):  # `aim_review_signed_groups._groups`
            held.append(d)
    comments = _decided(comments, by_n, rules, held)
    fixed = [c for c in comments if any(set(_lines(c)) & d for d in held)]
    groups = [[c] for c in comments if not any(c is f for f in fixed)]
    for takes, fits, parts in _PASSES:
        if set(takes) & set(rules):
            groups = _regroup(groups, by_n, rules, fits(rules), parts)
    groups = [part for g in groups for part in _per_page(g, by_n)]
    out = [c for g in groups for c in _composed(g, by_n, rules)]
    return _parts_again(out + [x for c in fixed for x in _composed([c], by_n, rules)])


def edit_marks(comments: list[dict]) -> None:
    """On each card of blanks: the note shown beside its Edit box (`edit_note`) and, when the engineer's edited text leaves out a
    field the card lists (`_exact`, as written), a label on its decision (`warning`, on the page) and in its sentence (the team
    file's "Engineer decision"). A label, never a block; the contractor copy carries the edited text as written."""
    from .aim_review_decisions import EDIT

    for c in comments:
        if c.get(MARK) != BLANKS:
            continue
        c["edit_note"] = EDITED_NOTE
        d = c.get("decision") or {}
        if d.get("state") != EDIT:
            continue
        listed = list(
            dict.fromkeys(_exact(a.get("field")) for a in c.get("applies_to") or [])
        )
        listed = [f for f in listed if f]
        found = _named(_exact(d.get("text")), listed)
        gone = [f for f in listed if f not in found]
        if gone:
            d["warning"] = EDIT_GAP.format(n=len(gone), m=len(listed))
            d["sentence"] = f"{d.get('sentence') or ''} [{d['warning']}]".strip()


def _per_page(group: list[dict], by_n: dict) -> list[list[dict]]:
    """A card of blanks as one card per page, whatever its count (a comment goes with its lowest page; no page last): a decision on
    one page's card never reshapes another's. Any other group as it is."""
    members = [by_n[n] for c in group for n in _lines(c)]
    if len(group) < 2 or not all(map(blank, members)):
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
        got = recompose(
            [by_n[n] for n in sorted(d) if n in by_n], rules, links=len(inside) > 1
        )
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
