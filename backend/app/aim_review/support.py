"""S4d, THE QUOTE SUPPORT READER (2 Dec 2026, after a second reviewer's read of a live sheet: a comment asked the contractor to
"state" a limit and quoted the tail of the very sentence that states it; code proves only that a quote stands on its page, never
that it shows the claim).

After the editor, on the connected Claude app lane ONLY (`host_model`, USD 0; never the Claude API, never the local model), one
reader is given, for each SENT line (`offered`), its claim (the comment), its quote and the quote's own sentence on the page
(`sentence_of`, at most `SENTENCE_SIDE` characters each side: no other paper text) and answers "supported", "partly" or "not".
Code decides:
  supported  nothing changes (a reader's yes never raises confidence);
  partly     a team note only;
  not        a team note, then ONE retry: the paper is given (cached, as for the judge) and the reader is asked for words that show
             the claim; code finds them on their page, the reader reads the new pair again, and only a "supported" pair replaces
             the quote ("corrected"); anything else ("partly", no words, words code cannot find, the same words, a failed call)
             HOLDS the line for the engineer (`QUOTE_NOT_SHOWN`, `aim_review.held_for_engineer`): never sent by itself, never lost.
It may only mark or hold: a label is never changed. Code's own first checks (`code_flags`: a figure of the claim not in the quote,
by `answer.ground_numbers`; few of the field's words in the quote) only ORDER the lines and add to a "not" note: never a hold.
A failed call applies nothing and the run's calls say so; off the app lane the step does not run and the run says so.
Every request passes the app's own send gate (`HostModel.ask` -> `claude_approved.refusal`) for the documents it carries."""

from __future__ import annotations

import logging
import re

from app.crs_completeness import CUT_MARK

from . import PROVISIONAL, QUOTE_NOT_SHOWN, held_for_engineer, sendable
from . import check_flags as CF
from .engine import StepFailed
from .references import NOTE_CHECKED as REFERENCE_CHECKED
from .verify import norm, quote_in

log = logging.getLogger(__name__)

STEP = "aim_quote_support"
RETRY_STEP = "aim_quote_support_retry"
WHAT, RETRY_WHAT = "quote support reader", "quote support retry"
NOT_APP_LANE = "not the connected Claude app lane"
#: The team-note prefix of this step's notes (never a not-sent note: a held line is held by `QUOTE_NOT_SHOWN` alone).
NOTE = "quote support"
CHUNK, MAX_TOKENS = 60, 6000
#: The quote's own sentence: at most this many characters on each side of the quote.
SENTENCE_SIDE = 300
REASON_MAX = 200
ANSWERS = ("supported", "partly", "not")
#: A retry's words as code accepts them (as the whole-paper check: `answered.QUOTE_WORDS`).
QUOTE_WORDS = (3, 40)
#: Under this share of the field's own words in the quote, code flags the line (order and note only).
FIELD_SHARE = 0.5
FIGURE_FLAG = "a figure of the claim is not in the quote"
FIELD_FLAG = "few of the field's words are in the quote"
_OFFERED = ("Question", "AI opinion", "Not met")
_STOP = re.compile(r"[.!?][\"'”)\]]*\s")

READ_TASK = """TASK S4D - DOES THE QUOTE SHOW THE CLAIM. Each line below is a reviewer's comment on a paper ("claim"), the exact
paper words it quotes as its evidence ("quote", found by code on its page) and the paper's own sentence around those words
("sentence"). You see nothing else of the paper. As a strict senior engineer checking the reviewer's work, answer for EACH line
whether the QUOTE shows what the claim says about the paper:
"supported": the quote shows it. For a claim that something is missing, unclear or not stated, or that asks the contractor to
state, specify or define it, the quote may be the place where it would be stated: supported when neither the quote nor its
sentence states it;
"partly": the quote shows part of what the claim says about the paper;
"not": the quote is about something else, or does not hold the thing, value or condition the claim rests on, or the quote or its
sentence STATES what the claim says is missing or asks to be stated, or says the opposite of the claim.
Judge only what the claim says about the paper, not whether its request is good engineering. "reason": at most 20 words.
Reply COMPACT, with ONE JSON object only and no other words:
{"supports": [{"n": n, "answer": "supported", "reason": "..."}]}
THE LINES:
%(lines)s"""

