"""THE SOURCES OF A REPLY LOADED FROM A WORD FILE (owner, 24 Dec 2026: "Resolve the missing-source approval problem without bypassing engineering
evidence requirements"). The loaded letter carries no source marks, so code links the passages it rests on, by strict rules:
  * A CLAUSE THE LETTER NAMES belongs to the ONE paper that stands directly beside it, in the plain ways to cite one: "Schedule X (Rev 07) clause
    4.2", "clauses 4.1 and 4.2 of the Schedule X". Any other word between them, a paper that is not held, or a name the app does not know: nothing is linked. It is looked up in that
    paper with the app's own clause finder and taken only when its text is about the same thing; a quantity ("3.2 mm") and a table of changes at the
    front of a standard are no clause. Of several held copies that read differently, the one no other is newer than is suggested; which revision governs is a person's to say.
  * A QUOTATION is taken where it stands word for word on a page of a paper the letter names, or of one already found for the query.
    Where it stands in none of these, it is looked for in every contract paper in use: found there it is a SUGGESTION too, for the letter does not say it is that paper.
  * A PASSAGE the corrected reply cited stays when the letter still names its paper; a passage a person kept for this query always stays.
A CLAUSE FOUND BY ITS NUMBER IS ONLY A SUGGESTION (`suggested`): wording can always mislead a rule, so it counts for nothing until a person looks at
it and presses Keep or Do not use beside it; the approval waits for that and never presses it for them. A missing link is said and holds the approval.
Only papers the person may read. No network, no AI, no text in a log."""

from __future__ import annotations

import json
import re
from typing import Any

from . import document_copies

