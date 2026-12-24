"""IS THE EVIDENCE COMPLETE? A look-through that ran to its end is not one that found what decides (owner's audit, 23 Dec 2026: most look-throughs were
recorded as finished with points still open, and one reply refused a design on a clause whose own exception nobody had read).

One check, made once the app has given its points and before anything is decided. Code goes through the sources those points rest on:
  * a clause that decides "except as required by this standard", "unless otherwise specified": the same paper is searched for what the exception means;
  * a clause that sends the reader to another clause of its paper that was not read: that clause is read;
  * a source that starts in the second half of something: the end of the page before is read;
  * a look-up the app asked for that was not run;
  * a point that is still open, with the app's own reason for it.
What was found is put among the sources and handed back with the challenge that every look-through gets anyway, so no request is added for it. A point that
is open for no good reason gets one more round. What stays open is told to the one who decides, each with its kind: what only the contractor can give, a paper
that is not held, or what this search did not find (which never means that it is not there). No answer is forced. Nothing of a query is logged but counts.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

log = logging.getLogger(__name__)

#: Look-ups made by code at most, for one query: each is a search on this computer. What is over it is said, never dropped in silence.
MOST_LOOKUPS = 8
#: The passages one search for an exception brings: all of a technical standard's (the clause that decided one query came eighth), few of a contract's
#: general terms, which made every request longer and told no more (measured on 8 queries, 23 Dec 2026).
HITS, GENERAL_HITS = 8, 3
#: The pages before that are given for sources that start under no number of their own page; no search is made for them, so they are not among the look-ups above.
MOST_PAGES_BEFORE = 4

#: Why a point is open, as the app says it. The first four are honest ends; the last two are this search's own.
CONTRACTOR, NOT_HELD, NOT_SET, NO_REPLY, NOT_FOUND, NOT_LOOKED = (
    "contractor_must_give_it", "paper_not_held", "read_and_no_paper_sets_it", "no_earlier_reply", "searched_not_found", "not_searched_yet")
REASONS = (CONTRACTOR, NOT_HELD, NOT_SET, NO_REPLY, NOT_FOUND, NOT_LOOKED)
HONEST = frozenset({CONTRACTOR, NOT_HELD, NOT_SET, NO_REPLY})
REASON_WORDS = {
    CONTRACTOR: "the contractor has to give it",
    NOT_HELD: "the paper that says it is not held",
    NOT_SET: "the papers for it were read and none sets it",
    NO_REPLY: "no earlier COMPANY reply on it is held",
    NOT_FOUND: "the search did not find it; it may still be there",
    NOT_LOOKED: "it was not looked for",
}

#: The engineer's note for a paper that is truly not held (owner, 23 Dec 2026: that is no fault and holds nothing). Followed by its name.
PAPER_NOT_HELD = "Paper not held, compare it when it comes: "


#: Words of a name that name no paper of their own, and a part of the contract: it is in the contract held, so "not found" is all that can be said.
_NO_NAME = frozenset(
    "the and for with from this that its project spec specs rev revision edition issue latest document documents paper papers specification specifications standard standards contract contracts contractor "
    "company text none unknown not applicable named given vendor vendors manufacturer manufacturers certified approved held available drawing drawings report section clause paragraph query form".split())
_CONTRACT_PART = re.compile(r"\b(?:schedule|attachment|appendix|annex|exhibit|volume|part|division|form of agreement)\b", re.IGNORECASE)
#: A query, a clarification or a letter asks about a paper, and a list of contents names it: neither is the paper.
_ASKS_OF_IT = re.compile(r"(?<![A-Za-z])(?:TQ|CFC|IQ|RFI)(?![A-Za-z])|\b(?:letter|transmittal|minutes)\b", re.IGNORECASE)
#: A revision written onto the number ("...-73_Rev1", "...-73-R1"), as file names have it.
_REV_JOINED = re.compile(r"(?<=\d)[ _-]*(?:rev(?:ision)?|r)[ ._-]*(?:\d{1,2}[a-z]?|[a-z])(?![a-z0-9])", re.IGNORECASE)
#: A paper that came with a query (a drawing the contractor attached) is a held paper; the query itself is not.
_ATTACHED = re.compile(r"(?<![A-Za-z])(?:attachments?|att|annex|enclosures?|encl)(?![A-Za-z])", re.IGNORECASE)
_LISTS_IT = re.compile(r"\b(?:contents|index|list of|documents? list|references?)\b|\.{5}", re.IGNORECASE)
#: How far into a page a paper prints its own name.
_HEAD = 600
#: The words with which a page points to another paper: "Ref 1: ...", "(Doc. No: ...".
_POINTS_TO_IT = re.compile(r"\bref(?:erence)?\b\.?[ ]?(?:no\.?[ ]?)?\d|\([ ]?doc(?:ument)?\b\.?[ ]?(?:no|number)\b", re.IGNORECASE)
_POINTED = re.compile(r"(?:\b(?:as per|per|refer(?:red)?(?: to)?|see|in accordance with|according to|compl(?:y|ies) with|ref(?:erence)?\b\.?[ ]?(?:no\.?[ ]?)?\d{1,2})\b\W+(?:\w+\W+){0,4}|\([ ]?doc(?:ument)?\b[\W_]{0,3}(?:no|number)?\W{0,4})$", re.IGNORECASE)
_IN_A_SENTENCE = re.compile(r"(?<![A-Za-z])(?!(?:number|no|document|drawing|specification|title|rev)\b)[a-z]{2,}[\s(]{1,3}$")
#: A drawing sheet's own label, and the same when it opens its line right before the number.
_DRAWING_LABEL = re.compile(r"\b(?:dr[ao]wing|drg|dwg)s?\b[\s.:]{0,4}(?:number\b|num\b|no\b|n\u00b0|n\u00ba|#)|\bdocument[ \t]+(?=[A-Z0-9]+[-_/])", re.IGNORECASE)
_LABEL_BEFORE = re.compile(r"(\(?)\b(?:dr[ao]wing|drg|dwg|document|doc)\b[\s.:]{0,4}(?:number|num|no|id|n\u00b0|n\u00ba|#)?[\s.:]{0,6}$", re.IGNORECASE)
_POINTED_LABEL = re.compile(r"\b(?:per|see|refer to|with|to|ref(?:erence)?\b\.?[ ]?\d{0,2}:?)\W+(?:\w+\W+)?$", re.IGNORECASE)
_REFERENCES = re.compile(r"\breferences?\b", re.IGNORECASE)
_POINTED_ABOVE = re.compile(r"\b(?:as per|per|refer to|see|in accordance with|according to|compl(?:y|ies) with)[ \t]*\n\s*$", re.IGNORECASE)


def _may_be_its_own(number: str, page: str) -> bool:
    """The page may be the paper of this number: it stands there at least once without a sign that the page only speaks of it (words that point to it, a
    bracket, running text, a list of papers). A doubt is a yes: "not held" is never said on a doubt (23 Dec 2026: no word rule told every title block from a note)."""
    parts = re.findall(r"[A-Za-z]+|\d+", number)
    spaced = r"[\W_]{0,3}"
    like = re.compile(rf"(?<![A-Za-z0-9]){spaced.join(rf'[0-9]{{{len(p)}}}' if p.isdigit() else re.escape(p) for p in parts)}(?![A-Za-z0-9])", re.IGNORECASE)
    labelled = _DRAWING_LABEL.search(page)
    hits = list(re.finditer(rf"(?<![A-Za-z0-9]){spaced.join(map(re.escape, parts))}(?![A-Za-z0-9])", page, re.IGNORECASE))
    top = len(page) - len(page.lstrip())
    for m in hits:
        before = page[max(0, m.start() - 120) : m.start()]
        label = _LABEL_BEFORE.search(before)
        if m.start() == top or (label and not label.group(1) and not _POINTED_LABEL.search(before[: label.start()])):
            return True
    if not labelled and _LISTS_IT.search(_REFERENCES.sub(" ", page[:_HEAD])):
        return False
    for m in hits:
        before = page[max(0, m.start() - 120) : m.start()]
        line = before.rsplit("\n", 1)[-1]  # the notes above a title block point to other papers
        whole = line + page[m.start() :].split("\n", 1)[0]
        first = not page[: m.start() - len(line)].strip() and len(whole.split()) <= 12  # a title and its number on the first line
        if _POINTED.search(line) or (_IN_A_SENTENCE.search(line) and not first) or (not line.strip() and _POINTED_ABOVE.search(before)):
            continue
        near = {re.sub(r"[\W_]", "", o.group(0)).casefold() for o in like.finditer(page[max(0, m.start() - 200) : m.end() + 200])}
        if labelled or len(near) < 3:
            return True
    return False


def truly_not_held(paper: object) -> bool:
    """Code's own look at every held document, each kind of it: none is the paper of this name, has its number in its own name or as a drawing's own number, or prints its name at the head of a page. A paper that is only
    mentioned (in a query, a list, another paper) is not held.
    True only after a look that could have found it: a name that names no paper ("none", "the contract"), a part of the contract and a look that failed are
    False. So is a held document that the person may not read: it is "not found", a thing to look at, and nothing more is said."""
    from types import SimpleNamespace

    from . import agentic_rag, applicability, errors
    from .config import settings
    from .db import connect
    from .standard_ids import cited_standards

    if not settings.technical_query_not_held_look_enabled:
        return False  # nothing is said, and the point stays a thing for the engineer to look at
    name = re.sub(r"\b(?:rev(?:ision)?|issue|edition)\b\.?[ ]?\w{1,4}\b", " ", _REV_JOINED.sub(" ", " ".join(str(paper or "").split())[:200]), flags=re.IGNORECASE)

    def words_in(text: str) -> list[str]:
        return [w for w in re.findall(r"[a-z0-9]+", text.casefold()) if (len(w) > 2 or w.isdigit()) and w not in _NO_NAME]

    numbers = {n for n in re.findall(r"(?<![\w-])[A-Za-z0-9]+(?:[-_/][A-Za-z0-9]+)*(?![\w-])", f"{name} {paper}"[:400]) if re.search(r"[A-Za-z]", n) and re.search(r"\d", n) and len(n) > 4}
    title = words_in(re.sub("|".join(map(re.escape, [*cited_standards(name), *numbers])) or r"(?!)", " ", name))
    words = title if len(title) > 1 else words_in(name)  # its title, looked for apart from a number that stands beside it
    if _CONTRACT_PART.search(name) or not words or (len(words) < 2 and not any(n in name for n in numbers)):
        return False

    def flat(text: object) -> str:
        return re.sub(r"[^a-z0-9]", "", str(text or "").casefold())

    try:
        with connect() as conn:
            held = [dict(r) for r in conn.execute("SELECT d.id AS id, d.filename AS filename, c.document_number AS document_number, c.title AS title "
                                                  "FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id").fetchall()]  # fmt: skip
            standards = cited_standards(name)
            if any(applicability.find_standard(held, i) for i in standards):
                return False
            called = {e["id"]: f"{e['filename'] or ''} {e['title'] or ''}".replace("_", " ") for e in held}
            held = [e for e in held if not _ASKS_OF_IT.search(called[e["id"]]) or _ATTACHED.search(called[e["id"]])]
            named = [flat(" ".join(str(e.get(k) or "") for k in ("title", "filename", "document_number"))) for e in held]
            stems = [flat(w[:-1] if len(w) > 3 and w.endswith("s") else w) for w in words]  # "Data Sheets" in a file's name is the "datasheet" of the query
            if any(flat(n) in t for n in numbers for t in named) or any(all(w in t for w in stems) for t in named):
                return False
            # it may stand inside a bound volume. A standard is only looked for by its number: the other standards list it on short lines of their own, and so they do
            # any paper they refer to
            books = [e["id"] for e in held if not cited_standards(str(e["filename"] or "").replace("_", " "))]
            loop = SimpleNamespace(readable=frozenset(books))
            for n in (n for n in numbers if re.search(r"[-_/]", n)):
                own, others = agentic_rag.Loop.pages_numbered(loop, conn, n)
                if any(_may_be_its_own(n, p["text"]) for p in [*own, *others]):
                    return False
            wanted = [(re.findall(r"[A-Za-z0-9]+", n), n, 12, 40) for n in numbers if n not in standards] + ([(stems, None, 2, 4)] if len(title) > 1 and not standards else [])
            for look, number, more, first in wanted:
                rows = conn.execute("SELECT page FROM (SELECT p.document_id AS doc, substr(COALESCE(NULLIF(TRIM(p.text), ''), o.text, ''), 1, ?) AS page FROM pages p LEFT JOIN page_ocr o "
                                    "ON o.document_id = p.document_id AND o.page_no = p.page_no AND o.error IS NULL) WHERE doc IN (SELECT value FROM json_each(?)) AND "
                                    + " AND ".join("replace(replace(page, ' ', ''), '-', '') LIKE ?" for _ in look), (_HEAD, json.dumps(books), *(f"%{w}%" for w in look)))  # fmt: skip
                most = more + len(look)
                for (page,) in rows:
                    lines = [ln for ln in page.splitlines() if ln.strip()][:first]
                    if not _LISTS_IT.search(page) and any(all(w in flat(ln) for w in ([flat(number)] if number else look)) and not _POINTS_TO_IT.search(ln) and len(re.findall(r"[^\W_]+", ln)) <= most
                                                          and (not number or _may_be_its_own(number, page)) for ln in lines):  # fmt: skip
                        return False
            return True
    except Exception as exc:  # noqa: BLE001 - logged by its kind: a look that failed proves nothing, so the point stays a thing to look at
        return errors.fell_back("technical_query_complete: whether a paper is held was not looked at", exc, False)


_SAYING = r"(?:requir|specif|permit|allow|not|stat|indicat|provid|describ|giv|show|defin|modif|cover|list|agre|approv)\w*"
#: The words that open an exception, up to the end of what they say.
EXCEPTION = re.compile(rf"\b(?:except(?:ions?|ed)?|unless|other than|save as|notwithstanding)\b[^.;\n]{{0,160}}|\bwhere (?:noted|{_SAYING} otherwise)\b[^.;\n]{{0,80}}|\bor otherwise {_SAYING}\b[^.;\n]{{0,60}}", re.IGNORECASE)
#: An exception that says itself where its meaning stands: in this paper, in another clause, elsewhere.
_ELSEWHERE = re.compile(rf"\b(?:{_SAYING}|below|above|elsewhere|herein|otherwise)\b", re.IGNORECASE)
_REFERS = re.compile(r"\b(?:paragraphs?|sections?|clauses?|sub-?clauses?|sub-?sections?|para\.?)[ \t]{1,3}(\d{1,2}(?:\.\d{1,3}){1,5})(?![\w%]|[.,]\d)(?!,?[ ](?:of|in|to)[ ](?!this\b|the[ ]present\b|these\b))", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.;:])\s+(?=[A-Z(\d])|\n{2,}")


def sentences_of(text: str) -> list[str]:
    return [" ".join(s.split()) for s in _SENTENCE.split(text or "") if s.strip()]


def exceptions_in(text: str) -> list[tuple[str, str]]:
    """[(the sentence, its exception)] of a source's text."""
    return [(s, m.group(0).strip()) for s in sentences_of(text) for m in [EXCEPTION.search(s)] if m]