RETRY_TASK = """TASK S4D-RETRY - WORDS THAT SHOW THE CLAIM. For each comment below, the words it quoted from the paper above do not
show what it says about the paper. Read the whole paper (any page) and give the exact paper words that DO show it: 5 to 30 words
from ONE page, character for character, no "...", with that page. For a claim that something is missing or not stated, give the
words of the place where it would be stated, only if the paper indeed does not state it. If the paper states what the comment
says is missing, or no words of the paper show the claim, give "quote": "".
Reply COMPACT, with ONE JSON object only and no other words:
{"quotes": [{"n": n, "page": p, "quote": "..."}]}
THE COMMENTS:
%(lines)s"""


def offered(lines: list[dict]) -> dict[int, dict]:
    """{line number: line} of the SENT lines (`aim_review.sendable`, not already held) that rest on a quote code found on its page:
    a Question, an AI opinion or a Not met with a comment, nothing compared by code, no value left open, no provisional figure and
    no reference paper's check (that line rests on the other paper)."""
    from .engine import to_line

    out = {}
    for n, d in enumerate(lines, 1):
        line = to_line(n, d)
        parts = [x.strip() for x in str(d.get("code") or "").split(";")]
        if (
            sendable(line)
            and not held_for_engineer(line)
            and d.get("label") in _OFFERED
            and str(d.get("quote") or "").strip()
            and isinstance(d.get("page"), int)
            and str(d.get("comment") or "").strip()
            and not d.get("code_compare")
            and not d.get("deferred")
            and not any(x.startswith((PROVISIONAL, REFERENCE_CHECKED)) for x in parts)
        ):
            out[n] = d
    return out


def sentence_of(quote: str, text: str) -> str:
    """The quote's own sentence on the page (spacing folded), at most `SENTENCE_SIDE` characters on each side of the quote; the
    quote alone when code cannot place it on the page as written."""
    flat, q = " ".join(str(text or "").split()), " ".join(str(quote or "").split())
    low = flat.lower()
    i = low.find(q.lower()) if q and len(low) == len(flat) else -1
    if i < 0:
        return q
    j, lo = i + len(q), max(0, i - SENTENCE_SIDE)
    starts = [m.end() for m in _STOP.finditer(flat, lo, i)]
    end = _STOP.search(flat, j, min(len(flat), j + SENTENCE_SIDE + 1))
    a = starts[-1] if starts else lo
    b = end.end() if end else min(len(flat), j + SENTENCE_SIDE)
    return flat[a:b].strip()


def _content(text) -> set[str]:
    from .retry import _GRAMMAR

    grammar = set(_GRAMMAR.split())
    return {
        w[:6]
        for w in re.findall(r"[a-z]{4,}", norm(str(text or "")))
        if w not in grammar
    }


def code_flags(d: dict) -> list[str]:
    """Code's first checks of one line (order and note only, never a hold): a figure the claim states that the quote does not hold
    (`answer.ground_numbers` with the quote as the only passage), and fewer than `FIELD_SHARE` of the field's words in the quote."""
    quote, flags = str(d.get("quote") or ""), []
    try:
        from app.answer import ground_numbers

        if ground_numbers(str(d.get("comment") or ""), [{"text": quote}])[1]:
            flags.append(FIGURE_FLAG)
    except Exception as exc:  # noqa: BLE001 - a first check that fails only loses its flag; it never holds a line
        log.info("quote support: the figure check did not run (%s)", type(exc).__name__)
    words = _content(d.get("field"))
    if words and len(words & _content(quote)) / len(words) < FIELD_SHARE:
        flags.append(FIELD_FLAG)
    return flags


