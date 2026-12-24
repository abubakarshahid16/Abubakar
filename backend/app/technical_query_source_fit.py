"""Does a cited source SAY what the reply's sentence claims? A MARK for the engineer, never a stop (owner, 27 Nov 2026 12:32 PKT: "some
answers look wrong"; builder H's table of the 34 live queries: 22 of 33 replies cite a real source that does not support the claim).

Measured before it was built (builder A, 27 Nov 2026, on a clone of the live data against H's labels, local AI only, nothing sent):
word overlap alone caught 11 of 22 with 3 false alarms on 11 clean replies; the local AI asked "does the source state this?" 16 of 22 with
6 false alarms; the AI made to copy the supporting words, checked by code, 18 of 22 with 8 false alarms. This module (both, the AI asked
only below the overlap floor), measured at three floors: 0.34 caught 8 of 22 with 1 false alarm, 0.5 11 with 2, 0.67 15 with 3 (chosen:
a mark only asks for a look, so a missed misfit costs more than one extra look). Not enough to stop a reply.

How: for each sentence that cites [Sn] (a "not found" sentence aside), the share of its key words found in the cited source text. Only
below OVERLAP_FLOOR is the local AI asked to copy, word for word, the source words that state the claim; when it copies none, or words
that are not in the source (the answer lane's own claim check), the sentence's sources are marked. The AI on this computer first; it
reads only what the draft was already given. A judge that did not answer is said, never taken as a pass.

The check never depends on the local AI alone (second reviewer of #2181, 7 Dec 2026): when it does not answer and the reply was
written by the connected Claude app, the caller may pass `app` (the same app, the same send gate and consent as the reply it checks,
USD 0, never the Claude API): ONE request asks it to copy the supporting words for every sentence still unjudged, and code checks each
copy is in its source, exactly as the local AI's. When no AI answers, or a sentence is past the `MAX_JUDGED` limit, the reply carries
a visible "Source check not run" label; a sentence is never skipped silently.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from .sentence_guard import NOT_INSIDE_A_REVISION

log = logging.getLogger(__name__)

#: Below this share of a sentence's key words in its cited source, the AI is asked to show the supporting words (measured, see above).
OVERLAP_FLOOR = 0.67
#: Sentences with fewer key words than this are not judged (an opening line, a bare reference).
MIN_TERMS = 3
#: At most this many sentences of one reply are judged (each is one local AI call).
MAX_JUDGED = 8

_SYSTEM = (
    "You check one sentence of a reply against the SOURCE it cites. Copy, word for word, the shortest passage of the SOURCE "
    "that states what the sentence claims. If the SOURCE does not state it, write NONE. Write nothing else."
)
#: Words every reply uses: they say nothing about whether a source fits.
_GENERIC = frozenset(
    """company contractor contractors request requests requested clause clauses confirm confirms confirmed item items document
    documents searched found reply query accordance shall provide provided required requires require project specification
    specifications standard standards section sections page pages note notes regarding following respect therefore however also may
    must will would should can could per within under above below stated states state statement information details detail technical
    review reviewed reviews approval approve approved submission submit submitted""".split()
)
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9\-/.]{3,}")
_SENTENCE = re.compile(r"(?<=[.!?])" + NOT_INSIDE_A_REVISION + r"\s+")
_TAG = re.compile(r"\[S(\d+)[^\]]*\]")
_NOT_FOUND = re.compile(r"not found in the documents|do(?:es)? not (?:contain|state|specify|mention)", re.IGNORECASE)
#: A plain request ("Submit the extract of the lid drawing.") and a remark that a paper was not found claim nothing a source could say (scored on
#: 23 Dec 2026: 8 of 19 held sentences were such). Two short forms and no other, read whole: the thing asked for is the paper itself, and a name follows
#: with no joining word but "of" and "for" (`_JOINS` is a closed class: "with", "at", "in line with", "following" open a duty, a cost or a time). A
#: list of forbidden words let a new wording through each time (two reviews of 23 Dec 2026); what does not fit these forms is judged as before.
_PAPER = (r"(?:extracts?|cop(?:y|ies)|drawings?|diagrams?|documents?|papers?|pages?|datasheets?|calculations?|clauses?|specifications?|procedures?|"
          r"reports?|attachments?)")
_JOINS = (r"(?:about|above|across|after|against|ahead|along|alongside|amid|among|around|as|at|and|because|before|behind|below|beneath|beside|besides|between|beyond|but|by|considering|"
          r"despite|down|due|during|except|excluding|following|from|given|if|in|including|inside|instead|into|like|near|nor|not|off|on|onto|or|out|outside|over|owing|pending|per|plus|"
          r"regarding|showing|since|so|subject|than|that|through|throughout|to|toward|towards|under|unless|until|up|upon|using|versus|via|when|where|whereas|which|while|who|with|"
          r"within|without|free|charge|third-party|is|are|was|were|be|been|being|has|have|had|shall|must|should|may|can|will|would|could|might|do|does|did|no|only)")
_NAME = r"(?!" + _JOINS + r"\b)(?:[\w&/'’()-]|\.(?=\d)){1,40}"
_ASKS = re.compile(r"[\s>*\-•]{0,6}(?:\(?\d{1,3}[.)][ \t]{0,3})?(?:next step:[ \t]*)?(?:please[ \t]+)?(?:submit|send|share|provide)[ \t]+(?:the|a|an)[ \t]+(?:(?:revised|updated|missing|"
                   r"relevant|complete|full|current|latest)[ \t]+)?" + _PAPER + r"(?:[ \t]+(?:of|for)(?:[ \t]+" + _NAME + r"){1,8})?[ \t]*\.?\s*", re.IGNORECASE)  # fmt: skip
_ABSENT = re.compile(r"[\s>*\-•]{0,6}(?:(?:the|this)[ \t]+)?(?:" + _NAME + r"[ \t]+){0,4}?" + _PAPER + r"(?:[ \t]+(?:of[ \t]+)?" + _NAME + r"){0,5}?[ \t]+(?:is|are|was|were|has|have)[ \t]+not[ \t]+"
                     r"(?:been[ \t]+)?(?:(?:found|seen)(?:[ \t]+(?:in|among)[ \t]+the(?:[ \t]+" + _NAME + r"){1,6})?|among[ \t]+the[ \t]+(?:documents|papers)[ \t]+(?:seen|held|given))"
                     r"[ \t]*\.?\s*", re.IGNORECASE)  # fmt: skip


def _claims_nothing(sentence: str) -> bool:
    """The sentence only asks for a paper, only says that one was not found, or leaves a point open."""
    from .answer_structure import left_open
    from .technical_query_unsupported import _VALUE

    if left_open(re.sub(r"^[\s>*#\-\u2022]+", "", _TAG.sub(" ", sentence)).strip()):  # "Item 1 - not yet confirmed [S1]": nothing is said by it
        return True
    plain = re.sub(r"[ \t]+(?=[.;]?\s*$)", "", _TAG.sub(" ", sentence))
    return bool(len(plain) <= 250 and (_ASKS.fullmatch(plain) or _ABSENT.fullmatch(plain)) and not _VALUE.search(plain))


MARK = "The AI found no support in {tags}. Check that source, then approve."
#: Every label of a check that did not run starts so (the screen and `stored_reply_marks` read it back by this start).
NOT_RUN = "Source check not run"
NOT_CHECKED = (
    NOT_RUN + ": no AI answered. Check the sources yourself, then approve."
)
#: The label stored by drafts written before 7 Dec 2026, still read back.
OLDER_NOT_CHECKED = "The check that each source says what its sentence claims did not run"
PAST_LIMIT = NOT_RUN + " after the first {limit}: {n} more. Check them yourself."
_APP_SYSTEM = (
    "You check sentences of a reply against the SOURCE each one cites. For each numbered item, copy, word for word, the shortest "
    "passage of its SOURCE that states what its SENTENCE claims, or write NONE. Answer one line per item, as <number>: <copied words "
    "or NONE>. Write nothing else."
)
_APP_LINE = re.compile(r"^\s*(\d+)\s*[:.)]\s*(.*)$")


def _terms(text: str) -> list[str]:
    from .lexical import STOPWORDS

    out = []
    for word in _WORD.findall(_TAG.sub(" ", text)):
        word = word.rstrip(".").lower()
        if len(word) >= 4 and word not in STOPWORDS and word not in _GENERIC:
            out.append(word)
    return list(dict.fromkeys(out))


def overlap(claim: str, source: str) -> float:
    """The share of the claim's key words found in the source (by their first six letters: "requirement" meets "required")."""
    terms = _terms(claim)
    if not terms:
        return 1.0
    seen = {w.lower()[:6] for w in _WORD.findall(source or "")}
    return sum(1 for t in terms if t[:6] in seen) / len(terms)


