"""WHAT A PAPER GOVERNS, WHAT IT LEAVES OUT, ITS TABLES, AND WHICH PAPER RULES A KIND OF REQUEST (24 Dec 2026).

`paper_covers` gives one scope line per paper. Choosing the right standard for a question needs more of it as facts:

  governs   the items its scope clause names, in the paper's own words ("made-up pumps"), each with its page
  excludes  what the scope leaves out, with the numbers the same words point to ("sunken pumps", ABCD-41)
  tables    the titles of its tables with their pages: a limit or a selection often stands only there
  procedures_for(request)   the plan or procedure for a kind of request (a deviation, an interface, a clarification ...)

The rules of `paper_covers` hold here too: it only HELPS to choose (a missing value never hides a paper), every value has its page, a value
code is not sure of is `guessed`, a caller hears only of papers it may open, and nothing here says which edition governs. Read by code from
the stored words in the same step as the scope line; no model, no request.
"""

from __future__ import annotations

import json
import re
from collections import Counter

from . import standard_ids
from .document_register import number_key

TABLE = """CREATE TABLE IF NOT EXISTS paper_governs (
    document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    clause TEXT, page INTEGER, guessed INTEGER NOT NULL DEFAULT 0, tables_json TEXT NOT NULL, follows_json TEXT NOT NULL, clauses_json TEXT NOT NULL)"""

#: How much of the scope clause is read, and the longest item kept.
CLAUSE_CHARS, ITEM_CHARS = 2600, 220

# --- the scope clause -------------------------------------------------------------------------------------------------------------
#: The next main heading ends the clause. "Scope" itself may follow "Purpose": both belong to it.
_NEXT = re.compile(
    r"^(?:\d{1,2}(?:\.0)?\.?\s+)?(?:CONFLICTS?\b.{0,40}|REFERENCES?(?: DOCUMENTS?)?|(?:APPLICABLE|REFERENCE|RELATED) (?:DOCUMENTS?|CODES?|STANDARDS?).{0,40}|"
    r"DEFINITIONS?\b.{0,60}|(?:TERMS|ACRONYMS|ABBREVIATIONS)\b.{0,60}|RESPONSIBILIT(?:Y|IES)|GENERAL(?: REQUIREMENTS)?|MANDATES?)\s*:?$", re.I)
_NEW_PART = re.compile(r"^\d{1,2}(?:\.0)?\.?\s+[A-Z][A-Za-z ,&/()-]{3,70}$")
_V = r"(?:appl(?:y|ies|icable)|cover(?:s|ed)?|includ(?:e|es|ed)|address(?:es|ed)?|governs?|intended|required|extends?)"
#: What may stand between "not" and the verb: "not, however, apply", "not meant to cover".
_BETWEEN = r"(?:,? (?:\w+ly|however|therefore|itself|(?:meant|intended|designed) to|extend to),?){0,2}"
_NOT = re.compile(
    rf"\b(?:neither (?:this|the|it)\b.{{0,80}}?\bnor\b[^,;]{{0,60}}?\b{_V}|nor (?:does|do|shall|is|are|will) (?:it|they|(?:this|these) \w+) {_V}|"
    rf"(?:(?:does|do|shall|is|are|will|has|can) )?(?:(?:not(?! only)|never|no longer|(?:does|do|is|are)n['\u2019]t){_BETWEEN}|in no way|nothing in (?:this|the) \w+(?: shall)?) {_V}|"
    r"cover(?:s|ing)? no\b(?!\.? ?\d)|"
    r"exclud(?:e|es|ed|ing)|exempt(?:ed)?(?= from)|exclusions?|with the exception of|but not(?! limited)|except(?:ing)?(?: for)?|other than|outside the scope)\b", re.I)
