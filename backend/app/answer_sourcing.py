"""THE SOURCE OF A SENTENCE THE AI LEFT WITHOUT ONE (label count of 23 Dec 2026: in 26 replies most "to be checked" labels stood on a sentence
that one of the given sources does state, or that only names the contractor's own paper).

A sentence of a technical-query reply that states a figure, a code or an abbreviation with no quoted source, or a figure its cited page does not
print, is kept and labelled by the quote check (`answer.verify_claims`). `sourced` asks the connected Claude app ONCE, for all of them together:
copy the exact words of a source that state it, or of the query when the sentence only says what the query says.
The app decides nothing. Code puts the found source behind the UNCHANGED sentence and runs the SAME check again; only a sentence that passes it
loses its label. Words copied from the query are never a source: they lift a label only when the sentence adds no word of its own
(`says_the_query`). A position, a cost and an acceptance are never asked about: they keep their label. Any failure keeps every label. No text
is logged.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

#: At most this many sentences are asked about, and this many source words found for one of them.
MAX_SENTENCES = 20
MAX_WORDS = 3
MIN_QUERY_WORDS = 3

SYSTEM = (
    "You find where sentences of a reply come from. You are given the QUERY, numbered SOURCES and numbered SENTENCES of the reply that show no "
    "source. For each sentence choose one: `source`: a SOURCE states all of it; copy, word for word, the shortest passages that state it, at "
    "most three, each with its source number and at least three words. `query`: the sentence only repeats what the QUERY says and adds nothing; "
    "copy, word for word, the QUERY's words. `none`: anything else, also when a source states only a part of the sentence, another item, another limit, another "
    "condition, or when the sentence names another paper or clause than the source's. Never guess: `none` is a good answer."
)
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "sentences": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "from": {"type": "string", "enum": ["source", "query", "none"]},
                    "words": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"source": {"type": ["integer", "null"]}, "copied": {"type": "string"}},
                            "required": ["source", "copied"],
                        },
                    },
                },
                "required": ["n", "from", "words"],
            },
        }
    },
    "required": ["sentences"],
}

#: The sentence says that the contractor or the query said it: "CONTRACTOR asks ...", "The query proposes ...".
_REPORTS = re.compile(
    r"^\W{0,6}(?:\d{1,2}[.)][ ])?(?:the[ ])?(?:CONTRACTOR|query|request|form)[ ](?:(?:has|also|only)[ ]){0,2}"
    r"(?:asks|asked|says|said|states|stated|proposes|proposed|reports|reported|requests|requested|refers|referred|compares|compared|notes|noted)\b",
    re.IGNORECASE,
)
#: Words that carry nothing of their own in such a sentence; every other word of it must stand in the query's copied words, in their order.
_SMALL = frozenset(["a", "an", "the", "of", "in", "on", "at", "to", "for", "by", "from", "with", "that", "this", "its", "it", "is", "are", "be", "and", "or", "as", "whether", "if"])
_NEGATES = re.compile(r"\b(?:instead|rather|not|no|never|nor|neither|none|without|cannot|except|unless|only)\b", re.IGNORECASE)


def _tokens(text: str) -> list[str]:
    return [t for t in (w.strip(".,-/").casefold() for w in re.findall(r"[\w./,%\u00b0-]+", text)) if t]


#: A decision in the passive: "The lid is accepted", "may proceed". Never asked about: the engineer looks at it.
_DECIDES = re.compile(
    r"\b(?:is|are|be|was|were|not|remains?|stands?)[ ](?:\w{1,12}[ ]){0,2}(?:accepted|acceptable|approved|rejected|agreed|permitted|allowed|refused|waived|granted|fine|sufficient|adequate)\b"
    r"|\b(?:may|can)[ ](?:be[ ])?\w{1,14}|\b(?:is|are)[ ](?:ok|okay)\b|\b(?:suffic\w+|meets?|compl(?:y|ies)|satisf\w+|costs?|price|charge|expense|schedule impact|extension of time)\b", re.IGNORECASE)  # fmt: skip


def asked_about(kept: list[dict]) -> list[dict]:
    """The labelled sentences the app is asked about: no source, or a figure its cited page does not print; never a position, a cost or an
    acceptance, and never one whose quote was not found (a false quote stays labelled)."""
    from . import technical_query_reply_checks as RC
    from .answer import _NO_SOURCE_REASONS, POSITION_WHY, _query_kept, _states_position, accepts_proposal

    out = []
    for point in kept:
        text, why = str(point.get("text") or ""), str(point.get("why") or "")
        if why == POSITION_WHY or "position" in why or not (why in _NO_SOURCE_REASONS or why == "a figure in it is not on the cited page"):
            continue
        if _DECIDES.search(text) or _states_position(text) or accepts_proposal(text) or RC.unsourced_positions(text) or RC.split_unsourced_cost(text)[1]:
            continue
        shown = _query_kept(text, why)
        if shown:
            out.append({"text": text, "why": why, "shown": shown})
    return out[:MAX_SENTENCES]


def _paper(passage: dict) -> str:
    """Which paper and place a source is, as the reply's own request names it: a sentence about another paper is not stated by it."""
    said = [str(passage.get(k) or "").strip() for k in ("filename", "title", "section", "locator")]
    return f" ({', '.join(dict.fromkeys(x[:160] for x in said if x))})" if any(said) else ""


