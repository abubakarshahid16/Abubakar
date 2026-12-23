"""ONE SECOND LOOK AT A NEW REPLY BEFORE ITS CHECKS (owner, 23 Dec 2026: "too long, so much noise"; "the answer should be complete").

Scored on 23 Dec 2026: the first reply holds the right points, but its letter runs to 190 to 570 words, prints the sources' words inside
its sentences, and leaves points the contractor must act on in the engineer's notes. More rules in the first request did not change that.
So the Claude app is asked once more, with a SMALL task of its own: here is your reply, here is what code found in it, set it right. It gets
the query and its own reply only (no source again), so it can move, join and shorten, never add.

CODE DECIDES WHETHER THE SECOND TEXT IS USED (`refused`): the same decisions, no new source, no new quotation, not longer than before. Each
sentence of the first letter that matters (a value, a duty, a condition, a "not", a position) is looked for in the second (`fate`): one that
lost its value, limit, condition, "not" or party is always refused; one that is gone sends the text back once more, named, and may then stand
in the notes when it is no decision. What fails is refused and the first reply stands, whole. Whatever the second text does not say
word for word comes back as a note in the first reply's own words (`put_back`), so the engineer sees every change.
Every check of a reply runs after this, unchanged. Way back: TECHNICAL_QUERY_SECOND_LOOK_ENABLED=false.
"""

from __future__ import annotations

import functools
import json
import logging
import re
from collections import Counter
from collections.abc import Callable

log = logging.getLogger(__name__)

#: The most times the reply is sent back: from the second time on with what code refused.
TRIES = 3
#: The words a letter may have: for one decision, and for each further one.
FIRST_DECISION, NEXT_DECISION = 110, 45
#: How much longer than its limit a first letter must be before its length alone sends it back.
SLACK = 20
_LETTER = ("evaluation", "resolution", "next_step", "information_required")
_MARK = re.compile(r"\[[ \t]{0,3}S(\d{1,3})\b([^\[\]\n]{0,900})\]")
_WORD = re.compile(r"[^\W_]+(?:[-'’./][^\W_]+)*")
#: A value with its unit; a dotted clause number; a document's or an item's own number; a number of three digits or more.
_VALUE = re.compile(r"(?<![\w.\-])\d+(?:[.,]\d+)?[ \t]?(?:%|°[ \t]?[CF]|[a-zA-Zµ]{1,7}(?:[²³/][a-zA-Z²³\d]{0,4})?)(?![\w-])")
_UNITS = frozenset("% °c °f mm cm m km in inch inches ft m2 m² m³ m3 kg g t ton tons tonnes kn n nm mpa kpa pa bar barg bara psi psig psia ksi kv v a ma kva "
                   "mva kw mw w hz db dba ppm ppb s sec second seconds min mins minute minutes h hr hrs hour hours day days week weeks month months year years rpm m/s l l/s mol wt%".split())  # fmt: skip
_CITED = re.compile(r"(?<![\w.\-])(?:\d+(?:\.\d+)+|\d{3,}|(?=[A-Z0-9-]*\d)[A-Z0-9]{1,24}(?:-[A-Z0-9]{1,24})+)(?![\w-])")
_DUTY = re.compile(r"\b(?:shall|must|should|required?|requires|responsib\w+|not[ \t]+(?:allowed|permitted|accepted|acceptable)|prohibited)\b", re.IGNORECASE)
_CONDITION = re.compile(r"\b(?:unless|except|provided|subject[ \t]+to|only|until|prior[ \t]+to|before|without|minimum|maximum|at[ \t]+least|not[ \t]+(?:less|more|exceed))\b", re.IGNORECASE)
_HEADING = re.compile(r"^[^.:]{1,90}[ \t][\u2013\u2014-][ \t][^.]{1,60}\.?$")

