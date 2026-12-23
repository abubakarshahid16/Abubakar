"""A QUERY REPLY IN TWO LAYERS: THE LETTER AND ITS EVIDENCE (owner, 16 Dec 2026: "TQ/CFC replies must read like a senior company
engineer's reply and be easy to read"; an independent score of the seven-query benchmark found 11 to 30 "to be checked" labels,
"AI recommendation" openings, evidence notes, code-comparison lines and source numbers in every reply, so none was sendable).

The stored draft (`query_drafts.answer`) is unchanged: it keeps every label the checks wrote, so approval holds, the Word file's
record and every existing check read exactly what they read before. This module READS it and returns two layers:

  * THE LETTER (`text`, `lines`): the AI's own words, sentence by sentence, with NO process words: no source numbers ([S1]), no
    check labels ("... - to be checked"), no "AI recommendation, to be checked:" opening, no "(Evidence for this part ...)" note and
    no "Numbers compared:" line. A quote that is part of a sentence keeps its words in quotation marks (a letter quotes a clause).
    Code never rewrites, adds or decides a word of it: it only takes process words out (REVIEW.md: code never asserts COMPANY's
    position; the AI writes it).
  * THE EVIDENCE (`evidence`), team only, one entry per sentence that states something, keyed by its number `n`: the sentence's
    class (rule 4: verified contract fact, verified standard requirement, earlier COMPANY reply, AI interpretation of a cited source,
    engineering knowledge, AI recommendation, calculated by code, unverified), its sources (number, document, page, exact quote) and
    every check label the stored reply carried for it, in full.

RULE 4 STILL HOLDS: a sentence whose claim failed a check (any label left on it: a quote not found, no source, not confirmed, a
difference code gets otherwise, a cost or schedule position with no source, an AI recommendation) is `flag`ged: the team view shows
it HIGHLIGHTED in the letter and marked in the evidence; it never disappears. A heading or a letter-head line carries an entry only
when the checks labelled it (a pure heading or address line is structure: `answer.structure_line`). A "Numbers compared:" line and a
part's evidence note are process lines: they leave the letter and are kept in full in the evidence, keyed to the sentence before them.
POLISHED (independent score of seven real clean letters, 16 Dec 2026: 0 sendable as written). No source mark of any form stays in the
letter ("[S1, S3]", "(S1)" of a source of this draft, a mark whose quote holds a quote mark, a mark left open, a mark cut by a full stop
inside it); a mark the quote check never read as one HOLDS its sentence, its quote never shown or counted as checked (review A of #2303).
No "Numbers compared" line in any form or inside a paragraph (kept in the panel). Code never cuts the AI's own words by word match (a
parenthesis about the library is the AI's: the reply prompt forbids such notes); the AI's own "to be checked" leaves the letter only
together with holding its sentence. Taking a label, an opening or a mark off the front of a sentence leaves it starting with a capital,
and a BARE mark that was the sentence's subject reads as the cited document's name; a label standing after a full stop labels the
sentence before it; a sentence held for its quote shows no quotation marks; a part's evidence note never marks a cited sentence. An
unsourced claim is still marked, exactly as before; when unsure, the sentence is held.
Text handling on this computer only; nothing is sent anywhere.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

#: The one line above every model-written letter (the model from the draft's own run record, `model_words`).
HEADER = "Draft by {who} — an engineer checks and signs before it is sent."

#: Rule 4's classes, as the evidence panel words them.
CLASS_WORDS = {
    "contract": "Verified contract fact",
    "standard": "Verified standard requirement",
    "earlier_reply": "Earlier COMPANY reply (to be confirmed as a ruling)",
    "interpretation": "AI interpretation of the cited source",
    "knowledge": "Engineering knowledge (no source)",
    "recommendation": "AI recommendation (engineer to confirm)",
    "code": "Difference worked out by code (its figures are as the AI wrote them)",
    "unverified": "Unverified, needs confirmation",
}

# A check label: a parenthesis holding one of the check phrases. Bounded runs and a single optional space before it: linear on any
# text (timed on 50,000 spaces, `tests/test_tq_clean_letter.py`).
_LABEL = re.compile(
    r"[ \t]?\((?=[^()\n]{0,300}\))[^()\n]{0,300}?(?:to be checked|needs confirmation|checked by code|worked out by code|"
    r"clause not checked|source not given to the AI)[^()\n]{0,300}?\)",
    re.IGNORECASE,
)
#: The AI-recommendation opening in any form the AI writes it ("AI recommendation, to be checked:", "AI recommendation (to be checked) -",
#: "**AI recommendation:**", "**AI recommendation**:"): it leaves the letter; the sentence is marked as a recommendation.
_RECOMMENDATION = re.compile(
    r"(?:\*\*[ \t]*+AI[ \t]++recommendation\b[^*\n]{0,40}?\*\*[ \t]*+[:\-\u2013\u2014]?"
    r"|\bAI[ \t]++recommendation\b(?:[ \t,]*+\(?[ \t]*+to[ \t]++be[ \t]++checked[ \t]*+\)?)?[ \t]*+[:\-\u2013\u2014]?)[ \t]*+",
    re.IGNORECASE)  # fmt: skip
#: A "Numbers compared" line in any form the AI writes it (numbered, bold, a dash instead of the colon): a process line.
_NUMBERS_LINE = re.compile(r"^[ \t>*_\-•]{0,8}+(?:\d{1,3}[.)][ \t]++)?(?:\*\*|__)?[ \t]*+Numbers[ \t]++compared\b", re.IGNORECASE)
#: A check label written bare at the end of a sentence (" - to be checked.", ", needs confirmation"): only the label goes. It starts
#: only at the first space of a run, so it reads any run of spaces once.
_BARE_LABEL = re.compile(
    r"(?<![ \t])[ \t]*+[-\u2013\u2014,;:][ \t]*+(?:unverified,[ \t]*+)?(?:to[ \t]++be[ \t]++checked|needs[ \t]++confirmation)"
    r"(?=[ \t]*+(?:[.;:!?)]|$))", re.IGNORECASE)  # fmt: skip
#: Every other form of a source mark a model writes: several in one bracket ("[S1, S3]", "[S1-S3]", "[S1; p. 4]"), a quote with a
#: quote mark inside it ('[S1 "words "inner" words"]'), a mark left open at the end of a line, or one in round brackets ("(S1)",
#: "(see S2, p. 4)"). Bounded runs: linear on any text. The quote check never read such a mark as one, so it leaves the letter only
#: together with HOLDING its sentence (`MARK_LABEL`; review A of #2303): its quote is never shown as the document's words and never
#: makes the sentence verified. When unsure, hold.
_OTHER_MARK = re.compile(r"\[[ \t]{0,3}S\d{1,3}(?!\w)[^\[\]\n]{0,600}\]|\[S\d{1,3}[ \t]{0,3}[:,]?[ \t]{0,3}[\"“][^\[\]\n]{0,600}$")
_PAREN_MARK = re.compile(
    r"[ \t]?\((?:[ \t]{0,3}(?:see|source|sources|ref\.?)[ \t:]{1,3})?[ \t]{0,3}S\d{1,3}"
    r"(?:[ \t]{0,3}(?:[,;&/\u2013\-]|and)[ \t]{0,3}S?\d{1,3}){0,20}"
    r"(?:[ \t]{0,3},?[ \t]{0,3}(?:p\.|pp\.|page|pages)[ \t]{0,3}\d{1,4}(?:[ \t]{0,3}[\u2013\-][ \t]{0,3}\d{1,4})?)?[ \t]{0,3}\)",
    re.IGNORECASE)  # fmt: skip
_MARK_LABELS = re.compile(r"S(\d{1,3})")
_MARK_QUOTE = re.compile(r"[\"“]([^\n]{3,600})[\"”]|[\"“]([^\n]{3,600})$")
#: A BARE source mark standing as a sentence's subject ("[S1] requires ..."): read as the cited document's name when the page has
#: it. A mark carrying a quote is never replaced: its words stay (review A of #2303).
_SUBJECT_MARK = re.compile(r"^([ \t*_]*+)\[S(\d{1,3})\][ \t]++(?=[a-z])")
#: The same inside a sentence, where the mark is the word a verb or a preposition waits for ("noting that [S1] requires ...", "the conditions set in [S2] before ..."):
#: taken out, it left a hole (23 Dec 2026).
_NOUN_MARK = re.compile(r"(?<![\w\]])(that|in|of|by|under|with|from|per|to|on)([ \t]{1,3})\[S(\d{1,3})\](?=[ \t]{1,3}(?!(?:the|an?|when|is|are|and|or|it|this)\b)(?-i:[a-z]))", re.IGNORECASE)
#: Words before "(S2)" that make it a name, not a citation ("zone (S2)", "grade (S355)").
_NAME_BEFORE = re.compile(
    r"\b(?:zone|class|grade|type|category|level|group|series|section|schedule|annex|appendix|item|stage|phase|steel|material|"
    r"seismic|exposure|sil|division|size|model|option|case|scenario|tier|duty)[ \t]*+$", re.IGNORECASE)  # fmt: skip
#: Said beside a sentence whose source mark was not in the checked form (`_OTHER_MARK`, `_PAREN_MARK`): the sentence is held.
MARK_LABEL = "(source mark not in the checked form: its quote and source were not checked - to be checked)"
#: A lead-in left with nothing to lead at the start of a sentence ("Per [S1], the ...", "In [S2], ..."): it goes with the mark.
_LEAD_COMMA = re.compile(r"^([ \t*_]*+)(?:per|from|under|in|see|by|as[ \t]++per)[ \t]*+\x00[ \t]*+,[ \t]*+", re.IGNORECASE)
#: A unit written first in lower case is never capitalised ("mm", "barg").
_UNITS = frozenset(["mm", "cm", "m", "km", "kg", "g", "t", "kpa", "mpa", "pa", "bar", "barg", "bara", "psi", "psig", "kw", "mw", "w", "kv", "v", "hz", "rpm", "l", "ml", "mbar"])
_FIRST_WORD = re.compile(r"[^\W\d_][\w'\u2019-]*+")
#: A piece of a line that opens with a check label: the label belongs to the sentence BEFORE it (a label always follows what it labels).
_LEADING_LABEL = re.compile(r"^[ \t]*+(?:" + _LABEL.pattern.replace("[ \\t]?", "", 1) + r")", re.IGNORECASE)
#: A marker TOKEN ("[[END PROPOSED POSITION]]"): only the token leaves the letter; any words beside it on its line stay and are classed
#: (#2301 review A: a sentence sharing a line with a marker was lost). A marker-ONLY line is `answer._MARKER_LINE`.
_MARKER_TOKEN = re.compile(r"[ \t]?\[\[[A-Z][A-Z ]{2,40}\]\][ \t]?")
_PART_COUNT = re.compile(r"(\d{1,3}) statements")
_LIST_PREFIX = re.compile(r"^[ \t]*+(?:[-*•][ \t]++|\d{1,3}[.)][ \t]++)?")
_WORD = re.compile(r"[^\W_]")
#: A label that holds its sentence: any check that failed, and any "to be checked" / "needs confirmation" / "unverified" the AI or a
#: person wrote (review A of #2303: such words were taken out and the sentence left as knowledge). Code's own positive arithmetic
#: label ("(difference worked out by code)") holds nothing.
_FAILED = re.compile(r"does not match|not confirmed|not found|no source|not in the source|not given to the AI|not checked"
                     r"|to be checked|needs confirmation|unverified", re.IGNORECASE)  # fmt: skip


def who(draft: dict[str, Any] | None) -> str | None:
    """"Claude (<model>)" / "the AI on this computer (<model>)" from the draft's own record; None for an engineer's own reply."""
    from . import model_words

    if not draft:
        return None
    model = str(draft.get("model") or "").strip()
    if draft.get("system") is False or not model:
        return None
    if "(through mcp" in model.lower():
        return f"Claude ({model_words.safe_name(model_words.app_model_name(model))})"
    if "claude" in model.lower():
        return f"Claude ({model_words.safe_name(model)})"
    return f"the AI on this computer ({model_words.safe_name(model)})"


#: A lead-in that only pointed at a citation mark ("as stated in [S1]", "see [S2]"): it goes with the mark. Never "from" or "per": in a
#: letter those are the AI's own words ("the data it designs from [S2]").
@lru_cache(maxsize=1)
def _lead_in() -> re.Pattern:
    from .answer_sections import _GONE

    return re.compile(
        r"(?:,[ \t]*+)?\b(?:as (?:stated|given|shown|set out|required|specified|defined) (?:in|by)|according to|in accordance with"
        r"|as per|refer to|see|cf\.?)[ \t]*+" + _GONE, re.IGNORECASE)


#: A full stop after a closing quotation mark that already ends in one ("... by COMPANY.".").
_TWO_STOPS = re.compile(r"((?<!\.)[.!?][\"\u201d])\.(?=[ \t]|$)")


def _tidy(text: str) -> str:
    from . import answer_sections as AS

    text = _LEAD_COMMA.sub(r"\1", text)
    text = _lead_in().sub(AS._GONE, text).replace(AS._GONE, "")
    text = AS._EMPTY_BRACKETS.sub("", text)
    text = AS._EMPTY_BOLD.sub("", text)
    text = AS._BOLD_TAIL.sub("**", text)
    text = AS._DOUBLE_SPACE.sub(" ", text)
    text = AS._SPACE_PUNCT.sub(r"\1", text)
    text = AS._DANGLING_CONJ.sub("", text)
    text = AS._REPEAT_SEP.sub(r"\1", text)
    text = _TWO_STOPS.sub(r"\1", text)
    text = AS._SEP_BEFORE_END.sub("", text)
    text = AS._SEP_AT_START.sub(lambda m: m.group(1) + (" " if m.group(1).strip() else ""), text)
    return AS._SPACE_PUNCT.sub(r"\1", AS._DOUBLE_SPACE.sub(" ", text)).rstrip()


def _capitalised(original: str, shown: str) -> str:
    """`shown` with its first word capitalised when code took words off the front of the sentence (a label, an AI-recommendation
    opening, a source mark, a lead-in): a letter sentence never starts in lower case because of code. A sentence the AI itself began
    in lower case ("e.g. ..."), and a word with a capital inside it ("pH"), stay as written."""
    plain_shown = shown.replace("*", " ")
    first = _FIRST_WORD.search(plain_shown)
    if not first:
        return shown
    word = first.group(0)
    if not word[0].islower() or any(c.isupper() for c in word) or word in _UNITS or re.search(r"[\"\u201c\u2018']", plain_shown[: first.start()]):
        return shown  # a quoted word is the source's own: never changed
    original_first = _FIRST_WORD.search(original.replace("*", " "))
    if original_first and original_first.group(0) == word:
        return shown  # the AI's own first word: untouched
    at = first.start()
    return shown[:at] + word[0].upper() + shown[at + 1 :]


_QUOTE_MARKS = re.compile(r"[\"“”]")


#: READABLE LETTER (owner, 17 Dec 2026: "the whole Company evaluation is one paragraph"; item headings ran inline with the sentences).
#: An item's heading sentence: "<subject> - <its standing in one to four words>." ("Free height - clarified.", "2. Cable route -
#: not accepted."), read as the letter shows it (its source mark, if any, already gone to the evidence). It opens its own line in the letter (`head`); its words and its evidence entry are unchanged.
#: Bounded runs, one dash between subject and standing (a dash inside the subject is never a heading): linear on any text.
_ITEM_HEAD = re.compile(
    r"^[ \t*_]{0,4}(?:\d{1,3}[.)][ \t]{1,4})?(?P<subj>[^\s.;:?!\[\]\u201c\u201d\"\u2013\u2014*][^.;:?!\[\]\u201c\u201d\"\u2013\u2014*]{0,90}?)"
    r"[ \t]{1,4}[\u2013\u2014-][ \t]{1,4}(?P<tail>[A-Za-z][A-Za-z ]{0,40}?)[ \t]{0,4}[.:]?[ \t*_]{0,4}$"
)


#: A list line ("- ", "* ", "• "): a bullet (a Basis line) is never an item heading (#2310 review A).
_BULLET_LINE = re.compile(r"[ \t]{0,8}[-*•][ \t]")
#: A heading's standing that ACCEPTS ("accepted", "agreed", "no objection", "approved", "acceptable", "confirmed"), not negated.
_ACCEPTING_STANDING = re.compile(r"\b(?:accepted|acceptable|agreed|approved|confirmed|no objection)\b", re.IGNORECASE)
_NEGATED_STANDING = re.compile(r"\bnot\b|\bno\b(?![ \t]objection)|\brejected\b", re.IGNORECASE)


def _heading_match(shown: str) -> re.Match | None:
    text = (shown or "")[:200]  # a heading is short: never read further
    if _BULLET_LINE.match(text):
        return None
    m = _ITEM_HEAD.match(text)
    if not m or " - " in m.group("subj") or m.group("subj").startswith(("-", "•")):
        return None
    return m if len(m.group("subj").split()) <= 10 and 1 <= len(m.group("tail").split()) <= 4 else None


def item_heading(shown: str) -> bool:
    """True for an item's heading sentence (`_ITEM_HEAD`): a subject of at most ten words with no " - " inside it, and a standing of at
    most four words; never a bullet line."""
    return _heading_match(shown) is not None


def heading_accepts(text: str) -> bool:
    """True for an item heading whose standing accepts ("Free height - accepted.", "- no objection.", "- agreed."): a stated
    position, held like any accepting sentence when it cites nothing, whatever stance the item was given (the most accepting reading
    wins, as in #2306)."""
    m = _heading_match(text)
    return bool(m) and bool(_ACCEPTING_STANDING.search(m.group("tail"))) and not _NEGATED_STANDING.search(m.group("tail"))


#: The WHOLE standing of a plain refusal: every other standing ("permitted", "as proposed", "clarified") is never taken for one.
_REFUSING_STANDING = re.compile(r"(?:not[ \t]{1,3}(?:accepted|acceptable|agreed|approved|permitted|allowed)|rejected|refused)", re.IGNORECASE)


def heading_refuses(text: str) -> bool:
    """True for an item heading whose whole standing is a plain refusal ("Used pump - not accepted.")."""
    m = _heading_match(text)
    return bool(m) and bool(_REFUSING_STANDING.fullmatch(m.group("tail").strip()))


#: A quote that stops short (owner, 17 Dec 2026: '... checked by the CONTRACTOR before starting the".'): the quote check passes because
#: the fragment IS on the page, so code says so beside it. A quote ending in one of these words, or a long quote (`CUT_MIN_WORDS`) that
#: stops inside its source's sentence, is labelled `CUT_LABEL` in the evidence and its sentence carries the wavy mark. The AI's words are
#: never rewritten.
CUT_LABEL = "Quote cut short - see source"
CUT_WHY = "A quotation in this sentence stops mid-sentence: read the source before signing."
CUT_MIN_WORDS = 8
_FUNCTION_WORDS = frozenset(
    re.findall(r"[a-z]+", "the a an of to and or nor but by for with before after from in on at as into onto upon than that which who whose whom "
    "shall will must should may be is are was were been being not if when where while per via its their this these those our "
    "under over between without within during until unless whether such any each")
)
#: A quote's last word, read on its last `_WORD_CAP` characters only, anchored at the end: linear on any text (#2310 review A: an
#: unanchored search took 33 s on one 50,000-letter word).
_WORD_CAP = 60
_LAST_WORD = re.compile(r"[\w'\u2019]{1,60}$")
#: How much of a quote is read (a quote is a few lines; a longer one is judged on this much), and of its passage, ten times that.
CUT_CAP = 2000
_CLOSERS = " \t\r\n\"'\u201c\u201d\u2018\u2019)]*_"
_ENDS = ".;:!?"
#: A quote shorter than this is never labelled for ending on a function word ("Class A").
CUT_MIN_SHORT = 4


def _plain(text: str) -> str:
    return " ".join(text.replace("\u201c", " ").replace("\u201d", " ").replace('"', " ").split()).lower()


def quote_cut_short(quote: str, passage: str | None = None) -> bool:
    """True when the quoted words stop short:
      * they end in a function word ("... before starting the"), for a quote of `CUT_MIN_SHORT` words or more ("Class A" is whole);
      * or, when the source passage is known, a quote of `CUT_MIN_WORDS` words or more stops inside the passage's sentence (more words
        follow it before any sentence or clause end).
    A quote that runs to its source sentence's end is never cut ("to be agreed upon" where the sentence ends so). A short quote of
    the exact operative words is never labelled for where it stops. String operations and one anchored, bounded pattern only."""
    words = (quote or "").strip()[:CUT_CAP]
    body = words.rstrip(_CLOSERS)
    ends_sentence = body[-1:] in _ENDS
    body = body.rstrip(_ENDS + ",").rstrip(_CLOSERS)
    last = _LAST_WORD.search(body[-_WORD_CAP:])
    if not last:
        return False
    count = len(words.split())
    rest = None  # the source's words after the quote (None: the passage is unknown or the quote is not found in it)
    if passage:
        q, p = _plain(body).rstrip(" .,;:"), _plain(passage[: CUT_CAP * 10])
        at = p.find(q) if q else -1
        if at >= 0:
            rest = p[at + len(q) :].lstrip()
    if rest is not None and (not rest or rest[0] in _ENDS):
        return False  # the quote runs to its sentence's end: whole
    if count >= CUT_MIN_SHORT and last.group(0).lower() in _FUNCTION_WORDS:
        return True
    if rest is None or count < CUT_MIN_WORDS or ends_sentence:
        return False
    return rest[0] not in _ENDS + ",)]"


def _leans(before: str) -> bool:
    """The words after `before` belong to its sentence: it ends on a word that needs them ("requires", "that", "of")."""
    last = _TAIL_WORD.search(before.rstrip()[-60:].rstrip(":,"))
    return bool(last and last.group(1).lower() in _LEANS_ON)


def letter_words(segment: str, names: dict[str, str] | None = None, known: set[str] | None = None,
                 after: list[str] | None = None) -> tuple[str, list[str], list[dict[str, Any]], list[str]]:  # fmt: skip
    """(the segment as the letter shows it, the check labels taken out of it, its citations {label, quote}, the process notes taken out
    of it). Only process words go: every form of source mark (`_OTHER_MARK`, `_PAREN_MARK`), every check label (in brackets or bare),
    the AI-recommendation opening. A malformed mark holds its sentence (`MARK_LABEL`). A bare mark standing as the sentence's subject reads as the cited
    document's name (`names`, by label) when the page has one; a sentence code took words off the front of starts with a capital."""
    from . import answer_sections as AS
    from .answer import _QUOTED_CITATION

    segment = segment.replace(_HELD, " ")  # a sentence break kept inside a mark while the line was split (`_protect`)
    labels = [m.group(0).strip() for m in _LABEL.finditer(segment)]
    text = _LABEL.sub("", segment)
    if _RECOMMENDATION.search(text):
        labels.append("AI recommendation, to be checked")
        text = _RECOMMENDATION.sub("", text)
    labels += [m.group(0).strip(" \t-\u2013\u2014,;:") for m in _BARE_LABEL.finditer(text)]  # each holds its sentence (`_FAILED`)
    text = _BARE_LABEL.sub("", text)
    notes: list[str] = []
    cites: list[dict[str, Any]] = []
    subject = _SUBJECT_MARK.match(text)
    if subject and (names or {}).get(f"S{subject.group(2)}"):
        cites.append({"label": f"S{subject.group(2)}", "quote": None})
        text = f"{subject.group(1)}{names[f'S{subject.group(2)}']} " + text[subject.end() :]

    def named(m: re.Match) -> str:
        label = f"S{m.group(3)}"
        if not (names or {}).get(label):
            return m.group(0)
        cites.append({"label": label, "quote": None})
        return f"{m.group(1)}{m.group(2)}{names[label]}"

    text = _NOUN_MARK.sub(named, text)
    # a sentence a check holds never shows a quote as the document's words, and a quote under three words proves nothing
    # (`model_evidence.MIN_CLAIM_QUOTE_WORDS`): its words stay plain and it never makes the sentence verified (review A of #2303)
    held = any(_FAILED.search(lab) for lab in [*labels, *(after or [])])
    unquote = any("quote" in lab.lower() and _FAILED.search(lab) for lab in [*labels, *(after or [])])

    def checked(quote: str) -> bool:
        from .model_evidence import MIN_CLAIM_QUOTE_WORDS

        return bool(quote) and not held and len(quote.split()) >= MIN_CLAIM_QUOTE_WORDS

    def shown(quote: str, before: str, quoted: bool) -> str:
        # the quote's words stay in the letter when they are part of the sentence or say what the sentence does not ("Clause 7.2
        # requires [S1 "a clear height of 3650 mm"]."): taking them out left a broken sentence; in quotation marks only when checked.
        # a quote after a sentence that is whole without it goes only when the sentence already says most of it (`_quote_lost`) with no
        # figure and no word that can carry a condition (`_BEARS_ON_IT`) left out: complete before short (owner, 22 Dec 2026). No list of deciding verbs: one word missing
        # from it ("granted", "concurs") made a conditional decision read as unconditional
        leans = AS._in_grammar(before) or _leans(before)
        lost = _quote_lost(quote, segment) if quote else False
        if quote and (leans or lost or _bearing_word_missing(quote, segment)):
            return f"“{quote}”" if quoted else quote
        return AS._GONE

    def drop(m: re.Match) -> str:
        quote = " ".join((m.group(2) or "").split())
        cites.append({"label": f"S{m.group(1)}", "quote": quote if checked(quote) else None})
        return shown(quote, text[: m.start()], checked(quote))

    def drop_other(m: re.Match) -> str:
        # a mark the quote check never read as one: its sources are listed (never as verified: no quote is kept with them), the
        # sentence is HELD, and words that are part of the sentence stay as plain words, never in quotation marks as the document's
        inside = m.group(0)
        q = _MARK_QUOTE.search(inside)
        quote = " ".join(((q.group(1) or q.group(2)) if q else "").replace("”", " ").replace('"', " ").split())
        for n in list(dict.fromkeys(_MARK_LABELS.findall(inside)))[:20]:
            cites.append({"label": f"S{n}", "quote": None})
        if MARK_LABEL not in labels:
            labels.append(MARK_LABEL)
        before = text[: m.start()].rstrip()
        quote = re.sub(r"\](?=[.!?]?$)", "", quote)
        if quote and quote_cut_short(quote) and not AS._in_grammar(before) and not _leans(before):
            # half a quote glued to a whole sentence read as a broken one (live, 22 Dec 2026): it stands apart and says so. Never dropped: it
            # can hold the condition of the decision, and no list of words finds every condition. The sentence stays held
            end = quote[-1] if quote[-1] in ".!?" else ""
            return f" (quoted only in part: {quote.rstrip('.!?, ')} \u2026){end}"
        return shown(quote, text[: m.start()], False)

    def drop_paren(m: re.Match) -> str:
        # "(S1)" is a citation only when every number is a source of THIS draft, and it stands as one: led by "see" / "source", or at
        # the end of its sentence after a word that does not make it a name ("zone (S2)", "EN 10025 (S355)" stay as written)
        numbers = _MARK_LABELS.findall(m.group(0))
        before = text[: m.start()]
        led = re.match(r"[ \t]?\([ \t]{0,3}(?:see|source|sources|ref)", m.group(0), re.IGNORECASE)
        at_end = re.match(r"[ \t]*+(?:[.;!?]|$)", text[m.end() :])
        if not numbers or any(f"S{n}" not in (known or ()) for n in numbers) or not (led or at_end) or _NAME_BEFORE.search(before):
            return m.group(0)
        drop_other(m)
        return AS._GONE

    text = _QUOTED_CITATION.sub(drop, text)
    if "S" in text:
        text = _OTHER_MARK.sub(drop_other, text)
        text = _PAREN_MARK.sub(drop_paren, text)
    for m in _COUNT_BOUNDARY.finditer(text):  # what a count covers is for the engineer: a letter to a contractor never speaks of passages
        notes.append(f"Check this number: it was {m.group(1)}.")
    text = _COUNT_BOUNDARY.sub("", text)
    if unquote:  # a quote the check did not find is never shown as the document's words: its words stay, without quotation marks
        text = _QUOTE_MARKS.sub("", text)
    return _capitalised(segment, _tidy(text).lstrip(" \t")), labels, cites, notes


#: `corpus.bound_counts`' words behind a count of documents.
_COUNT_BOUNDARY = re.compile(r"[ \t]?\((counted in the \d+ passages? retrieved for this question, not in the library)\)")
#: Kept in place of a space after a full stop INSIDE a source mark while a line is split into sentences ("[S1, p. 4]", a quote of
#: two sentences): the mark is never cut in two (a raw mark with its quote was left in a letter, 16 Dec 2026).
_HELD = "\x01"
_ANY_MARK = re.compile(r"\[[ \t]{0,3}S\d{1,3}(?!\w)[^\[\]\n]{0,600}\]|\([ \t]{0,3}(?:see[ \t]{1,3})?S\d{1,3}(?!\w)[^()\n]{0,80}\)"
                       r"|[\"“][^\"“”\n]{1,600}[\"”]", re.IGNORECASE)  # fmt: skip
_BREAK_INSIDE = re.compile(r"(?<=[.!?])[ \t]++")


def _protect(line: str) -> str:
    """`line` with every space after a full stop inside a source mark or a quotation held (`_HELD`), so the sentence split never cuts
    a mark or a quote in two (a quote's label then labels the whole sentence that holds it)."""
    return _ANY_MARK.sub(lambda m: _BREAK_INSIDE.sub(_HELD, m.group(0)), line)


_FIGURE_WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)*")


