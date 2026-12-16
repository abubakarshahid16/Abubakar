"""The comment CARD of the general review (planner 19:00, 18 Nov 2026; the target design BUILD/design/comment-card-design.html): for
every comment the page and the file show, a SEVERITY decided by CODE from the comment's points (never from its wording), a short
TITLE built from the checklist item or the field (no model call), and the parts PAPER SAYS / RULE SAYS / WE ASK / APPLIES TO as
separate fields, so the results page and the Excel lay the card out without parsing text.

THE CLASSES (owner's corrective action 5, 2 Dec 2026, "professional CRS classification"; card rule `RULE_CLASSES_V2`), most severe
first (a comment takes its most severe point). Each is decided by CODE from the point's stored state only, never from its words:
  "Must fix"               (a) code's own verdict: shown "Fail, compared by code", not a provisional figure. Basis "Verified by code".
                           (b) the AI's non-compliance finding (label "Not met": the paper states something that breaks a clause)
                           on a HELD rule book, with a code-verified paper quote that states a value (not only the field's label),
                           the rule's clause, the SECOND READER's recorded agreement (`aim_review.TWO_READERS_AGREE`: a single
                           reader, a failed or skipped second read, or an older run with no reader mark is never enough), no
                           provisional figure, no mark that the answer may be in a part not read, and NO number at stake (a number
                           code did not prove is "Check a value"). Basis "AI judgment, to be checked".
  "Check a value"          a number is at stake (`number_at_stake`): the judge's numbers holding a digit, a comparison code ran or
                           tried, a provisional figure, or a number with a unit in the verified paper quote (the app's unit reader;
                           "in" counts as inches only when no word follows it).
  "Missing information"    the value is left open or blank (the run's own flag or mark), or found on no page (as before).
  "Clarification question" a Question with no number at stake; also an AI finding on a held paper that falls short of (b).
  "Recommendation"         an AI finding (an AI opinion) from engineering knowledge, where no held rule book decides it; its
                           ask is advice ("should", never "shall").
  "Please confirm"         a confirmation (its own sheet and closed part of the page).
A review signed before this rule keeps the four classes it was signed with (`_severity_v1`): "Must fix" for (a) only, "Check a
value" for every other finding, "Missing information", "Please confirm"."""

from __future__ import annotations

import re

from . import aim_review
from .aim_review import answered as _answered
from .aim_review import formulas as _formulas
from .aim_review import steps as _steps
from .aim_review.always import TOPIC as ALWAYS_TOPIC
from .aim_review.fail_words import PAIRED_MARK
from .aim_review_gate import AI_MARK
from .aim_review_store import FAIL_BY_CODE, PASS_BY_CODE