SYSTEM = (
    "You are COMPANY's senior engineer. You finish a reply to a contractor's query that you drafted yourself. The first reader is a busy manager who is "
    "not a specialist. You are given the query, the draft as a JSON object, and a list of what is wrong with the draft. Return the WHOLE object again, "
    "same fields, corrected. Return the object only.\n"
    "1. COMPLETE FIRST. Each note listed under NOTES: if the contractor has to do it, meet it, use it, avoid it or submit it, or if the decision rests on "
    "it, it belongs in the letter: join it to the sentence it limits, or give it one short sentence, and take it out of the notes. If it only agrees, "
    "explains or records a search, it stays a note.\n"
    "2. THEN SHORT. The letter (evaluation, resolution, next_step, information_required, position) has at most the number of words given. Say each thing "
    "once. A thing the contractor did not ask about, a second reason, a clause that only agrees, standing contract procedure nobody asked "
    "about (how to ask for a deviation, review stages, rights in case of delay): to the notes. A conflict query needs ONE sentence on cost and "
    "schedule. What was not found or not seen takes ONE "
    "short sentence in all, and only when a decision hangs on it.\n"
    "3. YOUR OWN WORDS. Each sentence says the whole requirement itself, with its value and its condition, in plain everyday words. The words inside a "
    'source mark [S1 "..."] are proof for the engineer, never read by the contractor: a sentence must be complete without them. Write no other quotation.\n'
    "4. SOURCE MARKS. Every sentence with a decision, a requirement, a value or a clause ends with the source mark that proves it, copied from the draft "
    "character for character. Use only marks that are in the draft. Never write a new quotation and never change one.\n"
    "5. CHANGE NOTHING ELSE. No decision, value, condition, exception, responsibility, document number or cost position changes, and nothing new is added. "
    "`stances` has one entry for every evaluation paragraph of your object, with the same decisions as the draft.\n"
    "6. No sentence longer than 22 words. No semicolons. Never explain how the sources were searched."
)


def _texts(obj: dict, *fields: str) -> list[str]:
    from .technical_query_reply_format import _lines

    return [line for name in fields for line in _lines(obj.get(name))]


def letter_lines(obj: dict) -> list[str]:
    """What the contractor reads: every field of the letter but the Basis (a list of sources)."""
    position = obj.get("position")
    return [*_texts(obj, *_LETTER), *(_texts(position, "proposal") if isinstance(position, dict) else [])]


def _plain(text: str) -> str:
    return " ".join(_MARK.sub(" ", text).split())


def words(lines: list[str]) -> int:
    return sum(len(_WORD.findall(_plain(line))) for line in lines)


def limit(obj: dict) -> int:
    decisions = sum(1 for line in _texts(obj, "evaluation") if not line.lower().startswith("numbers compared"))
    return FIRST_DECISION + NEXT_DECISION * max(0, min(decisions, 6) - 1)


def values(text: str) -> set[str]:
    """Every value with a unit, written one way ("40 °C" and "40°C" are one)."""
    found = (re.sub(r"\s", "", m.group(0)).lower() for m in _VALUE.finditer(_plain(text)))
    return {v for v in found if re.sub(r"^[\d.,]+", "", v) in _UNITS}


def numbers(text: str) -> set[str]:
    return {m.group(0).upper() for m in _CITED.finditer(_plain(text))} | values(text)


def _sentences(lines: list[str]) -> list[str]:
    from .answer import _segments

    return [s for line in lines for s in _segments(line) if re.search(r"\w", _MARK.sub("", s))]


def prints_its_quote(sentence: str) -> bool:
    """The letter would print the source's words in this sentence, because the sentence does not say them itself."""
    from .answer import _QUOTED_CITATION, _shown_citation
    from .technical_query_letter import letter_words

    if not _MARK.search(sentence) or _HEADING.match(_plain(sentence)):
        return False
    if any(_shown_citation(m, sentence).startswith("\u201c") for m in _QUOTED_CITATION.finditer(sentence)):
        return True
    return "\u201c" in letter_words(sentence)[0] and "\u201c" not in _MARK.sub("", sentence)