#: A figure or a condition in a quote: words that can change what the sentence before it means.
_BEARS_ON_IT = re.compile(
    r"\d|\b(?:if|unless|only|except|exception|provided|subject|where|when|until|before|without|not|no|neither|nor|never|minimum|maximum|least|most|"
    r"approval|approved|cannot|can't|prohibit\w*|forbid\w*|exclud\w*|refus\w*|reject\w*|after|prior|during|within|once|event|case|consent|"
    r"permi\w+|authori\w+|written|cost|costs|expense|price|pay|paid|schedule|delay|other|none|additional|extra|liab\w+|warrant\w*|"
    r"limit\w*|restrict\w*|condition\w*|receipt|upon|following|writing|pending|risks?|assum\w*|using|with|service|order|alone|endors\w*|concur\w*|grant\w*|satisf\w*|suitab\w*|accept\w*|agree\w*|while|whilst|long|remote|temporar\w*|instead|rather|waiv\w*|deviat\w*)\b", re.IGNORECASE)  # fmt: skip
#: A quote as the letter prints it, with the space before it.
_PRINTED_QUOTE = re.compile(r"[ \t]{0,3}\u201c([^\u201c\u201d]{1,600})\u201d")
_BASIS_HEAD = re.compile(r"^[ \t]{0,3}\*\*Basis\*\*[ \t]{0,8}$", re.IGNORECASE)
_SECTION_TITLE = re.compile(r"^[ \t]{0,3}\*\*[^*\n]{1,80}\*\*[ \t]{0,8}$")
_TAIL_WORD = re.compile(r"([^\W\d_]+)[ \t]{0,3}$")
_LEANS_ON = _FUNCTION_WORDS | frozenset("require requires state states say says set sets read reads following below only least most because provided providing provides confirm confirms "
    "specify specifies allow allows permit permits prohibit prohibits give gives define defines note notes subject".split())


