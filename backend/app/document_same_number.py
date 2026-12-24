"""WHY SEVERAL PAPERS CARRY ONE NUMBER (owner, 24 Dec 2026): a person should see only the numbers that need a choice.

`relation` says what the papers of one number are to each other:
  same_text  the same words in every file (a paper loaded twice, an e-mail's copy)
  word_pdf   a Word file and the PDF made from it (nearly every word of the Word file stands in the PDF, and every value of it, after the
             same word)
  near_text  the same paper word for word but for the name of an office or of a contact (the words are named)
  attachment one paper and the attachments its file names say belong to it
  editions   papers with different printed issue dates: told apart (which one governs is the edition rule's business, never this list's)
  revisions  papers with different revisions that nobody has linked: a person says which one replaces which
  look       anything else: a person has to look, and `why` says at what
Papers that print different revisions, or different dates, are never folded as copies, and neither is a scan with next to no words.
Copies are folded first, so two editions that were each loaded twice are still two editions. Nothing is stored, linked or marked as
replaced here. Pure, except `words`, which reads the pages' text of the papers asked for.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter

from .word_fold import fold_compat

#: The relations a person must act on.
OPEN = ("revisions", "look")
WORDS = {
    "same_text": "Same text in each file",
    "word_pdf": "Word and PDF of the same paper",
    "near_text": "Same paper, only a few words differ",
    "attachment": "The paper and its attachments",
    "editions": "Different editions of the same paper",
    "revisions": "Different revisions, not linked yet",
    "look": "Needs a look",
}
#: Said of a number whose papers are linked, one of them current: nobody has to act.
LINKED = "Different revisions, linked: one is marked as current"
#: Every paper of the number was replaced, by a paper with another number or one the reader may not open: none here is current.
REPLACED = "Linked: replaced by another paper"
#: Checked on the live library's queries, 24 Dec 2026: a Word file and its own PDF share 95% or more of the Word file's words; a pair
#: under that had words changed or a reply added.
_IN_PDF = 0.95
_NEAR_SIZE = 0.65
#: Two editions of one paper share at least this much of the shorter one's words; less is another paper under the same number.
_SAME_PAPER = 0.3
#: The id a digital signature prints on the page: never a word of the paper.
_SIGNATURE_ID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.I)
_NOT_PLAIN = re.compile(r"[^\x00-\x7f]+")
_ATTACHMENT = re.compile(r"(?<![a-z])attachments?(?![a-z])", re.I)

#: A sign or a comparison belongs to its value: "-29" is not "29", and "at most 40" is not "at least 40".
_SIGNS = ((re.compile(r"(?<![^\s(\[=:])[-\u2212\u2013](?=\d)"), " signminus "), (re.compile(r"\u2264|<="), " signatmost "),
          (re.compile(r"\u2265|>="), " signatleast "), (re.compile("<"), " signless "), (re.compile(">"), " signmore "),
          (re.compile("\u00b1"), " signplusminus "))  # fmt: skip
#: The office a standard's waivers go to was renamed between two prints of the same edition, and a cover names another contact: the only
#: words two copies may differ by.
_OFFICE = frozenset(["coordinator", "manager", "chairman"])
_COVER_WORDS = 200
_MOST_CHANGES = 6
#: A word that turns a requirement round or changes its strength: two papers that differ by one are not the same paper.
_WEIGHTY = frozenset(["no", "not", "nor", "non", "never", "none", "neither", "without", "except", "unless", "only", "excluding", "including", "shall", "should", "may", "must", "will", "can", "cannot", "minimum", "maximum", "min", "max", "above", "below",
                      "signminus", "signatmost", "signatleast", "signless", "signmore", "signplusminus"])
#: Fewer words a page than this (a scan with a date line) say nothing about what the pages hold.
_MIN_PER_PAGE = 15

_CACHE: dict[str, tuple[str | None, dict]] = {}


def paper(tokens, pages: int = 1, heads=()) -> dict:
    """What `relation` compares, from a paper's words in order, its number of pages, and the words of the lines every page repeats (a PDF
    prints a page head the Word file's text does not have)."""
    tokens = tuple(tokens)
    values = tuple(w for w in tokens if re.search(r"\d", w))
    enough = len(tokens) >= _MIN_PER_PAGE * max(1, pages)
    return {"tokens": tokens, "words": Counter(tokens), "body": Counter(tokens) - Counter(heads), "values": values, "enough": enough,
            "print": hashlib.sha256(" ".join(tokens).encode()).hexdigest() if tokens else ""}  # fmt: skip


def _lines(text: str | None) -> list[tuple[str, ...]]:
    """The words of each line of a page, written one way ("\u00bd" and "1/2", a bold and a plain digit), signs kept as words."""
    raw = _SIGNATURE_ID.sub(" ", text or "")
    for sign, name in _SIGNS:
        raw = sign.sub(name, raw)
    raw = _NOT_PLAIN.sub(lambda m: fold_compat(m.group()), raw).casefold()
    return [found for ln in raw.splitlines() if (found := tuple(re.findall(r"[^\W_]+", ln)))]