def faults(obj: dict) -> dict[str, list[str]]:
    """What code finds in a reply's fields, by kind; empty when there is nothing to set right."""
    from .technical_query_letter import _needs_source

    lines = letter_lines(obj)
    sentences = _sentences([line for line in lines if not line.lower().startswith("numbers compared")])
    asked = set(_sentences(_texts(obj, "information_required")))
    letter = " ".join(lines)
    out = {
        "notes": [n for n in _texts(obj, "notes") if _DUTY.search(_plain(n)) or values(n) - values(letter)],
        "quoted": [s for s in sentences if prints_its_quote(s)],
        "unsourced": [s for s in sentences if s not in asked and not _MARK.search(s) and _needs_source(s)],
        "length": [str(words(lines))] if words(lines) > limit(obj) + SLACK else [],
    }
    return {kind: found for kind, found in out.items() if found}


_SAID = {
    "notes": "NOTES to look at (rule 1):",
    "quoted": "SENTENCES that are not complete without the words of their source mark (rule 3):",
    "unsourced": "SENTENCES with no source mark (rule 4: give the mark of the draft that proves it, join it to the sentence that has one, or leave it out when "
                 "it is not needed; when no mark of the draft proves it, leave it as it is):",
}  # fmt: skip


def request(question: str, obj: dict, found: dict[str, list[str]], refusal: str | None) -> str:
    """The second request: the query, the reply, what code found, and what was wrong with a second text refused before."""
    said = [f"The letter has {words(letter_lines(obj))} words. It may have at most {limit(obj)} (rule 2)."]
    for kind, head in _SAID.items():
        if found.get(kind):
            said.append(head + "".join(f"\n- {line}" for line in found[kind][:20]))
    if refusal:
        said.append(f"Your last correction was not used: {refusal} Correct the draft again without that.")
    return (f"THE QUERY:\n{question.strip()}\n\nYOUR DRAFT:\n{json.dumps(obj, ensure_ascii=False)}\n\nWHAT IS WRONG WITH IT:\n" + "\n\n".join(said))


def _marks(obj: dict, *, plain: bool = True) -> list[tuple[int, str]]:
    position = obj.get("position")
    lines = [*letter_lines(obj), *_texts(obj, "basis", "notes"), *(_texts(position, "basis") if isinstance(position, dict) else [])]
    return [(int(m.group(1)), " ".join(_WORD.findall(m.group(2).casefold())) if plain else m.group(2)) for line in lines for m in _MARK.finditer(line)]


def _decisions(obj: dict) -> set[str]:
    from .technical_query_reply_format import stances_of

    return {s["stance"] for s in stances_of(obj).values()} - {"information_only"}


#: Words that make a sentence hold only sometimes, for some things, or from some moment on.
_SOMETIMES = re.compile(r"\b(?:unless|except\w*|only|if|when|where|whether|provided|providing|subject[ \t]+to|until|till|before|prior|after|upon|once|without|"
                        r"within|during|in[ \t]+case|exclud\w+|other[ \t]+than|pending|as[ \t]+long[ \t]+as|following)\b", re.IGNORECASE)  # fmt: skip
_NOT = re.compile(r"\b(?:not|no|never|nor|neither|none|cannot|declin\w+|refus\w+|reject\w+|prohibit\w+|forbid\w+|forbidden|outside|exclud\w+)\b", re.IGNORECASE)
#: "without extra cost" is "at no extra cost": said one way before two sentences are compared, and only of cost and schedule ("without delay" is "at once").
_FREE_OF = re.compile(r"\b(?:without|free[ \t]+(?:of|from))(?=[ \t]+(?:any[ \t]+)?(?:(?:additional|extra|further)[ \t]+)?(?:costs?|charges?|schedule)\b)", re.IGNORECASE)
_AT_LEAST = re.compile(r"\b(?:at[ \t]+least|min(?:imum|\.)?|not[ \t]+(?:be[ \t]+)?(?:less|lower|below|smaller|fewer)|no[ \t]+less|or[ \t]+(?:more|greater|higher|above)|above|exceed\w*|more[ \t]+than|greater[ \t]+than|over)\b", re.IGNORECASE)  # fmt: skip
_AT_MOST = re.compile(r"\b(?:at[ \t]+most|max(?:imum|\.)?|not[ \t]+(?:be[ \t]+)?(?:more|exceed\w*|higher|above|greater|over)|no[ \t]+more|or[ \t]+(?:less|lower|below)|below|less[ \t]+than|up[ \t]+to|within)\b", re.IGNORECASE)  # fmt: skip
_LIMIT_NOT = re.compile(r"\bnot[ \t]+(?:be[ \t]+)?(?:less|lower|below|smaller|fewer|more|exceed\w*|higher|above|greater|over)\b|\bno[ \t]+(?:less|more)\b", re.IGNORECASE)
_PAYS = re.compile(r"\b(?:costs?|pays?|paid|expense|schedule|delay)\b", re.IGNORECASE)
#: A decision: it never leaves the letter.
_DECIDES = re.compile(r"\b(?:accept\w*|approv\w*|grant\w*|declin\w*|reject\w*|refus\w*|confirm\w*|agree\w*|conflicts?|waive\w*|allow\w*|permit\w*|correct|incorrect)\b", re.IGNORECASE)
_OTHER_PARTY = re.compile(r"\b(?:contractor|vendor|supplier|licensor|bidder|subcontractor)\b", re.IGNORECASE)
_COMPANY = re.compile(r"\bcompany\b", re.IGNORECASE)


