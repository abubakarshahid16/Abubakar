"""A SENTENCE THE APP'S OWN CHECK FOUND UNSUPPORTED NEVER STANDS IN THE REPLY AS FACT (independent live read of 22 Dec 2026: in 11 of 12
replies, sentences the source check had flagged stayed in the reply; the flag sat in the team notes only. CLAUDE.md rule 4: an
unsupported sentence is labelled, never silently kept as fact).

After a reply is written and checked, three kinds of sentence are LABELLED IN PLACE (the AI's words are never moved, cut or rewritten;
code only adds a label after them):
  * a sentence whose cited source an AI could not show saying it (`technical_query_source_fit.judge`): UNSUPPORTED_LABEL;
  * a sentence stating COMPANY's position ("COMPANY confirms ...", "COMPANY does not accept ...") with no source of its own: code never
    asserts COMPANY's position, an engineer confirms it (POSITION_LABEL);
  * an abbreviation given a meaning ("ABC (Alpha Beta Charlie)" or "Alpha Beta Charlie (ABC)") that no source the reply was given, nor
    the query's own words, holds: an invented meaning credited to a source (ABBREVIATION_LABEL).
Each label holds approval until an engineer edits or removes the sentence and the label (`technical_query_auto.approval_reasons`), and
the letter view shows the sentence highlighted, never as plain fact (`technical_query_letter`: a label ending "to be checked" flags
its sentence). Text handling on this computer only; nothing is sent.
"""

from __future__ import annotations

import re

UNSUPPORTED_LABEL = "(not supported by its source: edit or remove - to be checked)"
POSITION_LABEL = "(COMPANY position with no source: an engineer confirms or removes it - to be checked)"
ABBREVIATION_LABEL = "(meaning of {abbr} not found in the sources - to be checked)"
#: The start of the mark beside a reply that holds any of these labels (read back by its start).
MARK_START = "Kept out of the letter as fact: "

#: The labels as a person may retype them (any case, spacing, dash): each holds approval.
UNSUPPORTED_LOOSE = re.compile(r"\(\s*not\s+supported\s+by\s+its\s+source\b[^()\n]{0,80}\)", re.IGNORECASE)
POSITION_LOOSE = re.compile(r"\(\s*COMPANY\s+position\s+with\s+no\s+source\b[^()\n]{0,80}\)", re.IGNORECASE)
ABBREVIATION_LOOSE = re.compile(r"\(\s*meaning\s+of\s+[^()\n]{1,20}\s+not\s+found\s+in\s+the\s+sources\b[^()\n]{0,40}\)", re.IGNORECASE)

#: "ABC (Alpha Beta Charlie)" and "Alpha Beta Charlie (ABC)": an abbreviation of 2 to 8 capitals and a meaning of 2 to 7 words.
_ABBR_FIRST = re.compile(r"\b([A-Z][A-Z0-9&]{1,7})[ \t]{0,2}\([ \t]{0,2}([A-Za-z][A-Za-z'’-]{0,30}(?:[ \t][A-Za-z][A-Za-z'’-]{0,30}){1,6})[ \t]{0,2}\)")
_ABBR_LAST = re.compile(r"\b([A-Z][a-z'’-]{0,30}(?:[ \t][A-Za-z][a-z'’-]{0,30}){1,6})[ \t]{0,2}\([ \t]{0,2}([A-Z][A-Z0-9&]{1,7})[ \t]{0,2}\)")
_TAG = re.compile(r"\[S\d{1,4}")
_QUOTED = re.compile(r'["“][^"“”\n]{0,600}["”]')
_LABELLED = re.compile(r"to\s+be\s+checked", re.IGNORECASE)
#: Short connecting words of a meaning ("Fire and Gas") that carry no initial.
_SMALL = frozenset({"and", "of", "the", "for", "in", "to", "on", "or", "a", "an", "&"})


def _squash(text: str) -> str:
    return " ".join((text or "").split()).casefold()


def _insert_after(answer: str, sentences: list[str], label: str) -> tuple[str, int]:
    """`answer` with `label` after each of `sentences` (found in order, each once); (the text, how many were labelled)."""
    spots: list[int] = []
    at = 0
    for sentence in sentences:
        s = sentence.rstrip()
        if not s:
            continue
        found = answer.find(s, at)
        if found < 0:
            found = answer.find(s)
        if found < 0:
            continue
        end = found + len(s)
        if _LABELLED.search(answer[end : end + 120].split("\n", 1)[0][:120]) and answer[end : end + 3].lstrip().startswith("("):
            at = end
            continue  # already labelled
        spots.append(end)
        at = end
    for end in sorted(set(spots), reverse=True):
        answer = answer[:end] + " " + label + answer[end:]
    return answer, len(set(spots))


def _sentences(answer: str) -> list[str]:
    from .technical_query_reply_checks import _SENTENCE

    return [s for line in (answer or "").split("\n") for s in _SENTENCE.split(line) if s.strip()]


def positions_without_source(answer: str) -> list[str]:
    """The sentences that state COMPANY's position and cite no source, as they stand in the reply (a quoted COMPANY sentence, or one
    already labelled, is not one)."""
    from .technical_query_reply_checks import _POSITION

    return [s for s in _sentences(answer)
            if _POSITION.search(_QUOTED.sub(" ", s)) and not _TAG.search(s) and not _LABELLED.search(s)]  # fmt: skip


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
    """(abbreviation, the end of its meaning in `answer`) for each meaning the reply gives an abbreviation that none of `known` (the
    sources the reply was given, the query's own words) holds."""
    seen = _squash(" \n ".join(known))
    out: list[tuple[str, int]] = []
    for pattern, abbr_at, meaning_at in ((_ABBR_FIRST, 1, 2), (_ABBR_LAST, 2, 1)):
        for m in pattern.finditer(answer or ""):
            abbr, meaning = m.group(abbr_at), m.group(meaning_at)
            if pattern is _ABBR_LAST:
                meaning = _meaning_before(abbr, meaning) or ""
            if not meaning or not _initials_fit(abbr, meaning) or _squash(meaning) in seen:
                continue
            if _LABELLED.search(answer[m.end() : m.end() + 80].split("\n", 1)[0]):
                continue
            out.append((abbr, m.end()))
    return out


def label(answer: str, unsupported: list[str], known: list[str]) -> tuple[str, list[str]]:
    """(the reply with every unsupported sentence, unsourced COMPANY position and invented meaning labelled in place, the marks beside
    it). Never a word of the AI's taken out or changed."""
    text, n_unsupported = _insert_after(answer or "", unsupported, UNSUPPORTED_LABEL)
    text, n_positions = _insert_after(text, positions_without_source(text), POSITION_LABEL)
    meanings = invented_meanings(text, known)
    for abbr, end in sorted(meanings, key=lambda m: m[1], reverse=True):
        text = text[:end] + " " + ABBREVIATION_LABEL.format(abbr=abbr) + text[end:]
    parts = []
    if n_unsupported:
        parts.append(f"{n_unsupported} sentence{'s' if n_unsupported != 1 else ''} whose source does not say {'them' if n_unsupported != 1 else 'it'}")
    if n_positions:
        parts.append(f"{n_positions} COMPANY position{'s' if n_positions != 1 else ''} with no source")
    if meanings:
        parts.append(f"{len(meanings)} abbreviation meaning{'s' if len(meanings) != 1 else ''} not found in the sources")
    marks = [MARK_START + "; ".join(parts) + ". Each is labelled in the reply: edit or remove it, then remove its label, before "
             "approval."] if parts else []
    return text, marks