#: A negative word before the covering verb: whatever the sentence says, it does not say that the thing is covered.
_NEGATIVE = re.compile(r"\b(?:not(?! only)|never|nor|neither|nothing|none|cannot|no(?!\.? ?\d))\b|n['\u2019]t\b", re.I)
#: A point of a list that is a statement of its own: "It also covers ...".
_OWN = re.compile(r"^(?:it|they|(?:this|the|these) (?:\w+ )?(?:standards?|scope|procedure|document|specification|directive))\b(?:\s+\w+){0,3}?\s+(?:covers?|appl(?:y|ies)|includes?|address(?:es)?|governs?)\b", re.I)
_VERB = r"(?:is|are|was|were|shall|will|must|may|can|has|have)"
#: A full sentence, not a thing: a verb with no "that" or "which" before it. "IS instruments" and "can lids" have none.
_FINITE = re.compile(rf"^(?:(?!\b(?:that|which|who|whose|where|when|if)\b).)+?\b{_VERB}\b")
#: Where a second statement on the thing begins: "painted gates and is applicable to ...", "toy gates, these are covered by ...".
_AND_IS = re.compile(rf"(?:\s*,\s*|\s+(?:and|but)\s+)(?:(?:these|they|it|this|all|and|but)\s+)?{_VERB}\b.*$", re.S)
#: A line of the page's own frame.
_PAGE_LINE = re.compile(r"\bpage\s+\d+(?:\s+of\s+\d+)?\b", re.I)
_ITEM_NO = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2}){0,3}\.?|[a-z][.)]|[ivx]{1,4}[.)]|[\u2022\u25aa\uf0b7\uf0a7\u25cf-])\s+", re.I)
_COVERS = re.compile(
    r"\b(?:cover(?:s|ing)?|defin(?:es|ing)|describ(?:es|ing)|establish(?:es|ing)?|specif(?:ies|ying)|provid(?:es|ing)|prescrib(?:es|ing)|outlin(?:es|ing)|"
    r"address(?:es|ing)?|presents?|details?|governs?|appl(?:y|ies|icable) to|(?:is|are) to (?:\w+))\s+(?P<rest>.+)$", re.I | re.S)
#: Words that say "the rules for" before the item itself.
_RULES = re.compile(
    r"^(?:(?:the|a|an|all|its|general|specific|basic|additional|supplemental|minimum|mandatory|technical|functional|administrative|safety|security|and|,)\s+)*"
    r"(?:requirements?|rules?|guid(?:elines?|ance)|instructions?|criteria|limitations?|procedures?|provisions?|methods?|measures?)\b"
    r"(?:\s+(?:and|,)\s+\w+)?\s*(?:governing|for|of|on|to|regarding|concerning|that apply to|in)?\s+", re.I)
_ACT = (r"(?:design|procurement|supply|manufactur\w*|fabrication|material(?:s)?(?: selection)?|selection|construction|installation|inspection|testing|test|shipment|"
        r"transportation|preparation|presentation|commissioning|operation|maintenance|repair|engineering|specification|configuration|application|use|qualification|"
        r"performance|assembly|coating|delivery|storage|examination|approval|development|implementation|sizing|evaluation|factory|shop|field|mechanical|proper)")  # fmt: skip
#: "design, fabrication and testing of": what is done to the item.
_DONE_TO = re.compile(rf"^(?:the\s+)?{_ACT}(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s*/\s*|\s+){_ACT})*\s+(?:of|for)\s+", re.I)
#: Where the item ends and a remark on it starts.
_TAIL = re.compile(r"\s*,?\s*\b(?:in accordance with|as (?:defined|per|described|specified)|(?:and )?(?:is|are) in addition to|with reference to)\b.*$", re.I | re.S)
#: "Yard keepers with the requirements for ...": whom it tells, before what it is about.
_TO_WHOM = re.compile(r"^.{0,60}?\bwith\s+(?=(?:\w+\s+){0,4}(?:requirements?|guid(?:elines?|ance)|instructions?|rules?)\b)", re.I)
#: No item: a condition, or the paper speaking of itself.
_NO_ITEM = re.compile(
    r"^(?:(?:as|where|when|if|to|that|unless|by|in|under|herein|otherwise|only)\b|but not limited\b|including\b|of the requirements\b|"
    r"(?:by|from|in|of|to)?\s*(?:the scope of )?(?:this|the) (?:\w+ )?(?:standard|procedure|document|specification|directive|guideline|scope|section)\s*$|(?:the )?following$)", re.I)


