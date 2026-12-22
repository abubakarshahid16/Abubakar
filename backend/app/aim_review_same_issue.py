"""DUPLICATE-COMMENT STEP 4: THE AI GROUPS, CODE JOINS (planner, 16 Dec 2026; owner: the client CRS repeats one point in reworded rows).

REVIEW.md, 7 Dec 2026: code cannot prove that an AI-written sentence keeps the meaning; let the AI group, let code write the words.
Step 3 (`aim_review_issue_join`) joins only word-for-word repeats and flags the rest for the team. This step asks the AI which of
those FLAGGED pairs are the same decision for the contractor (one thing to fix), and code joins a group only when it passes every
guard; the joined row is written by the same code as any joined row, from the lines' own words (no AI word reaches a row).

  * WHEN: at the end of a general review (`aim_review_jobs._done`, before the CRS editor pass), for a run that recorded the issue
    record, when code flagged at least one pair (`aim_review_issue_join.pairs`). ONLY on the connected Claude app (MCP, USD 0;
    owner, 16 Dec 2026: Claude-only reasoning, never the local model and no paid call). A review on the Claude API, an app that is
    away, or a Local only review: nothing is joined and the run says "Repeats not grouped: <why>" (`APP_AWAY`, `LOCAL_WORDS`); the
    step-3 rows and flags stay exactly as they were. A signed review, or the way-back switch off (AIM_AI_SAME_ISSUE_ENABLED): no call.
  * WHAT IT SEES (step `STEP`, answer key `KEY`): the flagged lines (id L1..., page, field, class, an opaque rule-book label B1...,
    clause, the verified quote, the comment, the action) and the flagged pairs (P1...). Never a line resting on a rule book the
    starter may not open, a line naming a paper whose id is not stored, or one whose documents the send gate does not let go
    (counted). Two lines of different parts (a comment and a please-confirm) are not offered.
  * WHAT CODE ACCEPTS (`check`): a group of offered line ids, each line in one group only, EVERY two lines of it an offered pair (a
    clique; never a chain) that passes `guard`: the same page or the same field; the same equipment tags code read; the same stored
    numbers; the same numbers WITH THEIR UNITS as code reads them in the comment and the action (case kept: 10 MPa is not 10 mPa;
    10 bar g is not 10 bar a); the same number words; no pair of opposite words or phrases (`OPPOSITES`: maximum / minimum,
    missing / present, upstream / downstream, normally open / normally closed, required / not required ...); no word negated
    (not, no, without) on one line and stated plainly on the other (`negated`); and two comments never one or two words apart (such a word decides the meaning: shall / shall
    not, Two / Three). A guard only REFUSES (a missed join is weak, a false join wrong). Anything else is refused and counted.
  * WRITTEN: `ai_joined` links (`aim_review_issues.ai_join`, made by "ai", line numbers only) and one line of the run's calls with
    the counts. SHOWN: one row, the strongest class first, every line's own words, basis and rule beside it, the full "We ask"; the
    team flag `aim_review_issue_join.AI_JOINED`; the first sheets count code's joins and the AI's apart.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from datetime import UTC, datetime

log = logging.getLogger(__name__)

STEP = "aim_same_issue_groups"
KEY = "same_issue_groups"
MAX_TOKENS = 4000
#: At most this many flagged pairs are offered in one call (the rest stay flagged, counted).
MAX_PAIRS = 150
#: The words shown in place of a hidden thing are never sent; a line's own words are cut at this length in the request.
WORDS = 600

APP_AWAY = "the Claude app was not connected"
LOCAL_WORDS = "a Local only review sends nothing to Claude"
STOPPED_WORDS = "the review stopped before its end"
SIGNED_WORDS = "the review was signed while the AI was asked"
NOT_OFFERED = "lines not offered (a rule book the starter may not open, or a document the send gate does not let go)"
TOO_MANY = "flagged pairs over the limit of one call, not offered"
UNKNOWN, TWICE, NOT_A_PAIR, DECIDED = (
    "a group naming a line that was not offered",
    "a line in two groups",
    "two lines of a group that code had not flagged as a pair",
    "a group touching a row an engineer decided meanwhile",
)
#: Guard refusals (`guard`), counted by reason, never with text.
NOT_SAME_PLACE, TAGS, STORED_NUMBERS, NUMBERS, NUMBER_WORDS, OPPOSITE, NEGATED, NEAR = (
    "neither the same page nor the same field",
    "different equipment tags",
    "different stored numbers",
    "different numbers or units in the comment or the action",
    "different number words",
    "opposite words",
    "a word negated (not, no, without) on one line only",
    "sentences one or two words apart (such a word decides the meaning)",
)

#: Pairs of words or phrases of opposite meaning (each side may list several spellings, words in lower case, a hyphen read as a
#: space): two lines are never joined when one says the first side and not the second and the other the second and not the first.
#: A longer phrase is read before the words inside it ("normally closed" is not also "closed", "counter clockwise" is not
#: "clockwise", "not required" is not "required"). A refusal list only (it can only stop a join).
OPPOSITES = (
    ("maximum", "minimum"), ("max", "min"), ("upper", "lower"), ("highest", "lowest"), ("high", "low"), ("missing", "present"),
    ("absent", "present"), ("inlet", "outlet"), ("open", "closed"), ("internal", "external"), ("inside", "outside"),
    ("positive", "negative"), ("stainless", "carbon"), ("increase", "decrease"), ("above", "below"), ("hot", "cold"),
    ("before", "after"), ("more", "less"), ("larger", "smaller"), ("none", "some"),
    ("upstream", "downstream"), ("horizontal", "vertical"), ("left", "right"), ("supply", "return"),
    ("suction", "discharge"), ("indoor", "outdoor"), ("primary", "secondary"), ("duty", "standby"),
    ("clockwise", ("anticlockwise", "anti clockwise", "counterclockwise", "counter clockwise")),
    ("normally open", "normally closed"), ("fail open", "fail closed"),
    (("required", "shall", "must", "shall be provided", "is required"),
     ("not required", "shall not", "must not", "need not", "not needed", "not to be provided", "is not required")),
)  # fmt: skip
#: The words that negate the word they stand before (`negated`), and the small words skipped to reach it ("not be", "no such").
#: "can't", "isn't", "cannot" are read as "can not", "is not" (`_unshort`), so "not" covers them.
NEGATORS = frozenset(
    {"not", "no", "without", "never", "lacks", "lack", "lacking", "lacked"}
)
_SHORT = re.compile(
    r"\b(can)not\b|\b([A-Za-z]+)n['\u2019\u2018\u02bc`]t\b", re.IGNORECASE
)
_SHORT_WORDS = {"wo": "will", "ca": "can", "sha": "shall"}


def _unshort(text) -> str:
    """'cannot', "can't", "isn't", "won't" (straight or curly apostrophe) as 'can not', 'is not', 'will not'."""

    def one(m: re.Match) -> str:
        if m.group(1):
            return f"{m.group(1)} not"
        stem = m.group(2)
        return f"{_SHORT_WORDS.get(stem.casefold(), stem)} not"

    return _SHORT.sub(one, str(text or ""))


_SKIP = frozenset({"be", "been", "being", "a", "an", "the", "any", "such", "to"})
#: The words that end the run a negation attaches to (verbs of being, prepositions, joining words).
_JOIN = frozenset(
    [
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "has",
        "have",
        "had",
        "shall",
        "must",
        "will",
        "may",
        "can",
        "should",
        "for",
        "of",
        "in",
        "on",
        "at",
        "to",
        "and",
        "or",
        "by",
        "from",
        "with",
        "as",
        "that",
        "which",
        "per",
        "than",
        "nor",
        "but",
        "if",
    ]
)
_TOKEN = re.compile(r"[A-Za-z]+|[^\sA-Za-z]")
NUMBER_WORD_SET = frozenset(
    [
        "zero",
        "one",
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
        "ten",
        "eleven",
        "twelve",
        "single",
        "double",
        "triple",
        "twice",
        "once",
    ]
)
_WORD = re.compile(r"[A-Za-z]+")
_UNIT_STOP = re.compile(r"[,;:()\[\]{}\n.]")

TASK = """TASK - WHICH LINES ARE THE SAME POINT FOR THE CONTRACTOR. Below are lines of one review of one document, written by different
reviewers (a writer, a checking engineer, a page-by-page reader). Code listed the PAIRS of lines that may raise one point twice: the
same quoted statement, the same requirement and field on another page, or the same field under two rule books. Say which lines are
the SAME decision for the contractor: fixing one fixes the other, so one comment row is enough. You do NOT write any words: code
builds the joined row from the lines' own words, each line kept.
1. Same only when they ask the contractor to fix the same thing. Never when they ask for different things, different values or
   units, a minimum against a maximum, one says something is missing and the other that it is present, or when two rule books
   state opposite requirements.
