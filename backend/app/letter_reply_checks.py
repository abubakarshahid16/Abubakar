"""WHAT CODE CHECKS OF A LETTER THE AI WROTE (`letter_reply`): its parts, every quote on its page, and what a person has to settle before it goes.

Nothing here rewrites a sentence or takes a decision out: a fault is listed beside the letter in plain words and holds approval until a person says
that it is settled; a blank COMPANY has to fill in holds it in any case."""

from __future__ import annotations

import json
import re
from typing import Any

from . import letter_reader, letter_sentences, letters
from . import technical_query_direct as D
from .db import connect

_MARK = re.compile(r"\[S(\d{1,3})\]")
#: One bracket that holds source numbers and nothing else, a page beside them left out: "[S1, S2]", "[S1-S3]", "[S1, p. 12]".
_MARKS = re.compile(r"[\[\u3010]\s*(S\s?\d{1,3}(?:\s*(?:,|;|&|and|to|-|\u2013)\s*S?\s?\d{1,3}\b)*)(?:\s*[,;]?\s*(?:pages?|pp?\.)\s*\d[\d ,\u2013-]*)?\s*[\]\u3011]", re.IGNORECASE)
_SPAN = re.compile(r"(\d{1,3})\s*(?:-|\u2013|to)\s*S?\s?(\d{1,3})", re.IGNORECASE)
#: A source number with a letter behind it ("6a", "S6a"), and a bracket that holds marks alone, some of them so written.
_LETTERED = re.compile(r"(?:\bS\s?|\b)(\d{1,3})([a-z])\b", re.IGNORECASE)
_LETTERED_MARKS = re.compile(r"([\[(\u3010])\s*(S\s?\d{1,3}[a-z]?(?:\s*(?:,|;|&|and|to|-|\u2013)\s*S?\s?\d{1,3}[a-z]?\b)*)(?:\s*[,;]?\s*(?:pages?|pp?\.)\s*\d[\d ,\u2013-]*)?\s*[\])\u3011]", re.IGNORECASE)
_SPAN_WORD = re.compile(r"-|\u2013|\bto\b", re.IGNORECASE)
#: One sentence with the marks that stand behind its full stop ("Art. 7.1" does not end one), and the clauses it names. In round brackets only a
#: number of three parts is a clause: "(1.5 m)" and "(27.12.2031)" are none.
_SENTENCE = re.compile(r"[^\n]+?(?:(?<!\bart)(?<!\bpara)(?<!\bcl)(?<!\bsec)(?<!\bno)(?<!\bexh)(?<!\brev)(?<!\batt)(?<!\bapp)[.!?;](?:[ \t]*\[S\d{1,3}\])*(?=\s|$)|(?=\n|$))", re.IGNORECASE)
_NAMED_CLAUSE = re.compile(r"(?:\b(?:clauses?|cl\.|(?:sub-?)?articles?|art\.|(?:sub-?)?sections?|sec\.|paragraphs?|para\.?)\s+(?:no\.\s*)?(\d{1,3}(?:\.\d{1,3})+)|\((?!\d\d\.\d\d\.\d\d\b)(\d{1,3}(?:\.\d{1,3}){2,}))(?!\.?\d)(?!\s*(?:mm?|cm|km|bar|kg|%)(?:\W|$))", re.IGNORECASE)
#: A place COMPANY fills in: whatever stands in square brackets and is no source mark, closed or not; the asked words in round ones; a line to write on.
_BLANK = re.compile(r"\[(?!S\d{1,3}\])[^\[\]]{0,400}\]?|\(\s*COMPANY (?:to|has to|must) (?:(?:fill|insert|complete|add)\b|decide\b|confirm\b(?!\s+(?:receipt|that|whether|if)\b))[^()]{0,400}\)?|[<{]\s*COMPANY\b[^<>{}]{0,400}|\bTB[CD]\b|_{3,}", re.IGNORECASE)
_DECIDE = re.compile(r"^(?:\[S\d{1,3}\]|[\W\d_])*decide first\b\W*", re.IGNORECASE)
_LATER = re.compile(r"^\W*since then\b", re.IGNORECASE)
#: A sentence on cost, time or a claim that also speaks of asking, notifying, a right or a later look may show the contractor a way to a claim;
#: so may a notice with its period or clause. A plain refusal does not.
_MONEY = re.compile(
    r"\b(?:claims?|change (?:order|request)s?|(?:requests?|asks?) (?:for )?(?:a )?changes?|variation (?:order|request)s?|priced?|prices|costs?|compensation|reimburse\w*"
    r"|extensions? of|(?:additional|extra|more) (?:time|payments?)|(?:project|completion|delivery|or|and|on|contract|the) schedule(?! of\b|\W+[a-z0-9]\b|\W+\d)|schedule (?:impact|effect|relief)|adjustments? (?:of|to|in) (?:the )?(?:contract|price|cost|time|completion))\b", re.IGNORECASE)  # fmt: skip
