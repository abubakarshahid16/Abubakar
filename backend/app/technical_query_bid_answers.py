"""COMPANY'S ANSWERS TO THE BIDDERS, for the look-through of a query (score of 23 Dec 2026: a CFC was decided the wrong way because two
answers in the contract's record of clarifications were never handed over: among all documents they stood outside the hits a search
gives, and the look-through did not know that they exist).

Read by code from the held contract documents the person may read: the pages of its record of clarifications, known by the answer
and request labels that stand on them page after page, whatever the file is called; then the entries on the query's subject. Each
request of the query is looked for on its own with its whole wording, and the query's short title alone (its few rare words when it has
none): the entries its words choose are then read by the reranker, once for each wording (the app's own search was measured beside it on
the real contract: it brings other pages of the same files and pushed the right entries down). Entries that stand together on a page support each other. The same entry held in two files is
given once. The caller keeps each one as a source (whole, with COMPANY's answer). Local reading only; nothing is stored or logged here.
"""

from __future__ import annotations

import math
import re
from collections import Counter

#: Entries given for the whole query.
MOST = 14
#: Entries the words choose for one request, how much of each the reranker reads, and the rare words that say a request's subject.
POOL, READ_CHARS, RARE_WORDS = 120, 2000, 6
#: The most requests of one query looked for on their own.
MOST_REQUESTS = 6
#: A file with this many labelled pages, and this share of its pages, is a record from end to end (a heading is not repeated on each
#: page); in another file a labelled page counts when another one stands within `NEAR` pages.
RECORD_PAGES, RECORD_SHARE, NEAR = 10, 0.1, 2
_K1, _B = 1.2, 0.6
#: {(database, document): (its pages' count and last row, its title), its pages of a record}: most papers hold none, and reading them all
#: again took over ten seconds a query (26 Dec 2026). A paper read in anew has other rows, so it is looked at again.
_SEEN: dict[tuple[str, str], tuple[tuple, set[int]]] = {}

HEAD = (
    "COMPANY'S ANSWERS TO THE BIDDERS NEAREST THIS SUBJECT (chosen by code from the contract's record of clarifications): {refs}. Read each "
    "one to its answer. An answer on the same item or the same question is COMPANY's decision for this contract: name it in the sources "
    "of that point, and say so when it changes what a clause alone would say. Leave out those about something else. They are not all the "
    "answers: search the record again in other words when a point is still open."
)


def _words(text: str) -> list[str]:
    from .technical_query_match import MIN_TERM_LEN, STOP, WORD, stem

    return [stem(w) for w in WORD.findall(text or "")
            if w.casefold() not in STOP and (len(w) >= MIN_TERM_LEN or any(c.isdigit() for c in w))]  # fmt: skip


def record_pages(pages: list[tuple[int, str]], title: str) -> set[int]:
    """The pages of one document that belong to a record of clarifications (labels of an answer and of a request, page after page)."""
    from .technical_query_entries import is_labelled, is_record

    labelled = {no for no, text in pages if is_labelled(text)}
    if len(labelled) >= RECORD_PAGES and len(labelled) >= RECORD_SHARE * len(pages):
        return {no for no, _text in pages}
    return {no for no, text in pages if no in labelled
            and (is_record(title, text) or any(no + d in labelled for d in range(-NEAR, NEAR + 1) if d))}  # fmt: skip


