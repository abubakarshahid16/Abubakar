"""A SENTENCE THE APP'S OWN CHECK FOUND UNSUPPORTED NEVER STANDS IN THE REPLY AS FACT (independent live read of 22 Dec 2026: in 11 of 12
replies, sentences the source check had flagged stayed in the reply; the flag sat in the team notes only. CLAUDE.md rule 4: an
unsupported sentence is labelled, never silently kept as fact).

After a reply is written and checked, three kinds of sentence are LABELLED IN PLACE (the AI's words are never moved, cut or rewritten;
code only adds a label right after the sentence):
  * a sentence whose cited source an AI could not show saying it (`technical_query_source_fit.judge`): UNSUPPORTED_LABEL;
  * a sentence stating COMPANY's position ("COMPANY confirms ...", "Company does not accept ...") with no source of its own nor on a
    source sentence right after it ("See [S1].") that the source check found saying it: code never asserts COMPANY's position, an
    engineer confirms it (POSITION_LABEL). A request with an asking verb ("COMPANY requires the CONTRACTOR to state ...") is not a
    position;
  * an abbreviation given a meaning ("ABC (Alpha Beta Charlie)" or "Alpha Beta Charlie (ABC)") that no source the reply was given, nor
    the query's own words, holds: the AI's own expansion, to be checked (ABBREVIATION_LABEL; never called unsupported).
ALL THREE ARE FOUND ON THE UNLABELLED REPLY and every label is inserted in ONE pass by offset (review A of #2329: labels added first
made the next sentence look labelled). A sentence counts as already labelled only when its label stands RIGHT AFTER it.
Each labelled sentence holds approval once, named with its reasons (`holds`), until an engineer edits the reply; the letter view shows the sentence flagged, never as plain fact (`technical_query_letter`). Text handling on this computer
only; nothing is sent.
"""

from __future__ import annotations

import itertools
import re

from .sentence_guard import NOT_INSIDE_A_REVISION

UNSUPPORTED_LABEL = "(not supported by its source: edit or remove - to be checked)"
POSITION_LABEL = "(COMPANY position with no source: an engineer confirms or removes it - to be checked)"
ABBREVIATION_LABEL = "(meaning of {abbr}: the AI's expansion, not in the sources - to be checked)"
#: The start of the mark beside a reply that holds any of these labels (read back by its start).
MARK_START = "Kept out of the letter as fact: "

UNSUPPORTED = "unsupported"
POSITION = "position"
ABBREVIATION = "abbreviation"

#: The labels as a person may retype them (any case, spacing, dash): each holds approval.
UNSUPPORTED_LOOSE = re.compile(r"\(\s*not\s+supported\s+by\s+its\s+source\b[^()\n]{0,80}\)", re.IGNORECASE)
POSITION_LOOSE = re.compile(r"\(\s*COMPANY\s+position\s+with\s+no\s+source\b[^()\n]{0,80}\)", re.IGNORECASE)
ABBREVIATION_LOOSE = re.compile(r"\(\s*meaning\s+of\s+[^()\n]{1,20}?(?::\s*the\s+AI.s\s+expansion|\s+not\s+found\s+in\s+the\s+sources)\b[^()\n]{0,60}\)",
                                re.IGNORECASE)  # fmt: skip
LOOSE = {UNSUPPORTED: UNSUPPORTED_LOOSE, POSITION: POSITION_LOOSE, ABBREVIATION: ABBREVIATION_LOOSE}