def s4d_support(model, paper, lines: list[dict], lead: str) -> dict:
    """The reader on the offered lines, in calls of at most `CHUNK`, then the one retry of the lines it answered "not". Returns the
    counts it recorded ({} when switched off or nothing is offered)."""
    from app import aim_review_gate

    from . import budget, faults
    from .host_model import host_of

    if not aim_review_gate.quote_support_on():
        return {}
    pool = offered(lines)
    if not pool:
        return {}
    if budget.is_local() or host_of(model) is None:
        faults.record_once(
            STEP, WHAT, NOT_APP_LANE
        )  # said, never silent: no line's quote was read against its claim
        return {}
    flags = {n: code_flags(d) for n, d in pool.items()}
    order = sorted(
        pool, key=lambda n: (not flags[n], n)
    )  # flagged lines first: the only use of code's flags besides the note
    counts = dict.fromkeys(
        ("offered", "flagged", *ANSWERS, "no answer", "corrected", "held"), 0
    )
    counts.update(offered=len(pool), flagged=sum(1 for f in flags.values() if f))
    nots: dict[int, dict] = {}
    for part in (order[i : i + CHUNK] for i in range(0, len(order), CHUNK)):
        shown = {n: (pool[n]["quote"], pool[n]["page"]) for n in part}
        got = _read(model, paper, pool, shown, lead)
        for n in part:
            a = got.get(n)
            kind = a["answer"] if a else "no answer"
            counts[kind] += 1
            if kind == "partly":
                _add(pool[n], f"{NOTE}: the quote shows part of the claim")
            elif kind == "not":
                why = f" ({a['reason']})" if a["reason"] else ""
                seen = ", code also saw: " + " and ".join(flags[n]) if flags[n] else ""
                _add(pool[n], f"{NOTE}: the quote does not show the claim{why}{seen}")
                nots[n] = pool[n]
    if nots and CF.on():
        # store-time flags: the line stays sent with the quote the AI gave; "the quote may not show the claim" is a flag, and a better
        # quote is the checking engineer's to give (no retry, no replacement here)
        for d in nots.values():
            CF.add(d, CF.QUOTE_MAY_NOT_SHOW)
        counts["flagged not shown"] = len(nots)
    elif nots:
        _correct(model, paper, pool, nots, lead, counts)
    _counted(model, counts)
    return counts


def _carries(paper, rows: dict) -> set[str]:
    out = {paper.paper_id}
    for d in rows.values():
        if d.get("book_document_id"):
            out.add(str(d["book_document_id"]))
        out |= {
            str(b["id"])
            for b in d.get("named_books") or []
            if isinstance(b, dict) and b.get("id")
        }
    return out


def _read(model, paper, pool: dict, shown: dict, lead: str) -> dict[int, dict]:
    """{n: {"answer", "reason"}} of one call over `shown` ({n: (quote, page)}); {} when the call failed (said in the run)."""
    from .steps import _dumps

    rows = "\n".join(
        _dumps(
            {
                "n": n,
                "claim": pool[n]["comment"],
                "quote": q,
                "sentence": sentence_of(q, paper.pages.get(p, "")),
            }
        )
        for n, (q, p) in shown.items()
    )
    out = _ask(
        model,
        STEP,
        READ_TASK % {"lines": rows},
        _carries(paper, {n: pool[n] for n in shown}),
        None,
        lead,
    )
    got = {}
    for r in (out or {}).get("supports") or []:
        if isinstance(r, dict) and r.get("n") in shown and r.get("answer") in ANSWERS:
            got[r["n"]] = {"answer": r["answer"], "reason": _reason(r.get("reason"))}
    return got


