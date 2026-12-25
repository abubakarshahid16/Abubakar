"""A DECISION THAT IS COMPANY'S OWN CHOICE: BOTH READY TEXTS, AND THE ENGINEER PICKS ONE (25 Dec 2026).

Why: the writer took decisions that no paper settles (a method, a refusal, a product) while its own note doubted them, and two repairs of its
wording did not cure that. A form does: at such a place the letter holds an open place and no decision, and the notes hold the question, what
speaks for each side and both texts ready to send. A person picks one on the page; code puts that text in as it was written and checked (a new
version, no second AI run). An open place holds approval, however it is written; approving stays its own step.

While the reply is checked, both texts stand in the letter as lines of their own (`shown_in_letter`), so every check of a letter's sentence
reads them and its labels stay with them; `to_notes` then takes them out and leaves the place."""

from __future__ import annotations

import re
from typing import Any

from .technical_query_reply_format import HEADINGS, NOTES_HEADING, notes_span

#: What the session writes, and what the reader of the stored letter sees.
ASKED = "[COMPANY decides {n}]"
PLACE = "[COMPANY chooses text A or text B of choice {n}]"
_DECIDES = r"(?:deci[ds]|choos|chose|choice|select)"
#: AN OPEN PLACE HOLDS APPROVAL, asked of the letter without its bold and source marks. Only shapes that no finished letter has: a square or curly
#: bracket that speaks of COMPANY (its bare name and the name of its papers aside), of a numbered choice or of something to be confirmed;
#: "COMPANY decides 1" as a sentence's end; the app's own place with its bracket taken off.
_IN = r"[^\[\]{}\u3010\u3011]"
_OPEN = re.compile(rf"[\[{{\u3010](?!\s*COMPANY\s*[\]}}])(?!{_IN}{{0,40}}?\bCOMPANY(?:['\u2019]s)?\s+(?:standard|specification|procedure|drawing|document|letter)s?\b)"
                   rf"{_IN}{{0,160}}?(?:\bCOMPANY\b|\b(?:choice|decision)\s*\d|\bTB[DCA]\b|\bto\s+be\s+(?:confirmed|decided|advised|determined)\b)"
                   r"|\bCOMPANY[\]}]?\s*(?:to\s+)?(?:decides?|chooses?)\s*[(\[]?\d[)\]]?\s*(?:$|[.;,:])|\btext\s+A\s+or\s+(?:text\s+)?B\s+of\s+choice\b", re.IGNORECASE | re.MULTILINE)  # fmt: skip
#: A round bracket or a bare name with such words may be an open point or an earlier decision ("(COMPANY's decision in its letter 4)"); no pattern can
#: tell. So it is asked ONCE, when the AI's reply is stored: a note names the words, and an engineer settles them or takes the note out.
_WAITS = rf"(?:{_DECIDES}|to\s+(?:be\s+)?(?:confirm|determin|advise))"
_MAYBE = re.compile(rf"\([^()\n]{{0,80}}?(?:\bCOMPANY\b[^()\n]{{0,80}}?\b{_WAITS}|\b{_WAITS}[^()\n]{{0,80}}?\bCOMPANY\b)[^()\n]{{0,80}}\)?|\[COMPANY\]\s*(?:to\s+)?{_DECIDES}\w*", re.IGNORECASE)
_ASKS = "is this still open, or an earlier decision? "
MAYBE = f"- Decide first: {_ASKS}{{words}} Settle it in the letter, or take this note out."
_SOURCE_MARK = re.compile(r"\[S\d{1,3}\b[^\[\]\n]{0,900}\]", re.IGNORECASE)
_PLACE = re.compile(rf"\[\s*(?:COMPANY\b[^\[\]\n]{{0,40}}?\b{_DECIDES}[^\[\]\n]{{0,60}}?|(?:choice|decision)[ \t]*)(\d)\s*\]", re.IGNORECASE)
_LINE = r"^[ \t]{0,8}(?:[-*\u2022][ \t]+)?[*_# \t]{0,10}"
_TITLE = re.compile(_LINE + r"choice\s*(\d)\b[ \t*_]{0,6}(?:$|[:.\u2013\u2014-])", re.IGNORECASE)
_FIELD = re.compile(_LINE + r"(?:text[ \t]+)?(question|for[ \t]+(?:text[ \t]+)?[ab]|[ab][ \t]*[:,\u2013-]?[ \t]*(?:evaluation|instruction)|(?:evaluation|instruction)[ \t]+[ab])"
                    r"(?:[ \t]*\([^()\n]{0,60}\))?[ \t*_]{0,6}:[ \t*_]{0,6}(.*)$", re.IGNORECASE)  # fmt: skip