def _verified(copied: str | None, source: str) -> bool:
    """The copied words state the claim only when they are really in its source (code, never the AI's say)."""
    from .model_evidence import claim_quote_verified

    copied = (copied or "").strip().strip('"“”').strip()
    if not copied or copied.upper().startswith("NONE"):
        return False
    return claim_quote_verified(copied, source)


def _shown(claim: str, source: str) -> bool | None:
    """The local AI copies the source words that state the claim; True when it did and they are in the source, None when it did not
    answer."""
    from . import chat_model

    prompt = f"SOURCE:\n{source[:3500]}\n\nSENTENCE:\n{claim}\n\nThe SOURCE words that state it (or NONE):"
    try:
        out = chat_model.generate(_SYSTEM, prompt, temperature=0.0, preference=chat_model.LOCAL, timeout=60)
    except Exception as exc:  # noqa: BLE001 - logged by its class only; the reply then says the check did not run
        log.info("query source check: the local AI did not answer (%s)", type(exc).__name__)
        return None
    return _verified(out.get("response"), source)


def _app_shown(app, items: list[tuple[str, str, list[int]]]) -> list[bool | None]:
    """ONE request to the connected Claude app for every sentence the local AI did not judge (`app(system, prompt, tags)` returns its
    text). Each copy is checked by code in its own source; an item it left out, or an app that did not answer, stays None."""
    blocks = [f"ITEM {i}\nSOURCE:\n{source[:3500]}\nSENTENCE:\n{claim}" for i, (claim, source, _tags) in enumerate(items, 1)]
    prompt = "\n\n".join(blocks) + "\n\nFor each item, its SOURCE words that state its SENTENCE (or NONE):"
    tags = sorted({n for _c, _s, t in items for n in t})
    try:
        text = app(_APP_SYSTEM, prompt, tags)
    except Exception as exc:  # noqa: BLE001 - logged by its class only; the reply then says the check did not run
        log.info("query source check: the Claude app did not answer (%s)", type(exc).__name__)
        return [None] * len(items)
    copies: dict[int, str] = {}
    for line in (text or "").splitlines():
        found = _APP_LINE.match(line)
        if found and found.group(1).isdigit():
            copies.setdefault(int(found.group(1)), found.group(2))
    return [_verified(copies[i], source) if i in copies else None for i, (_c, source, _t) in enumerate(items, 1)]