#: "ABC (Alpha Beta Charlie)" and "Alpha Beta Charlie (ABC)": an abbreviation of 2 to 8 capitals and a meaning of 2 to 7 words.
_ABBR_FIRST = re.compile(r"\b([A-Z][A-Z0-9&]{1,7})[ \t]{0,2}\([ \t]{0,2}([A-Za-z][A-Za-z'’-]{0,30}(?:[ \t][A-Za-z][A-Za-z'’-]{0,30}){1,6})[ \t]{0,2}\)")
_ABBR_LAST = re.compile(r"\b([A-Z][a-z'’-]{0,30}(?:[ \t][A-Za-z][a-z'’-]{0,30}){1,6})[ \t]{0,2}\([ \t]{0,2}([A-Z][A-Z0-9&]{1,7})[ \t]{0,2}\)")
_TAG = re.compile(r"\[S\d{1,4}")
_QUOTED = re.compile(r'["“][^"“”\n]{0,600}["”]')
#: A sentence ends at ". " / "! " / "? ", also when the end is inside bold (".** ") - as the reply checks split it.
_SENTENCE_END = re.compile(r"(?<=[.!?])" + NOT_INSIDE_A_REVISION + r"[ \t]++|(?<=[.!?]\*\*)[ \t]++")
#: Any of this module's labels, or another "... to be checked" label, standing at a point (spaces first).
_LABEL_AT = re.compile(r"[ \t]{0,3}\([^()\n]{0,200}?to\s+be\s+checked[ \t]{0,3}\)", re.IGNORECASE)
#: COMPANY's position ("COMPANY", "Company" or "company"), never inside a quotation.
_POSITION = re.compile(
    r"\b(?i:company)\s+(?:hereby\s+)?(?:confirms|accepts|agrees|approves|requires|rejects|finds|considers|has\s+no\s+objection|"
    r"does\s+not\s+(?:accept|agree|approve|object)|cannot\s+accept|is\s+not\s+in\s+agreement)\b"
)
#: "COMPANY requires the CONTRACTOR to state ...": an ASKING verb only (review A of #2329, round 2: "requires the CONTRACTOR to use
#: invented 316L" is a position, never a request). "provide" asks only for information ("provide the calculation"); "provide a 3 mm
#: corrosion allowance" is COMPANY's requirement (review B of #2329, round 3).
_REQUEST = re.compile(r"\b(?i:company)\s+(?:hereby\s+)?requires\s+(?:the\s+)?(?i:contractor|vendor|supplier|bidder|seller|manufacturer)\s+to\s+"
                      r"(?:state|submit|confirm|advise|clarify|provide\s+(?:[\w-]{1,30}\s+){0,3}?(?:details?|information|data|documents?|documentation|confirmation|calculations?|datasheets?|"
                      r"data\s+sheets?|drawings?|justification|evidence|clarification|list|reports?|certificates?|records?|explanation|"
                      r"proof|cop(?:y|ies)|references?|schedule)\b)\b")  # fmt: skip
#: A sentence that only points at the source of the one before ("See [S1].", "Refer to [S2].", "[S1]").
_SOURCE_LEAD = re.compile(r"^[ \t*(]{0,4}(?:(?:see|refer(?:\s+to)?|ref\.?|reference|source|as\s+per|per|cf\.?)\b[^.\n]{0,40}?)?\[S\d{1,4}",
                          re.IGNORECASE)  # fmt: skip
#: A sentence that refuses one thing and says nothing else: the one kind of position that may take its source from the sentence that gives the reason
#: right after it. One clause, few words, no joining word, no comparison: "does not accept 40 mm and grants 5 days" and "does not accept less than
#: 60 mm" also grant or require, and need the source behind themselves.
_ONLY_REFUSES = re.compile(r"[ \t*]{0,4}(?i:company)\s+(?:does\s+not\s+accept|cannot\s+accept|does\s+not\s+approve)((?:\s+[\w./%\u00b0\"\u2019'-]+){1,14}?)\s*[.*]{1,3}[ \t]*")
_SAYS_MORE = re.compile(r"\b(?:and|or|nor|but|as|so|if|when|while|where|until|unless|except|only|just|that|which|because|than|less|more|below|above|under|over|fewer|lower|higher|without|need|any|"
                        r"no|not|is|are|was|were|be|has|have|will|shall|must|may|can|should|grants?|pays?|accept\w*|requir\w*|allow\w*|permit\w*|agree\w*|provides?)\b", re.IGNORECASE)  # fmt: skip
_ANSWERS_BACK = re.compile(r"^[ \t*]{0,4}(?:however|but|nevertheless|still|yet|if|unless|where|otherwise|except|instead|for|on|in)\b", re.IGNORECASE)
REASON_NEXT = "Refused by COMPANY, with the source only in the next sentence. See that the page gives this reason: {said}"
#: Short connecting words of a meaning ("Fire and Gas") that carry no initial.
_SMALL = frozenset({"and", "of", "the", "for", "in", "to", "on", "or", "a", "an", "&"})