_IN_LETTER = re.compile(r"^(- )?Choice (\d), text ([AB]): (.*)$")
_IN_NOTES = re.compile(r"^- Choice (\d)(?:, (for|evaluation|instruction|paper) ([AB]))?: (.*)$")
_NEEDED = ("question", "for a", "for b", "a evaluation", "b evaluation")
_NOTHING = re.compile(r"\W*(?:(?:none|nothing|n/a|no (?:further |added |other |new )?(?:instruction|action|step))\b[^.;]{0,30})?\W*", re.IGNORECASE)
SETTLED = "- Choice {n} was settled by COMPANY's engineer, text {side}: {question}"
#: A choice the session did not finish: it holds as every point COMPANY settles does, with the words that came.
UNFINISHED = "- Decide first: choice {n} was not written out in full. {words}"
BESIDE = "- Decide first: other words stood beside the open place of choice {n}. Read them together with the text you chose, then take this note out."
HALF = "- Decide this first, before the letter is approved: only one of the two boxes still had the open place of choice {n}. Read both boxes together, then take this note out."
NO_ACTION = "- Decide this first, before the letter is approved: the reply gives the contractor no instruction with text {side}. Add one, or take this note out."


def _name(field: str) -> str:
    """"B: Evaluation", "evaluation b" -> "b evaluation"; "for text A" -> "for a"."""
    words = re.findall(r"[a-z]+", field.lower())
    if words == ["question"]:
        return "question"
    side = next(w for w in reversed(words) if w in ("a", "b"))
    return f"for {side}" if words[0] == "for" else f"{side} {next(w for w in words if len(w) > 4)}"


def read(lines: list[str]) -> tuple[dict[int, dict[str, Any]], list[str]]:
    """({n: its fields; an instruction is a list of lines}, notes for what could not be read as a whole choice)."""
    found: dict[int, dict[str, Any]] = {}
    twice: set[int] = set()
    loose: list[str] = []
    now: dict[str, Any] | None = None
    field = ""
    for line in lines:
        if title := _TITLE.match(line):
            n = int(title.group(1))
            if n in found:  # two choices under one number are never joined
                twice.add(n)
            now, field = found.setdefault(n, {}), ""
            if rest := line[title.end() :].strip(" *_#"):
                now["question"], field = rest, "question"
        elif now is not None and (m := _FIELD.match(line)):
            field, words = _name(m.group(1)), m.group(2).strip().rstrip("*_")
            if field.endswith("instruction"):
                now.setdefault(field, []).append(words)
            else:
                now[field] = f"{now[field]} {words}" if field in now and field != "question" else words
        elif line.strip() and now is not None and field:
            words = re.sub(r"^\s*(?:[-*\u2022]|\d{1,2}[.)])\s+", "", line).strip()
            if field.endswith("instruction") and words != line.strip():
                now[field].append(words)
            elif field.endswith("instruction"):
                now[field][-1] = f"{now[field][-1]} {words}".strip()
            else:
                now[field] = f"{now[field]} {words}".strip()
        elif line.strip(" `#*_-"):
            loose.append("- " + line.strip(" -*"))
    for n in list(found):
        choice = found[n]
        for side in "ab":
            choice[f"{side} instruction"] = [x for x in choice.get(f"{side} instruction", []) if not _NOTHING.fullmatch(x)]
        texts = [x for v in choice.values() for x in (v if isinstance(v, list) else [v])]
        if n < 1 or n in twice or any(not choice.get(k, "").strip() for k in _NEEDED) or any(open_in(x) for x in texts):
            loose.append(UNFINISHED.format(n=n, words=" ".join(f"{k.capitalize()}: {' '.join(v) if isinstance(v, list) else v}" for k, v in choice.items() if v)))
            del found[n]
    return found, loose


