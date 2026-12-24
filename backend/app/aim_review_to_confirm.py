"""THE POINTS A GENERAL REVIEW USED TO HIDE, NOW SHOWN AND LABELLED (owner directive "goals first", 6 Dec 2026; restrictions
inventory rows 2 and 3). A rule may label a result, never hide it: these points were counted as "no comment raised" and nobody was
asked about them.

  1. CITED, NOT HELD. A placeholder point per standard the paper cites that we do not hold (`book_names.cited_points`, code note
     `aim_review.CITED_NOT_HELD`) is no point of the review: it is taken out of the point count and listed on the FIRST sheet of
     every file, "Cited by the paper, not held, not checked: <standard>" (`cited_list`; trailing full stops dropped, and a name with
     no number, a bare family name, said once on one line, `BARE_WORDS`). The stored line stays in the database; the
     completeness check counts it apart and checks that the first sheet lists it. The review checks such a standard with engineering
     knowledge instead (`aim_review.book_names.with_cited_knowledge`: the existing knowledge-item path), labelled as such.
  2. THE AI'S OWN "DOES NOT APPLY" AND "MET". A point the AI alone read as not applying, or as met with no value compared by code
     (its own "Met"; an engineering-knowledge item it read as met, shown as "Does not apply"; a Question it read as met whose numbers
     code could not prove, `aim_review.AI_MET_UNPROVEN`), goes to the engineer's "Please confirm" list (`add`): one confirmation per
     point, with the AI's reason ("no reason given" when there is none, such a point listed last), an engineering-knowledge item
     asked as advice, never as a requirement (`ASKS_KNOWLEDGE`), never sent to the contractor until an engineer accepts it
     (`waiting`). Pass and Fail stay code's
     own comparison (`aim_review_store.PASS_BY_CODE`); a code-compared pass is not one of these.

A SIGNED REVIEW IS UNCHANGED: both parts apply only under the card rule `RULE` (`aim_review_card.CARD_RULES`), which an unsigned
review takes and a sign-off records (`aim_review_signoff.card_rules`); a review signed before this rule keeps every point, comment and
count it was signed with. No model, no network, no write.
"""

from __future__ import annotations

from collections import Counter

from . import aim_review
from .aim_review import book_names, kept_out_books
from .aim_review.fail_words import CALCULATION
from .aim_review_card import (
    ADVICE_SOURCES,
    _ask_of,
)
from .aim_review_card import (
    RULE_HIDDEN_CONFIRM as RULE,  # in force for an unsigned review; a sign-off records it
)