MAX_SOURCES = 40
#: A longer sentence, or one with more numbers, is a table or a list: nothing is linked from it.
MAX_SENTENCE, MAX_NUMBERS = 2000, 40
_CLAUSE = re.compile(r"(?<![\w.])\d{1,3}(?:\.\d{1,3}){1,6}(?![\w]|\.\d)")
#: A quantity ("3.2 mm", "4.5 bar") is no clause number, in the letter or at the start of a line of the paper.
_UNIT = re.compile(r"\s?(?:(?:milli|centi|kilo)?met(?:re|er)s?|N\s?m|[mckµ]?m[23\u00b2\u00b3]?|inch(?:es)?|in\.|ft|feet|bar[ag]?|psi[ag]?|[kmMG]?Pa|k?g|tons?|tonnes?|[kMG]?[WVAJN]|[kMG]?Hz|k?VA|dB[A]?|ppm|l|lit(?:er|re)s?|h|hrs?|hours?|min(?:utes)?|days?|years?|times|x)(?!\w|\.\w)|\s?[%\u00b0\u00ba\"\u2033]")
_QUOTE = re.compile(r"[\u201c\"]([^\u201c\u201d\"\n]{12,600})[\u201d\"]")
#: A document or equipment number of any family; when it is no held paper, a clause beside it belongs to nothing.
_LIKE_A_NUMBER = re.compile(r"(?<![\w-])[A-Z0-9]{1,8}(?:-[A-Z0-9]{1,8}){1,6}(?![\w-])")
_SCOPE = re.compile(r"\bscope[ _-]{1,2}of[ _-]{1,2}work\b", re.IGNORECASE)
_WORD = r"(?:(?:sub-?)?clauses?|sections?|sub-?sections?|para(?:graph)?s?\.?|items?|(?:sub-?)?articles?)"
_NUMBER_WITH_LETTER = r"\d{1,3}(?:\.\d{1,3}){1,6}(?:\s?\(?[a-z]\))?"
#: "4.1, 4.2 (a) and clause 4.3": one run of clause numbers, all of one paper.
_RUN = re.compile(rf"(?<![\w.]){_NUMBER_WITH_LETTER}(?:\s{{0,2}}(?:,|/|&|\band\b|\bor\b|\bto\b|\bthrough\b){{1,2}}\s{{0,2}}(?:{_WORD}\s{{1,2}})?{_NUMBER_WITH_LETTER}){{0,12}}(?!\w|\.\d)", re.IGNORECASE)
#: ONLY THE PLAIN WAYS TO CITE A CLAUSE ARE READ (free wording can always be built to mislead a rule; what is not read is only not linked):
#: "clause 4.2 of the PAPER" (of, in, under), and "PAPER (Rev 07), clause 4.2". A number of two levels needs the word "clause": alone it can be a quantity.
_POINTS = re.compile(r"\s{0,2},?\s{0,2}(?:of|in|under)\s{1,2}(?:the\s{1,2})?", re.IGNORECASE)
_AFTER = re.compile(r"\s{0,2},?\s{0,2}(?:of|in|under|from|as\s+per|per|to|on)\b|\s{0,2}[(\u2013\u2014-]", re.IGNORECASE)
_BESIDE = re.compile(rf"\s{{0,2}}(?:\(\s?rev(?:ision)?\.?\s?\w{{1,4}}\s?\)|,?\s?rev(?:ision)?\.?\s?\w{{1,4}})?\s{{0,2}}[,:]?\s{{0,2}}(?:{_WORD}\s{{0,2}}(?:no\.?\s{{0,2}})?)?", re.IGNORECASE)
_CLAUSE_WORD = re.compile(rf"\b{_WORD}\s{{0,2}}(?:no\.?\s{{0,2}})?$", re.IGNORECASE)
#: Said of a paper that the clause after it does not belong to; and a contract that is not named as this one.
_SET_APART = re.compile(r"\b(?:in addition to|unlike|without prejudice to|besides|apart from|other than|except(?: for)?|instead of|notwithstanding|contrary to|not (?:in|by|under|from))\s{1,2}(?:the\s{1,2})?$", re.IGNORECASE)
_OTHER_CONTRACT = re.compile(r"\b(?!(?:the|this|our|of|to|in|under|by|a|that|main|said|present|and|or|with|per|from|company|its|for)\b)[\w-]+\s{1,2}(?:sub-?)?contracts?\b|\bsub-?contract|\bagreements?\b|\bpurchase orders?\b|\bcontracts? for\b", re.IGNORECASE)
#: A paper that is told by what it is, not by a name the app knows.
_SOME_PAPER = re.compile(r"\b(?:manual|specification|procedure|drawing|data ?sheet|standard|agreement|order|calculation|report|plan|code|letter|list|bill|document|query|query form|vendor|supplier)s?\b", re.IGNORECASE)
#: Two names with only this between them are one paper; "Schedule X-1", "Schedule X/Y" and "Schedule X of the other contract" are none we know.
_SAME_NAME = re.compile(r"[\s,(/\u2013\u2014-]{0,4}")
_GOES_ON = re.compile(r"[-/]\w|\s{1,2}(?:of|to|for)\s{1,2}(?!(?:the\s{1,2}|this\s{1,2})?contract\b)|\s{0,2}(?:or|and|&|/|,)\s{0,2}(?-i:[A-Z]|\d{1,2})(?!\w|\.\d)"
                      r"|[\s,(]{1,3}(?:part|volume|vol|book|chapter)\b", re.IGNORECASE)
#: "Table 4.2", "Figure 4.2", "Rev. 4.2": a number, but no clause.
_NO_CLAUSE = re.compile(r"\b(?:tables?|fig(?:ure)?s?|notes?|pages?|sheets?|rev(?:ision)?|version|ver)\.?\s{0,2}(?:no\.?\s{0,2})?$", re.IGNORECASE)
#: A wrapped line that opens with a clause number and goes on in small letters ("4.2 of Schedule X as the ...") only speaks of that clause.
_GOES_ON_IN_TEXT = re.compile(r"\.?\s{0,3}(?:[,;)]|[a-z])")
#: The table of changes at the front of a standard repeats clause numbers and their subjects.
_CHANGES = re.compile(r"summary of changes|^\W*(?:modification|addition|deletion|new paragraph|editorial)\s*(?:[:.]|$)", re.IGNORECASE | re.MULTILINE)
#: Words of every contract sentence: two texts that share only these are not about the same thing.
_COMMON = frozenset(re.findall(r"[a-z]+", "shall contractor company clause clauses schedule contract section required requirement requirements which their these those under other where "
                    "there within accordance document documents standard standards design including provided following project works stated reply confirmed "
                    "with that this from have been only also when such must than they were will what each into does more most over upon them"))  # fmt: skip