def points_elsewhere(exception: str) -> bool:
    """The exception's meaning stands somewhere else ("as required by this standard", "unless otherwise specified"), not in its own words."""
    return bool(_ELSEWHERE.search(exception))


def referred_in(text: str) -> list[str]:
    """The clause numbers this text sends its reader to, each once; not its own headings (a number is taken only behind the word clause or its like)."""
    return list(dict.fromkeys(m.group(1) for m in _REFERS.finditer(text or "")))


#: The words that forbid; what stands beside them is the thing forbidden.
_FORBIDS = re.compile(r"\b(?:shall not be (?:used|permitted|allowed|installed)|shall not|must not|(?:is|are) not (?:allowed|permitted|acceptable)|not (?:allowed|permitted|acceptable)|(?:is|are) prohibited|prohibited)\b", re.IGNORECASE)


def forbidden(said: str, exception: str) -> str:
    """The words of a forbidding sentence before its exception, without the forbidding words; "" when it forbids nothing there."""
    head = said.split(exception, 1)[0]
    if not _FORBIDS.search(head):
        return ""
    return " ".join(_FORBIDS.sub(" ", re.sub(r"^\s*(?:\d{1,3}(?:\.\d{1,3}){0,5}\.?\s+)?", "", head)).split()).strip(" ,;:.")