NOT_APPLY, MET = "not_apply", "met"
KINDS = (NOT_APPLY, MET)
#: AI-first numbers: a point the AI read as met on which code made a calculation (`fail_words.CALCULATION` in its note). Its ask is
#: main's MET sentence without "no value was compared" (not true for it); the calculation is said only in the team note and the team
#: first sheet (`team_words`), never to the contractor. Counted only when a review has one (`counts`).
MET_CALC = "met_calculated"
#: A stated figure that code's calculation of the paper's own figures does not match (`aim_review.derived`; the AI paired, code
#: calculated): it waits for the engineer like every calculation that disagrees, never sent by itself. Counted only when a review has one.
DERIVED = "derived_figure"
#: A point the checking engineer asked to remove and the writer accepted (`aim_review.CHECKER_REMOVED`, #2315): it waits for the
#: engineer like every to-confirm point, never in a file for the contractor or the client until an engineer accepts it; its "We ask"
#: stays the writer's own and the checker's reason is in the team note. Counted apart, with its own reason (`REASON_CHECKER`).
CHECKER = "removed_by_checker"
REASON_CHECKER = "removed by the checker, waiting for the engineer to decide"
#: The first-sheet line of each standard the paper cites that is not held (team, contractor and client files).
CITED_WORDS = "Cited by the paper, not held, not checked: {name}"
#: The same for a book the library holds but keeps out of reviews (`kept_out_books.say_kept_out`): never "not held".
KEPT_OUT_WORDS = "Cited by the paper, not available to this review, not checked: {name}"
#: The ONE first-sheet line of the names the paper cites with no number (a bare family name such as a publisher's initials): no
#: standard can be named from them, so none is a line of its own.
BARE_WORDS = "Named without a number: {names}"
#: The ONE first-sheet line each for the references the paper cites that are not rule books (W37): the project's own document
#: numbers, and fragments cut off at a separator.
PROJECT_WORDS = (
    "Project documents cited, not held in the library: ask for them: {n}: {names}"
)
CUT_OFF_WORDS = (
    "Cut-off references (no standard can be named, not rule books): {n}: {names}"
)
#: A paper that names a document only by what it is ("approved QA/QC Plan", "vendor standard"): no standard's number, so not a rule
#: book not held; the document is to be asked for.
DESCRIBED_WORDS = "Documents cited by description, not held: ask for them: {n}: {names}"
#: A family named with no number, and the forms the paper names: neither is a missing rule book (16 Dec 2026).
FAMILY_WORDS = (
    "Families mentioned, no specific standard named (not rule books): {n}: {names}"
)
FORM_WORDS = "Forms named by the paper (not rule books): {n}: {names}"
#: A material grade the paper names (`book_names.MATERIAL`, 22 Dec 2026): the material, not a rule book; said, never dropped.
MATERIAL_WORDS = (
    "Material grades named by the paper (not rule books), not checked: {n}: {names}"
)
#: How a point from engineering knowledge is labelled where the first sheet counts them (team file only: it names the AI).
KNOWLEDGE_LABEL = "Engineering knowledge, no held rule book, AI opinion"
#: The judge's code note when an engineering-knowledge item was read as Met (`aim_review.steps._decide`: shown "Does not apply").
KNOWLEDGE_READ_AS_MET = "not from a held standard: never Met or Not met"
_SHOWN = {
    "Met": "AI opinion: met",
    "Does not apply": "AI opinion: does not apply",
}
#: What the confirmation asks (no "AI" word: an accepted one goes to the contractor), then the review's own reason.
ASKS = {
    NOT_APPLY: "Please confirm that this requirement does not apply to this paper.",
    MET: "Please confirm that the paper meets this requirement (no value was compared by calculation).",
    MET_CALC: "Please confirm that the paper meets this requirement.",
    DERIVED: "Please check this figure: calculated from the figures the paper states, it does not match the stated figure.",
}
#: The same for an item from engineering knowledge (no held rule book is its rule, `knowledge`): it is advice, not a requirement,
#: so it never asks whether the paper "meets this requirement".
ASKS_KNOWLEDGE = {
    NOT_APPLY: "Please confirm that this engineering advice does not apply to this paper (no held rule book).",
    MET: "Please confirm that engineering advice finds no problem here (no held rule book; nothing compared by calculation).",
    MET_CALC: "Please confirm that engineering advice finds no problem here (no held rule book).",
    DERIVED: ASKS[DERIVED],
}
REASON = "The review's reason:"
#: The team file's first-sheet label of the counts that changed since the review ended.
SINCE_LABEL = "Since the review ended"
#: Said in place of the reason when the review gave none; such a point is listed after every other confirmation (`add`).
NO_REASON = "no reason given"
#: A to-confirm point no engineer accepted yet: never in a file for the contractor or the client (counted, with this reason).
REASON_WAITING = "waiting for the engineer to confirm (read as not applying, or as met with no value compared)"
#: The same reason on a review whose points waiting include a comment held for a page reading that may be garbled
#: (`aim_review_held_quality.hold`); `reason_waiting` picks it only for such a review.
#: Added inside the reason above on a review whose points waiting include a stated figure code's calculation does not match.
REASON_DERIVED = ", or a stated figure a calculation does not match"
REASON_WAITING_READING = (
    "waiting for the engineer to confirm (read as not applying, read as met with no value compared, or quoted from a page "
    "reading that may be garbled)"
)


def reason_waiting(view: dict) -> str:
    """The reason of the points waiting for the engineer, true for THIS review: it speaks of a garbled page reading only when one
    of its waiting comments is held for one. A signed review never has one waiting (every comment and confirmation is decided
    before a sign-off), so its files never carry it."""
    from .aim_review_held_quality import READING

    held = any(c.get("to_confirm") == READING for c in waiting(view))
    words = REASON_WAITING_READING if held else REASON_WAITING
    if any(c.get("to_confirm") == DERIVED for c in waiting(view)):
        words = words[:-1] + REASON_DERIVED + ")"
    return words