MUST_FIX, CHECK, MISSING, CLARIFY, RECOMMEND, CONFIRM = (
    "Must fix",
    "Check a value",
    "Missing information",
    "Clarification question",
    "Recommendation",
    "Please confirm",
)
#: Most severe first: the order of the summary tiles and of a comment's points.
SEVERITIES = (MUST_FIX, CHECK, MISSING, CLARIFY, RECOMMEND, CONFIRM)
#: The classes of a review signed before `RULE_CLASSES_V2` (it keeps them).
SEVERITIES_V1 = (MUST_FIX, CHECK, MISSING, CONFIRM)
#: THE BASIS of a card, shown beside its class: how the finding is known (decided by code from the point's state).
BASIS_CODE = "Verified by code"
BASIS_AI = "AI judgment, to be checked"
BASIS_QUESTION = "Question for the contractor"
BASIS_ADVICE = "Engineering advice, no held rule book"
#: A point whose quote stands only in an AI's reading of a picture (or an equation as code wrote it): code compared nothing, so it is
#: never "Check a value" however many figures the reading holds (honesty review of #2129).
BASIS_READING = "AI reading of the picture"
BASES = (BASIS_CODE, BASIS_AI, BASIS_QUESTION, BASIS_ADVICE)
#: A point's source when a HELD rule book is its rule (`aim_review.steps.HELD`).
HELD = "held standard"
#: The sources whose rule is a held document's verified clause: a held standard, or a clause of the project contract or a
#: specification (`aim_review.contract_reqs`): judged and classed alike, never engineering advice.
CLAUSE_SOURCES = frozenset({HELD, aim_review.CONTRACT_REQUIREMENT})
#: The stored sources of an item from engineering knowledge, where no held rule book is its rule (`aim_review.checklist.KNOWLEDGE`,
#: `KNOWLEDGE_NOT_HELD`, and `book_names`' cited-not-held line). Another source (a held contract paper of the same package, an
#: older line with none) is not advice: its AI finding is a clarification question.
#: The source a HELD-clause finding is read with when it is not about its cited clause (`aim_review_held_quality`, card rule
#: `RULE_HELD_QUALITY`): engineering judgment, never the clause's verdict. Read time only; never a stored source.
JUDGMENT_SOURCE = "engineering judgment, not from a held standard (the cited clause is about something else)"
#: Its RULE SAYS: the card never shows the held clause as the basis of a finding that is not about it.
JUDGMENT_RULE_SAYS = "Engineering judgment, not from the cited clause"
ADVICE_SOURCES = frozenset(
    {
        "not from a held standard",
        "engineering knowledge (book not held)",
        "cited by the paper (book not held)",
        JUDGMENT_SOURCE,
    }
)
#: G2 (lead-4, 26 Nov 2026): a Question that asks to confirm, or raises a concern about, a value the paper is said to state, with
#: NO code-verified quote of it at any place, is never shown as if the paper stated it: it is open, "Missing information", and
#: its ask starts with this sentence. It is said both when no quote exists and when a quote exists that code could not find on
#: the page, so it claims neither (update 13 review N3: it goes to the contractor).
VALUE_NOT_SHOWN = (
    "We could not find this value on the page; please state it or point to it."
)
#: The card rules that change a comment's WORDING. A SIGNED review keeps the wording it was signed with: its sign-off records the
#: rules in force when it was signed (`aim_review_signoff.card_rules`), and a rule it did not record is not applied to it
#: (lead-4, 26 Nov 2026). An unsigned review takes every rule.
RULE_VALUE_NOT_SHOWN = "value_not_shown"
#: The six classes with their basis (owner's corrective action 5, 2 Dec 2026). A review signed before it keeps the four classes.
RULE_CLASSES_V2 = "classes_v2"
#: The COMPANY issued the paper (`paper_issuer.company_issued`) and the run recorded the marker when it started
#: (`aim_review_merge.per_issue_for`): every point and card is worded for the company ("Contract gap for COMPANY", never "Contractor
#: to ..."). Not a rule of every review (not in `CARD_RULES`): `aim_review_signoff.card_rules` adds it for such a run, and a
#: sign-off records it (`RECORDED_RULES`).
RULE_COMPANY_WORDS = "company_words"
#: The points a review used to hide, shown and labelled (`aim_review_to_confirm`, owner, 6 Dec 2026): a signed review keeps its points.
RULE_HIDDEN_CONFIRM = "hidden_points_confirm"
#: A page READ but with no point of the review on it is said on the page and in the file (`aim_review_pages_no_point.pages`,
#: builder's live walk of 6 Dec 2026). A review signed before it keeps its file byte for byte.
RULE_PAGES_WITHOUT_POINTS = "pages_without_points"
#: The same line for a WORD paper (its pages are reading units; `aim_review_pages_no_point`). A Word review signed before it keeps its
#: file byte for byte.
RULE_WORD_PAGES_WITHOUT_POINTS = "word_pages_without_points"
#: "N were used" also says how many of them gave at least one point (`aim_review_book_why.listed_and_used`; builder's live walk of
#: 6 Dec 2026: "20 of 20 used" while 4 gave a point). A review signed before it keeps its file byte for byte.
RULE_BOOKS_GAVE_POINTS = "books_gave_points"
#: One comment per finding with every basis kept, and one card for the values the vendor left blank (`aim_review_one_finding`; the
#: builder's comment-by-comment read of a live datasheet review, 6 Dec 2026). A review signed before them keeps its file byte for byte.
RULE_ONE_FINDING = "one_finding_all_bases"
RULE_BLANK_CARD = "vendor_blank_one_card"
#: ONE BLANK VALUE, ONE ROW (CRS output audit A2, 7 Dec 2026; `aim_review_one_finding.per_field` and `_same_missing`): a comment or
#: confirmation that is a list of values the vendor left blank (not one editor same-point group) over several fields (the exact
#: folded field name, `aim_review_one_finding.field_of`) is one per field; on one field and page the "Missing information" lines are
#: one row with every basis. Every other comment keeps its grouping (one finding over related fields stays one row: no duplicates).
#: A group an engineer decided keeps its lines and words; a review signed before it keeps its files byte for byte.
RULE_ONE_FIELD_PER_ROW = "one_field_per_row"
#: ONE DEFINITION OF ISSUED, AND THE CLIENT SHEET'S PROFESSIONAL LAYOUT (CRS output audit A9, A6, A7, A3, 7 Dec 2026): every file and
#: the page state the contractor's rows and points from ONE function (`aim_review_contractor.counts_of`, worded by
#: `aim_review_contractor.issued_statement`); the client sheet has a compact header, print setup and a concise COMPANY comment with
#: one basis line. A review signed before it keeps its files and statements byte for byte.
RULE_ISSUED_ONE_COUNT = "issued_one_count_client_v2"
#: A finding about wording, a citation, a number's or a tag's format or a spelling whose quote stands on a page reading that may be
#: garbled is held for the engineer, and a held-clause finding that is not about its clause is read as engineering judgment
#: (`aim_review_held_quality`, owner order of 7 Dec 2026). A review signed before it keeps its file byte for byte.
RULE_HELD_QUALITY = "reading_quality_and_clause_subject"
#: THE CRS EDITOR PASS (owner's acceptance targets, 7 Dec 2026; `aim_review_editor_pass`): the rows the review's own editor grouped at
#: its end, as code accepted them, are joined (rows of the same fields) and points of a list of blank values attached to the row
#: already asking them; code writes every word from the rows' own words. A review signed before it keeps its files
#: byte for byte; an unsigned review takes it only while its way-back switch is on (CRS_EDITOR_PASS_ENABLED).
RULE_EDITOR_PASS = "crs_editor_pass"
#: AI-FIRST OUTPUT (owner decision of 7 Dec 2026, "AI-first engineering review"; `aim_review_ai_first`): the AI's own label, words and
#: grouping reach the sheets unchanged; code's checks are FLAGS, never edits or removals. Under it the card rules that rewrite, regroup
#: or hold the AI's content (`AI_FIRST_BYPASSES`) are not in force. Only while its way-back switch is on (CRS_AI_FIRST_ENABLED); a
#: review signed before it keeps its files byte for byte.
RULE_AI_FIRST = "ai_first_output"
#: A comment's own card words (`aim_review_one_finding`): {"title", "we_ask"} in place of the lead line's.
OWN_WORDS = "card_words"
CARD_RULES = (
    RULE_VALUE_NOT_SHOWN,
    RULE_CLASSES_V2,
    RULE_HIDDEN_CONFIRM,
    RULE_PAGES_WITHOUT_POINTS,
    RULE_WORD_PAGES_WITHOUT_POINTS,
    RULE_BOOKS_GAVE_POINTS,
    RULE_ONE_FINDING,
    RULE_BLANK_CARD,
    RULE_ONE_FIELD_PER_ROW,
    RULE_ISSUED_ONE_COUNT,
    RULE_HELD_QUALITY,
    RULE_EDITOR_PASS,
)
#: The card rules whose effect is code rewriting, regrouping or holding the AI's content: never in force with `RULE_AI_FIRST`.
AI_FIRST_BYPASSES = (
    RULE_VALUE_NOT_SHOWN,
    RULE_ONE_FINDING,
    RULE_BLANK_CARD,
    RULE_ONE_FIELD_PER_ROW,
    RULE_HELD_QUALITY,
)
#: AI-first numbers as recorded at sign-off (`aim_review.calc_flags.recorded`; nothing recorded: off); unsigned: while the switch is on
RULE_AI_FIRST_NUMBERS = "ai_first_numbers"
RECORDED_RULES = (*CARD_RULES, RULE_AI_FIRST, RULE_COMPANY_WORDS, RULE_AI_FIRST_NUMBERS)