_WAY = re.compile(
    r"\b(?:submit\w*|sends?|presents?|raises?|requests?|proposes?|notif\w+|notices?|entitle\w*|free to|(?-i:may)|can|pursue\w*|substantiat\w*|until|later|after|in due course|remains? open"
    r"|will (?:review|consider|assess|evaluate|state|look|decide))\b", re.IGNORECASE)  # fmt: skip
_NOTICE = re.compile(r"\brights under\b|\bnotices?\b.{0,80}\b(?:within|under|days)\b|\bnotif\w+\b.{0,80}\bdays\b", re.IGNORECASE)
#: COMPANY keeping its own rights shows nobody a way; with the contractor, a claim, a notice, cost or time in the sentence it is read as before.
_OWN_RIGHTS = re.compile(r"^\W*(?:\d{1,2}[.)]\s*)?COMPANY (?:also |further )?(?:keeps|reserves|retains|waives none of|does not waive) (?:any of |all (?:of )?)?its rights\b(?!.*\b(?:contractor|request\w*|notices?|notif\w+|days|time|you|your|later|submi\w+|consider\w*|review\w*|will|unless|until|if|evaluat\w*|assess\w*|decid\w*|propos\w*)\b)", re.IGNORECASE)
_REFUSED = re.compile(r"\b(?:no|not|nor|neither|never|refuse[sd]?|reject(?:s|ed)?)\b", re.IGNORECASE)
_STILL_OPEN = re.compile(r"\b(?:unless|until|except|later|if|but|however|without|prevents?|objection to CONTRACTOR|CONTRACTOR (?:may|can)|again|will (?:review|consider|assess))\b", re.IGNORECASE)
CLAIM_WAY = "Read whether this shows the contractor a way to a claim, or leaves cost or time open: "
#: "COMPANY will answer after its review": a wait for which the contractor can blame COMPANY, unless a date or a number of days stands beside it.
_AFTER_REVIEW = re.compile(r"\b(?:after|once|upon|following|on completion of|when|until)\b[^.;]{0,60}\b(?:review|evaluation|assessment|verification)|\b(?:in due course|at a later (?:date|stage|time)|later|shortly|separately)\b|\breviews?\b[^.;]{0,60}\band (?:then )?(?:gives?|answers?|decides?|repl(?:y|ies))\b", re.IGNORECASE)
_WILL_ANSWER = re.compile(r"\bCOMPANY\b[^.;]{0,60}\b(?:(?:will|shall|is to)\b[^.;]{0,60}\b(?:answer|reply|respond|decide|decision|approval|position|advise|inform|confirm|state)|answers|replies|responds|decides|(?:gives|issues|confirms) (?:its|the|an?) (?:final )?(?:answer|decision|position|approval|reply)|answer follows)\b")
_WHEN = re.compile(r"\b(?:by|before|on|no later than|not later than) (?:the )?\d{1,2} \w+ \d{4}\b|\b(?:\d+|two|three|five|seven|ten|fourteen|fifteen|twenty|thirty) (?:\w+ )?days?\b|\[[^\[\]]{0,200}COMPANY", re.IGNORECASE)
NO_DATE = "The letter promises an answer later without a date: "
NOTE_DECIDES = "To do before this letter goes, by its notes: "
#: At most three doubts are choices; a further one stands in the notes and held nothing (audit of 28 Dec 2026).
#: The plain words for it; such a note holds whatever day it speaks of.
_SAYS_SO = re.compile(
    r"\b(?:COMPANY(?:'s (?:Representative|people))?|KJO|a person|somebody|the (?:engineer|Representative|signatory)|management|legal|the contracts? (?:team|department))\s+(?:still\s+)?"
    r"(?:must|has to|have to|needs? to|should)\s+(?:first\s+|still\s+)?(?:decide|confirm|settle|choose)\b|\b(?:must|has to|have to|needs? to|should) (?:first |still )?be (?:(?:decided|confirmed|settled|chosen) (?:first|by (?:a person|somebody|COMPANY|KJO))|(?:first )?approved (?:first )?by (?:a person|somebody))\b|"
    r"\bmust (?:still )?approve (?:this|that|it)\b|\bthis (?:letter|reply) must be approved\b|(?:(?:^\W*(?:\d+\W+)?|[.,;:!?]\W*)(?:please |first |also |then )?|\b(?:please|must|to|should|and|first|so) )check (?:\w+ ){0,4}(?:that|whether|if)\b|\bneeds? (?:a|COMPANY.?s) decision\b|\bdecision needed\b|^\W*(?:settle|decide)\b|\b(?:who|whether|question|point|cost|time|date|price|schedule|approval)\b[^.]*\bis (?:still )?open(?=\W*$)|\bstill (?:to be decided|open for COMPANY)\b|"
    r"\bbefore (?:signing|signature|sending|(?:the|this) (?:letter|reply) (?:goes|is (?:signed|sent)|rests))\b", re.IGNORECASE)  # fmt: skip