def _sentences(clause: str) -> list[str]:
    """The sentences and numbered points of a clause; a point of a list is one of its own."""
    text = re.sub(r"\s+", " ", clause).strip()
    parts = re.split(r"(?<=[.;:?])(?<!\bNo\.)\s+(?=(?:[A-Z\u201c\"(\u2022\u25aa\uf0b7\uf0a7\u25cf]|\d{1,2}[.)\s]|[a-z][.)]\s|[ivx]{1,4}[.)]\s))|\s+(?=[\u2022\u25aa\uf0b7\uf0a7\u25cf]\s*)", text)
    out: list[str] = []
    for p in parts:
        p = p.strip()
        if out and re.fullmatch(r"(?:\d{1,2}(?:\.\d{1,2}){0,3}\.?|[a-z][.)]|[ivx]{1,4}[.)])", out[-1], re.I):
            out[-1] += " " + p
        elif p:
            out.append(p)
    return out


def frame_of(pages: list[tuple[int, str]]) -> frozenset[str]:
    """The lines a paper prints at the head or foot of its pages, their numbers left out."""
    from .paper_covers import _lines

    seen: Counter = Counter()
    for _, text in pages:
        lines = _lines(text)
        seen.update({_plain(ln) for ln in (*lines[:6], *lines[-4:])})
    least = max(2, min(3, len(pages)))
    return frozenset(ln for ln, n in seen.items() if n >= least and re.search(r"[a-z]{3}", ln))  # a mark of a list is no page head


def _plain(line: str) -> str:
    return re.sub(r"\d+", "#", " ".join(line.split())).casefold()


#: Stands in the kept clause where the next page begins.
_PAGE_BREAK = "\f"


def scope_clause(lines: list[str], at: int, after: list[str] = (), *, frame: frozenset[str] = frozenset()) -> str:
    """The words of the scope clause whose heading is line `at` of a page, on into the next page's lines `after` (behind `_PAGE_BREAK`), up
    to the next heading. Words on the heading's own line come first; the page's head and foot (`frame_of`) are left out."""
    from .paper_covers import _INLINE

    inline = _INLINE.match(lines[at])
    out: list[str] = [inline["rest"]] if inline else []
    for ln in [*lines[at + 1 :], _PAGE_BREAK, *after]:
        if ln == _PAGE_BREAK:
            out.append(ln)
            continue
        if _plain(ln) in frame or (_PAGE_LINE.search(ln) and len(ln.split()) <= 12):
            continue
        plain = re.sub(r"\s*:$", "", ln)
        if _NEXT.match(plain) or (_NEW_PART.match(plain) and not re.search(r"\b(?:scope|purpose|applicability)\b", plain, re.I) and len(plain.split()) <= 9):
            break
        if re.fullmatch(r"(?:\d{1,2}(?:\.0)?\.?\s+)?(?:SCOPE|PURPOSE|APPLICABILITY)", plain, re.I):
            continue
        out.append(ln)
        if sum(map(len, out)) > CLAUSE_CHARS:
            break
    while out and (out[-1] == _PAGE_BREAK or re.fullmatch(r"\d{1,2}(?:\.0?)?", out[-1])):  # the number of the next heading, printed on a line of its own
        out.pop()
    return "\n".join(out)[:CLAUSE_CHARS]


def _shape(point: str) -> str:
    """The kind of mark a point begins with: a bullet, "a)", "iv." or a number with so many parts."""
    m = _ITEM_NO.match(point)
    mark = m[0].strip().rstrip(".)").lower() if m else ""
    return str(mark.count(".") + 1) if mark[:1].isdigit() else "letter" if mark.isalpha() else mark


def _item(words: str, short: frozenset[str] = frozenset()) -> str | None:
    words = re.sub(r"^(?:the following|following)\b[^:]*:\s*", "", words.strip(), flags=re.I)
    words = re.sub(r"(?<=[.;]) \d{1,2}$", "", words).strip(" .;:,\u2212-")
    words = re.sub(r"^(?:\d{1,2}(?:\.\d{1,2}){1,3}\s+)?(?:this|the) \w+ (?:does|shall) not (?:apply to|cover|include|address)\s+", "", words, flags=re.I)
    if _NO_ITEM.match(words) or re.search(r"\b(?:which|that|the|of|and|or)$", words) or not 3 <= len(words) or len(re.findall(r"[A-Za-z]", words)) < 3:
        return None
    if _FINITE.match(words):
        words = _AND_IS.sub("", words)
    if _FINITE.match(words) or not re.search(r"[A-Za-z]{3}", _without_numbers(words, short)):
        return None  # a sentence of its own, or only the number of a paper
    return words if len(words) <= ITEM_CHARS else words[:ITEM_CHARS].rsplit(" ", 1)[0] + " ..."