#: A denial beside the quoted words turns them round: "No reuse is allowed" does not say "reuse is allowed".
_DENIES = re.compile(r"\b(?:not|no|never|nor|cannot|without|unless|except|neither|none|false)\b|n t\b", re.IGNORECASE)


def _not_said_twice(lines: list[list[dict[str, Any]]]) -> None:
    """An item's heading, and a line of the source list under Basis, do not print again the words a sentence of the letter prints (live,
    22 Dec 2026: the same quote stood after the heading, after its sentence and in the list). Judged on the letter as it is printed, so
    words leave a heading or the list only when a sentence still shows them; every entry keeps its quote for the engineer."""
    from . import answer_sections as AS

    def said(rows: list[list[dict[str, Any]]]) -> set[str]:
        return {m.group(1) for row in rows for p in row if not p.get("head") for m in _PRINTED_QUOTE.finditer(p["t"])}

    def title(row: list[dict[str, Any]]) -> bool:
        return len(row) == 1 and bool(_SECTION_TITLE.match(row[0]["t"]))

    def run(text: str) -> str:
        return f" {' '.join(re.findall(r'[^\W_]+(?:[.,][0-9]+)*|[-+<>=~/\u00b1\u00d7\u2013\u2212\u2264\u2265\u00b0%]', text.lower()))} "

    def tidy(piece: dict[str, Any], printed: set[str], own: tuple[str, ...] = ()) -> None:
        """`own`: the sentences of the heading's own item: a quote one of them says word for word is not printed above it too."""
        found = list(_PRINTED_QUOTE.finditer(piece["t"]))
        if len(found) != 1:
            return
        quote = found[0].group(1)
        if quote not in printed and not (run(quote) and any(run(quote) in run(s) and not _DENIES.search(run(s).replace(run(quote), " ", 1)) for s in own)):
            return
        before = piece["t"][: found[0].start()]
        last = _TAIL_WORD.search(before[-60:])
        if not (AS._in_grammar(before) or (last and last.group(1).lower() in _LEANS_ON)):
            piece["t"] = before + piece["t"][found[0].end() :]

    starts = [i for i, row in enumerate(lines) if title(row)]
    basis = next((i for i in starts if _BASIS_HEAD.match(lines[i][0]["t"])), len(lines))
    after = next((i for i in starts if i > basis), len(lines))
    text = lines[:basis] + lines[after:]
    for row in lines[basis:after]:
        for piece in row:
            tidy(piece, said(text)) if "\u201c" in piece["t"] else None
    # a heading: only what ITS OWN item says, up to the next heading or section, so an item never loses its condition to another one
    stops = [i for i, row in enumerate(lines) if title(row) or any(p.get("head") for p in row)] + [len(lines)]
    for n, i in enumerate(stops[:-1]):
        for piece in lines[i] if i < basis or i >= after else []:
            if piece.get("head"):
                item = lines[i : stops[n + 1]]
                tidy(piece, said(item), tuple(p["t"] for row in item for p in row if not p.get("head")))