2. A group may hold only lines every two of which are a listed pair. Leave out anything you are not sure of.
Reply with ONE JSON object only and no other words, in this shape (the ids here are a shape example only, not lines of this review):
{"same_issue_groups": [{"lines": ["L0", "L00"]}]}
An empty list when no pair is the same point.
THE LINES (one per row):
%(lines)s
THE PAIRS (one per row: id, the two lines, why code listed them):
%(pairs)s"""

#: Why code listed a pair, as the AI is told (`aim_review_issue_join.flag_kind`).
WHY = {
    "possible": "the same quoted statement, and the same field or requirement",
    "page": "the same requirement and field on another page",
    "books": "the same field on the same page under two rule books",
    # a "possible" pair flagged only as the checking engineer's add on the writer's statement (`issue_join.repeat_only`)
    "repeat": "the same quoted statement, raised by the first reviewer and again by the checking reviewer",
}


def on() -> bool:
    """The way-back switch (AIM_AI_SAME_ISSUE_ENABLED)."""
    from .config import settings

    return bool(getattr(settings, "aim_ai_same_issue_enabled", True))


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _fold(text) -> str:
    return " ".join(str(text or "").split())


# ------------------------------------------------------------------ the guards (code only; each can only refuse)


def numbers_of(text: str) -> Counter:
    """The numbers code reads in a text (`numparse.find_numbers`), each with its sign and the unit written after it (its first word,
    and a second word of one letter: "bar g"), case kept."""
    from .numparse import canonical, find_numbers

    out: Counter = Counter()
    text = str(text or "")
    for n in find_numbers(text):
        after = _UNIT_STOP.split(text[n.end : n.end + 40], 1)[0].split()
        unit = after[0] if after and not after[0][0].isdigit() else ""
        if unit and len(after) > 1 and len(after[1]) == 1 and after[1].isalpha():
            unit = f"{unit} {after[1]}"
        out[(canonical(n), n.sign or "", unit)] += 1
    return out


def _words(text: str) -> set[str]:
    return {w.casefold() for w in _WORD.findall(str(text or ""))}


def _lower_words(text: str) -> list[str]:
    return [w.casefold() for w in _WORD.findall(_unshort(text))]


def _phrases() -> list[tuple[tuple[str, ...], set[tuple[int, int]]]]:
    """Every spelling of `OPPOSITES` as a word tuple, longest first, with every (pair, side) it stands for (one word may stand
    in two pairs: "present" against "missing" and against "absent")."""
    out: dict[tuple[str, ...], set[tuple[int, int]]] = {}
    for n, pair in enumerate(OPPOSITES):
        for side, spellings in enumerate(pair):
            for spelling in (spellings,) if isinstance(spellings, str) else spellings:
                out.setdefault(tuple(spelling.split()), set()).add((n, side))
    return sorted(out.items(), key=lambda x: -len(x[0]))


def said(text: str) -> set[tuple[int, int]]:
    """The sides of `OPPOSITES` a text says, a longer phrase read first and its words then used up."""
    words: list[str | None] = list(_lower_words(text))
    out: set[tuple[int, int]] = set()
    for phrase, where in _phrases():
        k = len(phrase)
        for i in range(len(words) - k + 1):
            if tuple(words[i : i + k]) == phrase:
                out |= where
                words[i : i + k] = [None] * k
    return out


def negated(text: str) -> tuple[set[str], set[str]]:
    """(the words a text negates, the words it states plainly). "not", "no" or "without" negates the word it attaches to: past
    small words ("not be", "without the"), the last word of the run of words that follows, up to a joining word or a stop, at
    most four words ("shall not be coated" negates coated, "no minimum hold time is" negates time, "without the gasket" gasket)."""
    tokens = [t.casefold() for t in _TOKEN.findall(_unshort(text))]
    neg: set[str] = set()
    at: set[int] = set()
    for i, w in enumerate(tokens):
        if w not in NEGATORS:
            continue
        k = i + 1
        while k < len(tokens) and tokens[k] in _SKIP:
            k += 1
        head = None
        while (
            k < len(tokens)
            and k <= i + 6
            and tokens[k].isalpha()
            and tokens[k] not in _JOIN
            and tokens[k] not in NEGATORS
        ):
            head = k
            k += 1
        if head is not None:
            neg.add(tokens[head])
            at.add(head)
    plain = {
        w
        for i, w in enumerate(tokens)
        if i not in at and w.isalpha() and w not in NEGATORS and w not in _SKIP
    }
    return neg, plain


def _distance(a: list[str], b: list[str]) -> int:
    """Word-level edit distance (insert, delete, replace one word)."""
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def near(a: str, b: str, fold: bool = False) -> bool:
    """Two texts that differ, but in one or two words only (case kept unless `fold`)."""
    ta, tb = _fold(a).split(), _fold(b).split()
    if fold:
        ta, tb = [w.casefold() for w in ta], [w.casefold() for w in tb]
    if ta == tb or abs(len(ta) - len(tb)) > 2:
        return False
    return _distance(ta[:300], tb[:300]) <= 2


def guard(a: dict, b: dict) -> str | None:
    """Why code refuses to join these two stored lines, or None (module docstring). Reads only the lines' stored fields."""
    from . import aim_review_issue_join as J
    from .aim_review_one_finding import field_of

    fa = field_of(a)
    if a.get("page") != b.get("page") and not (fa and fa == field_of(b)):
        return NOT_SAME_PLACE
    if J._tags(a) != J._tags(b):
        return TAGS
    if J._numbers(a) != J._numbers(b):
        return STORED_NUMBERS
    ta = f"{a.get('comment') or ''}\n{a.get('action') or ''}"
    tb = f"{b.get('comment') or ''}\n{b.get('action') or ''}"
    if numbers_of(ta) != numbers_of(tb):
        return NUMBERS
    wa, wb = _words(ta), _words(tb)
    if wa & NUMBER_WORD_SET != wb & NUMBER_WORD_SET:
        return NUMBER_WORDS
    pa, pb = said(ta), said(tb)
    for n, _ in enumerate(OPPOSITES):
        x, y = (n, 0), (n, 1)
        if (x in pa and y not in pa and y in pb and x not in pb) or (
            y in pa and x not in pa and x in pb and y not in pb
        ):
            return OPPOSITE
    # a word one line only ever negates, and the other states plainly and never negates ("No temperature limits ... the maximum
    # temperature" states the word plainly too, so it is not read as negated)
    na, nb = negated(ta), negated(tb)
    if (na[0] - na[1] - nb[0]) & nb[1] or (nb[0] - nb[1] - na[0]) & na[1]:
        return NEGATED
    if near(
        a.get("comment"), b.get("comment")
    ):  # an action differing by its verb only ("State" / "Give") is a rewording
        return NEAR
    return None