def rules_in_force(ai_first: bool | None = None) -> tuple[str, ...]:
    """The card rules an UNSIGNED review takes now: every rule, but the six classes only while their way-back switch is on
    (CRS_CLASSES_V2_ENABLED), the reading-quality and clause-subject rule only while its own is (AIM_HELD_QUALITY_ENABLED), and the
    editor pass only while its own is (CRS_EDITOR_PASS_ENABLED); AI-first output only while its own is (CRS_AI_FIRST_ENABLED), and then
    without `AI_FIRST_BYPASSES`. `ai_first` False: the rules with that switch off (a row an engineer decided before it, rebuilt as it
    was decided: `aim_review_ai_first`). A signed review takes what its sign-off recorded (`aim_review_signoff.card_rules`)."""
    from .config import settings

    off = set()
    if not bool(getattr(settings, "crs_classes_v2_enabled", True)):
        off.add(RULE_CLASSES_V2)
    if not bool(getattr(settings, "aim_held_quality_enabled", True)):
        off.add(RULE_HELD_QUALITY)
    if not bool(getattr(settings, "crs_editor_pass_enabled", True)):
        off.add(RULE_EDITOR_PASS)
    switch = bool(getattr(settings, "crs_ai_first_enabled", True))
    first = switch and ai_first is not False
    if first:
        off.update(AI_FIRST_BYPASSES)  # code's checks are flags (`aim_review_ai_first`)
    ai_first = (RULE_AI_FIRST,) if first else ()
    numbers = (RULE_AI_FIRST_NUMBERS,) if by_label() else ()
    return tuple(r for r in CARD_RULES if r not in off) + ai_first + numbers


_ABOUT_A_STATED_VALUE = ("confirm", "concern")
#: The shown labels of code's own verdict: the only ones that are "compared by code".
BY_CODE = frozenset({FAIL_BY_CODE, PASS_BY_CODE})
#: A card title has fewer than this many words.
TITLE_WORDS = 12
KNOWLEDGE = "Engineering knowledge (no held rule book)"


def decided_by_code(points: list[dict], boundary: str) -> dict | None:
    """The planner's measure (19 Nov 2026): how many of the review's points code decided, out of all its points. A point is
    decided by code when its shown label is code's own verdict (Pass or Fail, compared by code: `BY_CODE`);
    every other point is an AI reading, an AI opinion or a question. The count always comes with its denominator; None for a
    review with no points (no measure, never "0 of 0")."""
    total = len(points)
    if not total:
        return None
    n = sum(1 for p in points if p.get("shown_label") in BY_CODE)
    return {
        "count": n,
        "of": total,
        "sentence": f"{n} of {total} points decided by code (code compared the paper's value with the rule's limit); the other "
        f"{total - n} are AI readings, AI opinions or questions ({boundary}).",
    }


def _parts(code_note) -> list[str]:
    return [x.strip() for x in str(code_note or "").split(";") if x.strip()]


def _provisional(parts: list[str]) -> bool:
    return any(x.startswith(aim_review.PROVISIONAL) for x in parts)


def _missing(p: dict, parts: list[str]) -> bool:
    """The value is left open (the run's own flag or the Question's ask) or found on no page."""
    return bool(
        p.get("deferred")
        or p.get("ask") == "open"
        or any(x.startswith(_steps.NOT_ON_ANY_PAGE) for x in parts)
    )


