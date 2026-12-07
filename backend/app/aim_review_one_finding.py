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
  * `RULE_ONE_FIELD_PER_ROW` (CRS output audit A2, 7 Dec 2026): ONE BLANK VALUE, ONE ROW. First (`per_field`) a comment or
    confirmation that is a LIST of blank values (every line `blank`, and not one editor same-point group) over several fields
    (`field_of`, exact equality, never containment; a hyphen and an en dash are one) is cut into one per field, whatever joined them
    (one checklist item, one cited clause). Every other comment keeps its grouping: one finding over related fields, a Question on a
    stated value, an editor's same-point group and a mixed comment stay one row (no duplicates). Then, in place of the card of
    blanks, `_same_missing` joins on ONE field and ONE page (the comment's lowest page) the plain lines of class "Missing
    information" (a value left blank or to be confirmed, or a request to supply a value the paper does not give): one decision, one
    row, every basis kept (a held rule book's line leads). A Question on a stated value's correctness is another class and never
    joins. The key (field, page) is fixed, so deciding one row never reshapes another. A group an engineer decided keeps its lines,
    its decision and its words (never made into one missing value). A review signed before this rule keeps its per-page cards.
  * `RULE_ONE_BLANK_LINE` (7 Dec 2026): ONE BLANK OF THE PAPER, ONE ROW. Values left blank (`blank`) that rest on the SAME
    code-verified quoted line of ONE page (the quote as written, `_spaced`, case kept) are one missing value even when the AI named
    the field two ways ("X concentration" and "X concentration (ppm)"), but only when that line is ONE label and ONE blank
    (`one_value_line`, positive evidence, the refusing side): one drawn blank, a label before it with no second value (no stated
    measurement, at most one standalone number, no list mark outside a unit), nothing but units after it; and no field name that
    lists several values ("min flow, power"). A line with two blanks
    ("RATING ____ bar g @ ____ C"), a "/" list, a sentence or a quote that is only the blank never joins: a missed join is a weak
    row, a false join a wrong one. The key (page and quoted line) is fixed; every line keeps its own words (a held rule book's line
    leads); a group an engineer decided keeps its lines and words. A review signed before this rule keeps its rows.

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
    RULE_ONE_BLANK_LINE,
    RULE_ONE_FIELD_PER_ROW,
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
#: Before the other lines of one missing value (`RULE_ONE_FIELD_PER_ROW`): the same field, its value not given.
ALSO_MISSING = "Also raised about the same missing value"
MISSING_MARK = "missing"
BLANK_TITLE = "Values left blank or to be confirmed"
#: The first words of the blank card's comment and of its ask ("We ask"), then each field with its page.
BLANK_HEAD = "{n} values are left blank or marked to be confirmed on the paper; each line's own words follow."
BLANK_ASK = "Please state each value the paper leaves blank or marks to be confirmed:"
#: The same for a card of ONE field (`RULE_ONE_FIELD_PER_ROW`): one value, one row, one decision.
BLANK_ONE_TITLE = "Value left blank or to be confirmed"
BLANK_ONE_HEAD = "This value is left blank or marked to be confirmed on the paper; each line's own words follow."
BLANK_ONE_ASK = (
    "Please state the value the paper leaves blank or marks to be confirmed:"
)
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


#: A drawn blank on a printed line: a run of "_" (two or more together) with any stars inside or at its ends ("___*___" is ONE blank).
_BLANK_RUN = re.compile(r"[_*]*_{2,}[_*]*")
#: A dotted run: another way a line leaves a value's place empty, so a second blank beside a drawn one.
_DOTS = re.compile(r"\.{4,}")
#: A number standing on its own ("40", "1234", "(9.8.7)" is one), not the digit of a word or a unit ("X2Y", "m3/h", "Q2.5").
_NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)*(?!\w)")
#: A list mark: a line that holds one is read as several values (the "/" inside a unit such as "m3/h" is checked apart, `_slash_list`).
_LIST_MARK = re.compile(r"[,;&+|]|(?<!\w)(?:and|or)(?!\w)", re.IGNORECASE)
#: A word of a label: two letters or more (a unit word such as "mm" or "min" is not counted, `_label_word`).
_WORD = re.compile(r"[^\W\d_]{2,}")
_EDGE = "()[]{}:;,.\"'"


def _units_only(text: str) -> bool:
    """Is `text` nothing but units (`claims.is_unit`, brackets and stops set aside) and punctuation: "kW", "(%)", "m3/h", "bar g"?"""
    from .claims import is_unit

    tokens = [t.strip(_EDGE) for t in text.split()]
    return all(is_unit(t) or not any(ch.isalnum() for ch in t) for t in tokens)


def _slash_list(text: str) -> bool:
    """A "/" outside a unit token ("Oil/Gas", "N/A", "A / B"); the "/" of a unit the app's unit reader knows ("m3/h") is not one."""
    from .claims import is_unit

    return any("/" in t and not is_unit(t.strip(_EDGE)) for t in text.split())


def _label_word(text: str) -> bool:
    """Does `text` hold a word that is not a unit (a label: "RATED", "LENGTH"), never only "mm", "min" or "bar"?"""
    from .claims import is_unit

    return any(not is_unit(w) for w in _WORD.findall(text))


def one_value_line(quote) -> bool:
    """Is this printed line ONE label and ONE blank, positive evidence that it holds ONE value (`RULE_ONE_BLANK_LINE`)? Exactly one
    drawn blank (`_BLANK_RUN`) and no dotted run; before it a label (a word that is not a unit) with no second value: no stated
    measurement (`claims.extract_measurements`), at most one standalone number (a clause or a standard's number), no list mark
    ("," ";" "&" "+" "|" "and" "or", a "/" outside a unit); after it nothing but units. Anything else, a sentence, a quote that is
    only the blank, two blanks ("RATING ____ bar g @ ____ C"), a stated value beside the blank, is refused: a missed join is a weak
    row, a false join a wrong one."""
    from .claims import extract_measurements

    line = " ".join(str(quote or "").split())
    runs = list(_BLANK_RUN.finditer(line))
    if len(runs) != 1 or _DOTS.search(line):
        return False
    before, after = line[: runs[0].start()], line[runs[0].end() :]
    return (
        _label_word(before)
        and _units_only(after)
        and len(_NUMBER.findall(before)) <= 1
        and not _LIST_MARK.search(before)
        and not _slash_list(before)
        and not extract_measurements(before)
    )


def _several_named(field) -> bool:
    """Does a field name list several values ("Min flow, power, NPSHR", "Coupling / spacer length")? Such an item asks more than the
    one blank it quotes, so it is never read as another name of that blank (its asks would leave the row's "We ask")."""
    name = str(field or "")
    return bool(_LIST_MARK.search(name)) or _slash_list(name)


def one_line(lines: list[dict]) -> bool:
    """ONE BLANK OF THE PAPER (`RULE_ONE_BLANK_LINE`): every line a value the vendor left blank (`blank`) whose quote code verified,
    all on ONE page and quoting the SAME line (`_spaced`, case kept, nothing else folded), that line ONE label and ONE blank
    (`one_value_line`), and no field name a list of several values (`_several_named`). Checked on the whole group, never a chain."""
    keys = {(m.get("page"), _spaced(m.get("quote"))) for m in lines}
    if len(keys) != 1:
        return False
    page, quote = next(iter(keys))
    return (
        page is not None
        and bool(quote)
        and all(blank(m) and not m.get("quote_unverified") for m in lines)
        and not any(_several_named(m.get("field")) for m in lines)
        and one_value_line(quote)
    )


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


def _bases(
    members: list[dict],
    rules: tuple[str, ...],
    also: str = ALSO_BASES,
    mark: str = BASES,
) -> dict:
    """ONE comment for the lines of one finding (or of one missing value): the strongest first, then every other line's own words
    and basis."""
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
    return {**out, "joined_lead": lead["n"], MARK: mark}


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


def _blank_card(members: list[dict], rules: tuple[str, ...] = ()) -> dict:
    """ONE card for the values the vendor left open: each field with its pages in the ask, each line's own words in the comment. Under
    `RULE_ONE_FIELD_PER_ROW` a card of ONE field is worded for that one value (`BLANK_ONE_*`)."""
    from .aim_review_view import _same_point

    ordered = sorted(members, key=lambda m: (m["page"] is None, m["page"] or 0, m["n"]))
    fields = _fields(ordered)
    out = _same_point(ordered, keep_order=True)
    one = RULE_ONE_FIELD_PER_ROW in rules and len({field_of(m) for m in ordered}) == 1
    head = (
        BLANK_ONE_HEAD if one else f"{BLANK_HEAD.format(n=len(fields))} {EDITED_NOTE}"
    )
    out["comment"] = (
        head + "\n" + "\n".join(f"{i}. {_basis(m)}" for i, m in enumerate(ordered, 1))
    )
    ask = (
        (BLANK_ONE_ASK if one else BLANK_ASK)
        + " "
        + "; ".join(f"{f} ({_pages(p)})" for f, p in fields.items())
        + "."
    )
    return {
        **out,
        "joined_lead": ordered[0]["n"],
        MARK: BLANKS,
        OWN_WORDS: {"title": BLANK_ONE_TITLE if one else BLANK_TITLE, "we_ask": ask},
    }


def recompose(
    members: list[dict], rules: tuple[str, ...], decided: bool = False
) -> dict | None:
    """THE comment these lines make under the rules, from the lines alone (so a decided group keeps its words), or None when they make
    neither a blank card nor one finding (then the comment stays as it is). A `decided` group is never made into one missing value
    (`_same_missing`): the engineer decided its words, and they stay."""
    if len(members) < 2:
        return None
    if (
        RULE_ONE_BLANK_LINE in rules
        and not decided
        and len({field_of(m) for m in members}) > 1
        and one_line(members)
    ):
        # one blank of the paper the AI named two ways: one missing value, every line's own words (not a card of several fields)
        return _bases(members, rules, ALSO_MISSING, MISSING_MARK)
    if RULE_BLANK_CARD in rules and all(map(blank, members)):
        return _blank_card(members, rules)
    if RULE_ONE_FINDING in rules and one_finding(members):
        return _bases(members, rules)
    if (
        RULE_ONE_FIELD_PER_ROW in rules
        and not decided
        and _same_missing([], members, rules)
    ):
        return _bases(members, rules, ALSO_MISSING, MISSING_MARK)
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


def _low(members: list[dict]):
    got = [m.get("page") for m in members if m.get("page") is not None]
    return min(got) if got else None


def _same_missing(old: list[dict], new: list[dict], rules: tuple[str, ...]) -> bool:
    """ONE missing value (`RULE_ONE_FIELD_PER_ROW`): plain lines (`_plain`) all of class "Missing information", ONE field (`field_of`,
    exact equality, not empty) and, when joining, the same lowest page as the group (a fixed key: page and field); or, under
    `RULE_ONE_BLANK_LINE`, values left blank on ONE quoted line of one page that holds one value (`one_line`; a fixed key: page and
    quoted line)."""
    from .aim_review_card import MISSING

    lines = old + new
    fields = {field_of(m) for m in lines}
    by_field = (
        all(_plain(m) and point_severity(m, rules) == MISSING for m in lines)
        and len(fields) == 1
        and "" not in fields
        and (not old or _low(old) == _low(new))
    )
    return by_field or (RULE_ONE_BLANK_LINE in rules and one_line(lines))


def _composed(
    group: list[dict], by_n: dict, rules: tuple[str, ...], decided: bool = False
) -> list[dict]:
    """The one comment a group's lines make (`recompose`), else the group's comments unchanged (never a line lost). One part of a cut
    group, worded again, stays in its reading group."""
    got = recompose([by_n[n] for c in group for n in _lines(c)], rules, decided)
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


def _passes(rules: tuple[str, ...]) -> tuple:
    """`_PASSES`; under `RULE_ONE_FIELD_PER_ROW` one missing value per field and page (`_same_missing`) in place of the card of blanks."""
    if RULE_ONE_FIELD_PER_ROW not in rules:
        return _PASSES
    return (
        *(p for p in _PASSES if p[0] != RULE_BLANK_CARD),
        (RULE_ONE_FIELD_PER_ROW, lambda old, new: _same_missing(old, new, rules), True),
    )


#: Dash and quote characters folded to one (`_dashes`): the same field written with a hyphen or an en dash is one field in a split.
_DASHES = str.maketrans(
    dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-")
    | dict.fromkeys("\u2018\u2019\u201a\u201b\u2032", "'")
    | dict.fromkeys("\u201c\u201d\u201e\u201f\u2033", '"')
)


def _dashes(name: str) -> str:
    """A folded field name (`field_of`) with its dash and quote characters made one kind; NOTHING else changed."""
    return name.translate(_DASHES)


def _list_of_blanks(c: dict, by_n: dict) -> bool:
    """Is the comment a LIST of separate blank values: every line a value the vendor left blank (`blank`: ask "open" and the run's
    deferred flag) and the lines NOT one editor same-point group (one `same_point_as` mark shared by every line: the editor read
    them as one point, so they stay one row)?"""
    marks = {by_n[n].get("same_point_as") for n in _lines(c)}
    one_group = len(marks) == 1 and isinstance(next(iter(marks)), int)
    return all(blank(by_n[n]) for n in _lines(c)) and not one_group


def per_field(groups: list[dict], by_n: dict, decided=()) -> list[dict]:
    """ONE BLANK VALUE, ONE ROW (`RULE_ONE_FIELD_PER_ROW`): each comment (or confirmation) that is a list of blank values
    (`_list_of_blanks`) over several fields (`field_of`; a hyphen and an en dash are one, `_dashes`) is one per field, in its place,
    each made from its own lines by the review's lossless rules (`aim_review_signed_groups._group`), keeping its reading group
    (`issue_group`) and to-confirm mark. Every other comment keeps its grouping, even over several fields: one finding over related
    fields, a Question on a stated value, an editor's same-point group and a mixed comment are ONE row, never several rows asking the
    same thing. Never cut: a group that shares a line with one an engineer `decided`. Lossless."""
    from .aim_review_signed_groups import _group

    held = [set(d) for d in decided]
    out: list[dict] = []
    for c in groups:
        names: dict[str, list[dict]] = {}
        for n in _lines(c):
            names.setdefault(_dashes(field_of(by_n[n])), []).append(by_n[n])
        if (
            len(names) < 2
            or not _list_of_blanks(c, by_n)
            or any(set(_lines(c)) & d for d in held)
        ):
            out.append(c)
            continue
        keep = {k: c[k] for k in ("issue_group", "to_confirm") if k in c}
        out += sorted(
            ({**_group(ms), **keep} for ms in names.values()), key=lambda g: g["n"]
        )
    return out


def apply(
    comments: list[dict],
    by_n: dict,
    rules: tuple[str, ...],
    decided=(),
    shown=frozenset(),
) -> list[dict]:
    """The comments with one comment per finding (`RULE_ONE_FINDING`) and one card for the blanks (`RULE_BLANK_CARD`), under the card
    `rules` a review takes; unchanged without them. Every comment whose lines make one finding or one card is worded by `recompose`
    (from its lines alone). `decided`: the line groups an engineer decided (`aim_review_signed_groups`): such a group is made again
    from its lines whatever an earlier pass rebuilt or cut (`_decided`), and a comment that shares a line with one is never joined to
    another. A decided group keeps the shape it was decided in: one missing value (`_same_missing`) only when it was SHOWN so (`shown`:
    its lines, as `aim_review_decisions.SHOWN_MISSING` recorded), never made into one otherwise. The parts of one cut group
    (`issue_group`) keep their reading group, counted again (`_parts_again`)."""
    if RULE_ONE_FINDING not in rules and RULE_BLANK_CARD not in rules:
        return comments
    held: list[set] = []
    for d in map(
        set, decided
    ):  # the latest decided first: a group sharing a line with a newer one is passed over, as in
        if not any(d & h for h in held):  # `aim_review_signed_groups._groups`
            held.append(d)
    comments = _decided(comments, by_n, rules, held, shown)
    fixed = [c for c in comments if any(set(_lines(c)) & d for d in held)]
    groups = [[c] for c in comments if not any(c is f for f in fixed)]
    for rule, fits, parts in _passes(rules):
        if rule in rules:
            groups = _regroup(groups, by_n, rules, fits, parts)
    groups = [part for g in groups for part in _per_page(g, by_n)]
    out = [c for g in groups for c in _composed(g, by_n, rules)]
    return _parts_again(
        out
        + [
            x
            for c in fixed
            for x in _composed([c], by_n, rules, frozenset(_lines(c)) not in shown)
        ]
    )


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


def _decided(
    comments: list[dict], by_n: dict, rules, held: list[set], shown=frozenset()
) -> list[dict]:
    """Each decided group whose lines make one finding or one card, made again from its lines (`recompose`), whatever earlier pass
    rebuilt or cut it: the comments inside it become one comment again, worded by these rules (a group decided under them keeps the
    words it was decided with; one decided before this update keeps its lines and decision, its words as these rules give them). One
    missing value only for a group decided while shown so (`shown`)."""
    out = list(comments)
    for d in held:
        inside = [c for c in out if set(_lines(c)) <= d]
        got = recompose(
            [by_n[n] for n in sorted(d) if n in by_n], rules, frozenset(d) not in shown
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