def words(conn, document_id: str, stamp: str | None) -> dict:
    """`paper` of a stored document; its pages are read once per reading of it."""
    held = _CACHE.get(document_id)
    if held is None or held[0] != stamp:
        pages = [_lines(r[0]) for r in conn.execute("SELECT text FROM pages WHERE document_id = ? ORDER BY page_no", (document_id,))]
        on = Counter(line for page in pages for line in set(page))
        found = [w for page in pages for line in page for w in line]
        heads = [w for page in pages for line in page if on[line] > 1 for w in line]
        held = (stamp, paper(found, len(pages), heads))
        _CACHE[document_id] = held
    return held[1]


def _same_issue(a: dict, b: dict) -> bool:
    """Neither the revision nor the date the two print says they are different issues."""
    return all(not (a[f] and b[f]) or str(a[f]).strip().casefold() == str(b[f]).strip().casefold() for f in ("revision", "date"))


def _in_order(some: tuple, all_of: tuple) -> bool:
    """Every one of `some` stands in `all_of`, as often and in the same order (a PDF adds page numbers and stamps between them)."""
    rest = iter(all_of)
    return all(any(x == y for y in rest) for x in some)


def _word_pdf(a: dict, b: dict) -> bool:
    kinds = {a["ext"], b["ext"]}
    if not (kinds & {"doc", "docx"} and "pdf" in kinds):
        return False
    word, pdf = (a, b) if a["ext"] != "pdf" else (b, a)
    n_word, n_pdf = sum(word["words"].values()), sum(pdf["words"].values())
    both = sum((word["words"] & pdf["words"]).values())
    if set(word["words"]) - set(pdf["words"]) or not _in_order(word["values"], pdf["values"]):
        return False
    if any(word["body"][w] != pdf["body"][w] for w in _WEIGHTY):
        return False
    return bool(n_word) and both / n_word >= _IN_PDF and both / max(n_word, n_pdf) >= _NEAR_SIZE


def _few_words(a: dict, b: dict) -> list[str] | None:
    """The words by which two papers differ, when word for word they are the same but for the name of an office, or of the contact on the
    cover; else None. No list of words that change a meaning ("open", "closed") could be complete, so any other difference is for a
    person."""
    x, y = a["tokens"], b["tokens"]
    if not x or len(x) != len(y):
        return None
    at = [i for i, (v, w) in enumerate(zip(x, y, strict=True)) if v != w]
    if not at or len(at) > _MOST_CHANGES:
        return None
    if not all({x[i], y[i]} <= _OFFICE or (0 < i < _COVER_WORDS and x[i - 1] == "contact" and not re.search(r"\d", x[i] + y[i])) for i in at):
        return None
    return sorted({w for i in at for w in (x[i], y[i])})


def relation(papers: list[dict]) -> tuple[str, str]:
    """(relation, why) of papers (`paper`, with "ext", "revision", "date" and "name") that carry one number."""
    main = [p for p in papers if not _ATTACHMENT.search(p.get("name") or "")]
    attached = bool(main) and len(main) < len(papers)
    papers = main or papers
    differ: set[str] = set()
    kept: list[dict] = []
    seen: set[str] = set()
    for p in papers:
        for k in kept:
            if not (p["enough"] and k["enough"] and _same_issue(p, k)):
                continue
            if p["print"] == k["print"]:
                seen.add("same_text")
            elif _word_pdf(p, k):
                seen.add("word_pdf")
            elif (few := _few_words(p, k)) is not None:
                seen.add("near_text")
                differ |= set(few)
            else:
                continue
            # a copy that prints nothing takes the revision and date of its twin: it never joins two issues into one
            for f in ("revision", "date"):
                k[f] = k[f] or p[f]
            break
        else:
            kept.append(dict(p))
    if len(kept) == 1:
        how = next((h for h in ("near_text", "word_pdf", "same_text") if h in seen), "attachment" if attached else "same_text")
        words = WORDS[how] + (f": {', '.join(sorted(differ)[:6])}" if how == "near_text" and differ else "")
        return how, words + (", with attachments" if attached and how != "attachment" else "")

    def apart(field: str) -> bool:
        values = [str(p[field] or "").strip().casefold() for p in kept]
        return all(values) and len(set(values)) == len(values)

    if apart("revision"):
        return "revisions", WORDS["revisions"]
    def alike(a: dict, b: dict) -> bool:
        return not (a["enough"] and b["enough"]) or sum((a["words"] & b["words"]).values()) >= _SAME_PAPER * min(len(a["tokens"]), len(b["tokens"]))

    if apart("date") and all(alike(a, b) for i, a in enumerate(kept) for b in kept[i + 1 :]):
        return "editions", f"{WORDS['editions']}: {', '.join(sorted(str(p['date']) for p in kept))}"
    if any(not p["enough"] for p in kept):
        return "look", "One of the files has too little text to compare"
    return "look", "Same number, but the text is different and no revision or date tells them apart"