def _severity_v1(p: dict) -> str:
    """The four classes a review signed before `RULE_CLASSES_V2` keeps: "Must fix" only for code's own Fail, "Check a value" for
    every other finding."""
    parts = _parts(p.get("code_note"))
    if p.get("shown_label") == FAIL_BY_CODE and not _provisional(parts):
        return MUST_FIX  # code's own verdict only, never an AI opinion
    return MISSING if _missing(p, parts) else CHECK


def stake_of(numbers, compare_kind, quote: str, code_note) -> bool:
    """Is a NUMBER at stake? By code from the stored state: the judge gave a paper figure or a rule limit, code ran or tried a
    comparison (`compare_kind`), the figure is provisional (a stated figure beside a who-supplies note), or the code-verified paper
    quote holds a number with a unit the app's unit reader knows (`claims.extract_measurements`, never a word list)."""
    from . import claims

    nums = numbers if isinstance(numbers, dict) else {}
    if any(
        _DIGIT.search(str(nums.get(k) or "")) for k in ("paper_value", "rule_value")
    ):
        return True  # a figure, never "N/A", a material name or "not stated"
    if compare_kind or _provisional(_parts(code_note)):
        return True
    found = claims.extract_measurements(str(quote)) if quote else ()
    return any(not _word_after_in(m, str(quote)) for m in found)


_DIGIT = re.compile(r"\d")


def _word_after_in(m, quote: str) -> bool:
    """A figure the unit reader read as INCHES ("in") that is the preposition: a word follows it ("see Note 3 in Annex B", "page 4
    in the table"). "2 in", "2 in, ...", "2 in x 3 in" stay inches."""
    if str(m.raw_unit).strip().casefold() != "in":
        return False
    after = re.compile(re.escape(str(m.raw_value)) + r"\s*in\b\s*(?P<next>\S*)")
    hits = [h.group("next") for h in after.finditer(quote)]
    return bool(hits) and all(
        re.match(r"[A-Za-z]", n) and n not in ("x", "X") for n in hits
    )


def class_facts(row: dict, numbers, compare_kind: str) -> dict:
    """The facts a class rests on, read from the STORED line before a hidden book's clause, numbers and code note are masked
    (`aim_review_view.line_view`), so every viewer sees the same class: {"number_at_stake", "has_clause", "missing"}."""
    quote = place_text(row)
    reading = from_reading(row.get("code_note"))
    return {
        "number_at_stake": not reading
        and not by_label()
        and stake_of(numbers, compare_kind, quote, row.get("code_note")),
        "from_reading": reading,
        "has_clause": bool(str(row.get("clause") or "").strip()),
        "missing": _missing(row, _parts(row.get("code_note"))),
    }


def from_reading(code_note) -> bool:
    """Does the point's quote stand only in a reading (`aim_review.parts.qualify`'s note)? Read on the STORED note."""
    from .aim_review.parts import AI_READ, EQUATION

    return any(x.startswith((AI_READ, EQUATION)) for x in _parts(code_note))


def by_label() -> bool:
    """AI-first numbers (`aim_review.updates.ai_first`): a number never sets a class; the AI's label does (no number at stake)."""
    from .aim_review.updates import ai_first

    return ai_first()


def number_at_stake(p: dict) -> bool:
    """`stake_of` for a point. The page's points carry it computed from the STORED line before a hidden book is masked
    (`aim_review_view.line_view`), so every viewer sees the same class. A point resting on a reading: never."""
    if "number_at_stake" in p:
        return bool(p["number_at_stake"])
    if from_reading(p.get("code_note")) or by_label():
        return False
    return stake_of(
        p.get("numbers"), p.get("compare_kind"), place_text(p), p.get("code_note")
    )


def _ai_must_fix(p: dict, parts: list[str]) -> bool:
    """Must fix (b): the AI's non-compliance finding, substantiated as far as code can check it without a number (see the module)."""
    clause = p["has_clause"] if "has_clause" in p else bool(p.get("clause"))
    held_mark = any(x.split(":", 1)[0].strip() in aim_review.HELD_MARKS for x in parts)
    readers_differ = bool(p.get("readers")) or any(
        x.startswith(aim_review.READERS_DIFFER) for x in parts
    )
    # the second reader's agreement must be RECORDED (a state word every viewer keeps): no mark means one reader only
    agreed = aim_review.TWO_READERS_AGREE in {x.split(":", 1)[0].strip() for x in parts}
    return (
        p.get("label") == "Not met"
        and p.get("source") in CLAUSE_SOURCES
        and bool(place_text(p))
        and clause
        and agreed
        and not readers_differ
        and not held_mark
        and not _provisional(parts)
        and not number_at_stake(p)
    )


def basis_of(p: dict) -> str:
    """How a point is known: code's own comparison, a Question, advice from engineering knowledge, else an AI judgment."""
    if p.get("shown_label") in BY_CODE:
        return BASIS_CODE
    if p.get("shown_label") == "Question" or p.get("label") == "Question":
        return BASIS_QUESTION
    return BASIS_ADVICE if p.get("source") in ADVICE_SOURCES else BASIS_AI


#: The AI's own severity words (`aim_review.comment_bar.SEVERITIES`) and the class each is shown as; "clarification" decides nothing.
STORED_CLASS = {"must fix": MUST_FIX, "should fix": CHECK}