#: By the shape of the sentence, not by its subject: an order at its beginning, or somebody at COMPANY who has to do it. What CONTRACTOR has to do, and what
#: the contract says that COMPANY does, is no step before this letter.
_US = r"(?:COMPANY(?:.s [A-Za-z]+)?|KJO|(?:a|the|some|any|its|one|your) (?:\w+ ){0,2}(?:person|manager|management|engineer|Representative|signatory|team|department|planner|lawyer|people|office|user)|somebody|someone|management|legal)(?: at COMPANY| of COMPANY)?"
_ORDER = (r"(?:ask|check|confirm|verify|make sure|ensure|settle|decide|choose|agree|do not (?:send|sign|issue|use)|obtain|consult|clarify|see (?:first|whether|if|to it)|find out|look (?:up|whether|first)|get|compare|read|wait|resolve|call|speak)")
_DECIDES = re.compile(
    rf"(?:^\W*(?:\d+\W+)?|[.;:!?]\W+|, (?:so|and|then) )(?:(?:please|first|also|then|so|to do first)\W+)*{_ORDER}\b|"
    rf"\b{_US}\s+(?:(?:still|first|then|also)\s+)*(?:must|has to|have to|needs? to|should|ought to|is to|are to)\s+(?:(?:first|still|then|also)\s+)*(?:decide|confirm|settle|choose|make|approve (?!\w+ (?:in|within) \d)|agree|check|verify|say|tell|select|see|read|sign|look|compare|find|ask|give|set|accept|judge|fill)\b|"
    rf"\bfor {_US} to (?:\w+)\b|\b(?:is|stays|remains) (?:COMPANY|KJO).s (?:own |free )*(?:choice|decision|matter|call)\b|"
    r"\bneeds? (?:first )?(?:(?:an?|the|COMPANY.?s) )?(?:\w+ )?(?:decision|agreement|approval|consent|confirmation|check)\b(?! by CONTRACTOR)|\b(?:undecided|decision needed)\b|"
    r"\b(?:must|has to|have to|needs? to|should) (?:first |still )?be (?:(?:decided|confirmed|settled|chosen|checked|verified|read|compared) (?:first|before|by (?:a|the|some|COMPANY|KJO)\b)|(?:first )?approved (?:first )?by (?:a |the |some)\w+)|"
    r"\bmust (?:still )?approve (?:this|that|it)\b|\bthis (?:letter|reply) must be approved\b|\b(?:please|must|to|and|first|so) check (?:\w+ ){0,4}(?:that|whether|if)\b|"
    r"\b(?:who|whether|question|point|cost|time|date|price|schedule|approval)\b[^.]*\bis (?:still )?open(?=\W*$)|\bstill (?:to be decided|open for COMPANY)\b|"
    r"\bbefore (?:signing|signature|sending|(?:the|this) (?:letter|reply) (?:goes|is (?:signed|sent)|rests)|this goes out)\b", re.IGNORECASE)  # fmt: skip
#: A step for a later day, or for another letter, holds nothing: "before any order", "before the pass is printed", "letter 12 needs its own reply".
_ANOTHER_DAY = re.compile(r"\bbefore (?:any|an?|the) (?:\w+ )?(?:orders?|accounts?|pass|purchase|payments?|countersign\w*)\b|\bits own (?:reply|letter|answer)\b", re.IGNORECASE)
_THIS_LETTER = re.compile(r"\b(?:this|the) (?:letter|reply)\b|\b(?:send|sign|issue) (?:this|it)\b|\bbefore this\b", re.IGNORECASE)
NO_SOURCE = "These sentences seem to settle cost, time or a permission, and the app saw no source behind them. Look for the clause: "
_HEADS = (NOTE_DECIDES, NO_SOURCE, CLAIM_WAY, NO_DATE)
#: The writer's own mark on each note of a reply (the re-check of 28 Dec 2026: no list of words finds every step). A note without a mark holds.
BEFORE, KNOW = "Before this letter goes:", "To know:"
_MARKED = re.compile(rf"^\W*(?:(?P<before>{BEFORE[:-1]})|{KNOW[:-1]})[\s*_`\"')\]]*(?::|[\u2013\u2014-](?=[\s*_`]))[\s*_`]*", re.IGNORECASE)  # a sign behind it, as in "-5", belongs to the note
_SENT = re.compile(r"\b(?:closed|open|issued|sent|transmitted|delivered)\b", re.IGNORECASE)
_NOT_SENT = re.compile(r"\b(?:not|to be|yet|unsent|sign|draft\w*|review|cancel\w*|hold|pending|await\w*|approv\w*|intern\w*)\b", re.IGNORECASE)
RIGHT, INCOMPLETE, WRONG, UNCLEAR = "right", "incomplete", "wrong", "unclear"
_FIELDS = ("subject", "references", "letter", "decide", "notes", "sources")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
#: "Here is the corrected letter:" says nothing; any other word beside the answer is shown.
_LEAD_IN = re.compile(r"^(?:here it is[:.]?|(?:(?:here|this|below) is )?the (?:corrected |checked )?(?:letter|reply|answer|json)(?: object)?[:.]?)?$", re.IGNORECASE)
NO_FORM = "its answer could not be read"