def check(
    answer, offered: dict[str, dict], pair_of: dict[frozenset, str]
) -> tuple[list[list[int]], Counter]:
    """(the groups code accepts, as line numbers ascending; refusals counted by reason) of the AI's answer. `offered`: {line id:
    stored line}; `pair_of`: {frozenset of two line ids: pair id} of the offered pairs."""
    refused: Counter = Counter()
    raw = answer.get(KEY) if isinstance(answer, dict) else None
    proposed: list[list[str]] = []
    for g in raw if isinstance(raw, list) else []:
        ids = g.get("lines") if isinstance(g, dict) else g
        if isinstance(ids, list):
            ids = list(dict.fromkeys(str(x).strip() for x in ids))
            if any(i not in offered for i in ids):
                refused[UNKNOWN] += (
                    1  # a line that was not offered (an echoed example, a line never flagged): never joined
                )
            elif len(ids) > 1:
                proposed.append(ids)
    seen = Counter(i for g in proposed for i in g)
    groups: list[list[int]] = []
    for ids in proposed:
        if any(seen[i] > 1 for i in ids):
            refused[TWICE] += 1
            continue
        why = None
        for k, x in enumerate(ids):
            for y in ids[k + 1 :]:
                if frozenset((x, y)) not in pair_of:
                    why = NOT_A_PAIR
                else:
                    why = guard(offered[x], offered[y])
                if why:
                    break
            if why:
                break
        if why:
            refused[why] += 1
            continue
        groups.append(sorted(int(offered[i]["line_no"]) for i in ids))
    return sorted(groups), refused