_QUOTE_WORDS = 5  # a shorter one reads as a value of the sentence ("the class is “Class 300”")
_AFTER_QUOTE = re.compile(r"[ \t]{0,3}(?:[.;,)]|$|\u201c)")


#: A word of a quote that can turn its sentence: the quote stays beside a sentence that does not say it ("accepted" is not "accepted only after a test").
_TURNS_IT = re.compile(
    r"\b(?:if|unless|only|except\w*|provided that|provided[ ](?=[^.]{0,60}\b(?:is|are|has|have)\b)|subject to|where|when|until|before|without|not|no|neither|nor|never|cannot|minimum|maximum|at least|"
    r"at most|less|more|after|prior|once|upon|pending|condition\w*|limit\w*|restrict\w*|exclud\w*|approv\w*|consent|permi\w+|authori\w+|prohibit\w*|cost|costs|expense|price|pay|paid|delay)\b|\d", re.IGNORECASE)  # fmt: skip


def _turns_its_sentence(quote: str, sentence: str) -> bool:
    said = set(re.findall(r"[^\W_]+", _PRINTED_QUOTE.sub(" ", sentence).lower()))
    return any(not set(re.findall(r"[^\W_]+", m.group(0).lower())) <= said for m in _TURNS_IT.finditer(_LIMIT_WORDS.sub(" ", quote)))