class Followed:
    """What code looked up for one query: {what: refs found}, and what it could not."""

    def __init__(self) -> None:
        self.done: set[tuple] = set()
        self.found: list[tuple[str, list[str]]] = []
        self.nothing: list[str] = []
        self.over = 0
        self.placed: set[tuple] = set()
        self.pages = 0


def follow_up(run: Any, conn, numbers: list[int], subject: str) -> Followed:
    """Look up the exceptions and the referred clauses of the sources `numbers` (1-based) with the loop's own tools (`agentic_rag.Loop`): the same scope, the
    same store, the same authority label. What it finds is numbered like every other source."""
    out = run.followed
    general = {run.sources[n - 1]["document_id"] for n in numbers if "contract" in str(run.sources[n - 1].get("label") or "").split(":")[0].casefold()}
    lookups: list[tuple[tuple, str, Any]] = []
    for n in numbers:
        source = run.sources[n - 1]
        doc, text = source["document_id"], source["text"]
        for said, exception in exceptions_in(text):
            if points_elsewhere(exception):
                # what the query is about, then the exception's own words: with the clause's sentence in front the clause it means came eighth (23 Dec 2026)
                words = f"{subject} {exception}" if subject else said
                lookups.append((("exception", doc, said[:200]), f'[S{n}] says "{exception[:160]}"', lambda doc=doc, words=words: _search(run, conn, doc, words[:400], GENERAL_HITS if doc in general else HITS)))
                # "X is not allowed, except ...": the clause that means the exception may name only X, so X alone is searched for too: with the query's
                # subject in front that clause came 24th, alone 3rd (24 Dec 2026)
                if doc not in general and (thing := forbidden(said, exception)):
                    lookups.append((("forbidden", doc, said[:200]), f'[S{n}] forbids "{thing[:160]}" with an exception', lambda doc=doc, words=thing: _search(run, conn, doc, words[:400])))
        for clause in referred_in(text):
            if not _read_already(run, doc, clause):
                lookups.append((("clause", doc, clause), f"[S{n}] sends to its clause {clause}", lambda doc=doc, clause=clause: _clause(run, conn, doc, clause)))
    # a technical standard's exceptions first: the contract's general clauses ("notwithstanding", "unless agreed") are nearly the same in every query
    for key, what, look in sorted(lookups, key=lambda one: (one[0][1] in general, one[0][0] == "forbidden")):
        if key in out.done:
            continue
        if len(out.done) >= MOST_LOOKUPS or run._over(run.cancel):
            out.over += 1
            continue
        out.done.add(key)
        refs = look()
        if refs:
            out.found.append((what, refs))
        else:
            out.nothing.append(what)
    from . import errors

    try:
        _pages_before(run, conn, numbers, out)
    except Exception as exc:  # noqa: BLE001 - logged by its kind: what the look-ups above found is never lost for it
        errors.fell_back("technical_query_complete: the pages before were not read", exc, None)
    return out