def stored_severity(parts: list[str]) -> str:
    """The stored severity word of a point ("severity: should fix" in its code note) when it names a fix, else ""."""
    for x in parts:
        head, _, tail = x.partition(":")
        if head.strip() == "severity" and tail.strip().lower() in STORED_CLASS:
            return tail.strip().lower()
    return ""


def point_class(p: dict) -> tuple[str, str]:
    """(class, basis) of ONE point under `RULE_CLASSES_V2`, by code from its recorded state only (the module says each class)."""
    parts = _parts(p.get("code_note"))
    basis = basis_of(p)
    if p.get("shown_label") == FAIL_BY_CODE and not _provisional(parts):
        return MUST_FIX, basis
    if p["missing"] if "missing" in p else _missing(p, parts):
        return MISSING, basis
    stored = stored_severity(parts)
    if stored:  # the AI's own severity as it was stored (label only; a value left open is still Missing, above)
        return STORED_CLASS[stored], basis
    # code compared nothing on a reading: a question to clarify, never "Check a value"
    if p["from_reading"] if "from_reading" in p else from_reading(p.get("code_note")):
        return CLARIFY, BASIS_READING
    if number_at_stake(p):
        return CHECK, basis
    if _ai_must_fix(p, parts):
        return MUST_FIX, basis
    if basis == BASIS_ADVICE:
        return RECOMMEND, basis
    return CLARIFY, basis


def point_severity(p: dict, rules: tuple[str, ...] | None = None) -> str:
    """The class of ONE point, by code from its recorded state only, under the card `rules` that apply (`rules_in_force` when none
    is given): the six classes, or a signed review's four."""
    rules = rules_in_force() if rules is None else rules
    return point_class(p)[0] if RULE_CLASSES_V2 in rules else _severity_v1(p)


def title(p: dict) -> str:
    """A one-line title (fewer than `TITLE_WORDS` words) from the point's checklist item topic, else its field."""
    topic = str(p.get("topic") or "")
    if (
        topic.strip().lower() == ALWAYS_TOPIC
    ):  # an always-checked item has no subject of its own: the field is the subject
        topic = ""
    if (
        p.get("source") == JUDGMENT_SOURCE
    ):  # the item's topic is the unrelated clause's: the field is the subject
        topic = ""
    words = str(topic or p.get("field") or "Comment").replace("\n", " ").split()
    short = " ".join(words[: TITLE_WORDS - 1]).strip(" .;:,")
    return short + (" ..." if len(words) >= TITLE_WORDS else "")


def rule_says(p: dict) -> str:
    """The rule a point rests on as the viewer may see it (a hidden book is already masked): the checklist item's own few words (its
    topic), then the book and clause, with code's comparison when made. A finding read as engineering judgment because it is not
    about its cited clause (`JUDGMENT_SOURCE`) says so, never the clause."""
    if p.get("source") == JUDGMENT_SOURCE:
        return JUDGMENT_RULE_SAYS
    if p.get("source") not in CLAUSE_SOURCES:
        return KNOWLEDGE
    rule = " ".join(
        x for x in (p.get("standard"), p.get("clause") and f"clause {p['clause']}") if x
    )
    said = " ".join(str(p.get("topic") or "").split())
    rule = f"{said} ({rule})" if said and rule else (rule or said)
    return (
        f"{rule}: {p['compared']}"
        if p.get("compared") and rule
        else (rule or p.get("compared") or "")
    )


_TAG = re.compile(r"\(([^()]*)\)\s*$")
#: A row number the sheet prints before a label ("74   Rated area").
_ROW_NO = re.compile(r"^\s*\d{1,3}\s+")


def is_blank(quote: str, field: str) -> bool:
    """The quote is only the field's own label (with a printed row number): the paper's value is blank. Read against the field's own
    words, never a list of values: a quote with any other word or number is a value."""
    words = re.findall(r"\w+", _ROW_NO.sub("", str(quote or "")).lower())
    label = set(re.findall(r"\w+", str(field or "").lower()))
    return bool(words) and all(w in label for w in words)


def place_text(m: dict) -> str:
    """What the paper says at one place: the code-verified quote, or NOTHING. A quote that is only the field's own label states no
    value; it is left out, never replaced by a summary word such as "blank" (planner 19 Nov, item 2)."""
    quote = " ".join(str(m.get("quote") or "").split())
    if not quote or m.get("quote_unverified") or is_blank(quote, m.get("field") or ""):
        return ""
    return quote


def _places(members: list[dict]) -> list[dict]:
    """APPLIES TO: ONE chip per field (planner 19 Nov, item 3), with every page the field stands on; the tag is the field's last bracket
    (a valve tag, a sheet). `page` stays the first page and `quote` is that page's own quote (older readers); `quotes` holds every member's quote with its own page; `value` is what the paper says there when it says the same on
    every page, else nothing (the quotes are under the card's evidence)."""
    out: dict[str, dict] = {}
    for m in members:
        field = str(m.get("field") or "")
        item = out.setdefault(
            field,
            {
                "page": m.get("page"),
                "pages": [],
                "field": field,
                "quote": "",
                "quotes": [],
                "tag": ((_TAG.search(field) or [None, ""])[1]).strip(),
                "values": [],
            },
        )
        page = m.get("page")
        if page is not None and page not in item["pages"]:
            item["pages"].append(page)
        quote = (m.get("quote") or "").strip()
        if quote and {"page": page, "quote": quote} not in item["quotes"]:
            item["quotes"].append(
                {"page": page, "quote": quote}
            )  # every quote stays with ITS OWN page
        text = place_text(m)
        if text and text not in item["values"]:
            item["values"].append(text)
    for item in out.values():
        item["pages"].sort()
        if item["pages"]:
            item["page"] = item["pages"][0]
        item["quotes"].sort(
            key=lambda q: (q["page"] is None, q["page"] if q["page"] is not None else 0)
        )
        item["quote"] = next(
            (q["quote"] for q in item["quotes"] if q["page"] == item["page"]), ""
        )  # older readers: the first page's own quote
        values = item.pop("values")
        item["value"] = values[0] if len(values) == 1 else ""
    return list(out.values())