def _squash(text: str) -> str:
    return " ".join((text or "").split()).casefold()


def sentences(answer: str) -> list[tuple[int, int]]:
    """(start, end) of each sentence of `answer`, a label that opens it skipped (a label belongs to the sentence BEFORE it)."""
    from .answer import SOURCE_MARK

    out: list[tuple[int, int]] = []
    at = 0
    for line in (answer or "").split("\n"):
        start = 0
        marks = [m.span() for m in SOURCE_MARK.finditer(line)] if "[S" in line else []
        bounds = [m for m in _SENTENCE_END.finditer(line) if not any(a < m.start() < b for a, b in marks)]
        for piece_end, next_start in [(m.start(), m.end()) for m in bounds] + [(len(line), len(line))]:
            s, e = start, piece_end
            while True:  # labels that open the piece belong to the sentence before
                lab = _LABEL_AT.match(line, s)
                if lab is None or lab.end() > e:
                    break
                s = lab.end()
                while s < e and line[s] in " \t":
                    s += 1
            if line[s:e].strip():
                out.append((at + s, at + e))
            start = next_start
        at += len(line) + 1
    return out


def _labels_after(answer: str, end: int) -> list[str]:
    """The labels standing right after a sentence that ends at `end`, one after another."""
    out = []
    lab = _LABEL_AT.match(answer, end)
    while lab is not None:
        out.append(lab.group(0).strip())
        lab = _LABEL_AT.match(answer, lab.end())
    return out


def _labelled_right_after(answer: str, end: int, pattern: re.Pattern[str]) -> bool:
    return any(pattern.fullmatch(lab) for lab in _labels_after(answer, end))


#: A value the request itself sets: a number with a unit, a percentage, a material or grade (review A of #2329, round 4: "to submit a
#: 3 mm corrosion allowance", "records of 100% radiography" are COMPANY's requirements, never mere requests).
_VALUE = re.compile(
    r"\d(?:[\d.,]{0,12})[ \t]{0,2}(?:%|percent\b|mm\b|cm\b|m\b|km\b|in\b|inch(?:es)?\b|\"|ft\b|bar[ag]?\b|psi[ag]?\b|k?pa\b|mpa\b|"
    r"°[ \t]?[cf]\b|deg(?:rees?)?[ \t]?[cf]?\b|k[gw]\b|mw\b|t\b|tonnes?\b|rpm\b|hz\b|v\b|kv\b|a\b|db\b|m3(?:/h)?\b|l/s\b|hours?\b|h\b|"
    r"years?\b|days?\b)|\b(?:\d{3}[lh]?\b(?=[ \t]{0,2}(?:ss|stainless|trim|material|grade))|3[01]\d[lh]?\b|duplex|super[ \t]duplex|inconel|"
    r"monel|hastelloy|incoloy|titanium|carbon[ \t]steel|stainless[ \t]steel|astm[ \t]{0,2}[ab][ \t]?\d|grade[ \t]+[a-z0-9]|class[ \t]+\d)",
    re.IGNORECASE,
)


def _is_position(sentence: str) -> bool:
    plain = _QUOTED.sub(" ", sentence)
    if not _POSITION.search(plain) or _TAG.search(sentence):
        return False
    asked = _REQUEST.search(plain)
    if asked is None or _VALUE.search(plain, asked.end()):  # a request that sets a value is COMPANY's requirement
        return True
    return bool(_POSITION.search(_REQUEST.sub(" ", plain)))


def positions_without_source(answer: str, backed: list[str] | tuple[str, ...] = ()) -> list[tuple[int, int]]:
    """The spans of the sentences that state COMPANY's position with no source of their own, not already labelled. A position followed
    on its line by a sentence that only points at a source ("See [S1].") is spared ONLY when the source check found that source saying
    it (`backed`, from `technical_query_source_fit.judge`); not judged, or not shown: labelled (review A of #2329, round 2)."""
    spans = sentences(answer)
    shown = {_squash(b) for b in backed}
    out = []
    for n, (s, e) in enumerate(spans):
        if not _is_position(answer[s:e]) or _labelled_right_after(answer, e, POSITION_LOOSE):
            continue
        nxt = spans[n + 1] if n + 1 < len(spans) else None
        if (nxt is not None and "\n" not in answer[e:nxt[0]] and _SOURCE_LEAD.match(answer[nxt[0]:nxt[1]])
                and _squash(answer[s:e]) in shown):
            continue  # "COMPANY accepts the deviation. See [S1]." and [S1] says so
        out.append((s, e))
    return out