def shown_as_sent(row: dict[str, Any]) -> bool:
    """A letter of ours counts as gone out when a person's log gives it a status that says so and no step still to do."""
    status = row["log_status"] or ""
    return bool(row["in_log"] and row["state"] != letters.WRITTEN and _SENT.search(status) and not _NOT_SENT.search(status))


def _text(found: Any, named: bool = False) -> str:
    """One entry as words. An answer that parts a point into fields ({"question": ..., "for": ...}) loses none of them; `named`: nor what each part is."""
    if isinstance(found, dict):
        return "; ".join(f"{str(k).replace('_', ' ')}: {x}" if named else x for k, v in found.items() if k not in ("n", "document_id") and (x := _text(v, named)))
    if isinstance(found, list):
        return "; ".join(x for y in found if (x := _text(y, named)))
    return "" if found is None else _CONTROL.sub("", str(found)).strip()


def _entries(found: Any, named: bool = False) -> list[str]:
    return [x for x in (_text(y, named) for y in (found if isinstance(found, list) else [found])) if x.lower().strip(" .-") not in ("", "none", "n/a")]


def _form(text: str) -> tuple[dict[str, Any], str]:
    """(the JSON object asked for, the words round it). Its fields keep the letter, what a person decides and the notes apart: none is ever
    guessed from headings. Of several the last whole one counts: a corrected answer stands behind the first."""
    text, at, form, round_it = str(text or ""), 0, None, []
    while (start := text.find("{", at)) >= 0:
        try:
            found, end = json.JSONDecoder(strict=False).raw_decode(text, start)
        except (ValueError, RecursionError):
            round_it.append(text[at : start + 1])
            at = start + 1
            continue
        round_it.append(text[at:start])
        at = end
        if isinstance(found, dict) and all(k in found for k in _FIELDS) and all(_text(found[k]) for k in ("subject", "letter")):
            form = found
        else:  # also a "correction" that is no whole answer: it is said, never dropped
            round_it.append(text[start:end])
    if form is None:
        raise D.NotWritten(NO_FORM)
    return form, " ".join(re.sub(r"```(?:json)?", " ", " ".join([*round_it, text[at:]])).split())


def _lines(found: Any) -> list[str]:
    return [" ".join(_marks(x).split()) for x in _entries(found, named=True)]


def _marks(text: str) -> str:
    """Every source mark in the one shape "[S1]". A bracket that holds anything else is left as it stands: it is a place to fill in."""

    def one(m: re.Match) -> str:
        spread = _SPAN.sub(lambda r: ",".join(map(str, range(int(r[1]), min(int(r[2]), int(r[1]) + 20) + 1))) if int(r[1]) <= int(r[2]) else r[0], m[1])
        return "".join(f"[S{int(n)}]" for n in dict.fromkeys(re.findall(r"\d+", spread)))

    return _MARKS.sub(one, text)