def not_held_of(run: dict, decided: dict | None = None) -> list[dict]:
    """The rule books not held, each standard said ONCE (the page and the team file read this one list; a run stored before the
    engine de-duplicated them is read the same way: `book_names.unique_not_held`, the first of each key stays). Moved here from
    `aim_review_view` unchanged. With the reading-quality rule's decisions (`split_lines`), a name read off a page reading that may
    be garbled is said as not readable (`aim_review_held_quality.rename_not_held`); None: as stored. A book the library holds but
    keeps out of reviews is not in this list: `kept_out_of`."""
    from .aim_review_held_quality import rename_not_held

    books = [b for b in _split_run(run)[0] if not kept_out_books.is_kept_out(b)]
    return [
        _plain(d)
        for d in (books if decided is None else rename_not_held(books, decided))
    ]


def kept_out_of(conn, run: dict, decided: dict | None, scope) -> list[dict]:
    """[{name, why, reason}] of the books a review names that the library holds and keeps out (waiting for confirmation, or replaced).
    `reason` only for a viewer who may open the book (`kept_out_books.shown_kept_out`); a name read off a garbled reading is said as such."""
    from .aim_review_held_quality import rename_not_held

    books = [b for b in _split_run(run)[0] if kept_out_books.is_kept_out(b)]
    may_read = scope.may_read if scope is not None else lambda _id: False  # no named reader: no reason is told
    shown = kept_out_books.shown_kept_out(conn, str(run.get("paper_document_id") or ""), books, may_read)  # fmt: skip
    if decided is None:
        return shown
    named = rename_not_held(books, decided)
    return [{**s, "name": str(n.get("name") or "")} for s, n in zip(shown, named, strict=True)]  # fmt: skip


def split_lines(
    conn, run: dict, rows: list[dict], points: list[dict], rules, scope=None
):
    """(the review's points, the cited-not-held list, the reading-quality rule's decisions or None): `split`, then, under
    `aim_review_held_quality.RULE`, each point's reading and clause subject decided on the STORED lines `rows` and labelled, and
    each cited name read off a garbled reading said as not readable. `scope`: the viewer (AI-first: what the viewer may open)."""
    from . import aim_review_ai_first as AF
    from . import aim_review_held_quality as HQ

    if AF.on(rules):  # the AI's lines as written, code's checks as flags
        return AF.points(conn, run, rows, points, rules, scope)
    points, cited = split(points, rules)
    if not HQ.on(rules):
        return points, cited, None
    decided = HQ.decide(conn, run, rows)
    HQ.apply_points(points, decided)
    return points, HQ.rename_cited(cited, rows, decided), decided


def attach_decisions(
    conn,
    run: dict,
    comments: list[dict],
    confirmations: list[dict],
    points: list[dict],
    rules,
) -> None:
    """The engineer's decisions attached to the comments and confirmations (`aim_review_decisions.attach`), then, under
    `aim_review_held_quality.RULE`, each comment resting on a page reading that may be garbled held until an engineer decides it."""
    from . import aim_review_decisions
    from .aim_review_held_quality import hold

    aim_review_decisions.attach(conn, run["run_id"], comments, confirmations)
    hold(comments, points, rules)


def _plain(d: dict) -> dict:
    return {"name": str(d.get("name") or ""), "why": str(d.get("why") or "")}


def _split_run(run: dict) -> tuple[list[dict], list[dict]]:
    from .aim_review_view import _json

    named = [d for d in _json(run.get("not_held_json"), []) if isinstance(d, dict)]
    return book_names.split_not_held(book_names.unique_not_held(named))


def project_documents_of(run: dict) -> list[dict]:
    """The references a review's paper cites that are NOT rule books: the project's own document numbers and cut-off fragments
    (W37: they were listed as "rule books not held"). [{name, kind, why}], the kind said in `book_names.KIND_WORDS`. Read-time, so
    a run stored earlier shows it too."""
    return [{**_plain(d), "kind": d["kind"]} for d in _split_run(run)[1]]


def on(rules) -> bool:
    return RULE in tuple(rules or ())


def _parts(code_note) -> set[str]:
    raw = {x.strip() for x in str(code_note or "").split(";")}
    return raw | {x.split(":", 1)[0].strip() for x in raw}


def placeholder(p: dict) -> bool:
    """The point is the placeholder of a cited standard not held (`book_names.cited_points`), not a point of the review."""
    return aim_review.CITED_NOT_HELD in _parts(p.get("code_note"))