@functools.lru_cache(maxsize=4096)
def _stems(text: str) -> frozenset[str]:
    """The words that carry a sentence, by their first five letters ("accepted" is "accept")."""
    return frozenset(w.casefold()[:5] for w in _WORD.findall(_plain(text)) if len(w) > 3 or any(c.isdigit() for c in w))


def _shares(said: frozenset[str], found: frozenset[str]) -> bool:
    return not said or len(said & found) * 2 >= len(said)


def _limits(text: str) -> tuple[bool, bool]:
    """(a least value, a greatest value) is given; "not less than" is a least one, never both."""
    plain = _plain(text)
    most = bool(_AT_MOST.search(re.sub(r"\bnot[ \t]+(?:be[ \t]+)?(?:less|lower|below|smaller|fewer)\b", " ", plain, flags=re.IGNORECASE)))
    least = bool(_AT_LEAST.search(re.sub(r"\bnot[ \t]+(?:be[ \t]+)?(?:more|exceed\w*|higher|above|greater|over)\b", " ", plain, flags=re.IGNORECASE)))
    return least, most


def _changed(old: str, new: str) -> bool:
    """`new` is about the same thing as `old` but lost its value, its limit, its condition, its "not" or its party."""
    before, after = _FREE_OF.sub("no", _plain(old)), _FREE_OF.sub("no", _plain(new))
    if values(old) - values(new) or (values(old) and any(o and not n for o, n in zip(_limits(old), _limits(new), strict=True))):
        return True
    if _NOT.search(_LIMIT_NOT.sub(" ", before)) and not _NOT.search(_LIMIT_NOT.sub(" ", after)):
        return True
    if _OTHER_PARTY.search(before) and _COMPANY.search(after) and not _OTHER_PARTY.search(after):
        return True
    opens = list(_SOMETIMES.finditer(before))
    if not opens:
        return False
    if not _SOMETIMES.search(after):
        return True
    ends = [m.start() for m in opens[1:]] + [len(before)]
    return any(not _shares(_stems(before[m.end() : end]), _stems(after)) for m, end in zip(opens, ends, strict=True))  # each condition, not only the first


def _refuses(sentence: str) -> bool:
    plain = _LIMIT_NOT.sub(" ", _plain(sentence))
    return bool(_DECIDES.search(plain) and _NOT.search(plain))


def _runs(lines: list[str]) -> list[str]:
    """Each sentence, and each two that follow one another (one sentence may have become two short ones)."""
    found = _sentences(lines)
    return [*found, *(f"{a} {b}" for a, b in zip(found, found[1:], strict=False))]


def _weighs(sentence: str) -> bool:
    """A sentence whose loss could matter: a value, a number, a duty, a condition, a "not", a cost, or a decision."""
    plain = _plain(sentence)
    return bool(numbers(sentence) or any(p.search(plain) for p in (_DUTY, _SOMETIMES, _CONDITION, _NOT, _PAYS, _DECIDES)))