def _plain_numbers(form: dict[str, Any]) -> dict[str, Any]:
    """Sources numbered "6" and "6a" are two papers: each one with a letter behind its number gets a number of its own, in the list and in every
    mark. Only a bracket that holds marks alone is touched, and only for sources the list has: any other stays as it stands, a place to look at."""
    listed = form["sources"] if isinstance(form["sources"], list) else []
    labels = [_label(m) if isinstance(s, dict) and (m := _LETTERED.fullmatch(str(s.get("n")).strip(" []"))) else None for s in listed]
    if not any(labels):
        return form
    taken = {int(n) for n in re.findall(r"\d+", " ".join(re.findall(r"(?i)[\[(\u3010]\s*S\s?\d[^\[\]()\u3010\u3011]{0,200}|\bS\s?\d{1,3}", json.dumps(form, ensure_ascii=False)))) if len(n) < 4}
    taken |= {int(n[0]) for s in listed if isinstance(s, dict) and (n := re.search(r"\d{1,3}", str(s.get("n"))))}
    free = range(max(taken, default=0) + 1, 1000)  # above every number that stands anywhere: a range such as S2-S4 never takes it in
    new = dict(zip(dict.fromkeys(filter(None, labels)), free, strict=False))

    def marks(m: re.Match) -> str:
        inside = list(_LETTERED.finditer(m[2]))
        if not inside or any(_label(x) not in new for x in inside) or _SPAN_WORD.search(m[2]):
            return m[0]
        return f"[{_LETTERED.sub(lambda x: f'S{new[_label(x)]}', m[2])}]"

    def walk(x: Any) -> Any:
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items()}
        return [walk(y) for y in x] if isinstance(x, list) else _LETTERED_MARKS.sub(marks, x) if isinstance(x, str) else x

    return {**{k: walk(v) for k, v in form.items() if k != "sources"}, "sources": [{**s, "n": new[x]} if x in new else s for s, x in zip(listed, labels, strict=True)]}


def _label(m: re.Match) -> str:
    return f"{int(m[1])}{m[2].lower()}"


def _sources(found: list) -> dict[int, dict]:
    """{n: the source}, also where a number is written "S1" or a page "12-13". One that cannot be read is left out: its marks are then named."""
    whole = []
    for s in found:
        s = {k: _CONTROL.sub("", v) if isinstance(v, str) else v for k, v in s.items()} if isinstance(s, dict) else None
        if s and (n := re.search(r"\d{1,3}", str(s.get("n")))) and (page := re.search(r"\d{1,5}", str(s.get("page")))):
            whole.append({**s, "n": int(n[0]), "page": int(page[0])})
    return D.sources_of([json.dumps(whole)]) if whole else {}


def _clause(said: str) -> str:
    """The number itself of "Sub-Article 7.1.9", so that it is looked for on the page too."""
    number = re.search(r"\d+(?:\.\d+)+", said)
    return number.group(0) if number else said


def _other_words(letter: str, held: str) -> bool:
    """A letter given back as right whose words are for a good part not those of the pages it was given."""
    said, there = (re.findall(r"\w+", x.lower()) for x in (_MARK.sub("", letter), held))
    runs = [tuple(said[i : i + 4]) for i in range(len(said) - 3)]
    known = {tuple(there[i : i + 4]) for i in range(len(there) - 3)}
    return bool(runs) and sum(r in known for r in runs) < 0.8 * len(runs)


def answers(found: Any) -> list[dict[str, str]]:
    """The AI's own list: each thing asked, the answer in one word, a paper it could not open that could change it."""
    return [{k: " ".join(" ".join(_entries(x.get(k))).split()) for k in ("asked", "answer", "decided_by", "not_held")} for x in (found if isinstance(found, list) else []) if isinstance(x, dict)]


def _whole(found: Any, listed: list[dict[str, str]]) -> bool:
    """Each thing asked has one of the six words; else the checks that rest on this list see nothing."""
    return isinstance(found, list) and bool(listed) and len(listed) == len(found) and all(x["asked"] and x["answer"].lower().strip(" .") in _WORDS for x in listed)


_WORDS = ("yes", "conditional", "no", "given", "elsewhere", "open")
_FIRM = re.compile(r"\W*(?:yes|conditional|no|given)\b", re.IGNORECASE)
_ATTACHED = re.compile(r"\b(?:attach(?:ed|es|ing|ments?)|enclos(?:ed|ures?)|encl\.|herewith)(?!\w)", re.IGNORECASE)
_NOTHING = re.compile(r"\b(?:attachments?|enclosures?|encl\.)\s*(?:\(s\))?\s*[:\-]?\s*(?:nil|none|n/?a|no)\b(?!\.?\s*\d)", re.IGNORECASE)


def names_attachment(text: str) -> bool:
    """The letter says that something came with it ("Attachments: none" says nothing)."""
    return bool(_ATTACHED.search(_NOTHING.sub(" ", re.sub(r"\s+", " ", text))))


def _marked(notes: list[str]) -> tuple[list[str], list[str]]:
    """(the notes without their marks, those that hold: marked as before the letter goes, or not marked at all)."""
    found = [(m, x[m.end() :] if m else x) for x in notes for m in [_MARKED.match(x)]]
    return [x for _m, x in found], [x for m, x in found if not m or m["before"]]


def steps(said: dict[str, Any]) -> list[str]:
    """What has to be done before the letter goes, by its notes: what the writer did not mark "to know", and beside it what the words say. A text from
    before the marks has only the words."""
    first = said.get("first") or []
    return [clean(x) for x in said.get("notes") or [] if x in first or holds(clean(x))]