def page_texts(conn, document_id: str, first: int = 1, last: int = 99_999) -> list[tuple[int, str]]:
    """The pages of a paper in order; a scanned page (its own text is thin) with the words recognised on its picture."""
    rows = conn.execute("SELECT p.page_no AS n, COALESCE(p.text, '') AS t, COALESCE(o.text, '') AS seen FROM pages p LEFT JOIN page_ocr o ON o.document_id = p.document_id "
                        "AND o.page_no = p.page_no AND o.error IS NULL WHERE p.document_id = ? AND p.page_no BETWEEN ? AND ? ORDER BY p.page_no", (document_id, first, last))  # fmt: skip
    return [(n, t if len(t.strip()) >= len(seen.strip()) // 2 else seen) for n, t, seen in rows]


def records_of(conn, contracts: list[str]) -> dict[str, tuple[tuple, set[int]]]:
    """{document: (its stamp, its pages that belong to a record of clarifications)} of the contracts that hold one."""
    if not contracts:
        return {}
    marks = ",".join("?" for _ in contracts)
    titles = {r[0]: " ".join(str(x or "") for x in r[1:]) for r in conn.execute(
        f"SELECT d.id, d.filename, c.title FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id IN ({marks})",
        contracts)}  # fmt: skip
    base = str(conn.execute("PRAGMA database_list").fetchone()[2])
    stamps = {r[0]: (r[1], r[2]) for r in conn.execute(
        f"SELECT document_id, COUNT(*), MAX(rowid) FROM pages WHERE document_id IN ({marks}) GROUP BY document_id", contracts)}  # fmt: skip
    records = {}
    for doc in contracts:
        now = (stamps.get(doc), titles.get(doc, ""))
        known_as, found = _SEEN.get((base, doc), (None, set()))
        if known_as != now:
            found = record_pages(page_texts(conn, doc), titles.get(doc, ""))
            _SEEN[base, doc] = (now, found)
        if found:
            records[doc] = (now, found)
    return records


def entries(conn, contracts: list[str]) -> list[dict]:
    """The passages standing on a page of a record of clarifications, in the documents' own order; the same one held twice, once."""
    records = records_of(conn, contracts)
    if not records:
        return []
    marks = ",".join("?" for _ in records)  # their passages only: all contracts hold half a million (timed 28 Dec 2026: 7.7 s, now 0.4 s)
    known: dict[str, dict] = {}
    for r in conn.execute(
        f"SELECT document_id, page_start, page_end, text FROM chunks WHERE retrievable IN (1, 2) AND document_id IN ({marks}) ORDER BY document_id, ordinal",
        list(records),
    ):
        text = str(r[3] or "").strip()
        same = re.sub(r"\W+", "", text).casefold()
        if not same or r[1] not in records[r[0]][1]:
            continue
        known.setdefault(same, {"document_id": r[0], "page_start": r[1], "page_end": r[2], "text": text})
    return list(known.values())


class Record:
    """The entries of one query's contract, with the two ways to rank them: by words and by the reranker."""

    def __init__(self, found: list[dict]) -> None:
        self.found = found
        self.held = [Counter(_words(e["text"])) for e in found]
        self.mean = sum(sum(h.values()) for h in self.held) / max(1, len(found)) or 1.0
        self.having = Counter(t for h in self.held for t in h)
        self.read: dict[str, dict[int, float]] = {}

    def weight(self, term: str) -> float:
        """A rare word counts more; a word no entry holds counts nothing."""
        n = self.having.get(term, 0)
        return math.log(1 + (len(self.found) - n + 0.5) / (n + 0.5)) if n else 0.0

    def by_words(self, asked: str) -> list[int]:
        """Best first: the asked words an entry holds; a long entry gains nothing by its length."""
        weights = {t: self.weight(t) for t in set(_words(asked))}
        scored = []
        for at, h in enumerate(self.held):
            size = _K1 * (1 - _B + _B * sum(h.values()) / self.mean)
            score = sum(w * h[t] * (_K1 + 1) / (h[t] + size) for t, w in weights.items() if h[t])
            if score > 0:
                scored.append((-score, at))
        return [at for _score, at in sorted(scored)[:POOL]]

    def by_reading(self, asked: str, pool: list[int]) -> list[int]:
        """The pool as the reranker orders it for this wording; [] when the reranker is not there (the words' order stands). An entry is
        read once for a wording: the title is asked beside every request."""
        from . import reranker

        known = self.read.setdefault(asked, {})
        new = [at for at in pool if at not in known]
        known.update({int(at): score for at, score in reranker.rerank(asked, [(str(at), self.found[at]["text"][:READ_CHARS]) for at in new])})
        return sorted((at for at in pool if at in known), key=lambda at: (-known[at], at))

    def found_for(self, questions: list[str], each: int, most: int) -> list[dict]:
        """The `each` nearest entries of each question by its words, in turn, each once and at most `most`."""
        ranked = [self.by_words(q)[:each] for q in questions if q.strip()]
        return [self.found[at] for at in list(dict.fromkeys(r[n] for n in range(each) for r in ranked if n < len(r)))[:most]]

    def rare(self, text: str) -> str:
        """The request's few rarest words the record knows, as they were written: its subject without its sentence."""
        from .technical_query_match import WORD, stem

        written = {stem(w): w for w in reversed(WORD.findall(text or ""))}
        ranked = sorted(set(_words(text)), key=lambda t: (-self.weight(t), t))
        return " ".join(written[t] for t in ranked[:RARE_WORDS] if self.weight(t))

    def best(self, wordings: list[str]) -> list[int]:
        """The entries nearest one request in its wordings, by their places added up, best first."""
        place: Counter[int] = Counter()

        def add(ranking: list[int]) -> None:
            for n, at in enumerate(ranking):
                place[at] += 1 / (10 + n)

        for asked in wordings:
            add(self.by_words(asked))
        pool = sorted(place, key=lambda at: (-place[at], at))[:POOL]
        for asked in wordings:
            add(self.by_reading(asked, pool))
        page = {at: (self.found[at]["document_id"], self.found[at]["page_start"]) for at in place}
        beside = {at: max((place[o] for o in place if o != at and page[o] == page[at]), default=0.0) for at in place}
        return sorted(place, key=lambda at: (-(place[at] + beside[at] / 4), at))[:MOST]


def nearest(conn, contracts: list[str], title: str, lead: str, requests: list[str], most: int = MOST) -> list[dict]:
    """At most `most` entries for the query: the best of each request in turn, each entry once. `title` and `lead`: the query's own title
    and lead line, read with every request (an item seldom says its subject)."""
    found = entries(conn, contracts)
    if not found:
        return []
    record = Record(found)
    asked = [r for r in requests[:MOST_REQUESTS] if r.strip()]
    subject = " ".join((title or record.rare(" ".join(asked))).split())
    wordings = [dict.fromkeys((" ".join(f"{title} {lead} {r}".split()), subject)) for r in asked] or [[subject]]
    ranked = [record.best([w for w in both if w]) for both in wordings]
    order = dict.fromkeys(r[n] for n in range(MOST) for r in ranked if n < len(r))
    return [found[at] for at in list(order)[:most]]