#: PAPER SAYS of a comment none of whose points quotes the paper (16 Dec 2026, all-kinds audit: issued rows had a blank cell): why.
NO_QUOTE_WORDS = "no quote: the point is about something the paper does not state"
#: ... and for points whose quote code could not use (not found on its page, or only the field's own label): said as such, never
#: as the paper saying nothing.
NO_USABLE_QUOTE_WORDS = "no quote shown: code did not find a usable quote on the page"


def paper_says(members: list[dict]) -> str:
    """PAPER SAYS: each distinct text once, with every page it stands on ("page 1, 2: <text>"), in first-seen order; for points none
    of which quotes the paper, `NO_QUOTE_WORDS` (never a blank cell)."""
    if members and not any(place_text(m) for m in members):
        quoted = any(str(m.get("quote") or "").strip() for m in members)
        return NO_USABLE_QUOTE_WORDS if quoted else NO_QUOTE_WORDS
    seen: dict[str, list] = {}
    for m in members:
        text = place_text(m)
        if not text:
            continue
        pages = seen.setdefault(text, [])
        if m.get("page") is not None and m["page"] not in pages:
            pages.append(m["page"])
    if len(seen) == 1 and len(next(iter(seen.values()))) <= 1:
        return next(
            iter(seen)
        )  # one text at one place: the card header already says the page
    out = []
    for text, pages in seen.items():
        where = (
            ""
            if not pages
            else ("page " if len(pages) == 1 else "pages ")
            + ", ".join(map(str, pages))
            + ": "
        )
        out.append(where + text)
    return " | ".join(out)


def proven(members: list[dict]) -> str:
    """How the card is proven: by code only when code's own verdict (Pass or Fail, compared by code) stands on a point of it; an
    AI opinion beside a comparison (a paper pairing, a knowledge item, a comparison that could not run) is an AI reading."""
    return (
        "compared by code"
        if any(m.get("shown_label") in BY_CODE for m in members)
        else AI_MARK
    )


def value_not_shown(members: list[dict]) -> bool:
    """True when a member asks to confirm, or raises a concern about, a stated value and NO member has a code-verified quote of
    it (`place_text`): the claim that the paper states it is unproven (G2)."""
    asks_about_value = any(
        m.get("label") == "Question" and m.get("ask") in _ABOUT_A_STATED_VALUE
        for m in members
    )
    return asks_about_value and not any(place_text(m) for m in members)


#: Before each other line's own ask in the "We ask" of one issue raised twice (`joined_ask`).
ALSO_ASKED = "Also:"


def _ask_of(m: dict) -> str:
    return (m.get("comment") or "").replace(_steps.PAIRED_NOTE, "")


def _whole(text: str) -> str:
    """A part's whole text for the comparison: spacing made single, one trailing full stop ignored, the case kept ("10 MW" is not
    "10 mW"). Never cut into sentences: a short form's stop ("dia.", "thk.", "U.S.") is not a sentence end (REVIEW.md)."""
    t = " ".join(text.split())
    return t[:-1] if t.endswith(".") else t


def joined_ask(lead: dict, members: list[dict], once: bool = False) -> str:
    """The "We ask" of one issue raised as a Question and an AI opinion: the lead finding's words, then each other line's own ask that
    says something else (line order), so the contractor copy loses neither. Under the one count (`once`; a review signed before it
    keeps its bytes) a part is not said again after "Also:" only when its WHOLE text equals an earlier part's (or the lead's) exactly
    (`_whole`); a missed repeat is weak, a dropped distinct ask is wrong."""
    asks = [_ask_of(lead)]
    said = {_whole(asks[0])}
    for m in members:
        own = _ask_of(m).strip()
        if m is not lead and own and all(own != a.strip() for a in asks):
            if once and _whole(own) in said:
                continue
            asks.append(own)
            said.add(_whole(own))
    return "\n".join([asks[0], *(f"{ALSO_ASKED} {a}" for a in asks[1:])])


def own_ask(comment: dict, members: list[dict], once: bool = False) -> str:
    """A comment's own "We ask" before its class words (advice, a value not shown, a to-confirm or COMPANY heading): its own card
    words, else its lead line's ask (one issue raised twice: every line's, `joined_ask`; `once` under the one count)."""
    lead = comment.get("joined_lead")
    first = next((m for m in members if m["n"] == lead), members[0])
    own = (comment.get(OWN_WORDS) or {}).get("we_ask")
    return own or (_ask_of(first) if lead is None else joined_ask(first, members, once))