def refusals_with_reason(answer: str) -> list[tuple[int, int]]:
    """The spans of the sentences that refuse and name no source, where the very next sentence of the same line names one and does not turn it
    round ("COMPANY does not accept 40 mm. The standard asks for 50 mm [S1]."). For a letter whose sources code found on their pages (the
    direct way): such a refusal is said beside the reply, not labelled inside it (15 of 99 replies, 24 to 27 Dec 2026)."""
    spans = sentences(answer)
    return [(s, e) for (s, e), (a, b) in itertools.pairwise(spans)
            if "\n" not in answer[e:a] and (said := _ONLY_REFUSES.fullmatch(answer[s:e])) and not _SAYS_MORE.search(said.group(1))
            and _TAG.search(answer[a:b]) and not _ANSWERS_BACK.match(answer[a:b]) and not _POSITION.search(answer[a:b])]  # fmt: skip


def _initials_fit(abbr: str, meaning: str) -> bool:
    words = [w for w in re.split(r"[ \t-]+", meaning) if w and w.casefold() not in _SMALL]
    return len(words) >= 2 and words[0][:1].upper() == abbr[:1].upper()


def _meaning_before(abbr: str, words_before: str) -> str | None:
    """The words just before "(ABC)" whose initials spell the abbreviation's letters (small joining words aside): the shortest such
    run, else None (then nothing is said: a meaning that cannot be told apart is not judged)."""
    letters = [c for c in abbr.upper() if c.isalpha()]
    words = words_before.split()
    for k in range(2, len(words) + 1):
        run = words[-k:]
        initials = [w[0].upper() for w in run if w.casefold() not in _SMALL]
        if initials == letters:
            return " ".join(run)
    return None


def invented_meanings(answer: str, known: list[str]) -> list[tuple[str, int]]:
    """(abbreviation, the offset in `answer` where its meaning ends) for each meaning the reply gives an abbreviation that none of `known`
    (the sources the reply was given, the query's own words) holds."""
    seen = _squash(" \n ".join(known))
    out: list[tuple[str, int]] = []
    for pattern, abbr_at, meaning_at in ((_ABBR_FIRST, 1, 2), (_ABBR_LAST, 2, 1)):
        for m in pattern.finditer(answer or ""):
            abbr, meaning = m.group(abbr_at), m.group(meaning_at)
            if pattern is _ABBR_LAST:
                meaning = _meaning_before(abbr, meaning) or ""
            if not meaning or not _initials_fit(abbr, meaning) or _squash(meaning) in seen:
                continue
            out.append((abbr, m.end()))
    return out


def _sentence_end_of(spans: list[tuple[int, int]], at: int) -> int | None:
    for s, e in spans:
        if s <= at <= e:
            return e
    return None


