"""HOW COMPANY DECIDES, for every writer of a TQ, CFC or letter reply (owner, 25 Dec 2026: COMPANY's approved answers teach the app).

Why: on five unseen CFCs the app found the governing requirement every time and still decided otherwise than COMPANY in four: it left cost and time
open where COMPANY refuses them, took a preliminary paper as final and accepted a lower value. Finding was not the fault; deciding was.

Two things, both given to the writer beside its task:
  * `WAY`: COMPANY's way of deciding in general words. The contract's clear words always come first.
  * `examples`: what COMPANY decided on the matters nearest to this one, from `<data_dir>/company_decisions.json` (on this computer only, never in git
    and never in the document library). No file: no examples, and nothing else changes. Taking the file away is the way back.

AN EXAMPLE IS NO SOURCE. It shows how COMPANY weighs a matter; what the reply says is proved by the pages opened for it. So the examples are kept out of
the text that proves numbers, are never named in a letter (`named_in` says so when one is), and go only to a writer working for an administrator,
because they may tell of a query another person may not open. A query never gets the answer to itself: its own number is left out by code, with every number
the file's `not_for` lists for it (a test under another number)."""

from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

from .config import settings
from .technical_query_match import key_terms
from .technical_query_records import key_of

log = logging.getLogger(__name__)

FILE_NAME = "company_decisions.json"
#: Examples given with one query, and the longest text of one part of an example.
MOST, PART_CHARS = 5, 2500

WAY = """HOW COMPANY DECIDES (its way in the answers it approved; a clear clause of the contract comes first, always, and so does safety):
- Cost and time are refused, both together in one sentence of the instruction, when an opened page shows one of these grounds, and the evaluation gives the ground: the work is part of the contractor's own design duty or scope; the stricter requirement was already in the contract; or a written bid answer settled it. Refusing without a ground on a page is not COMPANY's way, and neither is leaving it open because a doubt remains: the doubt is the engineer's note.
- Where papers differ, the stricter or higher requirement governs. A specification or standard stands above an indicative drawing. A wish for less is not taken up because it can be argued: of two readings of a paper, the one that keeps the requirement is COMPANY's. An easier material or value that a written bid answer accepted stays only for the part that answer covers.
- Usually there is then no conflict, and the answer says so: the stricter requirement, a written bid answer or the contractor's own design duty settles it.
- A paper that calls itself preliminary, indicative, typical or approximate is a starting point, never final. The contractor may go on with it, develops or validates it, and hands the result in for review.
- COMPANY does not do the contractor's design. It says which requirement governs and who works the value out (the contractor, with the licensor or vendor where the duty is theirs), and does not fix a value, or choose between ways that all meet the requirement, unless the contract does.
- A point that belongs to another query, or that this one does not ask, is not settled here: the answer names the other query, or says by which channel to raise it.
- It is firm and short, one decision for each question. Its reasons and conditions are few and each one changes what the contractor does."""

EXAMPLES = """WHAT COMPANY DECIDED EARLIER ON THE NEAREST MATTERS (approved answers, nearest first). They show how COMPANY weighs such a matter: what it refuses and on what ground, what it leaves to the contractor to prove, how short it is. First see whether the matter is really the same kind; leave out those that are not. They prove nothing here: open the pages for this query and rest on them, and where these pages say otherwise, they win. Never copy a value, clause or paper from an example without opening it, and never name or quote an example, in the letter or in the notes.
{examples}"""

NAMED = "Decide this first, before the letter is approved: this reply names {names}, which the writer saw only as an example of an earlier decision. Check that it belongs in this reply."

_read: tuple[tuple[str, int, int] | None, tuple[dict[str, dict[str, str]], dict[str, frozenset[str]]]] = (None, ({}, {}))


def _clean(value: Any) -> str:
    """One part of an example as plain lines, cut with a visible mark."""
    text = "\n".join(line for x in str(value or "").splitlines() if (line := " ".join(x.split())))
    return text if len(text) <= PART_CHARS else f"{text[:PART_CHARS].rsplit(' ', 1)[0]} [cut here]"


def _held() -> tuple[dict[str, dict[str, str]], dict[str, frozenset[str]]]:
    """({number: its decision}, {number: the numbers it never gets}), read again only when the file changed. A file that cannot be read gives nothing."""
    global _read
    path = Path(settings.data_dir) / FILE_NAME
    try:
        s = path.stat()
        stamp = (str(path), s.st_mtime_ns, s.st_size)
        if _read[0] != stamp:
            got = json.loads(path.read_text("utf-8"))
            # a line that says who must not see which answer and cannot be read: then nobody gets any
            apart = {}
            for number, others in (got.get("not_for") or {}).items():
                keys = [key_of(x) for x in others]
                if not (key := key_of(number)) or None in keys:
                    raise ValueError("not_for")
                apart[key] = frozenset(keys)
            found = {}
            for one in got["decisions"]:
                kept = {k: _clean(one.get(k)) for k in ("asks", "evaluation", "resolution")}
                if (key := key_of(one.get("number"))) and kept["asks"] and (kept["evaluation"] or kept["resolution"]):
                    found[key] = kept
            _read = (stamp, (found, apart))
        return _read[1]
    except FileNotFoundError:
        return {}, {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        log.warning("%s could not be read: no earlier decision is given to a writer", FILE_NAME)
        return {}, {}


def nearest(question: str, own: str | None, *, leave_out: frozenset[str] = frozenset(), most: int = MOST) -> list[tuple[str, dict[str, str]]]:
    """The earlier decisions whose question shares the most telling words with this one (a word few of them use tells more). `own`: the number of
    the query the reply is for; its own answer, those kept from it and `leave_out` ("CFC-7") are never among them."""
    held, apart = _held()
    key = key_of(own)
    usable = {n: d for n, d in held.items() if n != key and n not in apart.get(key or "", ()) and n not in leave_out}
    words = {n: Counter(key_terms(d["asks"])) for n, d in usable.items()}
    rare = Counter(w for ws in words.values() for w in ws)
    asked = set(key_terms(question))
    points = {n: sum(math.log(1 + len(usable) / rare[w]) for w in asked & ws.keys()) / math.sqrt(len(ws) or 1) for n, ws in words.items()}
    best = sorted((n for n in usable if points[n] > 0), key=lambda n: (-points[n], n))
    return [(n, usable[n]) for n in best[:most]]


def examples(question: str, own: str | None, *, admin: bool, leave_out: frozenset[str] = frozenset()) -> tuple[str, frozenset[str]]:
    """(the text for the writer, the numbers in it); ("", none) when there is none, or when the person it is written for is no administrator."""
    found = nearest(question, own, leave_out=leave_out) if admin else []
    if not found:
        return "", frozenset()
    shown = "\n\n".join(
        "\n".join([f"EXAMPLE {i}", f"The contractor's question:\n{d['asks']}", f"COMPANY's evaluation:\n{d['evaluation'] or '(none)'}", f"COMPANY's instruction:\n{d['resolution'] or '(none)'}"])
        for i, (_n, d) in enumerate(found, 1))  # fmt: skip
    return EXAMPLES.format(examples=shown), frozenset(n for n, _d in found)


def named_in(text: str, given: frozenset[str], known: str) -> str | None:
    """The line that holds approval when the letter names an example that the query itself does not name."""

    def numbers(words: str) -> set[str]:
        return {k for m in re.finditer(r"\b(?:TQ|CFC|IQ)[\s-]*0*\d+\b", words, re.IGNORECASE) if (k := key_of(m.group(0)))}

    names = sorted((numbers(text) & given) - numbers(known))
    return NAMED.format(names=", ".join(names)) if names else None