def marks(answer: str, sources: dict[int, str], app=None) -> list[str]:
    """The marks beside a reply: its sources that the AI could not show saying their sentence's claim, and a "Source check not run"
    label for every sentence no AI judged. `app`: the connected Claude app, asked once for what the local AI did not answer (see the
    module text); None: the local AI only."""
    return judge(answer, sources, app)[0]


def judge(answer: str, sources: dict[int, str], app=None, backed: list[str] | None = None) -> tuple[list[str], list[str]]:
    """(`marks`, the sentences of `answer` whose cited source an AI could NOT show saying them, as they stand in the reply). The
    sentences are the reply's own words, for the label that keeps them out of the letter as fact (`technical_query_unsupported`);
    a sentence no AI judged is not among them (it carries the "not run" mark instead).
    A sentence that only POINTS at a source ("See [S1].", too few words of its own) lends its tags to the untagged sentence right before
    it on the same line, which is judged with them (review A of #2329, round 2: "COMPANY confirms X. See [S1]." was never judged). Such a
    sentence found SAID by its source is added to `backed` (its words as in the reply), so a COMPANY position it states is not labelled;
    one not judged, or not shown, is not added (the position label stays)."""
    weak: list[int] = []
    items: list[tuple[str, str, list[int]]] = []
    said: list[str] = []
    pointed: list[bool] = []
    past = 0
    for line in (answer or "").split("\n"):
        before = ""  # the sentence just before on this line, when it cites nothing itself
        for sentence in _SENTENCE.split(line):
            tags = [int(n) for n in _TAG.findall(sentence)]
            if not tags or _NOT_FOUND.search(sentence) or _claims_nothing(sentence):
                before = sentence if not tags else ""
                continue
            claim = _TAG.sub(" ", sentence).replace("*", "").strip()
            lent = False
            if len(_terms(claim)) < MIN_TERMS:
                if not before:
                    continue
                sentence, claim, lent = before, before.replace("*", "").strip(), True  # judged as the sentence it points from
                if len(_terms(claim)) < MIN_TERMS:
                    continue
            before = ""
            source = "\n\n".join(sources.get(n, "") for n in tags)
            if overlap(claim, source) >= OVERLAP_FLOOR:
                if lent and backed is not None:
                    backed.append(sentence)
                continue
            if len(items) >= MAX_JUDGED:
                past += 1
                continue
            items.append((claim, source, tags))
            said.append(sentence)
            pointed.append(lent)
    results: list[bool | None] = []
    local_away = False
    for claim, source, _tags in items:  # the local AI first; once it has not answered, it is not asked again for this reply
        results.append(None if local_away else _shown(claim, source))
        local_away = local_away or results[-1] is None
    waiting = [i for i, r in enumerate(results) if r is None]
    if waiting and app is not None:
        for i, shown in zip(waiting, _app_shown(app, [items[i] for i in waiting]), strict=True):
            results[i] = shown
    unsupported: list[str] = []
    for (_claim, _source, tags), shown, sentence, lent in zip(items, results, said, pointed, strict=True):
        if shown is True and lent and backed is not None:
            backed.append(sentence)
        if shown is False:
            weak += [n for n in tags if n not in weak]
            unsupported.append(sentence)
    out = []
    if weak:
        out.append(MARK.format(tags=" and ".join(f"source {n}" for n in weak)))
    if any(r is None for r in results):
        out.append(NOT_CHECKED)
    if past:
        out.append(PAST_LIMIT.format(n=past, limit=MAX_JUDGED))
    return out, unsupported