def _names_in(text: str, short: frozenset[str]) -> list[str]:
    names = [m[0] for m in standard_ids.find_citations(text)]
    if short:
        names += re.findall(rf"(?<![\w-])(?:{'|'.join(sorted(short))}) ?- ?\d{{1,4}}(?![\w-]|\.\d|/\d)", text)
    return names


def _numbers_in(text: str, short: frozenset[str] = frozenset()) -> list[str]:
    """The standards a text names; `short`: the words of the short company numbers to read too (`paper_covers.families`)."""
    return list({number_key(n): " ".join(n.split()) for n in _names_in(text, short)}.values())


def _without_numbers(text: str, short: frozenset[str]) -> str:
    for name in _names_in(text, short):
        text = text.replace(name, " ")
    return text


def items_of(clause: str, short: frozenset[str] = frozenset()) -> tuple[list[str], list[dict]]:
    """(what the clause says it governs, [{"item", "see"}] what it leaves out and the numbers those words point to), in its own words."""
    governs: list[str] = []
    excludes: list[dict] = []
    listing = None  # the list a "... the following:" opened, and the shape of its points: a point of another shape is not in it
    shape = None
    for raw in _sentences(clause):
        point = bool(_ITEM_NO.match(raw))
        s = _ITEM_NO.sub("", raw).strip()
        mark = _shape(raw)
        if listing and not point and (s.endswith(":") or _NOT.search(s) or _COVERS.search(s) or re.search(r"\bincluded\b", s, re.I)):
            listing = None  # a new statement ends the list; a remark on a point does not
        if listing and point:
            shape = shape or mark
            if mark != shape:
                listing = None
        if _OWN.match(s):
            listing = None
        said = _NOT.search(s)
        if said:
            before, rest = s[: said.start()].strip(" ,("), s[said.end() :]
            if listing == "excludes" and point and (first := _item(before, short)):  # "b) Toy gates, nor does it cover their paint."
                excludes.append({"item": first, "see": _numbers_in(before, short)})
            if re.search(r"(?:appl\w+|extends?)$", said[0], re.I):
                rest = re.sub(r"^\s*(?:to|for)\s+(?=\S)", " ", rest, flags=re.I)
            if listing == "governs" and point and re.match(r"excluding|except|other than|but not|with the exception", said[0], re.I):  # "b) Iron gates, except toy gates."
                governs += [first] if (first := _item(before, short)) else []
            item = _item(rest, short) if len(rest.split()) > 1 else None
            is_out = re.search(r"\b(?<!that )(?<!which )(?:is|are|shall be)$", before, re.I)  # "Toy gates are excluded from this standard"
            if (is_out and re.match(r"exclu|exempt|outside", said[0], re.I)) or re.search(r"\b(?:is|are) not\b", said[0], re.I) or len(rest.split()) <= 1:
                thing = before[: is_out.start()].strip(" ,") if is_out else before
                if _COVERS.search(thing + " "):  # "covers iron gates, wheel gates excluded": the last part only
                    before, _, thing = thing.rpartition(",") if "," in thing else (thing, "", "")
                    thing = re.sub(r"^\s*(?:but|and|while)\s+", "", thing)
                thing = re.sub(r"^\s*(?:while|although|though)\s+", "", thing, flags=re.I)
                if len(thing.split()) >= 2 or is_out:
                    item, rest = (own, thing) if (own := _item(thing, short)) else (item, rest)  # "This standard is not meant to cover X": X
            opened = s[said.end() :].rstrip().endswith(":")
            if opened:  # what is left out stands in the points below; these words only introduce them
                listing, shape, item = "excludes", None, None
            elif item and not (said[0].lower() in ("excluded", "exempt", "exempted") and re.match(r"\s*(?:from|in|by)\b", rest)):  # "excluded from ABCD-41" is not left out here
                excludes.append({"item": re.sub(r"^(?:to|from|by|for|are|is)\s+(?:this (?:\w+) (?:are|is)\s+)?", "", item, flags=re.I), "see": _numbers_in(rest, short)})
                listing = listing if point else None
            if listing and point:
                continue
            s = before
            if opened and _COVERS.search(s + " "):
                governs += items_of(s + ".", short)[0]
                continue
            if not _COVERS.search(s + " "):
                continue
        elif point and listing and not re.search(r"\bthis (?:standard|procedure|document|specification|directive)\b", s, re.I):
            item = _item(s, short)
            if item and listing == "excludes":
                excludes.append({"item": item, "see": _numbers_in(s, short)})
            elif item:
                governs.append(item)
            continue
        m = _COVERS.search(s)
        if not m or not re.search(r"\b(?:this|these|the|it|scope|purpose|document|standard|specification|procedure|directive)\b", s[: m.start() + 1], re.I):
            continue
        if _NEGATIVE.search(s[: m.start()]):
            continue
        whole = _TO_WHOM.sub("", m["rest"].strip(), count=1)
        rest = _RULES.sub("", whole, count=1)
        if re.match(r"(?:at|in|by|when|during|with)\b", rest, re.I):  # "security requirements at X": the rules are part of the item
            rest = whole
        rest = _DONE_TO.sub("", re.sub(r"^for\s+", "", rest, flags=re.I), count=1)
        rest = re.sub(r"^(?:the|a|an|new|all|any)\s+", "", rest, flags=re.I)
        cut = _TAIL.sub("", rest)
        item = _item(cut if len(cut) >= 8 else rest, short)
        listing, shape = ("governs" if s.rstrip().endswith(":") else None), None
        if item and not re.fullmatch(r"(?:the )?following|this \w+", item, re.I):
            governs.append(item)
    if not governs:  # "This procedure for obtaining a waiver ...", "... purpose of this procedure is to explain ..."
        m = re.search(r"\bthis (?:\w+ )?(?:standard|procedure|document|specification|directive|plan) (?:is )?(?:for|to|on)\s+(?P<t>[^.;]{8,})", " ".join(clause.split()), re.I)
        m = m or re.search(r"\b(?:purpose|objective|intent)\b[^.;]{0,80}?\bis (?:intended )?to\s+(?P<t>[^.;]{8,})", " ".join(clause.split()), re.I)
        governs = [item] if m and (item := _item(m["t"], short)) else []
    return list(dict.fromkeys(governs))[:12], excludes[:12]