# ------------------------------------------------------------------ the request


def _line_row(lid: str, d: dict, book: str) -> str:
    return json.dumps({
        "id": lid, "page": d.get("page"), "field": d.get("field") or "", "class": d.get("label") or "", "rule_book": book,
        "clause": d.get("clause") or "", "quote": _fold(d.get("quote"))[:WORDS], "comment": _fold(d.get("comment"))[:WORDS],
        "action": _fold(d.get("action"))[:WORDS],
    }, ensure_ascii=False)  # fmt: skip


def _why_key(kind: str, a: dict | None, b: dict | None) -> str:
    """The WHY key of one pair: "repeat" for a "possible" pair code flagged only as a checking engineer's add on the writer's
    statement (review A of #2334: it shares neither field nor requirement, so the "possible" words would be false)."""
    from .aim_review_issue_join import repeat_only

    if kind == "possible" and a is not None and b is not None and repeat_only(a, b):
        return "repeat"
    return kind


def prompt(offered: dict[str, dict], pairs: list[tuple[str, str, str, str]]) -> str:
    books: dict[str, str] = {}
    rows = []
    for lid, d in offered.items():
        bid = str(d.get("book_document_id") or "")
        label = (books.setdefault(bid, f"B{len(books) + 1}")) if bid else "none"
        rows.append(_line_row(lid, d, label))
    shown = [
        json.dumps(
            {
                "id": pid,
                "lines": [x, y],
                "why": WHY[_why_key(k, offered.get(x), offered.get(y))],
            }
        )
        for pid, x, y, k in pairs
    ]
    return TASK % {"lines": "\n".join(rows), "pairs": "\n".join(shown)}


