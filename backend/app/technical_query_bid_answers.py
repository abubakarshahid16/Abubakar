"""COMPANY'S ANSWERS TO THE BIDDERS, for the look-through of a query (score of 23 Dec 2026: a CFC was decided the wrong way because two
answers in the contract's record of clarifications were never handed over: among all documents they stood outside the hits a search
gives, and the look-through did not know that they exist).

Read by code from the held contract documents the person may read: the pages of its record of clarifications, known by the answer
and request labels that stand on them page after page, whatever the file is called; then the entries on the query's subject. Each
request of the query is looked for on its own with its whole wording, and the query's short title alone (its few rare words when it has
none): by code's word count and by the app's own search inside those documents. Entries that stand together on a page support each other. The same entry held in two files is
given once. The caller keeps each one as a source (whole, with COMPANY's answer). Local reading only; nothing is stored or logged here.
"""

from __future__ import annotations

import math
import re
from collections import Counter

#: Entries given for the whole query.
MOST = 14
#: Places that count of the ranking by words and of the search, and the rare words that say a request's subject.
WORD_PLACES, SEARCH_PLACES, RARE_WORDS = 120, 40, 6
#: The most requests of one query looked for on their own.
MOST_REQUESTS = 6
#: A file with this many labelled pages, and this share of its pages, is a record from end to end (a heading is not repeated on each
#: page); in another file a labelled page counts when another one stands within `NEAR` pages.
RECORD_PAGES, RECORD_SHARE, NEAR = 10, 0.1, 2
_K1, _B = 1.2, 0.6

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


def entries(conn, contracts: list[str]) -> list[dict]:
    """The passages standing on a page of a record of clarifications, in the documents' own order; the same one held twice, once
    (`ids`: every stored passage it stands for)."""
    if not contracts:
        return []
    marks = ",".join("?" for _ in contracts)
    titles = {r[0]: " ".join(str(x or "") for x in r[1:]) for r in conn.execute(
        f"SELECT d.id, d.filename, c.title FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id IN ({marks})",
        contracts)}  # fmt: skip
    records = {}
    for doc in contracts:
        pages = [(r[0], r[1] or "") for r in conn.execute("SELECT page_no, text FROM pages WHERE document_id=?", (doc,))]
        if found := record_pages(pages, titles.get(doc, "")):
            records[doc] = found
    if not records:
        return []
    known: dict[str, dict] = {}
    for r in conn.execute(
        f"SELECT id, document_id, page_start, page_end, text FROM chunks WHERE retrievable=1 AND document_id IN ({marks}) ORDER BY document_id, ordinal",
        contracts,
    ):
        text = str(r[4] or "").strip()
        same = re.sub(r"\W+", "", text).casefold()
        if not same or r[2] not in records.get(r[1], ()):
            continue
        entry = known.setdefault(same, {"document_id": r[1], "page_start": r[2], "page_end": r[3], "text": text, "ids": set()})
        entry["ids"].add(r[0])
    return list(known.values())


class _Record:
    """The entries of one query's contract, with the two ways to rank them: by words and by the app's own search."""

    def __init__(self, found: list[dict]) -> None:
        self.found = found
        self.held = [Counter(_words(e["text"])) for e in found]
        self.mean = sum(sum(h.values()) for h in self.held) / max(1, len(found)) or 1.0
        self.having = Counter(t for h in self.held for t in h)
        self.place_of = {i: at for at, e in enumerate(found) for i in e["ids"]}
        self.documents = frozenset(e["document_id"] for e in found)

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
        return [at for _score, at in sorted(scored)[:WORD_PLACES]]

    def by_search(self, asked: str) -> list[int]:
        """The app's own search (meaning and words, then its reranker) inside the record's documents alone."""
        from . import search
        from .technical_query_contracts import WIDE_CANDIDATES

        hits = search.search(asked, limit=SEARCH_PLACES, rerank=True, dense=True, allowed_document_ids=self.documents,
                             candidates=2 * WIDE_CANDIDATES, rerank_candidates=WIDE_CANDIDATES).get("hits") or []  # fmt: skip
        return list(dict.fromkeys(at for h in hits if (at := self.place_of.get(h.get("chunk_id"))) is not None))

    def rare(self, text: str) -> str:
        """The request's few rarest words the record knows, as they were written: its subject without its sentence."""
        from .technical_query_match import WORD, stem

        written = {stem(w): w for w in reversed(WORD.findall(text or ""))}
        ranked = sorted(set(_words(text)), key=lambda t: (-self.weight(t), t))
        return " ".join(written[t] for t in ranked[:RARE_WORDS] if self.weight(t))

    def rankings(self, asked: str) -> list[list[int]]:
        return [self.by_words(asked), self.by_search(asked)] if asked else []

    def best(self, rankings: list[list[int]]) -> list[int]:
        """The entries by their places added up, best first."""
        place: dict[int, float] = {}
        for ranking in rankings:
            for n, at in enumerate(ranking):
                place[at] = place.get(at, 0.0) + 1 / (10 + n)
        page = {at: (self.found[at]["document_id"], self.found[at]["page_start"]) for at in place}
        beside = {at: max((place[o] for o in place if o != at and page[o] == page[at]), default=0.0) for at in place}
        return sorted(place, key=lambda at: (-(place[at] + beside[at] / 4), at))[:MOST]


def nearest(conn, contracts: list[str], title: str, lead: str, requests: list[str]) -> list[dict]:
    """At most `MOST` entries for the query: the best of each request in turn, each entry once. `title` and `lead`: the query's own title
    and lead line, read with every request (an item seldom says its subject)."""
    found = entries(conn, contracts)
    if not found:
        return []
    record = _Record(found)
    asked = [r for r in requests[:MOST_REQUESTS] if r.strip()]
    subject = " ".join((title or record.rare(" ".join(asked))).split())
    short = record.rankings(subject)
    ranked = [record.best([*record.rankings(" ".join(f"{title} {lead} {r}".split())), *short]) for r in asked] or [record.best(short)]
    order = dict.fromkeys(r[n] for n in range(MOST) for r in ranked if n < len(r))
    return [{k: v for k, v in found[at].items() if k != "ids"} for at in list(order)[:MOST]]