def _about(sentence: str, run: str) -> bool:
    """`run` says at least half of the sentence's words, or it is the sentence cut short (nearly all its own words come from it)."""
    said, new = _stems(sentence), _stems(run)
    return bool(new) and (_shares(said, new) or (len(said & new) > 1 and len(said & new) * 4 >= len(new) * 3))


def _same_matter(sentence: str, run: str) -> bool:
    """`_about`, or two decisions of which one says of the other's matter nearly nothing else, in whatever word of decision ("hot work is
    allowed" and "hot work is permitted only after the test")."""
    if _about(sentence, run):
        return True
    matter = _stems(_DECIDES.sub(" ", _plain(run))) - _stems("COMPANY")
    return bool(matter and _DECIDES.search(_plain(run)) and _DECIDES.search(_plain(sentence))) and len(matter & _stems(sentence)) * 4 >= len(matter) * 3


def fate(sentence: str, runs: list[str]) -> str:
    """What became of a sentence of the first reply in `runs` of the second: "kept", "changed" (said, without its value, limit, condition,
    "not" or party) or "gone"."""
    about = [r for r in runs if _about(sentence, r)]
    if not about:
        return "gone"
    return "kept" if any(not _changed(sentence, r) for r in about) else "changed"


def _own_words(sentence: str, others: list[str]) -> frozenset[str]:
    """The words of a sentence no other sentence of the letter has: what tells one item from the next ("gasket", "bolt")."""
    return _stems(sentence) - frozenset().union(*(_stems(o) for o in others if o != sentence))


#: Opens a note that holds a sentence of the first letter the shorter one does not say in the same words.
BEFORE = "Wording before the letter was shortened: "
_DASH = re.compile(r"^(?:[-*•–—]{1,3}[ \t]{1,8}){1,4}")
_NAMED = 12
#: A letter of more sentences than this is not sent back (a runaway reply: the comparison would take long).
MAX_SENTENCES = 150


def refused(first: dict, second: dict, *, considered: bool = False) -> str | None:
    """Why the second text is not used, in words for the writer (its first five words name the kind and hold no document text: the log), or
    None. `considered`: the writer was told once what left the letter; a sentence that is no decision may then stand in the notes only."""
    from .technical_query_reply_format import stances_of

    paragraphs = _texts(second, "evaluation")
    if not paragraphs:
        return "it has no evaluation."
    stances = stances_of(second)
    if any(n not in stances for n, p in enumerate(paragraphs, start=1) if not p.lower().startswith("numbers compared")):
        return "a paragraph of the evaluation has no stance."
    if _decisions(second) != _decisions(first):
        return "its decisions are not those of the draft."
    known: dict[int, list[str]] = {}
    for n, quote in _marks(first):
        known.setdefault(n, []).append(quote)
    for n, quote in _marks(second):
        if n not in known:
            return f"it names a source the draft does not name (S{n})."
        if quote and not any(f" {quote} " in f" {old} " for old in known[n]):
            return f"a quotation of S{n} is not one of the draft."
    before, after = letter_lines(first), letter_lines(second)
    given = " ".join([*before, *_texts(first, "notes", "basis"), *(q for _n, q in _marks(first, plain=False))])
    if values(" ".join(after)) - values(given):
        return "it gives a value the draft does not give."
    changed, gone = lost(first, second, considered=considered)
    if changed:
        return ("these sentences lost their value, limit, condition, exception, \"not\" or party. Say each one whole, in short words:"
                + "".join(f"\n- {s}" for s in changed[:_NAMED]))  # fmt: skip
    noes = [_stems(o) for o in _sentences([*before, *_texts(first, "notes")]) if _refuses(o)]
    turned = [s for s in _sentences(after) if _refuses(s) and not any(_shares(_stems(s), o) or _shares(o, _stems(s)) for o in noes)]
    if turned:
        return "it says \"not\" in a decision where the draft does not:" + "".join(f"\n- {s}" for s in turned[:_NAMED])
    if gone:
        return ("these left the letter. Put each back in short words when it is a decision, when the contractor has to meet it, or when a decision "
                "depends on it; else keep it whole in the notes:" + "".join(f"\n- {s}" for s in gone[:_NAMED]))  # fmt: skip
    if words(after) > max(words(before), limit(first)) + SLACK:
        return "the letter became longer."
    return None