def offer(
    conn,
    run_id: str,
    view: dict,
    lines: list[dict],
    flagged: list[tuple[int, int, str]],
    paper: str,
    scope,
):
    """({line id: stored line}, [(pair id, line id, line id, kind)], the documents carried, how many lines were not offered, how
    many pairs were over the limit). A line goes only when the starter may read every document its words come from (its rule
    book, the papers it names) and the send gate lets each go with the paper; two lines of different parts are not paired."""
    from .aim_review import host_model
    from .aim_review_editor_pass import _named
    from .aim_review_view import HIDDEN_BOOK_WORDS, _confirm_only

    points = {p["n"]: p for p in view.get("points") or []}
    named = _named(conn, run_id)
    by_n = {int(d["line_no"]): d for d in lines}
    ok: dict[str, bool] = {}

    def goes(doc: str) -> bool:
        if doc not in ok:
            ok[doc] = (
                scope is None or scope.may_read(doc)
            ) and host_model.gate_refusal({paper, doc}) is None
        return ok[doc]

    def sendable(n: int) -> bool:
        p, docs = points.get(n), named.get(n, [])
        return (
            p is not None and p.get("standard") != HIDDEN_BOOK_WORDS and docs is not None
            and all(goes(d) for d in docs if d != paper)
        )  # fmt: skip

    involved = sorted({n for a, b, _k in flagged for n in (a, b)})
    good = {n for n in involved if sendable(n)}
    kept = [
        (a, b, k) for a, b, k in flagged
        if a in good and b in good and _confirm_only(points[a]) == _confirm_only(points[b])
    ]  # fmt: skip
    over = max(0, len(kept) - MAX_PAIRS)
    kept = kept[:MAX_PAIRS]
    ids = {
        n: f"L{i + 1}"
        for i, n in enumerate(sorted({n for a, b, _k in kept for n in (a, b)}))
    }
    offered = {ids[n]: by_n[n] for n in sorted(ids)}
    pairs = [(f"P{i + 1}", ids[a], ids[b], k) for i, (a, b, k) in enumerate(kept)]
    carries = {paper} | {d for n in ids for d in (named.get(n) or [])}
    return offered, pairs, carries, len(involved) - len(good), over