def _too_firm(listed: list[dict[str, str]]) -> list[str]:
    """The requests answered firmly although the AI itself names a paper it could not open and that could change the answer."""
    return [f"{x['asked'] or 'one request'} (not held: {x['not_held']})" for x in listed if x["not_held"] and _FIRM.match(x["answer"])]


def made(text: str, check: bool, reader, held: str, rows: list[dict[str, Any]], sent: bool = False) -> dict[str, Any]:
    """The AI's answer as it is stored and shown. `held`: the words it was given beside the opened pages, without an earlier text of its own.
    Raises `NotWritten` when it is not the form asked for."""
    form, round_it = _form(text)
    form = _plain_numbers(form)
    known = {*_FIELDS, "answers", *(("result", "why", "findings") if check else ())}
    round_it = "; ".join(x for x in (round_it, _text({k: v for k, v in form.items() if k not in known}, named=True)) if x)  # a field nobody asked for is said
    findings = _lines(form.get("findings")) if check else []
    result = verdict = None
    notes, first = _lines(form["notes"].splitlines() if isinstance(form["notes"], str) else form["notes"]), None
    if not check:
        notes, first = _marked(notes)
    if check:
        said = _text(form.get("result")).lower().strip(" .")
        why = " ".join(_MARK.sub("", _marks(_text(form.get("why")))).split())
        result = said if said in (INCOMPLETE, WRONG) or (said == RIGHT and not findings and (sent or not any(_LATER.match(x) for x in notes))) else UNCLEAR
        # "right" beside a fault is not right, nor is a letter still to go out that something later has overtaken
        verdict = f"{'No clear result' if result == UNCLEAR else said.capitalize()}{f': {why}' if why else ''}"
    letter = _text(form["letter"] if not isinstance(form["letter"], list) else "\n\n".join(_entries(form["letter"]))).replace("\\n", "\n")
    listed = _sources(form["sources"] if isinstance(form["sources"], list) else [])
    # a mark in round brackets; "(S355)" is a grade of steel, not a mark, unless the answer lists such a source
    letter = re.sub(r"\(\s*(S\d{1,3}(?:\s*[,;]\s*S\d{1,3})*)\s*\)", lambda m: f"[{m[1]}]" if all(int(n) in listed for n in re.findall(r"\d+", m[1])) else m[0], letter)
    pages: dict[int, str] = {}
    sources, read = [], {d for d, _page in reader.opened}  # words that are right by chance in a paper nobody opened prove nothing
    with connect() as conn:
        for n, s in sorted(listed.items()):
            if s["document_id"] not in read:
                sources.append({"n": n, "document_id": None, "name": s["paper"] or "a paper that was not opened", "page": s["page"], "clause": s["clause"], "quote": s["quote"], "found": "no", "clause_seen": True})
                continue
            pages[n] = D._page_text(conn, s["document_id"], s["page"] - 1, s["page"] + 1)  # its words may stand one page beside, as in `checked_source`
            got = D.checked_source(conn, {**s, "clause": _clause(s["clause"])}, reader)
            sources.append({"n": n, "document_id": s["document_id"], "name": s["paper"] or D._stored_name(conn, s["document_id"]) or "a paper held without a title", "page": got["page"], "clause": s["clause"],
                            "quote": got["words"] or s["quote"], "found": "yes" if got["words"] else "table" if got["table"] else "picture" if got["seen"] else "no", "clause_seen": got["clause_seen"]})  # fmt: skip
        opened = " ".join(D._page_text(conn, d, p, p) for d, p in sorted(reader.opened))
    said = {
        "result": result, "verdict": verdict, "findings": findings, "subject": _text(form["subject"]), "references": _entries(form["references"]), "letter": letter, "other_words": result == RIGHT and _other_words(letter, held), "round_it": "" if _LEAD_IN.match(round_it) else round_it,
        "answers": (listed_answers := [] if check else answers(form.get("answers"))), "too_firm": _too_firm(listed_answers), "no_list": not check and not _whole(form.get("answers"), listed_answers),
        "decide": [_DECIDE.sub("", x) or x for x in [*_lines(form["decide"]), *(x for x in notes if _DECIDE.match(x))]], "notes": [x for x in notes if not _DECIDE.match(x)], **({} if first is None else {"first": first}), "sources": sources,
        "other_source": _other_source(_marks(letter), listed, pages),
        "numbers": D.lone_numbers(re.sub(r"(?m)^\s*\d{1,2}[.)]\s", "", _marks("\n".join([letter, *_lines(form["decide"])]))), f"{opened} {held}"),  # a text a person may put in from "decide" too: `again` says those that stand in the letter
    }  # fmt: skip
    return again(said, rows)