def lost(first: dict, second: dict, *, considered: bool) -> tuple[list[str], list[str]]:
    """The sentences of the first letter the second says without their value, limit, condition, "not" or party; and those it does not say."""
    runs, olds = _runs(letter_lines(second)), _sentences(letter_lines(first))
    letter = _stems(" ".join(letter_lines(second)))
    fates = [(s, "gone" if _DECIDES.search(_plain(s)) and not _shares(_own_words(s, olds), letter) else fate(s, runs)) for s in olds if _weighs(s)]
    return [s for s, f in fates if f == "changed"], [s for s, f in fates if f == "gone" and (not considered or _DECIDES.search(_plain(s)))]


def mended(first: dict, second: dict) -> dict | None:
    """The second text with each sentence it lost or changed standing in the letter in its old words again (whole sentences of the first
    letter, never new ones): the changed one in the place of what it became, a lost one in the field and the paragraph it came from. One such
    sentence does not cost the whole shorter letter (scoring of 23 Dec 2026: a cost sentence did, three times). What the mending itself takes
    out (the other half of two sentences joined in one) is put back the same way; None when something the second text said is still lost.
    `refused` judges the result like any other."""
    changed, gone = lost(first, second, considered=True)
    out = {**second, **{name: _texts(second, name) for name in _LETTER}}
    kept = {_as_written(s) for s in _sentences(letter_lines(first))}

    def of_it(sentence: str, s: str) -> bool:
        """`s` is what became of this sentence, and not of another one it shares more words with (the next item said in like words)."""
        near = max(len(_stems(s) & _stems(o)) for o in _sentences(letter_lines(first)))
        return len(_stems(s) & _stems(sentence)) == near and _same_matter(sentence, s) and _changed(sentence, s)

    taken: set[str] = set()  # the words that left with what was replaced
    for sentence in [*changed, *gone]:
        stale = [(len(_stems(sentence) & _stems(s)), name, i, s) for name in _LETTER for i, line in enumerate(out[name]) for s in _sentences([line])
                 if _as_written(s) not in kept and of_it(sentence, s)]  # fmt: skip
        best = max(stale, key=lambda f: f[0], default=None)
        for found in stale:  # every version of it goes, or the letter would say it twice, or two ways
            _score, name, i, old = found
            taken |= _stems(old) - _stems(sentence)
            out[name][i] = " ".join(out[name][i].replace(old, f" {sentence.strip()} " if found is best else " ", 1).split())
        if best is None:
            _join(first, out, sentence)
    known = {s for group in lost(first, second, considered=False) for s in group}
    again = {s for group in lost(first, out, considered=False) for s in group if s not in known or s in changed}
    for sentence in _sentences(letter_lines(first)):  # a word that left with it, and that no sentence of the letter says now, brings its own back
        if sentence in again or (_stems(sentence) & taken) - _stems(" ".join(letter_lines(out))):
            _join(first, out, sentence)
    if any(s not in known or s in changed for group in lost(first, out, considered=False) for s in group) or not all(_BARE.sub("", p).strip() for p in out["evaluation"]):
        return None  # an evaluation paragraph that is empty now would shift the stance of every one after it
    left = [s for s in _sentences(letter_lines(out)) if _as_written(s) not in kept]
    if any(of_it(sentence, s) for sentence in [*changed, *gone] for s in left):
        return None  # the letter would say it with and without its condition
    return {**out, **{name: [line for line in out[name] if line] for name in _LETTER if name != "evaluation"}}


#: A bold heading: a paragraph of nothing else is empty.
_BARE = re.compile(r"\*\*[^*\n]{1,120}\*\*[ \t:]{0,3}")


def _join(first: dict, out: dict, sentence: str) -> None:
    """The sentence at the end of the field it came from; in the evaluation, where each paragraph has its stance, in the one it is nearest
    to (of two alike, the one it stood in)."""
    name, at = next(((n, i) for n in _LETTER for i, line in enumerate(_texts(first, n)) if sentence in _sentences([line])), (None, 0))
    if name is None or sentence.strip() in " ".join(out[name]):
        return  # in the position: judged as it is
    lines = out[name]
    if name != "evaluation" or not lines:
        lines.append(sentence.strip())
        return
    at = max(range(len(lines)), key=lambda n: (len(_stems(sentence) & _stems(lines[n])), n == at))
    lines[at] = f"{lines[at]} {sentence.strip()}".strip()