def label(answer: str, unsupported: list[str], known: list[str], backed: list[str] | tuple[str, ...] = (), found: bool = False) -> tuple[str, list[str]]:
    """(the reply with every unsupported sentence, unsourced COMPANY position and AI expansion of an abbreviation labelled right after
    its sentence, the marks beside it). Everything is found on the reply AS GIVEN; the labels go in in one pass. Never a word of the
    AI's taken out or changed. `found`: every source number of the reply stands for words that code found on their page (`refusals_with_reason`)."""
    text = answer = answer or ""
    spans = sentences(text)
    adds: dict[int, list[str]] = {}

    def add(end: int, words: str) -> None:
        if words not in adds.setdefault(end, []):
            adds[end].append(words)

    n_unsupported = 0
    at = 0
    for sentence in unsupported:
        s = (sentence or "").strip()
        if not s:
            continue
        begin = text.find(s, at)
        if begin < 0:
            begin = text.find(s)
        if begin < 0:
            continue
        end = _sentence_end_of(spans, begin + len(s) - 1) or begin + len(s)
        at = end
        if _labelled_right_after(text, end, UNSUPPORTED_LOOSE) or UNSUPPORTED_LABEL in adds.get(end, []):
            continue
        add(end, UNSUPPORTED_LABEL)
        n_unsupported += 1
    # a position already labelled unsupported by its source needs no second label
    reasoned = set(refusals_with_reason(text)) if found else set()
    positions = [(s, e) for s, e in positions_without_source(text, backed) if UNSUPPORTED_LABEL not in adds.get(e, []) and (s, e) not in reasoned]
    for _s, end in positions:
        add(end, POSITION_LABEL)
    n_meanings = 0
    for abbr, at_meaning in invented_meanings(text, known):
        end = _sentence_end_of(spans, at_meaning - 1)
        if end is None:
            continue
        words = ABBREVIATION_LABEL.format(abbr=abbr)
        if any(ABBREVIATION_LOOSE.fullmatch(lab) and abbr in lab for lab in _labels_after(text, end)):
            continue
        if words not in adds.get(end, []):
            add(end, words)
            n_meanings += 1
    for end in sorted(adds, reverse=True):
        text = text[:end] + "".join(" " + w for w in adds[end]) + text[end:]
    parts = []
    if n_unsupported:
        parts.append(f"{n_unsupported} sentence{'s' if n_unsupported != 1 else ''} whose source does not say {'them' if n_unsupported != 1 else 'it'}")
    if positions:
        parts.append(f"{len(positions)} COMPANY position{'s' if len(positions) != 1 else ''} with no source")
    if n_meanings:
        parts.append(f"{n_meanings} abbreviation meaning{'s' if n_meanings != 1 else ''} written by the AI, not in the sources")
    marks = [MARK_START + "; ".join(parts) + ". Each is labelled in the reply: confirm it, remove it or edit it before approval."] if parts else []
    return text, [*marks, *(REASON_NEXT.format(said=named(answer[s:e])) for s, e in sorted(reasoned))]


# ---------------------------------------------------------------- the holds: one per labelled sentence, named by its words, with its reasons

_ANY_OWN_LABEL = re.compile("|".join(f"(?:{p.pattern})" for p in LOOSE.values()), re.IGNORECASE)
#: An item number that opens a line ("1.", "2)", "(a)", "ii.") is not a sentence of its own.
_ITEM_NUMBER = re.compile(r"[ \t]*(?:\(?(?:\d{1,3}|[a-z]|[ivx]{1,5})[.)])[ \t]*$", re.IGNORECASE)


def holds(answer: str) -> list[dict]:
    """ONE hold per labelled sentence of `answer`, in order (review B of #2329: two labels on one sentence named the second point ""):
    {"n": 1.., "kinds": [each label's kind, in order], "sentence" (the reply's own words before the labels, tags kept, an item number
    that opens the line included), "start"/"end" of the sentence}."""
    text = answer or ""
    out: list[dict] = []
    last_end = -1
    for m in _ANY_OWN_LABEL.finditer(text):
        kind = next(k for k, p in LOOSE.items() if p.fullmatch(m.group(0)))
        if out and not text[last_end : m.start()].strip(" \t"):  # right after the previous label: the same sentence
            if kind not in out[-1]["kinds"]:
                out[-1]["kinds"].append(kind)
            last_end = m.end()
            continue
        s = m.start()
        while s > 0 and text[s - 1] in " \t":
            s -= 1
        line_start = text.rfind("\n", 0, s) + 1
        start = line_start
        for b in _SENTENCE_END.finditer(text, line_start, s):
            if b.end() < s and not _ITEM_NUMBER.fullmatch(text[line_start : b.start()]):
                start = b.end()
        while True:  # labels before the sentence (of the sentence before) are not its words
            lab = _LABEL_AT.match(text, start)
            if lab is None or lab.end() > s:
                break
            start = lab.end()
            while start < s and text[start] in " \t":
                start += 1
        out.append({"n": len(out) + 1, "kinds": [kind], "sentence": text[start:s].strip(), "start": start, "end": s})
        last_end = m.end()
    return out


def named(sentence: str, limit: int = 120) -> str:
    """The sentence as an approval reason names it: tags out, one line, cut with a visible mark."""
    plain = " ".join(re.sub(r"\[S\d{1,4}\]", " ", sentence).split()).replace(" .", ".")
    return plain if len(plain) <= limit else plain[: limit - 1].rstrip() + "…"