#: A part of the contract a sentence names ("Schedule B", "Attachment V", "Appendix 3").
_PART = re.compile(r"\b(?i:schedule|attachment|appendix|annex|exhibit|volume|division)[ ](?:[A-Z]{1,4}|\d{1,3})\b")
#: Several named at once ("Clauses 4.3 and 7.9", "Schedules B and C"): which of them holds the words is not known.
_SEVERAL = re.compile(r"\b(?:clauses|sections|paragraphs|articles|schedules|attachments|appendices|annexes|exhibits|volumes)[ ](?:[A-Z]{1,4}\b|\d)", re.IGNORECASE)


def names_its_paper(sentence: str, cited: list[dict]) -> bool:
    """Every clause, standard and contract part the sentence names is where the found words stand: the clause in the source, the standard and the part in
    it, on its page or in its title. A right value never proves a wrong paper or clause beside it."""
    from . import answer_sections
    from .answer_structure import names_printed
    from .standard_ids import cited_standards, same_standard

    if _SEVERAL.search(sentence) or any(not answer_sections.resolves(n, cited) for n in answer_sections.clause_numbers(sentence)):
        return False
    standards, parts = cited_standards(sentence), _PART.findall(sentence)
    if not standards and not parts:
        return True
    printed = " ".join([*(str(p.get("text") or "") for p in cited), *(_paper(p) for p in cited), names_printed(cited)]).replace("_", " ")
    held = cited_standards(printed)
    return all(any(same_standard(s, h) for h in held) for s in standards) and all(
        re.search(r"\b" + re.escape(p) + r"\b", printed, re.IGNORECASE) for p in parts)


def request(points: list[dict], passages: list[dict], question: str) -> str:
    from .answer import _QUOTED_CITATION

    sources = "\n\n".join(f"SOURCE {n}{_paper(p)}\n{p.get('text') or ''}" for n, p in enumerate(passages, 1) if str(p.get("text") or "").strip())
    listed = "\n".join(f"{n}. {' '.join(_QUOTED_CITATION.sub(' ', p['text']).split())}" for n, p in enumerate(points, 1))
    return f"THE QUERY:\n{question.strip()}\n\nTHE SOURCES:\n{sources}\n\nTHE SENTENCES:\n{listed}"


def with_source(sentence: str, words: list[tuple[int, str]]) -> str:
    """The sentence, its words unchanged, with the found source marks before its closing full stop. Their quotes are checked, not printed."""
    body = sentence.rstrip()
    plain = body.rstrip("*")
    stars = body[len(plain) :]
    end = plain[-1] if plain[-1:] in (".", ";", "!", "?") else ""
    marks = " ".join(f'[S{n} : "{copied}"]' for n, copied in words)
    return f"{plain[: len(plain) - len(end)].rstrip()} {marks}{end}{stars}"