def _quotes_to_basis(lines: list[list[dict[str, Any]]], names: dict[str, str]) -> None:
    """A clause quoted straight after a sentence that is whole without it stands under Basis, with its paper and page, not in the sentence (live, 23 Dec 2026:
    a letter to a contractor had ten sentences broken by "(the source says: ...)"). Nothing is lost: every such quote is printed once, there. A quote that the
    sentence needs stays in it, and one with a condition the sentence does not say stays beside it in brackets. A letter with no Basis gets one."""
    from . import answer_sections as AS

    starts = [i for i, row in enumerate(lines) if len(row) == 1 and _SECTION_TITLE.match(row[0]["t"])]
    basis = next((i for i in starts if _BASIS_HEAD.match(lines[i][0]["t"])), None)
    stop = next((i for i in starts if basis is not None and i > basis), len(lines))
    printed = {m.group(1) for row in (lines[basis:stop] if basis is not None else []) for p in row for m in _PRINTED_QUOTE.finditer(p["t"])}
    moved: list[list[dict[str, Any]]] = []

    def paper(quote: str, entry: Any) -> str:
        sources = entry.get("sources") or [] if isinstance(entry, dict) else []
        of = next((r for r in sources if quote in " ".join(str(r.get("quote") or "").split())), sources[0] if len(sources) == 1 else None) or {}
        name, page = names.get(str(of.get("label")), ""), str(of.get("page") or "").strip()
        return ", ".join(part for part in (name, f"page {page}" if page and name else "") if part)

    def without(piece: dict[str, Any], in_basis: bool) -> str:
        text, out, end = piece["t"], "", 0
        for m in _PRINTED_QUOTE.finditer(text):
            before = text[max(0, m.start() - 300) : m.start()].rstrip()
            follows = end and end == m.start()  # straight after another quote that was taken
            whole = before[-1:].isalnum() or before[-1:] in ("%", ")", "\u00b0")
            if not (len(m.group(1).split()) >= _QUOTE_WORDS and _AFTER_QUOTE.match(text[m.end() :])
                    and (follows or (whole and not AS._in_grammar(before) and not _leans(before) and not re.search(r"\bsee$", before, re.IGNORECASE)))):  # fmt: skip
                continue
            if not in_basis and _turns_its_sentence(m.group(1), text):
                out += text[end : m.start()] + f" (\u201c{m.group(1)}\u201d)"
                end = m.end()
                printed.add(m.group(1))
                continue
            out += text[end : m.start()] + (f"{' ' if follows else ': '}\u201c{m.group(1)}\u201d" if in_basis else "")
            end = m.end()
            if not in_basis and m.group(1) not in printed:
                printed.add(m.group(1))
                of = paper(m.group(1), piece["n"])
                moved.append([{"t": f"- {of + ': ' if of else ''}\u201c{m.group(1)}\u201d", "n": None, "flag": False}])
        return out + text[end:]

    for i, row in enumerate(lines):
        for piece in row:
            if "\u201c" in piece["t"]:
                piece["t"] = without(piece, basis is not None and basis < i < stop)
    if not moved:
        return
    if basis is None:
        lines += [[], [{"t": "**Basis**", "n": None, "flag": False}], *moved]
        return
    while stop > basis + 1 and not any(p["t"].strip() for p in lines[stop - 1]):
        stop -= 1
    lines[stop:stop] = moved