def shown_in_letter(evaluation: list[str], resolution: list[str], choices: dict[int, dict[str, Any]]) -> tuple[list[str], list[str], list[str]]:
    """Both boxes with the two texts of each choice as lines of their own at its place (a choice without a place opens its box), and the notes for
    what a person has to look at after the pick."""
    first, second, notes = list(evaluation), list(resolution), []
    for n, choice in choices.items():
        both = [f"Choice {n}, text {side.upper()}: {choice[f'{side} evaluation']}" for side in "ab"]
        do = [f"- Choice {n}, text {side.upper()}: {x}" for side in "ab" for x in choice[f"{side} instruction"]]
        first, beside = _put(first, n, [both[0], "", both[1]], [""])
        second, beside_too = _put(second, n, do, [])
        if beside or beside_too:
            notes.append(BESIDE.format(n=n))
    return first, second, notes


def _put(lines: list[str], n: int, new: list[str], gap: list[str]) -> tuple[list[str], bool]:
    """(`new` at the first line that holds place `n`, whether other words stood beside a place). Those words stay, on lines of their own; a second
    place of the same choice goes."""
    out: list[str] = []
    placed = beside = False
    for line in lines:
        if not any(int(m.group(1)) == n for m in _PLACE.finditer(line)):
            out.append(line)
            continue
        at = next(m for m in _PLACE.finditer(line) if int(m.group(1)) == n)
        before, after = line[: at.start()], line[at.end() :]
        before = "" if re.fullmatch(r"\s*(?:[-*\u2022]\s*)?\(?\w{0,2}[.)]?[\s*_]*", before) else before  # the number of a list line is no word
        left, right = bool(re.search(r"\w", before)), bool(re.search(r"\w", after))
        beside = beside or left or right
        out += [before.rstrip(), *gap] if left else []
        out += [] if placed else new
        out += [*gap, ("- " if not gap else "") + after.lstrip(" .*_-")] if right else []
        placed = True
    return (out if placed or not new else [*new, *gap, *out]), beside


def notes_of(choices: dict[int, dict[str, Any]]) -> list[str]:
    return [line for n, c in choices.items() for line in (f"- Choice {n}: {c['question']}", f"- Choice {n}, for A: {c['for a']}", f"- Choice {n}, for B: {c['for b']}")]


def _side(line: str) -> tuple[str, str] | None:
    m = _IN_LETTER.match(line)
    return (m.group(2), m.group(3)) if m else None


def only_in_texts(letter: list[str], unmarked: dict[int, str], mark: re.Pattern) -> tuple[set[int], list[str]]:
    """(the sources without a mark of their own in the stored letter that only the texts of a choice use, the note lines that say which text rests on
    which): the basis names such a paper only when its text is picked."""
    used: dict[int, set] = {n: set() for n in unmarked}
    for line in letter:
        for n in {int(x) for x in mark.findall(line)} & used.keys():
            used[n].add(_side(line))
    only = {n for n, sides in used.items() if sides and None not in sides}
    return only, list(dict.fromkeys(f"- Choice {n}, paper {side}: {unmarked[k]}" for k in sorted(only) for n, side in sorted(used[k])))


def on_every_side(faults, letter: list[str]) -> list[str]:
    """`faults(lines)` of the letter whichever text is picked: what the common part leaves open, unless both texts of one choice settle it."""
    common = [x for x in letter if _side(x) is None]
    left = faults(common)
    for n in {s[0] for x in letter if (s := _side(x))}:
        either = [f for side in "AB" for f in faults([*common, *(x for x in letter if _side(x) == (n, side))])]
        left = [f for f in left if f in either]
    return left