# --- tables ------------------------------------------------------------------------------------------------------------------------
_TABLE = re.compile(r"^TABLE\s+(?P<n>[A-Z]?[-.]?\d{1,3}(?:[-.]\d{1,2})?[A-Z]?|[IVX]{1,5}|[A-Z])\b\s*(?P<rest>.*)$", re.I)


#: A page that only lists or tells of tables: the contents, the list of tables, the summary of changes.
_LISTS = re.compile(r"^(?:(?:table of )?contents?|list of (?:tables|figures).*)$", re.I)


def tables_of(pages: list[tuple[int, str]]) -> list[dict]:
    """[{"table", "title", "page", "guessed"}] of the captions the paper prints, each once: a caption with its title on its own line before
    one whose title is on the next line, which is `guessed`. Two tables of one number (an appendix counts anew) are both given. A contents page, a summary of changes, a mention inside a sentence and a "continued" line are none."""
    from .paper_covers import _CHANGES, _EDIT_NOTE

    best: dict[str, list[tuple[int, dict]]] = {}
    for page, text in pages:
        lines = [" ".join(ln.split()) for ln in (text or "").splitlines() if ln.strip()]
        if _CHANGES.search(text or "") or any(_LISTS.match(ln) for ln in lines) or sum(bool(re.search(r"\.{4,}|(?:\. ){4,}", ln)) for ln in lines) >= 4:
            continue
        for i, line in enumerate(lines):
            m = _TABLE.match(line)
            if not m or re.search(r"\bcont(?:'|\u2019)?(?:inue)?d\b", line, re.I):
                continue
            joined = re.match(r"^\s*(?:[-\u2013\u2014:.]\s*|,\s*(?=[A-Z][a-z]{2}))(?P<t>[A-Z0-9(\u201c\"].*)$", m["rest"])
            rank, title = (0, joined["t"]) if joined else (1, "")
            if not m["rest"] and i + 1 < len(lines) and re.match(r"^[A-Z(]", lines[i + 1]) and not _TABLE.match(lines[i + 1]):
                title = lines[i + 1]
            if len(re.findall(r"[A-Za-z]", title)) < 4 or len(title) > 160 or title.endswith(":") or re.match(r"\d+,", title) or _EDIT_NOTE.match(title) or re.search(r"\b(?:shall|was|were|has been)\b", title) or (title.endswith(".") and _FINITE.match(title)):
                continue
            have = best.setdefault(m["n"].upper(), [])
            row = (rank, {"table": f"Table {m['n']}", "title": title.strip(), "page": page, "guessed": bool(rank)})
            if not have or rank < have[0][0]:
                best[m["n"].upper()] = [row]
            elif rank == 0 and all(_plain(title)[:24] != _plain(t["title"])[:24] for _, t in have):
                have.append(row)
    return sorted((t for rows in best.values() for _, t in rows), key=lambda t: t["page"])[:200]