def says_the_query(sentence: str, copied: str, question: str) -> bool:
    """The sentence only reports the query (code, whatever the app says): the copied words stand in the query, the sentence says that the contractor or
    the query said it, and every other word of it that carries anything is among the copied words, in their order. So nothing is added (no
    judgement, no cost, no second clause), no value changes its place, and no "not" is lost."""
    from .model_evidence import claim_quote_verified

    copied = " ".join((copied or "").split()).strip('"\u201c\u201d')
    if len(re.findall(r"\w+", copied)) < MIN_QUERY_WORDS or not claim_quote_verified(copied, question):
        return False
    bare = re.sub(r"^[\s>*#\-\d.)]+", "", sentence)
    opening = _REPORTS.match(bare)
    if opening is None or len(_NEGATES.findall(bare)) != len(_NEGATES.findall(copied)):
        return False
    own = [t for t in _tokens(bare[opening.end() :]) if t not in _SMALL]
    started = False
    theirs = iter(_tokens(copied))
    for word in own:
        for t in theirs:
            if t == word:
                break
            if started and re.search(r"\d", t):
                return False  # a figure left out between them: "95 mm instead of 60 mm" is not "60 mm"
        else:
            return False
        started = True
    return bool(own)


def _found(answer: Any, count: int) -> dict[int, dict]:
    if not isinstance(answer, dict) or not isinstance(answer.get("sentences"), list):
        raise ValueError("the sources were not the object asked for")
    said: dict[int, dict] = {}
    for row in answer["sentences"]:
        n = row.get("n") if isinstance(row, dict) else None
        if isinstance(n, int) and 1 <= n <= count and isinstance(row.get("words"), list):
            said.setdefault(n, row)
    return said


def sourced(text: str, kept: list[dict], passages: list[dict], question: str, ask: Callable[[str, str, dict], str],
            check: Callable[[str], tuple[str, dict, list, int]]) -> tuple[str, list[dict], list[dict], int]:  # fmt: skip
    """(the reply, the points no longer unconfirmed, the claims now verified, how many were found in a source). `ask`: the connected Claude app,
    under the reply's own send gate. `check`: `answer.verify_claims` for one sentence, unchanged. A sentence that does not stand exactly
    once in the reply is left as it is."""
    from . import errors, model_transport

    try:
        return _sourced(text, kept, passages, question, ask, check)
    except model_transport.ModelHostRefused:
        raise
    except Exception as exc:  # noqa: BLE001 - every label stays, the written reply with them; the kind of failure is logged
        return errors.fell_back("answer_sourcing: the sources were not looked for; every label stays", exc, (text, [], [], 0))


def _sourced(text, kept, passages, question, ask, check) -> tuple[str, list[dict], list[dict], int]:
    from .aim_review.prompts import parse_json

    points = asked_about(kept)
    if not points:
        return text, [], [], 0
    said = _found(parse_json(ask(SYSTEM, request(points, passages, question), SCHEMA) or "", frozenset({"sentences"})), len(points))
    done, claims, found = [], [], 0
    for n, point in enumerate(points, 1):
        row = said.get(n) or {}
        words = [w for w in row.get("words") or [] if isinstance(w, dict) and str(w.get("copied") or "").strip()][:MAX_WORDS]
        if not words or text.count(point["shown"]) != 1:
            continue
        if row.get("from") == "query":
            if any(says_the_query(point["text"], str(w["copied"]), question) for w in words):
                text = text.replace(point["shown"], point["text"])
                done.append(point)
            continue
        pairs = [(w["source"], " ".join(str(w["copied"]).split()).strip('"\u201c\u201d')) for w in words if isinstance(w.get("source"), int)]
        if row.get("from") != "source" or not pairs or any(re.search(r'["\u201c\u201d\[\]]', c) for _n, c in pairs):
            continue
        if _NEGATES.search(point["text"]) and not any(_NEGATES.search(c) for _n, c in pairs):
            continue  # "shall not be 95 mm" is not said by "95 mm"
        cited = [passages[k - 1] for k, _c in pairs if 1 <= k <= len(passages)]
        if len(cited) != len(pairs) or not names_its_paper(point["text"], cited):
            continue
        shown, counts, its_claims, _removed = check(with_source(point["text"], pairs))
        if counts.get("verified") != 1 or counts.get("total") != 1 or "to be checked" in shown:
            continue
        text = text.replace(point["shown"], shown.strip("\n"))
        done.append(point)
        claims += its_claims
        found += 1
    log.warning("query reply: %d labelled sentence(s) asked about, %d found in a source, %d say the query", len(points), found, len(done) - found)
    return text, done, claims, found