def _pages_before(run: Any, conn, numbers: list[int], out: Followed) -> None:
    """The end of the page before each source that starts in the second half of something, as a source by itself; a page a source already gives is not given twice."""
    from .technical_query_cited import page_before

    for n in numbers:
        if out.pages >= MOST_PAGES_BEFORE or run._over(run.cancel):
            return
        source = run.sources[n - 1]
        place = (source["document_id"], source.get("page_start"), source["text"][:200])  # two sources of one page may start in two clauses
        if place in out.placed or source["document_id"] not in run.readable:
            continue
        out.placed.add(place)
        found = page_before(conn, source)
        if found is None or any(s["document_id"] == found["document_id"] and " ".join(found["text"].split())[-200:] in " ".join(s["text"].split()) for s in run.sources):
            continue
        if (ref := run.add(conn, found)) is not None:
            out.pages += 1
            out.found.append((f"[S{n}] starts under no clause number of its page, so it may go on from page {found['page_start']}", [ref]))


def _search(run: Any, conn, doc: str, query: str, hits: int = HITS) -> list[str]:
    """The passages of this one paper for an exception: known ones count too, the app may have passed over them."""
    return list(dict.fromkeys(r for h in run._search(query, run.readable & {doc})[:hits] if (r := run.add(conn, h)) is not None))