# --- the paper that rules a kind of request ----------------------------------------------------------------------------------------
#: The kinds of request, each by the words papers use for it.
REQUESTS = {
    "deviation": r"deviations?|waivers?|concessions?",
    "interface": r"interfaces?",
    "clarification": r"clarifications?|(?:technical |engineering )?quer(?:y|ies)|TQs?|requests? for information|RFIs?",
    "change": r"change (?:orders?|requests?|notices?|management|control)|requests? for (?:an? )?changes?|field changes?|CFCs?|management of change|MOC|variations?",
    "document submission": r"submittals?|submissions?|transmittals?|document control|documentation (?:requirements|procedure)",
    "correspondence": r"correspondence",
    "nonconformance": r"non-?\s?conformances?|non-?\s?conformity|NCRs?|corrective actions?",
    "inspection": r"inspection (?:requests?|notifications?|and test plans?)|requests? for inspection",
}
_REQUEST = {k: re.compile(rf"\b(?:{v})\b", re.I) for k, v in REQUESTS.items()}
#: A sentence that sends a request to a paper must speak of the request itself, not of a size or a voltage that deviates or varies.
_SENT = {**_REQUEST, "deviation": re.compile(
    r"\b(?:waivers?|concessions?|deviation requests?|requests? (?:for|to) deviat\w+|(?:any|all) deviations?(?=\s*$|\s+(?:shall|must)\b)|deviations? from [A-Z0-9]+(?:-[A-Z0-9]+)+|deviations? (?:from|to) (?:\w+ ){0,5}?(?:standards?|specifications?|requirements?|procedures?|documents?|codes?|contract|schedules?)\b)", re.I),
    "change": re.compile(rf"\b(?:{REQUESTS['change'].replace('|variations?', '')}|variation (?:orders?|requests?|notices?|proposals?)|variations? (?:to|of|in) the (?:contract|works?|scope))\b", re.I)}  # fmt: skip
_NOT_ALLOWED = re.compile(r"\b(?:not (?:be )?(?:allowed|permitted|accepted|acceptable))\b", re.I)
#: Words that as often name a part of the plant or a test as a request: a sentence on them says nothing on requests.
NAMED_BY = 3  # a paper rules a request when this many papers send it there; one sentence in one paper is a rule of its own part
_ALSO_THINGS = {"interface", "inspection"}
_RULES_ONE = re.compile(r"\b(?:procedures?|plans?|instructions?|process for|management|manual|guidelines?|obtaining)\b", re.I)
#: A paper that shows or lists something, or keeps the record of a tender, rules no request.
_SHOWS = re.compile(r"\b(?:diagrams?|drawings?|layouts?|lists?|registers?|index|forms?|templates?|bid|bidders?|tender)\b", re.I)
_FOLLOW = re.compile(r"\b(?:shall follow|follow(?:ing)?|in accordance with|as per|per|according to|refer to|governed by|using|through)\b", re.I)


def request_of(words: str) -> str | None:
    """The kind of request a person's words name ("waiver" is a deviation), the first one named; None when they name none."""
    if words.casefold() in _REQUEST:
        return words.casefold()
    first = {k: m.start() for k, rx in _REQUEST.items() if (m := rx.search(words))}
    return min(first, key=first.get) if first else None