def _rules_said(first: dict, members: list[dict], lead) -> str:
    """The rule of a plain comment; a card of several rules names every one, the lead's first (each sub-point's rule kept)."""
    if lead is None:
        return rule_says(first)
    return "; ".join(dict.fromkeys(r for r in map(rule_says, [first, *members]) if r))


def _class_of(first: dict, members: list[dict], v2: bool) -> tuple[str, str | None]:
    """(class, basis) of a comment: its most severe point's, the lead point first on a tie. A signed review's four classes carry
    no basis."""
    if not v2:
        return min(map(_severity_v1, members), key=SEVERITIES.index), None
    ordered = [first, *(m for m in members if m is not first)]
    return min(map(point_class, ordered), key=lambda c: SEVERITIES.index(c[0]))


#: The word of an obligation, outside quotation marks (a quote of the paper or a book keeps its own words).
_SHALL = re.compile(r"\b(S|s)hall\b")
#: The typographic quotation marks, by code point: double and single curly, low double, double and single angle, prime marks.
_LDQ, _RDQ, _LSQ, _RSQ, _LOW = (
    chr(0x201C),
    chr(0x201D),
    chr(0x2018),
    chr(0x2019),
    chr(0x201E),
)
_LAQ, _RAQ, _LSAQ, _RSAQ, _PRIMES = (
    chr(0xAB),
    chr(0xBB),
    chr(0x2039),
    chr(0x203A),
    chr(0x2032) + chr(0x2033),
)
#: Every quotation form: its opening mark and the marks that may close it (straight double and single, curly double and single,
#: low double closed by a curly one, double and single angle).
_CLOSES = {
    '"': '"',
    "'": "'",
    _LDQ: _RDQ,
    _LSQ: _RSQ,
    _LOW: _LDQ + _RDQ,
    _LAQ: _RAQ,
    _LSAQ: _RSAQ,
}
_STRAY_CLOSERS = _RDQ + _RSQ + _RAQ + _RSAQ
#: An apostrophe inside a word ("contractor's", the same with a curly one) is no quotation mark.
_APOSTROPHE = re.compile(r"(?<=[A-Za-z])['" + _RSQ + r"](?=[A-Za-z])")
#: An inch or foot mark after a figure (2", 3') makes the pairing of quotation marks unreliable.
_MEASURE_MARK = re.compile(r"\d\s?[\"'" + _PRIMES + "]")


def _quoted_spans(text: str) -> list[tuple[int, int]] | None:
    """The [start, end) of every quoted span, or None when the marks do not pair (then nothing may be rewritten)."""
    if _MEASURE_MARK.search(text):
        return None
    plain = _APOSTROPHE.sub("a", text)  # same length: positions stay
    spans, i = [], 0
    while i < len(plain):
        ch = plain[i]
        if ch in _STRAY_CLOSERS:
            return None  # a closing mark with no opening one
        if ch in _CLOSES:
            end = next(
                (j for j in range(i + 1, len(plain)) if plain[j] in _CLOSES[ch]), None
            )
            if end is None:
                return None  # an opening mark that never closes
            spans.append((i, end + 1))
            i = end + 1
            continue
        i += 1
    return spans


def as_advice(text: str) -> str:
    """A Recommendation's ask is advice: "shall" OUTSIDE every quotation becomes "should" (no held rule book requires it). A quote
    keeps its own words; when the quotation marks do not pair (or an inch or foot mark is present), nothing is rewritten."""
    text = text or ""
    spans = _quoted_spans(text)
    if spans is None:
        return text
    out, at = [], 0
    for start, end in [*spans, (len(text), len(text))]:
        out += [
            _SHALL.sub(lambda m: m.group(1) + "hould", text[at:start]),
            text[start:end],
        ]
        at = end
    return "".join(out)