def _quote_lost(quote: str, segment: str) -> bool:
    """The quote says what the rest of its sentence does not (`answer._shown_citation`'s own rule: a figure of the quote missing from
    the sentence, or most of its words), so taking it out would lose what the sentence states. Thousands separators and, beside a figure, a limit's own
    wording (`_LIMIT_WORDS`) are ignored."""
    from .answer import _QUOTED_CITATION

    def words(text: str) -> list[str]:
        return _FIGURE_WORD.findall(re.sub(r"(?<=\d),(?=\d{3})", "", text.lower()))

    rest = set(words(_OTHER_MARK.sub(" ", _QUOTED_CITATION.sub(" ", segment))))
    said = [w for w in words(_LIMIT_WORDS.sub(" ", quote) if any(c.isdigit() for c in quote) else quote) if len(w) > 2 or any(c.isdigit() for c in w)]
    figures = [w for w in said if any(c.isdigit() for c in w)]
    missing = [w for w in said if w not in rest]
    return any(f not in rest for f in figures) or len(missing) * 2 > len(said)


#: "not less than 3 m" after "requires 3 m": a limit's own wording, not a refusal.
_LIMIT_WORDS = re.compile(r"\bnot (?:less|more|greater|lower|higher) than\b", re.IGNORECASE)


#: A sentence with one of these states a requirement: the value beside it already reads as the limit.
_READS_AS_LIMIT = frozenset("require requires required shall must least most limit limits".split())


def _bearing_word_missing(quote: str, segment: str) -> bool:
    """A condition, a refusal or a cost word of the quote that the rest of its sentence does not have."""
    from .answer import _QUOTED_CITATION

    rest = _OTHER_MARK.sub(" ", _QUOTED_CITATION.sub(" ", segment)).lower()
    said = set(re.findall(r"[^\W\d_]+", rest))
    if _LIMIT_WORDS.search(quote) and not said & _READS_AS_LIMIT:  # "is 3 m" beside "not less than 3 m": a minimum read as the exact value
        return True
    return any(m.group(0).lower() not in said for m in _BEARS_ON_IT.finditer(_LIMIT_WORDS.sub(" ", quote)) if m.group(0)[0].isalpha())


def _class(cites: list[dict[str, Any]], rows: dict[str, dict[str, Any]], labels: list[str], recommended: bool,
           unverified_part: bool) -> str:  # fmt: skip
    from . import evidence_authority as EA

    if recommended:
        return "recommendation"
    if any(_FAILED.search(lab) for lab in labels) or (unverified_part and not cites):
        return "unverified"
    if not cites:
        return "knowledge"
    kinds = {(rows.get(c["label"]) or {}).get("authority") for c in cites if c.get("quote")}
    if EA.CONTRACT in kinds:
        return "contract"
    if EA.STANDARD in kinds:
        return "standard"
    if EA.COMPANY_APPROVED in kinds:
        return "earlier_reply"
    return "interpretation"


def _cost_unsourced(segment: str) -> bool:
    """A cost or schedule POSITION with no source of its own (`technical_query_reply_checks`): kept in the letter, highlighted."""
    from . import technical_query_reply_checks as RC
    from .technical_query_position import raises_cost

    bare = RC._QUOTED.sub(" ", segment)
    return bool(raises_cost(bare) and RC._COST_POSITION.search(bare) and not RC._LABEL.search(segment))