# ------------------------------------------------------------------ the step


def _note(words: str, ok: bool) -> dict:
    """A line of the run's calls with no model and no cost: what the step did, or why it did not ("<step> not applied: why")."""
    from .aim_review.engine import CallRecord

    return CallRecord(
        step=STEP,
        model="code",
        prompt_chars=0,
        ok=ok,
        code=words if ok else f"{STEP} not applied: {words}",
    ).as_dict()


def _add_calls(conn, run_id: str, calls: list[dict], settle=None) -> None:
    """The run's call lines, in ONE write holding the write lock from its first read (`settle` runs inside it and returns more)."""
    from .aim_review_store import RUNS

    with conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        if settle is not None:
            calls = [*calls, *settle()]
        row = conn.execute(
            f"SELECT calls_json FROM {RUNS} WHERE run_id = ?", (run_id,)
        ).fetchone()
        try:
            before = json.loads(row[0] or "[]") if row else []
        except (TypeError, ValueError):
            before = []
        conn.execute(
            f"UPDATE {RUNS} SET calls_json = ? WHERE run_id = ?",
            (json.dumps([*before, *calls]), run_id),
        )


def _why_failed(exc) -> str:
    text = str(exc).split(":", 1)[-1].strip() or "failed"
    return (
        APP_AWAY
        if ("host_not_connected" in text or "mcp_switched_off" in text)
        else text[:120]
    )