#: A clause the letter names is linked only when its text shares this many telling words with the paragraph that names it, or with the whole
#: letter when that paragraph is only a line of references.
_SHARED, _SHARED_WITH_ALL, _REFERENCES_ONLY = 3, 5, 3


def _telling(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[a-z]{4,}", (text or "").casefold()) if w not in _COMMON}


class _Papers:
    """The contract papers and standards the person may read."""

    def __init__(self, may_read, letter: str) -> None:
        from . import standard_ids
        from . import technical_query_contracts as TC
        from .aim_review import library as L
        from .db import connect

        with connect() as conn:
            names = {r["id"]: str(r["filename"] or "") for r in conn.execute("SELECT id, filename FROM documents WHERE status='ready'") if may_read(r["id"])}
            ids = document_copies.without_copies(conn, names)  # a new source comes from the file in use
        self.contracts, self.standards = TC.contract_ids(ids), TC.standard_entries(ids)
        self.families = frozenset(f for e in self.standards if (f := standard_ids.company_family(L.identifier_of(e))))
        self._pages: dict[str, list[tuple[int, str]]] = {}
        self._part: dict[Any, tuple[str, ...]] = {}
        self._in_use: list[str] | None = None
        self._copies: dict[str, str] | None = None
        self._named = {d: names[d].upper() for d in self.contracts}
        scopes = tuple(d for d in self.contracts if _SCOPE.search(names[d]) or re.search(r"(?<![A-Z])SOW(?![A-Z])", names[d]))
        numbers = {m.group(0) for m in _LIKE_A_NUMBER.finditer(letter) if re.search(r"\d", m.group(0))}
        told = tuple(d for d in scopes if any(d in self._numbered(n) for n in numbers))  # the letter gives its number too
        self._scopes = told or scopes

    def same_paper(self, document: str) -> frozenset[str]:
        """The copies set aside for this paper: what a person set aside in one of them stays aside."""
        from .db import connect

        if self._copies is None:
            with connect() as conn:
                self._copies = document_copies.aside(conn)
        return frozenset(c for c, kept in self._copies.items() if kept == document)

    def pages(self, document: str) -> list[tuple[int, str]]:
        from . import technical_query_cited as TQC
        from .db import connect

        if document not in self._pages:
            with connect() as conn:
                self._pages[document] = TQC._part_pages(conn, document)
        return self._pages[document]

    def in_use(self) -> list[str]:
        """The held contract papers that no newer held copy replaces."""
        from . import technical_query_revisions as REV
        from .db import connect

        if self._in_use is None:
            with connect() as conn:
                old = REV.older_copies(conn, self.contracts)
            self._in_use = [d for d in self.contracts if d not in old]
        return self._in_use

    def quoted(self, documents, quote: str, add) -> str | None:
        """The first of these papers with the quote word for word on a page, once `add` has taken it as a source."""
        from . import technical_queries as tq

        for document in documents:
            on = next((n for n, words in self.pages(document) if quote in tq._squash(words)), None)
            if on is not None and add(document, on, quote, None):
                return document
        return None

    def _held(self, part: Any) -> tuple[str, ...]:
        from . import technical_query_cited as TQC

        if part not in self._part:
            self._part[part] = tuple(TQC.which(self.contracts, part))
        return self._part[part]

    def _numbered(self, number: str) -> tuple[str, ...]:
        """The contract papers whose file name holds this whole number, never as a piece of a longer one."""
        if len(_flat(number)) < 8:
            return ()
        whole = re.compile(r"(?<![A-Z0-9])" + r"[^A-Z0-9]{1,3}".join(re.escape(p) for p in number.upper().split("-")) + r"(?![A-Z0-9]|-\d)")
        return tuple(d for d, name in self._named.items() if whole.search(name))

    def named_in(self, sentence: str) -> list[tuple[int, int, tuple[str, ...]]]:
        """(start, end, its held copies) of each paper the sentence names; a paper that is not held has none and still is that paper."""
        from . import applicability
        from . import contract_checks as CC
        from . import technical_query_cited as TQC

        spans: list[tuple[int, int, tuple[str, ...]]] = []
        for name in TQC._names_on(sentence, self.families):
            entry = applicability.find_standard(self.standards, name)
            spans += [(m.start(), m.end(), (entry["id"],) if entry else ()) for m in re.finditer(re.escape(name), sentence)]
        labels, n = list(CC._LABEL.finditer(sentence)), 0
        while n < len(labels):  # "Attachment 3 of Schedule X" is one paper
            m, part, end = labels[n], CC.parts(sentence)[n][0], labels[n].end()
            if part[1] is not None and n + 1 < len(labels):
                n, end = n + 1, labels[n + 1].end()
            spans.append((m.start(), end, self._held(part)))
            n += 1
        spans += [(m.start(), m.end(), self._scopes) for m in _SCOPE.finditer(sentence)]
        for m in _LIKE_A_NUMBER.finditer(sentence):
            if re.search(r"\d", m.group(0)) and not any(s < m.end() and m.start() < e for s, e, _d in spans):
                spans.append((m.start(), m.end(), self._numbered(m.group(0))))
        out: list[tuple[int, int, tuple[str, ...]]] = []
        for start, end, docs in sorted(spans):
            if out and _SAME_NAME.fullmatch(sentence, out[-1][1], max(start, out[-1][1])):  # "Schedule X, Attachment 3": both names are of one paper
                start, docs = out[-1][0], tuple(d for d in out.pop()[2] if d in docs)
            out.append((start, end, docs))
        return [(s, e, () if _GOES_ON.match(sentence, e) else d) for s, e, d in out]

    def clauses_in(self, sentence: str) -> tuple[list[tuple[tuple[str, ...], str]], list[str]]:
        """([(the held copies, clause number)] of each clause that stands directly beside its paper, every held paper the sentence names)."""
        if len(sentence) > MAX_SENTENCE:
            return [], []
        papers, out = self.named_in(sentence), []
        if _OTHER_CONTRACT.search(sentence):
            return [], []
        runs, last = list(_RUN.finditer(sentence)), None
        for run in runs if sum(len(_CLAUSE.findall(r.group(0))) for r in runs) <= MAX_NUMBERS else []:
            if any(s < run.end() and run.start() < e for s, e, _d in papers):
                continue  # digits of a paper's own number
            if _NO_CLAUSE.search(sentence, max(0, run.start() - 20), run.start()):
                continue
            numbers, called = list(_CLAUSE.finditer(sentence, run.start(), run.end())), _CLAUSE_WORD.search(sentence, max(0, run.start() - 25), run.start())
            if any(_UNIT.match(sentence, m.end()) or (not called and m.group(0).count(".") < 2) for m in numbers):
                continue  # "1.5 to 3.0 mm", "a factor of 1.5": no clause
            before = [d for s, e, d in papers if e <= run.start() and _BESIDE.fullmatch(sentence, e, run.start()) and not _SET_APART.search(sentence, max(0, s - 40), s)]
            points = _POINTS.match(sentence, run.end())
            after = [d for s, _e, d in papers if points and called and s == points.end()]
            # a paper on both sides, or something after the numbers that could own them: whose clause it is cannot be told
            docs = after[0] if after and not before else before[0] if before and not _AFTER.match(sentence, run.end()) else ()
            if docs:
                out, last = out + [(docs, m.group(0)) for m in numbers], (docs, numbers[-1].group(0), run.end())
            elif (last and not before and not points and sentence[run.start() - 1 : run.start()] == "(" and sentence[run.end() : run.end() + 1] == ")"
                  and all(m.group(0).startswith(last[1] + ".") for m in numbers) and not any(last[2] <= s < run.start() for s, _e, _d in papers)
                  and not _SOME_PAPER.search(sentence, last[2], run.start())):  # fmt: skip
                # "Schedule X, clause 4.2 ranks this (4.2.3) above that (4.2.7)": the parts of the clause named just before, no other paper between
                out += [(last[0], m.group(0)) for m in numbers]
            else:
                last = None
        return list(dict.fromkeys(out)), [d for _s, _e, docs in papers for d in docs]

    def clause(self, document: str, number: str, about: set[str], need: int) -> dict[str, Any] | None:
        """The clause of this number whose text is about the same thing (one file can number its clauses from 1 more than once); None: not there."""
        from . import technical_query_cited as TQC

        pages, best = [(n, t) for n, t in self.pages(document) if number in t], None
        standard = document not in self.contracts
        for _again in range(8):
            if (hit := TQC.find_clause(pages, number)) is None:
                break
            opened = re.search(rf"(?<![\d.]){re.escape(number)}(?![\d])", hit["text"])
            passing = opened and (_UNIT.match(hit["text"], opened.end()) or _GOES_ON_IN_TEXT.match(hit["text"], opened.end()))
            if not passing and not _CHANGES.search(next(t for n, t in pages if n == hit["page"])):
                shared = len(about & _telling(hit["text"]))
                # a standard numbers its clauses once: what stands before the last one is its list of changes
                if best is None or (hit["page"] > best[1]["page"] if standard else shared > best[0]):
                    best = (shared, hit)
            pages = [(n, t) for n, t in pages if n != hit["page"]]
        return best[1] if best and best[0] >= need else None

    def same_in_all(self, documents: tuple[str, ...], number: str, about: set[str], need: int) -> tuple[str, dict[str, Any]] | None:
        """(a held copy, its clause); None when copies that could each be in use read differently. Never the copy the app itself calls an older
        revision when another is there: that one can be the only one a person confirmed, and the approval must ask for the paper in use."""
        from . import technical_queries as tq
        from . import technical_query_revisions as REV
        from .db import connect

        with connect() as conn:
            standing = REV.standings(conn, documents) if len(documents) > 1 else {}
        in_use = [d for d in documents if standing.get(d) != REV.OLDER] or list(documents)
        hits = [(d, self.clause(d, number, about, need)) for d in in_use]
        if not hits or any(h is None for _d, h in hits) or len({tq._squash(h["text"]).casefold() for _d, h in hits}) != 1:
            return None
        with connect() as conn:
            return min(hits, key=lambda one: tq._source_supersession(conn, one[0]) != "current")


def _runs(text: str) -> set[tuple[str, ...]]:
    """Every six words in a row: two passages that share one overlap."""
    words = re.findall(r"\w+", text.casefold())
    return {tuple(words[i : i + 6]) for i in range(len(words) - 5)}


def _flat(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def _cited(raw: str | None) -> list[str]:
    try:
        return [c["evidence_id"] for c in json.loads(raw or "[]") if isinstance(c, dict) and c.get("evidence_id")]
    except ValueError:
        return []


def suggested_in(raw: str | None) -> set[str]:
    """The evidence ids a stored citation list marks as only suggested."""
    try:
        return {c["evidence_id"] for c in json.loads(raw or "[]") if isinstance(c, dict) and c.get("suggested") and c.get("evidence_id")}
    except ValueError:
        return set()


def sources_for(item: dict[str, Any], answer: str, *, user_id: str | None, visible: tuple[Any, ...], may_read) -> list[dict[str, Any]]:
    """The citations of a loaded letter, by the rules of this module's head."""
    from . import evidence_authority as EA
    from . import technical_queries as tq
    from .technical_query_auto import _found_in, key, working
    from .technical_query_clause_exists import _SENTENCE

    papers, wording = _Papers(may_read, answer), key(working(item)[0]) or "word-import"
    usable = ("proposed", "verified")
    solid = [r for r in item.get("evidence") or [] if r["evidence_state"] in usable and may_read(r["document_id"]) and r["supersession_state"] != "superseded"
             and r.get("authority") in (EA.CONTRACT, EA.STANDARD, EA.COMPANY_APPROVED, EA.GUIDANCE)]  # fmt: skip
    chosen: list[str] = []
    by_number: set[str] = set()

    def add(document: str, page: int, quote: str, locator: str | None) -> bool:
        said = tq._squash(quote)
        here = [r for r in item["evidence"] if r["document_id"] == document and (r["page_start"] or 0) <= page <= (r["page_end"] or 0)]
        same = papers.same_paper(document)
        twin = [r for r in item["evidence"] if r["document_id"] in same and (r["page_start"] or 0) - 1 <= page <= (r["page_end"] or 0) + 1]
        held = next((r["id"] for r in [*here, *(t for t in twin if may_read(t["document_id"]))] if r["evidence_state"] in usable and r["supersession_state"] != "superseded" and said[:120] in tq._squash(r["exact_quote"])), None)
        aside = [tq._squash(r["exact_quote"]) for r in [*here, *twin] if r["evidence_state"] not in usable]
        if held is None and any(said[:120] in a or a in said or _runs(a) & _runs(said) for a in aside if a):  # a person set this passage, or a part of it, aside: it stays so
            return False
        if held is None:
            before = {r["id"] for r in item["evidence"]}
            try:
                now = tq.add_evidence(item["id"], document, quote, page, page, locator, frozenset({document}), *visible, user_id, found_for=wording)
            except ValueError:  # its words do not stand on that page as they were read: no source
                return False
            item["evidence"] = (now or item)["evidence"]
            held = next((r["id"] for r in item["evidence"] if r["id"] not in before), None)
        if held:
            chosen.append(held)
        return bool(held)

    named: list[str] = []
    for line in answer.split("\n"):
        about, need = _telling(line), _SHARED
        if len(about) <= _REFERENCES_ONLY:
            about, need = _telling(answer), _SHARED_WITH_ALL
        for sentence in _SENTENCE.split(line):
            clauses, mentioned = papers.clauses_in(sentence)
            named += mentioned
            for documents, number in clauses:
                if found := papers.same_in_all(documents, number, about, need):
                    document, hit = found
                    if add(document, hit["page"], hit["text"], hit["heading"][:200]):
                        by_number.add(chosen[-1])
    for quote in dict.fromkeys(" ".join(m.group(1).split()) for m in _QUOTE.finditer(answer)):
        if len(quote.split()) < 3:
            continue
        if held := next((r["id"] for r in solid if _found_in(quote, r["exact_quote"])), None):
            chosen.append(held)
        elif len(quote.split()) >= 4 or "/" in quote:
            near = dict.fromkeys([*named, *(r["document_id"] for r in solid)])
            if papers.quoted(near, quote, add) is None and papers.quoted([d for d in papers.in_use() if d not in near], quote, add):
                by_number.add(chosen[-1])
    before = set(_cited((item.get("drafts") or [{}])[-1].get("citations_json")))
    for draft in item.get("drafts") or []:  # found by its number for an earlier version and still not answered: it stays a suggestion
        by_number |= suggested_in(draft.get("citations_json"))
    chosen += [r["id"] for r in solid if r["evidence_state"] == "verified" or (r["id"] in before and r["document_id"] in named)]
    by_id = {r["id"]: r for r in item.get("evidence") or []}
    out = []
    for n, r in enumerate([by_id[i] for i in dict.fromkeys(chosen) if i in by_id and may_read(by_id[i]["document_id"])][:MAX_SOURCES], start=1):
        first = r.get("quote_page_start") or r["page_start"]
        last = r.get("quote_page_end") or r.get("page_end") or first
        suggested = r["id"] in by_number and r["evidence_state"] != "verified"
        out.append({"label": f"S{n}", "evidence_id": r["id"], "document_id": r["document_id"], "page": first, "page_end": last,
                    "pages": tq.pages_words(first, last), "exact_quote": r["exact_quote"],
                    **({"suggested": True} if suggested else {}),
                    **({"evidence_kind": r["evidence_kind"], "ai_reading": True} if r.get("evidence_kind") else {})})  # fmt: skip
    return out