def _clause(run: Any, conn, doc: str, clause: str) -> list[str]:
    """The clause itself, never only its neighbours."""
    run.tool_clause(conn, {"document_id": doc, "clause": clause})
    return [f"{kind}{n}" for kind, given in (("S", run.sources), ("C", run.context)) for n, s in enumerate(given, 1) if s["document_id"] == doc and _heads(s, clause)]


def _heads(source: dict, clause: str) -> bool:
    return re.search(rf"(?m)^\W{{0,3}}{re.escape(clause)}(?!\d|\.\d)", f"{source.get('locator') or ''}\n{source['text']}") is not None


def _read_already(run: Any, doc: str, clause: str) -> bool:
    return any(s["document_id"] == doc and _heads(s, clause) for s in run.sources)


def told(followed: Followed, points: list[dict], failed: list[str]) -> str:
    """What is added to the challenge; "" when nothing is open."""
    lines = [f"- {what}: read {', '.join(f'[{r}]' for r in refs)} for what that means here." for what, refs in followed.found]
    lines += [f"- {what}: a search of that paper brought nothing. Look for it in other words, or say in the point that it is open." for what in followed.nothing]
    lines += [f"- This look-up did not work, do it again another way: {f}" for f in failed]
    lines += [f"- Still open: {p['point']} ({REASON_WORDS.get(p.get('open_because'), REASON_WORDS[NOT_LOOKED])})" for p in points if not p.get("answered")]
    if followed.over:
        lines.append(f"- {followed.over} more such place(s) in these sources were not looked up: look at those that could change a decision.")
    if not lines:
        return ""
    return "\nCHECKED BY CODE, go through each before you finish again:\n" + "\n".join(lines)