def to_notes(answer: str) -> str:
    """The checked reply with the open places in the letter and both texts, with the labels the checks gave them, in the notes."""
    lines = answer.split("\n")
    first, end = notes_span(lines)
    letter, notes, rest = lines[:first], lines[first:end], lines[end:]
    if not any(_IN_LETTER.match(x) for x in letter):
        return answer
    out: list[str] = []
    texts: dict[str, list[str]] = {}
    placed: set[tuple[str, bool]] = set()
    for line in letter:
        if not (m := _IN_LETTER.match(line)):
            out.append(line)
            continue
        bullet, n, side, words = bool(m.group(1)), m.group(2), m.group(3), m.group(4)
        texts.setdefault(n, []).append(f"- Choice {n}, {'instruction' if bullet else 'evaluation'} {side}: {words}")
        if (n, bullet) not in placed:
            placed.add((n, bullet))
            out.append(("- " if bullet else "") + PLACE.format(n=n))
        elif not bullet and out and not out[-1].strip():
            out.pop()  # the blank line between the two texts
    told: list[str] = []
    for line in notes or [NOTES_HEADING]:
        told.append(line)
        if (m := _IN_NOTES.match(line)) and m.group(2) == "for" and m.group(3) == "B":
            told += sorted(texts.pop(m.group(1), []), key=lambda x: _IN_NOTES.match(x)[3])  # type: ignore[index]
    return "\n".join([*out, *([] if notes else [""]), *told, *(x for left in texts.values() for x in left), *rest])


def _letter_lines(answer: str) -> tuple[list[str], int, int]:
    lines = answer.replace("\r", "").split("\n")
    first, end = notes_span(lines)
    return lines, first, end


def open_in(letter: str) -> bool:
    """An open place, or a stored line of a choice that a person's edit let into the letter."""
    bare = re.sub(r"[*_`]", "", _SOURCE_MARK.sub("", letter or ""))
    return bool(_OPEN.search(bare)) or any(_IN_NOTES.match(x) or _IN_LETTER.match(x) for x in ("- " + re.sub(r"^[\s\u2022-]*(?:\(?\w{1,2}[.)]\s+)?", "", line) for line in bare.split("\n")))


def is_line(note: str) -> bool:
    """A stored line of a choice (with or without its bullet): shown as a choice, never once more as a note."""
    return bool(_IN_NOTES.match(note if note.startswith("- ") else f"- {note}"))