def _correct(model, paper, pool: dict, nots: dict, lead: str, counts: dict) -> None:
    """The one retry: new words for each "not" line, found by code on their page and read again; else the line is held."""
    from .steps import _dumps, paper_block

    found: dict[int, tuple[str, int]] = {}
    keys = list(nots)
    for part in (keys[i : i + CHUNK] for i in range(0, len(keys), CHUNK)):
        rows = "\n".join(_dumps({"n": n, "claim": nots[n]["comment"], "page": nots[n]["page"], "quote": nots[n]["quote"]})
                         for n in part)  # fmt: skip
        out = _ask(model, RETRY_STEP, RETRY_TASK % {"lines": rows}, _carries(paper, {n: nots[n] for n in part}),
                   paper_block(paper), lead)  # fmt: skip
        for r in (out or {}).get("quotes") or []:
            new = _new_words(r, nots, paper)
            if new:
                found[r["n"]] = new
    again = (
        _read(model, paper, pool, {n: found[n] for n in found}, lead) if found else {}
    )
    for n, d in nots.items():
        verdict = (again.get(n) or {}).get("answer")
        if (
            verdict == "supported"
        ):  # "partly" is weaker evidence than a correction needs: held (review of #2113)
            d["quote"], d["page"] = found[n]
            _add(d, f"{NOTE}: corrected to the words on page {found[n][1]}")
            counts["corrected"] += 1
        else:
            _add(d, QUOTE_NOT_SHOWN)
            _add(
                d,
                f"{NOTE}: held: the quote does not show the claim; an engineer to check",
            )
            counts["held"] += 1


def _new_words(r, nots: dict, paper) -> tuple[str, int] | None:
    """A retry's words as code accepts them: its line was asked, a page of the paper, `QUOTE_WORDS` words, no "...", found by code
    on THAT page (its text, else its picture's reading, then labelled), and not the line's own words again."""
    if not isinstance(r, dict) or r.get("n") not in nots:
        return None
    page, quote = r.get("page"), " ".join(str(r.get("quote") or "").split())
    if not isinstance(page, int) or isinstance(page, bool) or page not in paper.pages:
        return None
    if (
        "..." in quote
        or "…" in quote
        or not QUOTE_WORDS[0] <= len(quote.split()) <= QUOTE_WORDS[1]
    ):
        return None
    from .parts import labelled, reading_of

    if quote_in(quote, paper.pages[page], loose=False):
        shown = quote
    else:  # the picture's reading of THAT page, labelled (owner's directive of 6 Dec 2026: a label, never a block)
        reading = reading_of(quote, paper, page, only_page=True)
        if reading is None:
            return None
        shown = labelled(quote, reading[1])
    old = norm(nots[r["n"]]["quote"])
    return None if old in (norm(shown), norm(quote)) else (shown, page)


def _ask(
    model, step: str, prompt: str, carries: set[str], cached, lead: str
) -> dict | None:
    from . import faults

    try:
        out = model.ask(
            step=step,
            model=lead,
            system="",
            cached=cached,
            prompt=prompt,
            carries=carries,
            max_tokens=MAX_TOKENS,
        )
    except (
        StepFailed
    ) as exc:  # nothing of a failed answer is applied; the run's calls say why
        faults.record(
            step,
            WHAT if step == STEP else RETRY_WHAT,
            str(exc).split(":", 1)[-1].strip()[:80] or "failed",
        )
        return None
    return out if isinstance(out, dict) else None


def _reason(text) -> str:
    why = " ".join(str(text or "").replace(";", ",").split())
    return why[: REASON_MAX - 1] + CUT_MARK if len(why) > REASON_MAX else why


def _add(d: dict, part: str) -> None:
    d["code"] = "; ".join(x for x in (d.get("code"), part) if x)


def _counted(model, counts: dict) -> None:
    """One row of the run's calls with the step's counts (no model, no cost, no document words)."""
    from .engine import CallRecord

    meter = getattr(model, "meter", None)
    if meter is not None and hasattr(meter, "calls"):
        words = ", ".join(f"{k} {v}" for k, v in counts.items())
        meter.calls.append(
            CallRecord(
                step=STEP, model="code", prompt_chars=0, ok=True, code=f"lines {words}"
            )
        )