PART_WHY = ("The part's evidence note could not be matched to its sentences: every sentence of the part with no source of its own "
            "is marked.")  # fmt: skip
COST_WHY = "A cost or schedule position with no source of its own: the engineer confirms it or adds its clause."
_EXTENSION = re.compile(r"\.(?:pdf|docx?|xlsx?|txt|msg|eml)$", re.IGNORECASE)


def _needs_source(segment: str) -> bool:
    """The sentence states what a source must back (a figure, a code, a clause number or a position): what the quote check labels
    "no source given" when it cites nothing (`answer.verify_claims`), so what a part's evidence note counts."""
    from .answer import _states_position
    from .answer_structure import checkable

    bare = re.sub(r"^[\s>*#\-\d.)]+", "", _LABEL.sub("", segment))
    return bool(_states_position(segment) or checkable(bare))


def _relabel(entry: dict[str, Any], labels: list[str]) -> None:
    """Check labels found after a sentence (a label standing alone, or opening the next piece) added to that sentence's entry."""
    entry["checks"].extend(labels)
    if any(lab.startswith("AI recommendation") for lab in labels) and entry["class"] != "recommendation":
        entry["class"], entry["why"] = "recommendation", "An AI recommendation: the engineer confirms or changes it."
    elif any(_FAILED.search(lab) for lab in labels) and entry["class"] != "recommendation":
        entry["class"] = "unverified"
        entry["why"] = entry["why"] or "A check failed on this sentence: see the checks."
    entry["class_words"] = CLASS_WORDS[entry["class"]]
    entry["flag"] = entry["class"] in ("unverified", "recommendation")


def _numbers_entry(text: str, line: int) -> dict[str, Any]:
    """A "Numbers compared" line: kept only in the evidence panel, with every label on it (code's arithmetic and any check)."""
    labels = [m.group(0).strip() for m in _LABEL.finditer(text)]
    words = _LABEL.sub("", text).strip(" \t*_-•>")
    failed = any(_FAILED.search(lab) for lab in labels)
    return {"n": 0, "sentence": words, "class": "unverified" if failed else "code",
            "class_words": CLASS_WORDS["unverified" if failed else "code"], "sources": [], "checks": labels, "flag": failed,
            "in_letter": False, "line": line, "why": "A check failed on this line: see the checks." if failed else None}  # fmt: skip