def run_step(
    conn, run_id: str, model=None, scope=None, *, local: bool = False, cancelled=None
) -> dict:
    """The step on one finished run (module docstring); returns what it did. Never raises for a model failure."""
    from . import aim_review_issue_join as J
    from . import aim_review_issues as I
    from . import aim_review_store, aim_review_view
    from .aim_review_editor_pass import _decided, _model, _signed, viewer

    run = aim_review_store.run(conn, run_id)
    if run is None:
        raise LookupError("no such general run")
    from . import sealed_access

    if (
        run.get("issue_record_version") != I.ISSUE_RECORD
        or _signed(conn, run_id) is not None
        or not on()
        # a run sealed at its end (a rule book deleted while it ran): its lines are never sent, nothing is written
        or sealed_access.is_sealed(conn, run_id)
    ):
        return {"status": "skipped"}
    cur = conn.execute(
        f"SELECT * FROM {aim_review_store.LINES} WHERE run_id = ?", (run_id,)
    )
    names = [d[0] for d in cur.description]
    lines = [dict(zip(names, r, strict=True)) for r in cur]
    flagged = J.pairs(lines, I.joins(conn, run_id)["groups"])
    if not flagged:
        return {"status": "skipped", "why": "no flagged pair"}

    def said(words: str) -> dict:
        _add_calls(conn, run_id, [_note(words, False)])
        return {"status": "not grouped", "why": words}

    if local:
        return said(LOCAL_WORDS)
    if run.get("status") != "done":
        return said(STOPPED_WORDS)
    host = _model(model, cancelled)
    if (
        host is None
    ):  # the review was answered on the Claude API: no paid call for this step
        return said(APP_AWAY)
    paper = str(run["paper_document_id"])
    view = aim_review_view.build(conn, run, viewer(scope))
    offered, pairs, carries, not_offered, over = offer(
        conn, run_id, view, lines, flagged, paper, viewer(scope)
    )
    refused: Counter = Counter()
    if not_offered:
        refused[NOT_OFFERED] = not_offered
    if over:
        refused[TOO_MANY] = over
    if not pairs:
        return said("no flagged pair could be sent")
    answer, why, calls = _ask(host, run_id, offered, pairs, carries, cancelled)
    if why is not None:
        _add_calls(conn, run_id, [*calls, _note(why, False)])
        return {"status": "not grouped", "why": why}
    groups, more = check(
        answer, offered, {frozenset((x, y)): pid for pid, x, y, _k in pairs}
    )
    refused.update(more)

    def settle() -> list[dict]:
        if _signed(conn, run_id) is not None:
            return [_note(SIGNED_WORDS, False)]
        decided = set().union(
            *(s for part in _decided(conn, run_id).values() for s in part)
        )
        kept = [g for g in groups if not set(g) & decided]
        if len(kept) < len(groups):
            refused[DECIDED] += len(groups) - len(kept)
        I.ai_join(conn, run_id, kept, _now())
        words = (f"same-issue groups applied: {len(pairs)} flagged pairs asked, {len(kept)} groups of "
                 f"{sum(len(g) for g in kept)} lines joined; {sum(refused.values())} refused or not offered by code"
                 + (" (" + "; ".join(f"{k}: {n}" for k, n in sorted(refused.items())) + ")" if refused else ""))  # fmt: skip
        return [_note(words, True)]

    _add_calls(conn, run_id, calls, settle=settle)
    return {"status": "applied", "groups": groups, "refused": dict(refused)}


def _ask(host, run_id: str, offered: dict, pairs: list, carries: set[str], cancelled):
    """(the answer, why it failed or None, the run's call lines) of the ONE call, under the run's own lane (the API bar, the host
    run, the run's stored list and its Stop), as the CRS editor pass asks (`aim_review_editor_pass._asked`)."""
    from . import review_engine
    from .aim_review import engine, faults, host_model

    meter = getattr(host, "meter", None)
    start, calls = len(getattr(meter, "calls", []) or []), []
    answer, why = None, None
    with (
        review_engine.barring(),
        host_model.host_run(),
        faults.during_run(run_id, calls, cancelled),
    ):
        try:
            answer = host.ask(step=STEP, model=engine._models()[1], system="", cached=None, prompt=prompt(offered, pairs),
                              carries=set(carries), max_tokens=MAX_TOKENS)  # fmt: skip
        except engine.StepFailed as exc:
            why = _why_failed(exc)
    if why is None and not isinstance(answer, dict):
        why = "no_json"
    made = [c.as_dict() for c in (getattr(meter, "calls", []) or [])[start:]]
    made += [c.as_dict() if hasattr(c, "as_dict") else c for c in calls]
    return answer, why, made


def at_end(conn, run_id: str, model, local: bool, scope, cancelled=None) -> None:
    """`run_step` from the review's job: a fault of it never changes the review's end; the run's calls say it did not run."""
    try:
        run_step(conn, run_id, model, scope, local=local, cancelled=cancelled)
    except Exception as exc:  # noqa: BLE001 - the review stands without the step (step-3 rows and flags), and its calls say so
        log.warning(
            "general review %s: the same-issue step did not run (%s)",
            run_id,
            type(exc).__name__,
        )
        try:
            _add_calls(conn, run_id, [_note(f"fault: {type(exc).__name__}", False)])
        except Exception:  # noqa: BLE001 - the run row could not be updated; the log above says why
            log.warning(
                "general review %s: the same-issue step's note was not stored", run_id
            )