def _clauses_and_marks(letter: str) -> list[tuple[list[str], list[int]]]:
    """Of each sentence the clauses it names and the sources marked behind it, where it has both."""
    found = [(list(dict.fromkeys(a or b for a, b in _NAMED_CLAUSE.findall(m[0]))), [int(n) for n in dict.fromkeys(_MARK.findall(m[0]))]) for m in _SENTENCE.finditer(letter.replace("**", ""))]
    return [(clauses, marks) for clauses, marks in found if clauses and marks]


def _other_source(letter: str, listed: dict[int, dict], pages: dict[int, str]) -> list[dict[str, Any]]:
    """The sentences that name clauses while every source behind them is about something else: neither its clause, its words nor its page has any of
    the numbers (letter of 27 Dec 2026: the right clause, and behind it the page of another paper). A source that was not opened is said elsewhere."""
    out = []
    for clauses, marks in _clauses_and_marks(letter):
        if any(n not in pages for n in marks):
            continue
        there = re.sub(r"(?<=\d)\s?\.\s?(?=\d)", ".", "\n".join(f"{listed[n]['clause']}\n{listed[n]['quote']}\n{pages[n]}" for n in marks))
        if not any(re.search(rf"(?<![\d.]){re.escape(c)}(?!\d)", there) for c in clauses):  # 7.1.9 shows Clause 7.1
            out.append({"clauses": clauses, "marks": marks})
    return out


def _way_to_a_claim(sentence: str) -> bool:
    if _REFUSED.search(sentence) and not _STILL_OPEN.search(sentence):
        return False
    if _OWN_RIGHTS.search(sentence) and not _MONEY.search(sentence):
        return False
    return bool((_MONEY.search(sentence) and _WAY.search(sentence)) or _NOTICE.search(sentence))


def ways_to_a_claim(text: str) -> list[str]:
    """The sentences a person reads for that: a hint, never proof (the letters and the replies to queries share it)."""
    return [x for x in re.split(r"(?<=[.!?;])\s+|\n+", text) if _way_to_a_claim(x)]


def _read_again(said: dict[str, Any]) -> list[str]:
    """The points that need nothing but the stored words: each one begins with its own head of `_HEADS`. What has to be done first stands first."""
    letter, right, out = _marks(said["letter"]), said.get("result") == RIGHT, []
    if open_notes := steps(said):
        out.append(f"{NOTE_DECIDES}{' / '.join(open_notes)}")
    if not right and _MARK.search(letter) and (bare := letter_sentences.alone(letter)):
        out.append(f"{NO_SOURCE}{' / '.join(bare)}")
    sentences = re.split(r"(?<=[.!?;])\s+|\n+", clean(letter))
    if ways := ways_to_a_claim("\n".join(sentences)):
        out.append(f"{CLAIM_WAY}{' / '.join(ways)}")
    if not right and (waits := [x for x in sentences if _WILL_ANSWER.search(x) and _AFTER_REVIEW.search(x) and not _WHEN.search(x)]):
        out.append(f"{NO_DATE}{' / '.join(waits)}")
    return out


def renewed(made: dict[str, Any]) -> dict[str, Any]:
    """A stored text that nobody approved yet, with today's checks: a better check also reaches the replies written before it (28 Dec 2026)."""
    return {**made, "faults": [*_read_again(made), *(x for x in made["faults"] if not x.startswith(_HEADS))]}