def split(draft: dict[str, Any] | None, evidence: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """The two layers of a draft (module text); None without a draft. `evidence`: the query's evidence rows as the page has them (their
    `authority`, document and page), read to class each cited sentence."""
    import json

    from .answer import _segments, structure_line
    from .technical_query_reply_checks import PART_LABEL_HEAD
    from .technical_query_reply_format import notes_span

    if not draft or not str(draft.get("answer") or "").strip():
        return None
    try:
        citations = [c for c in json.loads(draft.get("citations_json") or "[]") if isinstance(c, dict)]
    except (TypeError, ValueError):
        citations = []
    by_id = {e.get("id"): e for e in evidence or []}
    rows: dict[str, dict[str, Any]] = {}
    passages: dict[str, str] = {}  # each source's own passage, read only to see where a quote of it stops (`quote_cut_short`)
    for c in citations:
        row = by_id.get(c.get("evidence_id")) or {}
        if isinstance(row.get("exact_quote"), str):
            passages[str(c.get("label"))] = row["exact_quote"]
        rows[str(c.get("label"))] = {
            "label": c.get("label"), "document_id": c.get("document_id"), "page": c.get("pages") or c.get("page"),
            "quote": c.get("exact_quote"), "authority": row.get("authority"), "authority_words": row.get("authority_words"),
            "document": row.get("source_name"), "source_kind": row.get("source_kind"), "locator": row.get("locator"),
        }  # fmt: skip
    # the cited document's name, for a mark that stands as a sentence's subject ("[S1] requires ..." reads "<name> requires ...")
    names = {label: _EXTENSION.sub("", str(r["document"])).strip() for label, r in rows.items()
             if isinstance(r.get("document"), str) and r["document"].strip()}  # fmt: skip
    from .answer import _MARKER_LINE

    lines_out: list[list[dict[str, Any]]] = []
    entries: list[dict[str, Any]] = []
    raw_lines = str(draft["answer"]).replace("\r", "").split("\n")
    # a part's evidence note stands at the END of its part: read ahead so the part's sentences are tied to it
    from .technical_query_reply_checks import _PART_START

    note_at: dict[int, int] = {}
    for i, line in enumerate(raw_lines):
        if line.strip().startswith(PART_LABEL_HEAD):
            j = i - 1  # the part: back to the line that opened it (`_PART_START`), the note's line excluded
            while j > 0 and not _PART_START.match(raw_lines[j]) and not raw_lines[j].strip().startswith(PART_LABEL_HEAD):
                j -= 1
            if raw_lines[j].strip().startswith(PART_LABEL_HEAD):
                j += 1
            for m in range(max(j, 0), i):
                note_at[m] = i
    notes_from, notes_end = notes_span(raw_lines)
    noted: list[list[dict[str, Any]]] = []  # the notes for COMPANY's engineer: never in the letter
    for i, line in enumerate(raw_lines):
        stripped = line.strip()
        if i == notes_from < notes_end:
            continue
        rows_out = noted if notes_from < i < notes_end else lines_out
        if stripped.startswith(PART_LABEL_HEAD) or _MARKER_LINE.match(line):
            continue  # a process line (its words are on the entries of its part) or a marker-only line: never in the letter
        line = _MARKER_TOKEN.sub(" ", line).rstrip() if "[[" in line else line  # only the marker token goes; the words stay
        if _NUMBERS_LINE.match(line):
            entries.append(_numbers_entry(line, i))
            continue
        pieces: list[dict[str, Any]] = []
        prefix = _LIST_PREFIX.match(line).group(0) if line.strip() else ""
        segments = _segments(_protect(line[len(prefix):])) if line.strip() else []
        pending: list[str] = []  # labels of a piece with no words and no sentence before it on the line: they open the next one
        for k, segment in enumerate(segments):
            if _NUMBERS_LINE.match(segment):  # a comparison written inside a paragraph: it and its labels go to the panel
                entries.append(_numbers_entry(" ".join(segments[k:]).replace(_HELD, " "), i))
                break
            # a check label that opens a piece labels the sentence BEFORE it on this line (a label always follows what it labels)
            moved: list[str] = []
            lead = _LEADING_LABEL.match(segment)
            while lead and pieces and isinstance(pieces[-1]["n"], dict):
                moved.append(lead.group(0).strip())
                segment = segment[lead.end() :]
                lead = _LEADING_LABEL.match(segment)
            if moved:
                _relabel(pieces[-1]["n"], moved)
                pieces[-1]["flag"] = pieces[-1]["n"]["flag"]
            # the labels that open the NEXT piece are this sentence's: read ahead so a held sentence never shows a quote as checked
            after: list[str] = []
            if k + 1 < len(segments):
                rest = segments[k + 1]
                ahead = _LEADING_LABEL.match(rest)
                while ahead:
                    after.append(ahead.group(0))
                    rest = rest[ahead.end() :]
                    ahead = _LEADING_LABEL.match(rest)
            shown, labels, cites, notes = letter_words(segment, names, set(rows), after)
            if pending:  # "**AI recommendation:** the contractor shall ...": the opening was a piece of its own
                labels, pending = pending + labels, []
                shown = _capitalised("", shown)
            if not _WORD.search(_LIST_PREFIX.sub("", shown.replace("*", ""))):
                if labels and pieces and isinstance(pieces[-1]["n"], dict):  # a label standing alone: the sentence before it
                    _relabel(pieces[-1]["n"], labels)
                    pieces[-1]["flag"] = pieces[-1]["n"]["flag"]
                elif labels:
                    pending = labels
                continue  # only citation marks or a label were in it; the line's list number waits for its first sentence
            if prefix and not pieces:
                shown = prefix + shown.lstrip()
            recommended = any(lab.startswith("AI recommendation") for lab in labels)
            cost = _cost_unsourced(segment)
            if not labels and not cost and structure_line(segment):
                pieces.append({"t": shown, "n": None, "flag": False})  # a pure heading or address line: structure
                continue
            cls = _class(cites, rows, labels, recommended, False)
            if cost and cls not in ("unverified", "recommendation"):
                cls = "unverified"
            flag = cls in ("unverified", "recommendation")
            why = (COST_WHY if cost else "An AI recommendation: the engineer confirms or changes it." if recommended
                   else "A check failed on this sentence: see the checks." if flag else None)  # fmt: skip
            # a quote that stops short is said beside it and its sentence is marked; its class and words stay as they are
            cut = [c for c in cites if c.get("quote") and quote_cut_short(c["quote"], passages.get(c["label"]))]
            if cut:
                labels = [*labels, *(f"{CUT_LABEL} ({c['label']}: “{c['quote']}”)" for c in cut)]
                flag, why = True, why or CUT_WHY
            entry = {"n": 0, "sentence": shown.strip(), "class": cls, "class_words": CLASS_WORDS[cls],
                     "sources": [rows.get(c["label"]) or {"label": c["label"], "quote": c.get("quote")} for c in cites],
                     "quotes": [c["quote"] for c in cites if c.get("quote")], "checks": list(labels) + notes, "flag": flag,
                     "in_letter": True, "why": why, "line": i, "cited": bool(cites),
                     "needs_source": not cites and _needs_source(segment)}  # fmt: skip
            entries.append(entry)
            pieces.append({"t": shown, "n": entry, "flag": flag, **({"head": True} if item_heading(_PRINTED_QUOTE.sub("", shown)) else {})})
        # an item's heading sentence stands on its own line, its sentences under it (owner, 17 Dec 2026: one run-on paragraph)
        start = 0
        for k, piece in enumerate(pieces):
            if piece.get("head") and len(pieces) > 1:
                if pieces[start:k]:
                    rows_out.append(pieces[start:k])
                rows_out.append([piece])
                start = k + 1
        if start < len(pieces) or not pieces:
            rows_out.append(pieces[start:])
    _not_said_twice(lines_out)
    _quotes_to_basis(lines_out, names)
    # a part's evidence note: it rests on the part's statements with no source of their own, never on a cited one (the note is written
    # only for a part whose every quote was found; older replies only). The statements the note counts are those that state a figure,
    # a code or a position with no source (what the quote check labelled before grouping); when their count matches the note's,
    # exactly those are marked; else every statement of the part with no source of its own is, and the panel says so. A cited
    # sentence is never marked by the note (scorer, 16 Dec 2026: correct, sourced sentences were held by it).
    for note_line in sorted(set(note_at.values())):
        note = raw_lines[note_line].strip()
        part = [e for e in entries if note_at.get(e["line"]) == note_line and e["in_letter"]]
        uncited = [e for e in part if not e["cited"] and e["class"] not in ("recommendation",)]
        claims = [e for e in uncited if e["needs_source"]]
        count = _PART_COUNT.search(note)
        n = int(count.group(1)) if count else -1
        marked, mapped = (claims, True) if n == len(claims) else (uncited, n == len(uncited))
        for e in marked:
            e["checks"].append(note)
            if e["class"] not in ("unverified", "recommendation"):
                e["class"], e["class_words"] = "unverified", CLASS_WORDS["unverified"]
            if not mapped and not e["needs_source"] and not e["flag"]:
                e["wide"] = True  # held for the engineer, but no check names THIS sentence: a file does not colour it (`technical_query_clean`)
            e["flag"] = True
            e["why"] = e["why"] or ("A statement of a part whose note says it has no source of its own." if mapped else PART_WHY)
    # numbered in the letter's order, 1..k with no gap; the lines kept only in the panel (a numbers line) follow, each said after
    # the sentence it stands under (#2301 review B: superscripts never skip)
    k = 0
    before: dict[int, dict | None] = {}
    last_letter = None
    for e in entries:
        if e["in_letter"]:
            k += 1
            e["n"], last_letter = k, e
        else:
            before[id(e)] = last_letter
    for e in entries:
        if not e["in_letter"]:
            k += 1
            prior = before[id(e)]
            e["n"], e["after"] = k, prior["n"] if prior else None
    for pieces in [*lines_out, *noted]:
        for p in pieces:
            if isinstance(p["n"], dict):
                p["flag"] = p["n"]["flag"]
                if p["n"].get("wide"):
                    p["wide"] = True
                p["n"] = p["n"]["n"]
    for e in entries:
        e["note"] = e["in_letter"] and notes_from < e["line"] < notes_end  # a note for the engineer: checked like a sentence, never in the letter
        e["in_letter"] = e["in_letter"] and not e["note"]
        e.pop("line", None)
        e.pop("wide", None)
        e.pop("cited", None)
        e.pop("needs_source", None)
    # blank runs folded to one paragraph break
    tidy: list[list[dict[str, Any]]] = []
    for pieces in lines_out:
        if not pieces and (not tidy or not tidy[-1]):
            continue
        tidy.append(pieces)
    while tidy and not tidy[-1]:
        tidy.pop()
    text = "\n".join(" ".join(p["t"].strip() if j else p["t"].rstrip() for j, p in enumerate(pieces)) for pieces in tidy)
    writer = who(draft)
    return {
        "header": HEADER.format(who=writer) if writer else None,
        "text": text,
        "lines": tidy,
        "notes": [pieces for pieces in noted if pieces],  # for COMPANY's engineer only: beside the letter, never in it, the form or an e-mail
        "evidence": entries,
        "flagged": sum(1 for e in entries if e["flag"] and not e["note"]),
    }


def checks(marks: list[str] | None) -> list[str]:
    """The code checks beside a draft that belong in its evidence panel: the clause-existence lines (`technical_query_clause_exists`),
    the design-responsibility passages given (`technical_query_design_duty`) and the earlier replies used (`technical_query_rulings`)."""
    from .technical_query_clause_exists import MARK_START as CLAUSE_START
    from .technical_query_design_duty import MARK_START as DESIGN_START
    from .technical_query_rulings import MARK_START as RULING_START

    return [m for m in marks or [] if isinstance(m, str) and m.startswith((CLAUSE_START, DESIGN_START, RULING_START))]