def unfinished(points: list[dict]) -> list[dict]:
    """The open points without an honest end: the search has not found it, or nobody says why."""
    return [p for p in points if not p.get("answered") and p.get("open_because") not in HONEST]


LAST_ROUND = (
    "These points are still open, and nothing says that the contractor has to give them or that the paper is not held. Search each once more in the words the "
    "contract itself would use, and by the clause or document it names. Then call finish again with ALL the points, the answered ones unchanged: a point you now can answer with its sources, each other one with "
    "`open_because`. Do not answer a point without a source:\n"
)
OPEN_HEAD = (
    "WHAT THE LOOK-THROUGH LEFT OPEN (checked by code). An open point is never a reason to invent, and never a reason to leave open what the other sources decide:"
)
OPEN_RULES = {
    CONTRACTOR: "only the contractor can give it: ask for it when the decision waits for it",
    NOT_HELD: "the paper is not held: decide on what the contractor reports of it, and put the comparison in the notes for the engineer",
    NOT_SET: "the papers for it were read and none sets it: say who has to settle it under the contract, never invent a rule",
    NOT_FOUND: "this search did not find it: never write that it does not exist or is not required; when a decision rests on it, say so in the notes for the engineer",
}


def open_text(points: list[dict], followed: Followed) -> str:
    """Told to the one who decides; "" when nothing is open."""
    lines = [f"- {p['point']}: {OPEN_RULES.get(p.get('open_because'), OPEN_RULES[NOT_FOUND])}." 
             for p in points if not p.get("answered") and p.get("open_because") != NO_REPLY]  # fmt: skip
    # without the look-through's own source numbers: the reply numbers its sources again
    lines += [f"- {re.sub(r'^\[S\d+\]', 'a source', what)}, and the look-up of what that means brought nothing: unless a source given here shows it, say in the notes for the engineer that it is open." for what in followed.nothing]
    return "\n".join([OPEN_HEAD, *lines]) if lines else ""