def split(points: list[dict], rules) -> tuple[list[dict], list[dict] | None]:
    """(the review's points, the cited-not-held list) under `RULE`; (every point, None) otherwise. Each point keeps its number `n`
    (its place in the stored line order), so an engineer's decisions keep their keys."""
    if not on(rules):
        return points, None
    keep = [p for p in points if not placeholder(p)]
    return keep, cited_list([p for p in points if placeholder(p)])


def cited_name(raw) -> str:
    """The standard's name as the paper cites it (whole), its spacing made single and its trailing full stops dropped."""
    return " ".join(str(raw or "").split()).rstrip(". ")


def numbered(name: str) -> bool:
    """The name carries a number (a standard can be named from it); a bare family name does not."""
    return any(ch.isdigit() for ch in name)


def cited_list(placeholders: list[dict]) -> list[dict]:
    """[{n, name, page, words}] for each placeholder, in line order (every stored placeholder stays on this list, so the
    completeness check still finds each one). `words` is its own first-sheet line; None for a name with no number, which is said
    once with the others on `BARE_WORDS` (`first_sheet`)."""
    out = []
    for p in sorted(placeholders, key=lambda x: x["n"]):
        name = cited_name(p.get("standard") or p.get("field"))
        kept = p.get("source") == book_names.SOURCE_KEPT_OUT  # held, not used: always its own line, whatever its name looks like
        kind = book_names.STANDARD if kept else book_names.reference_kind(name)
        out.append(
            {
                "n": p["n"],
                "name": name,
                "page": p.get("page"),
                "kind": kind,
                # a name with no number: said once on `BARE_WORDS` (an empty name keeps its own line, as before); a project
                # document number or a cut-off fragment is no rule book: said once on its own line (`cited_lines`)
                "words": (KEPT_OUT_WORDS if kept else CITED_WORDS).format(name=name)
                if kept
                or (kind == book_names.STANDARD and (numbered(name) or not name))
                else None,
            }
        )
    return out


def cited_lines(cited: list[dict]) -> list[str]:
    """The first-sheet lines of the cited books not held: one per numbered name, then one line of every name with no number (each
    said once, in line order)."""
    std = [
        c for c in cited if c.get("kind", book_names.STANDARD) == book_names.STANDARD
    ]
    bare = list(dict.fromkeys(c["name"] for c in std if not c.get("words")))
    apart = []
    for kind, template in (
        (book_names.PROJECT_DOCUMENT, PROJECT_WORDS),
        (book_names.CUT_OFF, CUT_OFF_WORDS),
        (book_names.DESCRIBED, DESCRIBED_WORDS),
        (book_names.FAMILY_ONLY, FAMILY_WORDS),
        (book_names.FORM, FORM_WORDS),
        (book_names.MATERIAL, MATERIAL_WORDS),
    ):
        names = list(dict.fromkeys(c["name"] for c in cited if c.get("kind") == kind))
        if names:
            apart.append(template.format(n=len(names), names=", ".join(names)))
    return (
        [c["words"] for c in cited if c.get("words")]
        + ([BARE_WORDS.format(names=", ".join(bare))] if bare else [])
        + apart
    )


def kind(p: dict) -> str | None:
    """NOT_APPLY or MET for a point the AI alone read as not applying or as met (see the module); None otherwise: code's own
    decision (a pass compared by code, a rule book this paper does not cite), a value left open, or a point another rule keeps
    off the sheets with its own reason (not judged, edited, answered, no ask, ...)."""
    parts = _parts(p.get("code_note"))
    if p.get("deferred") or parts & (
        set(aim_review.NOT_SENT_NOTES)
        - {aim_review.AI_MET_UNPROVEN, aim_review.DERIVED_DISAGREES}
    ):
        return None
    if p.get("label") == "Question" and aim_review.DERIVED_DISAGREES in parts:
        return DERIVED
    label, shown = p.get("label"), p.get("shown_label")
    if label == "Met" and shown == _SHOWN["Met"]:
        return MET_CALC if CALCULATION in parts else MET
    if label == "Does not apply" and shown == _SHOWN["Does not apply"]:
        return MET if KNOWLEDGE_READ_AS_MET in parts else NOT_APPLY
    if label == "Question" and aim_review.AI_MET_UNPROVEN in parts:
        return MET
    return None