def listed(draft: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The choices a person can still make: {"n", "question", "for_a", "for_b", "a": {"evaluation", "instruction"}, "b": ...}; "papers" names
    what a text rests on besides its marks. One whose place no
    longer stands in the letter, or whose texts are not whole, is not listed; its place, if any, still holds approval."""
    from .technical_query_word_import import is_import

    if is_import(draft):  # the page, the file and the e-mail say the same: such a reply is corrected in Word
        return []
    lines, first, end = _letter_lines(str((draft or {}).get("answer") or ""))
    letter = "\n".join([*lines[:first], *lines[end:]])
    places = {m.group(1) for m in _PLACE.finditer(letter)}
    found: dict[str, dict[str, Any]] = {}
    for line in lines[first:end]:
        if (m := _IN_NOTES.match(line)) and m.group(1) in places:
            key, words = f"{m.group(2)} {m.group(3)}" if m.group(2) else "question", m.group(4).strip()
            c = found.setdefault(m.group(1), {})
            if m.group(2) in ("instruction", "paper"):
                c.setdefault(key, []).append(words)
            else:
                c[key] = words
    return [{"n": int(n), "question": c["question"], "for_a": c.get("for A", ""), "for_b": c.get("for B", ""),
             **{side.lower(): {"evaluation": c[f"evaluation {side}"], "instruction": c.get(f"instruction {side}", []), "papers": c.get(f"paper {side}", [])} for side in "AB"}}
            for n, c in sorted(found.items()) if {"question", "evaluation A", "evaluation B"} <= c.keys()]  # fmt: skip


_SOURCE = re.compile(r"\[S(\d{1,3})\b")


def with_pick(answer: str, choice: dict[str, Any], side: str) -> str:
    """The reply with the picked text at its place, word for word as it was written and checked; the other text leaves the notes (the version
    before keeps it) and a source only the other text used leaves the basis."""
    n, text = choice["n"], choice[side.lower()]
    lines, first, end = _letter_lines(answer)
    kept: list[str] = []
    filled: set[bool] = set()
    mixed = False  # a person wrote beside the place
    for i, line in enumerate(lines):
        if first <= i < end:
            m = _IN_NOTES.match(line)
            if m is None or int(m.group(1)) != n:
                kept.append(line)
            elif m.group(2) is None:
                kept.append(SETTLED.format(n=n, side=side.upper(), question=choice["question"]))
            continue
        if not any(int(m.group(1)) == n for m in _PLACE.finditer(line)):
            kept.append(line)
            continue
        words = [f"- {x}" for x in text["instruction"]] if line.lstrip().startswith("- ") else [text["evaluation"]]
        around = _PLACE.sub(lambda m: "" if int(m.group(1)) == n else m.group(0), line)
        filled.add(line.lstrip().startswith("- "))
        mixed = mixed or bool(re.search(r"\w", around))
        kept += [*words, *([around.strip()] if re.search(r"\w", around) else [])]
    letter = re.sub(r'[*_`"\u201c\u201d]', "", _SOURCE_MARK.sub("", "\n".join(line for line in kept if not line.startswith("- Decide "))))
    kept = [line for line in kept if _ASKS not in line or line.split(_ASKS, 1)[1].split(" Settle it in", 1)[0] in letter]  # words of the text not taken
    words = SETTLED.format(n=n, side=side.upper(), question=choice["question"])
    if False not in filled or (True not in filled and (choice["a"]["instruction"] or choice["b"]["instruction"])):  # a person took one of the two places out and wrote there
        kept.insert(kept.index(words) + 1, HALF.format(n=n))
    if mixed:
        kept.insert(kept.index(words) + 1, "- Decide this first, before the letter is approved: " + BESIDE.format(n=n).split(": ", 1)[1])
    lines, first, end = _letter_lines("\n".join(kept))
    basis = next((i for i, line in enumerate(lines[:first]) if line.strip() == HEADINGS["contractor"][2]), first)
    other = choice["b" if side.lower() == "a" else "a"]
    dropped = set(_SOURCE.findall(" ".join([other["evaluation"], *other["instruction"]])))
    # a source another open choice may still bring in stays as well
    used = set(_SOURCE.findall("\n".join([*lines[:basis], *(x for x in lines[first:end] if _IN_NOTES.match(x))])))
    gone = dropped - used
    papers = [x for name in text["papers"] if (x := f"- {name}") not in lines[basis:first]]  # what only the picked text rests on, without a mark
    if papers and basis == first:
        lines[first:first], basis, first = [HEADINGS["contractor"][2], ""], first, first + 2
    out: list[str] = []
    last = max([basis, *(i for i in range(basis, first) if lines[i].strip())])
    for i, line in enumerate(lines):
        if not (basis < i < first and (s := set(_SOURCE.findall(line))) and s <= gone):
            out.append(line)
        if papers and i == last:
            out += papers
    box = next((i for i, line in enumerate(out) if line.strip() == HEADINGS["contractor"][1]), None)
    if box is not None and next((x for x in out[box + 1 :] if x.strip()), "**").strip() in ("**", HEADINGS["contractor"][2], NOTES_HEADING):  # nothing is left for the contractor to do
        del out[box]
        settled = next(i for i, x in enumerate(out) if x == SETTLED.format(n=n, side=side.upper(), question=choice["question"]))
        out.insert(settled + 1, NO_ACTION.format(side=side.upper()))
    return "\n".join(out)


def _marks(latest: dict[str, Any], text: str) -> list[str]:
    """What stands beside the reply, without what was said of the text not taken: a false quote, a cost position or an unsourced one that is
    in the letter no more. For a reply a person edited, the AI's cost sentences of the picked text are written down as such, so they stay held."""
    from . import technical_query_auto as A
    from . import technical_query_checked as K
    from . import technical_query_reply_checks as RC
    from . import technical_query_unsupported as US
    from .technical_query_reply_format import letter_part

    letter, before = letter_part(text), str(latest.get("answer") or "")
    kept = K._stored(latest)
    if A._QUOTE_LABEL_LOOSE.search(before) and not A._QUOTE_LABEL_LOOSE.search(letter):
        kept = [m for m in kept if not A._QUOTE_CHECK_OPEN.search(m)]
    if not RC.split_unsourced_cost(letter)[1]:
        kept = [m for m in kept if not m.startswith((RC.COST_KEPT_MARK, RC.OLD_COST_KEPT_MARK))]
    if not RC.unsourced_positions(letter):
        kept = [m for m in kept if not m.startswith(RC.UNSOURCED_MARK)]
    if not US.holds(letter):
        kept = [m for m in kept if not m.startswith(US.MARK_START)]
    if not latest.get("model"):
        was = {K._key(h["bare"]) for h in K._found(letter_part(before), set(), True)}
        kept += [K.AI_COST + h["bare"] for h in K._found(letter, K.checked_sentences(latest), True) if "cost" in h["kinds"] and K._key(h["bare"]) not in was]
    return kept


def maybe_open(letter: list[str]) -> list[str]:
    """A note for each place of the letter as written that may be an open point in other words."""
    text = re.sub(r"[*_`]", "", _SOURCE_MARK.sub("", "\n".join(letter)))
    return [MAYBE.format(words=words) for words in dict.fromkeys(re.sub(r'["\u201c\u201d]', "", m[0]) for m in _MAYBE.finditer(text))]


def as_asked(answer: str) -> str:
    """A stored reply's open choices in the form the session writes them, for the session that writes the reply again."""
    lines, first, end = _letter_lines(answer)
    out, texts, notes = [_PLACE.sub(lambda m: ASKED.format(n=m.group(1)), x) for x in lines[:first]], [], []
    for line in lines[first:end]:
        m = _IN_NOTES.match(line)
        if m is None:
            notes.append(line)
        elif m.group(2) is None:
            texts += [f"Choice {m.group(1)}", f"Question: {m.group(4)}"]
        elif m.group(2) != "paper":
            texts.append(f"For {m.group(3)}: {m.group(4)}" if m.group(2) == "for" else f"{m.group(3)} {m.group(2)}: {m.group(4)}")
    return "\n".join([*out, *(["Choices for COMPANY", *texts, ""] if texts else []), *notes, *lines[end:]])


def pick(query_id: str, draft_id: str, n: int, side: str, question: str, actor: str | None, visible: tuple, *, reviewer: bool) -> dict[str, Any] | None:
    """A reviewer picks text A or B of an open choice of the latest reply: a new version awaiting approval. `question` is what the person read:
    another one there now means the page was old, and nothing is written."""
    from . import technical_queries as TQ
    from .technical_query_checked import _list, _loaded

    TQ._require_reviewer(reviewer, visible[2], "choose between the two texts of a reply")
    current = TQ.get(query_id, *visible)
    if current is None:
        return None
    latest = current["drafts"][-1] if current.get("drafts") else None
    if latest is None or latest["id"] != draft_id or current["status"] != "awaiting_review":
        raise ValueError("this reply changed or was decided a moment ago; open it again")
    choice = next((c for c in listed(latest) if c["n"] == n), None)
    if choice is None or choice["question"] != question or side not in ("A", "B"):
        raise ValueError("this choice changed a moment ago; open the query again")
    text = with_pick(str(latest["answer"]), choice, side)
    used = {f"S{n}" for n in _SOURCE.findall(text)}  # a source of the text not taken is no source of this reply: nobody has to keep it
    cites = [c for c in _list(latest.get("citations_json")) if not (isinstance(c, dict) and c.get("label")) or c["label"] in used]
    return TQ.add_draft(query_id, text, _list(latest.get("assumptions_json")), _marks(latest, text), actor, *visible,
                        citations=cites, model=latest.get("model"), prompt_version=latest.get("prompt_version"),
                        question=latest.get("question"), earlier_rulings=_loaded(latest.get("earlier_rulings_json"), dict),
                        direction=_loaded(latest.get("direction_json"), dict) or None, checked_from=draft_id, picked=f"{n}{side}")  # fmt: skip