def follows_of(pages: list[tuple[int, str]], short: frozenset[str] = frozenset()) -> list[dict]:
    """[{"request", "numbers", "page"}]: "any deviation from this standard shall follow ABCD-41" sends a kind of request to a numbered paper.
    Each page's are kept, and every number of the sentence: which of them a reader may be told of is decided when it is given (`procedures_for`)."""
    found: dict[tuple, dict] = {}
    for page, text in pages:
        flat = " ".join((text or "").split())
        for sentence in re.split(r"(?<=[.;])\s+(?=[A-Z0-9])", flat):
            if len(sentence) > 420 or not (follow := _FOLLOW.search(sentence)) or (_NOT_ALLOWED.search(sentence) and not re.search(r"\b(?:without|unless)\b", sentence, re.I)):
                continue
            numbers = _numbers_in(sentence[follow.end() :], short)
            for kind, rx in _SENT.items():
                if kind in _ALSO_THINGS:
                    continue
                if numbers and rx.search(sentence[: follow.start()]) and re.search(r"\bshall\b|\bmust\b", sentence):
                    found.setdefault((kind, page, *map(number_key, numbers)), {"request": kind, "numbers": numbers, "page": page})
    return list(found.values())


def clauses_on(contents: list[dict]) -> list[dict]:
    """[{"request", "clause", "page", "guessed"}]: the first clause of a clause list headed by each kind of request. A sentence is no heading."""
    out: dict[str, dict] = {}
    for h in contents:
        if h["title"].count(" ") > 9 or h["title"].endswith((".", "...")):
            continue
        for kind, rx in _REQUEST.items():
            if kind not in out and rx.search(h["title"]):
                out[kind] = {"request": kind, "clause": h["clause"], "page": h["page"], "guessed": h["guessed"]}
    return list(out.values())


# --- stored, and given ---------------------------------------------------------------------------------------------------------------