def add(points: list[dict], confirmations: list[dict], rules) -> list[dict]:
    """The confirmations with one more per to-confirm point (`kind`), each `{**point, lines, pages, to_confirm}`, in line order;
    unchanged without `RULE`. A point already in a confirmation is never added twice."""
    if not on(rules):
        return confirmations
    _hold_removed(points, confirmations)
    taken = {n for c in confirmations for n in (c.get("lines") or [c["n"]])}
    more = [
        {
            **p,
            "lines": [p["n"]],
            "pages": [p["page"]] if p.get("page") is not None else [],
            "to_confirm": k,
        }
        for p in points
        if p["n"] not in taken and (k := kind(p))
    ]
    # in line order, a to-confirm point with no reason from the review after every other confirmation
    return (
        sorted([*confirmations, *more], key=lambda g: (unreasoned(g), g["n"]))
        if more
        else confirmations
    )


def removed_reasons(p: dict) -> list[str]:
    """The checker's "removed by the checker: <reason>" parts of a point's code note, each once."""
    parts = [x.strip() for x in str(p.get("code_note") or "").split(";")]
    return list(
        dict.fromkeys(
            x for x in parts if x.split(":", 1)[0].strip() == aim_review.CHECKER_REMOVED
        )
    )


def _hold_removed(points: list[dict], confirmations: list[dict]) -> None:
    """A confirmation that covers a point the checker removed waits for the engineer as `CHECKER` (the whole group: its row
    carries that point's words), with the checker's reasons kept for the team note (`removed`)."""
    by_n = {p["n"]: p for p in points}
    for c in confirmations:
        found = [
            r
            for n in (c.get("lines") or [c["n"]])
            for r in removed_reasons(by_n.get(n) or {})
        ]
        if found:
            c["to_confirm"], c["removed"] = CHECKER, list(dict.fromkeys(found))


def reason_of(p: dict) -> str:
    """The review's own reason for a point (its comment, as the card reads it: `aim_review_card._ask_of`), spacing made single."""
    return " ".join(_ask_of(p).split())


def unreasoned(g: dict) -> bool:
    """A to-confirm confirmation for which the review gave no reason."""
    return bool(g.get("to_confirm")) and not reason_of(g)


def knowledge(p: dict) -> bool:
    """The point is an item from engineering knowledge: no held rule book is its rule (`aim_review_card.ADVICE_SOURCES`, or the
    judge's note of a knowledge item read as met)."""
    return p.get("source") in ADVICE_SOURCES or KNOWLEDGE_READ_AS_MET in _parts(
        p.get("code_note")
    )


def ask(k: str, reason: str, *, advice: bool = False) -> str:
    """The "We ask" of a to-confirm point: what to confirm (`ASKS_KNOWLEDGE` for an item from engineering knowledge, `advice`),
    then the review's own reason (whole), or `NO_REASON` when it gave none."""
    if (
        k == CHECKER
    ):  # the writer's own ask, unchanged: the checker's reason is a team note, never contractor text
        return reason
    reason = " ".join(str(reason or "").split()) or NO_REASON
    return f"{(ASKS_KNOWLEDGE if advice else ASKS)[k]} {REASON} {reason}"


def waiting(view: dict) -> list[dict]:
    """The to-confirm confirmations no engineer has decided yet (never in a contractor's or client's file), and the comments held
    for a page reading that may be garbled that no engineer has decided yet (`aim_review_held_quality.hold`: only under its rule)."""
    return [
        c
        for c in [*(view.get("confirmations") or []), *(view.get("comments") or [])]
        if c.get("to_confirm") and not c.get("decision")
    ]


def counts(view: dict) -> dict:
    """{kind: points} and {accepted, rejected, waiting} of the to-confirm confirmations; {} when the review has none."""
    from . import aim_review_decisions as D

    found = [c for c in view.get("confirmations") or [] if c.get("to_confirm")]
    if not found:
        return {}
    by = Counter(c["to_confirm"] for c in found)
    state = Counter(
        "waiting"
        if not c.get("decision")
        else "rejected"
        if c["decision"].get("state") == D.REJECT
        else "accepted"
        for c in found
    )
    return {
        **{k: by.get(k, 0) for k in KINDS},
        **(
            {MET_CALC: by[MET_CALC]} if by.get(MET_CALC) else {}
        ),  # AI-first: only a review that has one
        **(
            {DERIVED: by[DERIVED]} if by.get(DERIVED) else {}
        ),  # only a review that has one
        **(
            {CHECKER: by[CHECKER]} if by.get(CHECKER) else {}
        ),  # only a review that has one
        **{s: state.get(s, 0) for s in ("accepted", "rejected", "waiting")},
    }