def card(
    comment: dict,
    members: list[dict],
    confirmation: bool = False,
    rules: tuple[str, ...] | None = None,
) -> dict:
    """The card fields of one comment, from its member points (in line order). `rules`: the card rules that apply
    (`rules_in_force` unless the review's sign-off recorded fewer). With `RULE_COMPANY_WORDS` the ask is an internal "Contract gap
    for COMPANY" and a Question is one for COMPANY, never the contractor (`paper_issuer`)."""
    rules = rules_in_force() if rules is None else rules
    company = RULE_COMPANY_WORDS in rules
    v2 = RULE_CLASSES_V2 in rules
    lead = comment.get(
        "joined_lead"
    )  # one issue raised as a Question and an AI opinion (`aim_review_merge.joined`)
    first = next((m for m in members if m["n"] == lead), members[0])
    unshown = (
        RULE_VALUE_NOT_SHOWN in rules and not confirmation and value_not_shown(members)
    )
    severity, basis = _class_of(first, members, v2)
    if confirmation:
        severity, basis = CONFIRM, (basis_of(first) if v2 else None)
        # the AI's own reading, never a question to the contractor (`aim_review_to_confirm`)
        if comment.get("to_confirm") and v2:
            basis = BASIS_ADVICE if first.get("source") in ADVICE_SOURCES else BASIS_AI
    elif unshown:
        severity, basis = MISSING, (BASIS_QUESTION if v2 else None)
    own = comment.get(OWN_WORDS) or {}
    ask = own_ask(comment, members, RULE_ISSUED_ONE_COUNT in rules)
    if severity == RECOMMEND:
        ask = as_advice(ask)
    ask = f"{VALUE_NOT_SHOWN} {ask}".strip() if unshown else ask
    if confirmation and comment.get("to_confirm"):
        from .aim_review_to_confirm import ask as to_confirm_ask
        from .aim_review_to_confirm import knowledge

        # an item from engineering knowledge is advice: it is never asked to "meet this requirement"
        ask = to_confirm_ask(comment["to_confirm"], ask, advice=knowledge(first))
    if company:
        from . import paper_issuer

        ask = paper_issuer.headed(ask)
        basis = paper_issuer.basis_question() if basis == BASIS_QUESTION else basis
    return {
        "severity": severity,
        # how the finding is known, beside its class (None: a review signed before the six classes)
        "basis": basis,
        "title": own.get("title") or title(first),
        "paper_says": paper_says(members) if members else comment.get("quote") or "",
        "rule_says": _rules_said(first, members, lead),
        "we_ask": ask,
        # who answers the comment: the COMPANY itself for a paper it issued (an internal contract gap), else the contractor
        **({"audience": "company"} if company else {}),
        # G2: an unproven stated value is asked as open, on every comment (one place or many); the points keep their own ask
        **({"ask": "open"} if unshown else {}),
        "applies_to": _places(members),
        "proven": proven(members),
        "readers": readers_of(members),
        # internal AI process (never the comment, never the contractor copy): the team file's note column and the card's tag
        "paired": any(PAIRED_MARK in str(m.get("code_note") or "") for m in members),
        # a part the paper answers was cut out of a member's comment (S4b): the page and the full text before (team only)
        "cut": [
            c
            for m in members
            for c in _answered.cuts_of(m.get("code_note"))
            + _formulas.replaced_of(m.get("code_note"))
        ],
    }


def add(
    comments: list[dict],
    confirmations: list[dict],
    points: list[dict],
    rules: tuple[str, ...] | None = None,
) -> dict[str, int]:
    """Every comment and confirmation gets its card fields (in place), under the card `rules` that apply to this review
    (`rules_in_force` when none is given). With `RULE_COMPANY_WORDS` every point's and comment's own words are worded for the COMPANY
    first (`paper_issuer.address`: the page, All points and the Comments sheet say the same). Returns the count per class (the
    summary tiles): the six classes, or a signed review's four."""
    rules = rules_in_force() if rules is None else rules
    if RULE_COMPANY_WORDS in rules:
        from . import paper_issuer

        for p in [*points, *comments, *confirmations]:
            p["comment"] = paper_issuer.address(p.get("comment") or "")
    if RULE_AI_FIRST in rules:  # the AI's own words and class (`aim_review_ai_first`)
        from . import aim_review_ai_first

        return aim_review_ai_first.add(comments, confirmations, points, rules)
    by_n = {p["n"]: p for p in points}
    counts = dict.fromkeys(SEVERITIES if RULE_CLASSES_V2 in rules else SEVERITIES_V1, 0)
    for group, confirm in ((comments, False), (confirmations, True)):
        for c in group:
            members = [by_n[n] for n in sorted(c.get("lines") or [c["n"]]) if n in by_n]
            c.update(card(c, members or [c], confirm, rules))
            counts[c["severity"]] += 1
    return counts


#: The wording a run made before the readers moved out of the comment text: "To be checked: the two readers differ. First reader
#: (<label>): <the ask> Second reader (<label>): <reason>". Read back so an older run shows the same plain ask and tag.
_OLD_FRAME = re.compile(
    r"^To be checked: the two readers differ\.\s*First reader \((?P<first>[^)]*)\):\s*(?P<ask>.*?)(?:\s*Second reader \((?P<second>[^)]*)\):\s*(?P<why>.*))?$",
    re.DOTALL,
)
_NOTE = re.compile(
    r"readers differ: first (?P<first>[^,;]*), second (?P<second>[^:;]*)(?::\s*(?P<why>[^;]*))?"
)


def split_readers(
    comment: str, code_note, hidden: bool = False
) -> tuple[str, dict | None]:
    """(the comment's plain words, the readers' tag or None). A run made now keeps the first reader's plain ask as the comment and
    the readers in its code note; an older run's comment carried them in its text and is read back here. The tag: {"first", "second",
    "reason"}; for a line of a book the viewer may not open only {"first": "", "second": "", "reason": ""} (the words may hold rule
    words, rule 5)."""
    text = str(comment or "")
    old = _OLD_FRAME.match(text)
    found = _NOTE.search(str(code_note or ""))
    tag = None
    if old:
        text = old.group("ask").strip()
        tag = {
            "first": old.group("first") or "",
            "second": old.group("second") or "",
            "reason": (old.group("why") or "").strip(),
        }
    if found:
        tag = {
            "first": found.group("first").strip(),
            "second": found.group("second").strip(),
            "reason": (found.group("why") or "").strip(),
        }
    elif tag is None and "readers differ" in str(code_note or ""):
        tag = {"first": "", "second": "", "reason": ""}
    if tag is not None and hidden:
        tag = {"first": "", "second": "", "reason": ""}
    return text, tag


def readers_of(members: list[dict]) -> dict | None:
    """The tag of a card: the first member that carries one."""
    return next((m["readers"] for m in members if m.get("readers")), None)