def store(conn, document_id: str, pages: list[tuple[int, str]], scans: frozenset[int], scope: tuple[str, int, bool, int] | None, short: frozenset[str]) -> None:
    """Keep the facts of one paper, in the caller's transaction (`paper_covers.read`)."""
    from . import paper_covers as covers

    clause = None
    if scope:
        by_page = dict(pages)
        lines = covers._lines(by_page.get(scope[1]))
        after = covers._lines(by_page.get(scope[1] + 1))
        clause = scope_clause(lines, scope[3], after, frame=frame_of(pages))
    page = scope[1] if scope else None
    tables = [{**t, "guessed": t["guessed"] or t["page"] in scans} for t in tables_of(pages)]
    follows = [{**f, "guessed": f["page"] in scans} for f in follows_of(pages, short)]
    clauses = clauses_on(covers._contents(conn, document_id))  # of every paper: its role may be set or corrected later
    conn.execute("INSERT OR REPLACE INTO paper_governs VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (document_id, clause, page, int(bool(scope and (scope[2] or page in scans))), json.dumps(tables), json.dumps(follows), json.dumps(clauses)))  # fmt: skip


def _page_of(item: str, row) -> int | None:
    """The page an item begins on: the clause may run on into the next one."""
    words = item.removesuffix(" ...")
    here, _, on = (" ".join(part.split()) for part in (row["clause"] or "").partition(_PAGE_BREAK))
    return row["page"] + 1 if words not in here and words in on else row["page"]


def governs(document_ids, *, allowed) -> dict[str, dict]:
    """{document id: {"read", "governs", "excludes", "tables", "page", "guessed"}} for the asked papers the caller may read. `read` False
    (not read yet, or the switch is off) has None for each list: not known is never said as none. An empty `governs` or `excludes` means code
    found no such words in the scope clause, not that there are none: the scope line of `paper_covers.about` still stands. An excluded item's "see" is
    [{"number", "document_ids"}], the held papers of that number the caller may read. Each item has the page it begins on; "page" is the clause's."""
    from . import paper_covers as covers
    from .db import connect

    conn = connect()
    allowed = frozenset(allowed)
    asked = [d for d in document_ids if d in allowed]
    on = covers.enabled() and covers._made(conn)
    current = covers._current(conn, allowed) if on else {}
    by_key = covers._numbers(conn, allowed)[0] if on else {}
    short = covers.families(conn, allowed) if on else frozenset()
    out: dict[str, dict] = {}
    for doc in asked:
        r = conn.execute("SELECT * FROM paper_governs WHERE document_id = ?", (doc,)).fetchone() if doc in current else None
        if r is None:
            out[doc] = {"read": False, "governs": None, "excludes": None, "tables": None, "page": None, "guessed": False}
            continue
        items, left = items_of(r["clause"] or "", short)
        see = [{"item": x["item"], "page": _page_of(x["item"], r), "see": [{"number": n, "document_ids": [d for d in by_key.get(number_key(n), []) if d != doc]} for n in x["see"]]} for x in left]
        out[doc] = {"read": True, "governs": [{"item": i, "page": _page_of(i, r)} for i in items], "excludes": see, "tables": json.loads(r["tables_json"]), "page": r["page"], "guessed": bool(r["guessed"])}
    return out


def procedures_for(request: str, *, allowed, limit: int = 8) -> list[dict]:
    """[{"document_id", "request", "why", "page", "guessed", "named_by", "named_at"}]: the held plans and procedures for a kind of request, the best
    shown first. `why` "title" (the paper's own title says it), "named" (at least `NAMED_BY` papers send that request to it, `named_by` of them, copies of one paper counted once; `named_at` has three of the
    places) or
    "clause" (a contract paper has a clause headed so). `page` is the clause's; None for the others. Empty for a request of no known kind: that is not "there is none"."""
    from . import document_register_shown as shown
    from . import paper_covers as covers
    from .db import connect

    kind = request_of(request)
    conn = connect()
    if kind is None or not covers.enabled() or not covers._made(conn):
        return []
    allowed = frozenset(allowed)
    current = covers._current(conn, allowed)
    by_key, key_of, _ = covers._numbers(conn, allowed)
    known = covers.families(conn, allowed)
    rx = _REQUEST[kind]
    papers = {r["id"]: r for r in conn.execute(
        "SELECT d.id, d.filename, c.title, c.document_role AS role FROM documents d JOIN document_classification c ON c.document_id = d.id"
        " WHERE c.document_role IN ('COMPANY_STANDARD', 'CONTRACT_DOCUMENT')") if r["id"] in allowed}  # fmt: skip
    titles = shown.for_documents(conn, {d: r["filename"] for d, r in papers.items()}, allowed)
    found: dict[str, dict] = {}
    named: dict[str, dict] = {}  # {paper: {who sends to it, by number: where}}
    headed: dict[str, dict] = {}
    for r in conn.execute("SELECT document_id, follows_json, clauses_json FROM paper_governs WHERE follows_json LIKE ? OR clauses_json LIKE ?", (f'%"{kind}"%',) * 2):
        doc = r["document_id"]
        if doc not in current:
            continue
        headed.update({doc: h for h in json.loads(r["clauses_json"]) if h["request"] == kind})
        for f in json.loads(r["follows_json"]):
            told = [n for n in f["numbers"] if covers._told(n, known)] if f["request"] == kind else []
            for d in by_key.get(number_key(told[0]), []) if len(told) == 1 else ():  # two numbers: which one rules is not said
                if d != doc:
                    at = {"document_id": doc, "page": f["page"], "guessed": f["guessed"]}
                    who = named.setdefault(d, {})
                    key = key_of.get(doc) or doc
                    who[key] = min(who.get(key, at), at, key=lambda x: (x["guessed"], x["document_id"], x["page"]))
    for doc, r in papers.items():
        title = " ".join((r["title"] or (titles.get(doc, {}).get("title") or ("",))[0] or re.sub(r"\.\w{2,4}$", "", r["filename"]).replace("_", " ")).split())
        says = rx.search(title) and _RULES_ONE.search(f"{title} {r['filename'].replace('_', ' ')}") and not _SHOWS.search(title)
        count = len(named.get(doc, ()))
        count = count if count >= NAMED_BY else 0
        places = sorted(named[doc].values(), key=lambda x: (x["guessed"], x["document_id"]))[:3] if count else []
        row = {"document_id": doc, "request": kind, "why": None, "page": None, "guessed": True, "named_by": count, "named_at": places}
        if says:
            found[doc] = {**row, "why": "title", "guessed": r["title"] is None}
        elif count:
            found[doc] = {**row, "why": "named", "guessed": all(x["guessed"] for x in named[doc].values())}
        elif r["role"] == "CONTRACT_DOCUMENT" and (head := headed.get(doc)):
            found[doc] = {**row, "why": "clause", "page": head["page"], "clause": head["clause"], "guessed": head["guessed"]}
    order = {"title": 0, "named": 1, "clause": 2}
    ranked = sorted(found.values(), key=lambda f: (-(f["named_by"] > 2), order[f["why"]], -f["named_by"], f["guessed"], f["document_id"]))
    return ranked[:limit]