def team_words(view: dict) -> str | None:
    """The team file's first-sheet sentence (it may name the AI), or None when there is nothing to confirm."""
    c = counts(view)
    if not c:
        return None
    calc = (
        f" and {c[MET_CALC]} it read as met with a calculation by code in the team note"
        if c.get(MET_CALC)
        else ""
    )
    calc += (
        f" and {c[DERIVED]} stated figures code's calculation of the paper's own figures does not match (pairing by AI)"
        if c.get(DERIVED)
        else ""
    )
    calc += (
        f" and {c[CHECKER]} the checking engineer asked to remove"
        if c.get(CHECKER)
        else ""
    )
    return (
        f"{c[NOT_APPLY]} points the AI read as not applying and {c[MET]} it read as met with no value compared by code{calc} are on "
        f"the sheet of confirmations, each with the AI's reason: {c['accepted']} accepted, {c['rejected']} rejected, {c['waiting']} "
        "waiting for the engineer. None goes to the contractor until an engineer accepts it."
    )


def issued_words(view: dict) -> str | None:
    """The same counts for a file the contractor or the client reads (no AI words), or None."""
    c = counts(view)
    if not c:
        return None
    calc = (
        f" and {c[MET_CALC]} read as met" if c.get(MET_CALC) else ""
    )  # AI-first: no process words in this file
    calc += (
        f" and {c[DERIVED]} stated figures that do not match a calculation of the paper's own figures"
        if c.get(DERIVED)
        else ""
    )
    return (
        f"{c[NOT_APPLY]} points read as not applying and {c[MET]} read as met with no value compared by calculation{calc}: "
        f"{c['accepted']} accepted by the engineer and in this file, {c['rejected']} rejected, {c['waiting']} waiting for the engineer."
    )


def knowledge_points(view: dict) -> int:
    """The points of the review from the knowledge step where a book is not held (`checklist.KNOWLEDGE_NOT_HELD`: the items that
    stand in for a cited or governing book we do not hold)."""
    from .aim_review.checklist import KNOWLEDGE_NOT_HELD

    return sum(
        1 for p in view.get("points") or [] if p.get("source") == KNOWLEDGE_NOT_HELD
    )


def first_sheet(view: dict, *, team: bool) -> list[tuple[str, str]]:
    """(label, value) lines every file's first sheet adds: each cited standard not held, the to-confirm counts, and (team file) the
    points checked with engineering knowledge. [] for a review with none (a signed older review: nothing is added)."""
    out = [("Not checked", w) for w in cited_lines(view.get("cited_not_held") or [])]
    words = team_words(view) if team else issued_words(view)
    if words:
        out.append(("To confirm", words))
    if team:  # the figures the paper derives: what code's calculation found (`aim_review.derived`; team file only, it names the AI)
        derived = (
            (view.get("derived") or {}).get("words")
            if isinstance(view.get("derived"), dict)
            else None
        )
        if derived:
            out.append(("Derived figures", derived))
    if team:  # the comments held for a page reading that may be garbled (`aim_review_held_quality`; none without its rule)
        from .aim_review_held_quality import team_words as reading_words

        reading = reading_words(view)
        if reading:
            out.append(("Page reading", reading))
    joined = view.get("issue_joins")
    if (
        team and isinstance(joined, dict) and joined.get("words")
    ):  # the issue record's joins (`aim_review_issue_join.shown_joins`)
        out.append(("Joined", joined["words"]))
    since = (view.get("since_run_end") or {}).get("sentence")
    if (
        team and since
    ):  # counts changed since the review ended (`aim_review_completeness.since_run_end`): said, never silent
        out.append((SINCE_LABEL, since))
    k = knowledge_points(view)
    if (
        team and k and view.get("cited_not_held") is not None
    ):  # None: a review under the older rules says nothing new
        out.append(("Engineering knowledge", f"{k} points: {KNOWLEDGE_LABEL}"))
    return out