def again(said: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The text as it stands now, its marks in one shape, with its faults and blanks (after the AI, and after each change by a person)."""
    plain = re.sub(r"(?m)^[ \t]*[-\u2013\u2014*]{3,}[ \t]*$", "", _CONTROL.sub("", said["letter"].replace("\r", "")))
    letter = _marks(plain)
    said = {
        **said,
        "subject": " ".join(clean(_marks(_CONTROL.sub("", said["subject"]))).replace("**", "").split()),
        "references": [x for line in said["references"] if (x := " ".join(clean(_marks(re.sub(r"^\s*[-\u2022*]\s+", "", _CONTROL.sub("", line)))).replace("**", "").split())) and x.lower().strip(" .-") not in ("", "none", "n/a")],
        "letter": re.sub(r"\n{3,}", "\n\n", letter).strip(),
    }  # fmt: skip
    text = f"{said['subject']}\n\n" + "\n\n".join(said["references"]) + f"\n\n{said['letter']}"
    in_letter = {int(n) for n in _MARK.findall(said["letter"])}
    used = in_letter | {int(n) for n in _MARK.findall(" ".join([*said["findings"], *said["decide"]]))}
    listed = {s["n"]: s for s in said["sources"]}
    faults = []
    if said.get("result") == UNCLEAR:
        faults.append("The AI gave no clear result for this letter. Read what it says before you rely on it.")
    if said.get("other_words"):
        faults.append("The AI calls the letter right, but gave back other words than COMPANY's own. Use COMPANY's own letter.")
    if said.get("round_it"):
        faults.append(f"The AI wrote this beside its answer: {said['round_it']}")
    faults += _read_again(said)
    if left := re.findall(r"\(\s*S\d{1,3}\b[^()]{0,40}\)", letter):
        faults.append(f"The letter holds {', '.join(dict.fromkeys(left))}. If this is a source mark, take it out.")
    if gone := sorted(n for n in used if n not in listed or listed[n]["found"] == "no"):
        faults.append(f"The words behind {_which(gone)} were not found on the page named. Read the page before you rely on the sentence.")
    if seen := sorted(n for n in used if n in listed and listed[n]["found"] == "picture"):
        faults.append(f"The words behind {_which(seen)} were read from the picture of a page. Compare them.")
    if cells := sorted(n for n in used if n in listed and listed[n]["found"] == "table"):
        faults.append(f"The words behind {_which(cells)} stand in a table, whose cells the page's own text gives in another order. Compare them.")
    if unseen := sorted(n for n in used if n in listed and listed[n]["found"] == "yes" and not listed[n]["clause_seen"]):
        faults.append(f"The clause number of {_which(unseen)} was not seen on its page. Check it.")
    for clauses, marks in _clauses_and_marks(letter) if said.get("other_source") else []:  # after a person's change too: the sentence as it stands now
        if any(set(marks) <= set(x["marks"]) and set(clauses) <= set(x["clauses"]) for x in said["other_source"]):
            faults.append(f"A sentence names clause {', '.join(clauses)}, but {_which(marks)} behind it {'does' if len(marks) == 1 else 'do'} not show it. Open the clause and compare.")
    if not in_letter and said.get("result") != RIGHT:  # a letter found right is given back as COMPANY wrote it, without marks
        faults.append("The letter names no source.")
    if lone := [x for x in said.get("numbers", []) if re.search(rf"(?<![\w.]){re.escape(x)}(?![.,]?\d|\w)", _MARK.sub("", said["letter"]))]:
        faults.append(f"Numbers in the letter that stand on no page the AI opened: {', '.join(lone[:12])}. Check them.")
    if said.get("no_list"):
        faults.append("The AI did not list its answers in the form asked for, so the app could not check them. Read each decision before you approve.")
    if said.get("too_firm"):
        faults.append(f"The letter gives a firm answer, but a paper that could change it was not held. Read that paper first: {'; '.join(said['too_firm'])}")
    missing = said.get("missing") or ""
    if said.get("alone") and (firm := [x["asked"] for x in said.get("answers", []) if _FIRM.match(x["answer"]) and x["asked"]]):
        missing = missing or f"The contractor's letter names an attachment that the app does not hold (its file has {said['alone']} page(s))."
        missing += f" See whether this answer rests on it: {'; '.join(firm)}"
    if missing:
        faults.append(missing)
    faults += said.get("second", [])
    faults += said.get("beside", [])
    if said.get("kept_back"):
        faults.append(f"{said['kept_back']} of the AI's readings were too long to reach it whole. Something may be missing.")
    ours = {r["letter"]: r for r in rows if r["side"] == letters.OUT}
    named = [letters.key(n) for n in letter_reader.numbers(text)]
    if kept := [ours[n]["reference"] for n in dict.fromkeys(named) if n in ours and not shown_as_sent(ours[n])]:
        faults.append(f"It names a letter of ours that nobody has shown as sent: {', '.join(kept)}.")
    return {**said, "faults": faults, "blanks": list(dict.fromkeys(" ".join(m.group(0).split()) for m in _BLANK.finditer(text)))}


def holds(note: str) -> bool:
    """A sentence of the note names a step for COMPANY before this letter goes."""
    if _SAYS_SO.search(note):  # also a check that only CONTRACTOR has to do: every rule that took it out lost a step of COMPANY beside it
        return True
    return any(_DECIDES.search(x) and not (_ANOTHER_DAY.search(x) and not _THIS_LETTER.search(x)) for x in re.split(r"(?<=[.!?;])\s+", note))


def _which(numbers: list[int]) -> str:
    said = [f"S{n}" for n in numbers]
    return ("source " if len(said) == 1 else "sources ") + (said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}")


def clean(text: str) -> str:
    """The letter as it goes out: no source marks."""
    return re.sub(r"[ \t]+([.,;:])", r"\1", re.sub(r"[ \t]*\(\s*\)", "", re.sub(r"[ \t]*\[S\d{1,3}\]", "", text)))