def put_back(first: dict, second: dict) -> dict:
    """The second text, with every sentence of the first letter and its Basis, and every one of its notes that matters, that it does not have
    WORD FOR WORD, source mark and quoted words included (the letter prints them when the sentence does not say them), as a note in its own
    words: whatever the shortening took out or said otherwise, the engineer reads as it was (reviews of 23 Dec 2026: no rule on wording finds
    every lost condition, number or item, so the trace depends on none)."""
    notes = list(_texts(second, "notes"))
    left = Counter(_as_written(s) for s in _pieces([*_printed(second), *notes]))
    for sentence in _pieces(_printed(first)):  # every one: "Use 12 bolts." matters and has no duty word; the same words twice are two answers
        if left[_as_written(sentence)] > 0:
            left[_as_written(sentence)] -= 1
        else:
            notes.append(BEFORE + _DASH.sub("", sentence.strip()))
    kept = {_as_written(s) for s in _pieces([*_printed(second), *notes])}
    notes += [s.strip() for s in _pieces(_texts(first, "notes")) if _weighs(s) and _as_written(s) not in kept]
    return {**second, "notes": list(dict.fromkeys(notes))}


def _printed(obj: dict) -> list[str]:
    """Every line of the reply that is not a note. The reply prints a position's basis only under its proposal (`assemble`)."""
    position = obj.get("position")
    proposed = isinstance(position, dict) and _texts(position, "proposal")
    return [*letter_lines(obj), *_texts(obj, "basis"), *(_texts(position, "basis") if proposed else [])]


def _pieces(lines: list[str]) -> list[str]:
    """The sentences, also one that is only a source mark."""
    from .answer import _segments

    return [s for line in lines for s in _segments(line) if re.search(r"\w", s)]


def _as_written(sentence: str) -> str:
    return " ".join(sentence.split()).strip(" .;-")


def better(text: str, question: str, ask: Callable[[str, str], str]) -> str:
    """The reply's object after the second look, as text; the first text when nothing is wrong with it, when no second text may be used, or
    when the step itself fails (said in the log by its kind). `ask(system, prompt)`: the same Claude app, under the same send gate."""
    from . import errors
    from .aim_review.prompts import parse_json
    from .config import settings
    from .technical_query_reply_format import KEYS

    if not settings.technical_query_second_look_enabled:
        return text
    first = parse_json(text or "", KEYS)
    if not isinstance(first, dict) or not _texts(first, "evaluation"):
        return text  # said by the reader of the reply (`Unreadable`)
    found = faults(first)
    if not found or len(_sentences(letter_lines(first))) > MAX_SENTENCES:
        return text
    refusal = None
    for attempt in range(1, TRIES + 1):
        try:
            second = parse_json(ask(SYSTEM, request(question, first, found, refusal)) or "", KEYS)
            refusal = refused(first, second, considered=attempt > 1) if isinstance(second, dict) else "it was not the JSON object asked for."
            if refusal and attempt > 1 and isinstance(second, dict) and (whole := mended(first, second)) and refused(first, whole, considered=True) is None:
                second, refusal = whole, None
                log.info("technical query second look: sentences it had lost were put back")
            if refusal is None:
                done = json.dumps(put_back(first, second), ensure_ascii=False)
                log.info("technical query second look: used at try %d, letter %d to %d words, found %s", attempt, words(letter_lines(first)),
                         words(letter_lines(second)), {k: len(v) for k, v in found.items()})  # fmt: skip
                return done
        except Exception as exc:  # noqa: BLE001 - the first reply stands, whole; the kind of failure is logged
            return errors.fell_back("technical_query_second_look: the second look did not finish; the first reply stands", exc, text)
        log.info("technical query second look: try %d not used (%s)", attempt, " ".join(refusal.split()[:5]).split(":")[0])
    return text
