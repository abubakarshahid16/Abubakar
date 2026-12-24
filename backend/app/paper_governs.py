"""WHAT A PAPER GOVERNS, WHAT IT LEAVES OUT, ITS TABLES, AND WHICH PAPER RULES A KIND OF REQUEST (24 Dec 2026).

`paper_covers` gives one scope line per paper. Choosing the right standard for a question needs more of it as facts:

  governs   the items its scope clause names, in the paper's own words ("centrifugal pumps")
  excludes  what the scope leaves out, with the numbers the same words point to ("submersible pumps", ABCD-007)
  tables    the titles of its tables with their pages: a limit or a selection often stands only there
  procedures_for(request)   the plan or procedure for a kind of request (a deviation, an interface, a clarification ...)

The rules of `paper_covers` hold here too: it only HELPS to choose (a missing value never hides a paper), every value has its page, a value
code is not sure of is `guessed`, a caller hears only of papers it may open, and nothing here says which edition governs. Read by code from
the stored words in the same step as the scope line; no model, no request.
"""

from __future__ import annotations

import json
import re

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
_NOT = re.compile(
    r"\b(?:(?:does|do|shall|is|are|will) not (?:apply|applicable|cover(?:ed)?|include(?:d)?|address(?:ed)?|intended|required|extend)|not (?:applicable|covered|included)|"
    r"exclud(?:e|es|ed|ing)|exclusions?|except(?:ing)?(?: for)?|other than|outside the scope)\b", re.I)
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
#: "Facility Operators with the requirements for ...": whom it tells, before what it is about.
_TO_WHOM = re.compile(r"^.{0,60}?\bwith\s+(?=(?:\w+\s+){0,4}(?:requirements?|guid(?:elines?|ance)|instructions?|rules?)\b)", re.I)
#: No item: a condition, or the paper speaking of itself.
_NO_ITEM = re.compile(
    r"^(?:(?:as|where|when|if|to|that|unless|by|in|under|herein|otherwise|only)\b|but not limited\b|including\b|of the requirements\b|"
    r"(?:by|from|in|of|to)?\s*(?:the scope of )?(?:this|the) (?:\w+ )?(?:standard|procedure|document|specification|directive|guideline|scope|section|sharing)\s*$|(?:the )?following$)", re.I)


def _sentences(clause: str) -> list[str]:
    """The sentences and numbered points of a clause; a point of a list is one of its own."""
    text = re.sub(r"\s+", " ", clause).strip()
    parts = re.split(r"(?<=[.;:?])\s+(?=(?:[A-Z\u201c\"(\u2022\u25aa\uf0b7\uf0a7\u25cf]|\d{1,2}[.)\s]|[a-z][.)]\s|[ivx]{1,4}[.)]\s))|\s+(?=[\u2022\u25aa\uf0b7\uf0a7\u25cf]\s*)", text)
    out: list[str] = []
    for p in parts:
        p = p.strip()
        if out and re.fullmatch(r"(?:\d{1,2}(?:\.\d{1,2}){0,3}\.?|[a-z][.)]|[ivx]{1,4}[.)])", out[-1], re.I):
            out[-1] += " " + p
        elif p:
            out.append(p)
    return out


def scope_clause(lines: list[str], at: int, after: list[str] = ()) -> str:
    """The words of the scope clause whose heading is line `at` of a page, on into the next page's lines `after`, up to the next heading."""
    out: list[str] = []
    for ln in [*lines[at + 1 :], *after]:
        plain = re.sub(r"\s*:$", "", ln)
        if _NEXT.match(plain) or (_NEW_PART.match(plain) and not re.search(r"\b(?:scope|purpose|applicability)\b", plain, re.I) and len(plain.split()) <= 9):
            break
        if re.fullmatch(r"(?:\d{1,2}(?:\.0)?\.?\s+)?(?:SCOPE|PURPOSE|APPLICABILITY)", plain, re.I):
            continue
        out.append(ln)
        if sum(map(len, out)) > CLAUSE_CHARS:
            break
    while out and re.fullmatch(r"\d{1,2}(?:\.0?)?", out[-1]):  # the number of the next heading, printed on a line of its own
        out.pop()
    return "\n".join(out)[:CLAUSE_CHARS]


def _shape(point: str) -> str:
    """The kind of mark a point begins with: a bullet, "a)", "iv." or a number with so many parts."""
    m = _ITEM_NO.match(point)
    mark = m[0].strip().rstrip(".)").lower() if m else ""
    return str(mark.count(".") + 1) if mark[:1].isdigit() else "letter" if mark.isalpha() else mark


def _item(words: str) -> str | None:
    words = re.sub(r"^(?:the following|following)\b[^:]*:\s*", "", words.strip(), flags=re.I)
    words = re.sub(r"(?<=[.;]) \d{1,2}$", "", words).strip(" .;:,\u2212-")
    words = re.sub(r"^(?:\d{1,2}(?:\.\d{1,2}){1,3}\s+)?(?:this|the) \w+ (?:does|shall) not (?:apply to|cover|include|address)\s+", "", words, flags=re.I)
    if _NO_ITEM.match(words) or re.search(r"\b(?:which|that|the|of|and|or)$", words) or not 3 <= len(words) or len(re.findall(r"[A-Za-z]", words)) < 3:
        return None
    return words if len(words) <= ITEM_CHARS else words[:ITEM_CHARS].rsplit(" ", 1)[0] + " ..."


def _numbers_in(text: str, short: frozenset[str] = frozenset()) -> list[str]:
    """The standards a text names; `short`: the words of the short company numbers to read too (`paper_covers.families`)."""
    names = [m[0] for m in standard_ids.find_citations(text)]
    if short:
        names += re.findall(rf"(?<![\w-])(?:{'|'.join(sorted(short))}) ?- ?\d{{1,4}}(?![\w-]|\.\d|/\d)", text)
    return list({number_key(n): " ".join(n.split()) for n in names}.values())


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
        if listing and point:
            shape = shape or mark
            if mark != shape:
                listing = None
        said = _NOT.search(s)
        if said:
            before, rest = s[: said.start()].strip(" ,("), s[said.end() :]
            item = _item(rest) if len(rest.split()) > 1 else _item(before)
            if re.search(r"\b(?:is|are) not\b", said[0], re.I) and len(before.split()) >= 2:
                item = _item(before)  # "Buried pipes are not covered by this standard"
            if rest.rstrip().endswith(":") and re.search(r"following|:\s*$", rest) and len(rest.split()) <= 6:
                listing, shape, item = "excludes", None, None
            elif item:
                excludes.append({"item": re.sub(r"^(?:to|from|by|for|are|is)\s+(?:this (?:\w+) (?:are|is)\s+)?", "", item, flags=re.I), "see": _numbers_in(rest, short)})
                listing = None
            s = before
            if not _COVERS.search(s + " "):
                continue
        elif point and listing and not re.search(r"\bthis (?:standard|procedure|document|specification|directive)\b", s, re.I):
            item = _item(s)
            if item and listing == "excludes":
                excludes.append({"item": item, "see": _numbers_in(s, short)})
            elif item:
                governs.append(item)
            continue
        m = _COVERS.search(s)
        if not m or not re.search(r"\b(?:this|these|the|it|scope|purpose|document|standard|specification|procedure|directive)\b", s[: m.start() + 1], re.I):
            continue
        whole = _TO_WHOM.sub("", m["rest"].strip(), count=1)
        rest = _RULES.sub("", whole, count=1)
        if re.match(r"(?:at|in|by|when|during|with)\b", rest, re.I):  # "security requirements at X": the rules are part of the item
            rest = whole
        rest = _DONE_TO.sub("", re.sub(r"^for\s+", "", rest, flags=re.I), count=1)
        rest = re.sub(r"^(?:the|a|an|new|all|any)\s+", "", rest, flags=re.I)
        cut = _TAIL.sub("", rest)
        item = _item(cut if len(cut) >= 8 else rest)
        listing, shape = ("governs" if s.rstrip().endswith(":") else None), None
        if item and not re.fullmatch(r"(?:the )?following|this \w+", item, re.I):
            governs.append(item)
    if not governs:  # "This procedure for obtaining a waiver ...", "... purpose of this procedure is to explain ..."
        m = re.search(r"\bthis (?:\w+ )?(?:standard|procedure|document|specification|directive|plan) (?:is )?(?:for|to|on)\s+(?P<t>[^.;]{8,})", " ".join(clause.split()), re.I)
        m = m or re.search(r"\b(?:purpose|objective|intent)\b[^.;]{0,80}?\bis (?:intended )?to\s+(?P<t>[^.;]{8,})", " ".join(clause.split()), re.I)
        governs = [item] if m and (item := _item(m["t"])) else []
    return list(dict.fromkeys(governs))[:12], excludes[:12]


# --- tables ------------------------------------------------------------------------------------------------------------------------
_TABLE = re.compile(r"^TABLE\s+(?P<n>[A-Z]?[-.]?\d{1,3}(?:[-.]\d{1,2})?[A-Z]?|[IVX]{1,5}|[A-Z])\b\s*(?P<rest>.*)$", re.I)


#: A page that only lists or tells of tables: the contents, the list of tables, the summary of changes.
_LISTS = re.compile(r"^(?:(?:table of )?contents?|list of (?:tables|figures).*)$", re.I)


def tables_of(pages: list[tuple[int, str]]) -> list[dict]:
    """[{"table", "title", "page"}] of the captions the paper prints, each table once: a caption with its title on its own line before one
    whose title is on the next line. A contents page, a summary of changes, a mention inside a sentence and a "continued" line are none."""
    from .paper_covers import _CHANGES, _EDIT_NOTE

    best: dict[str, tuple[int, dict]] = {}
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
            if len(re.findall(r"[A-Za-z]", title)) < 4 or len(title) > 160 or _EDIT_NOTE.match(title) or re.search(r"\b(?:shall|was|were|has been)\b", title):
                continue
            key = m["n"].upper()
            if key not in best or rank < best[key][0]:
                best[key] = (rank, {"table": f"Table {m['n']}", "title": title.strip(), "page": page})
    return sorted((t for _, t in best.values()), key=lambda t: t["page"])[:60]


# --- the paper that rules a kind of request ----------------------------------------------------------------------------------------
#: The kinds of request, each by the words papers use for it.
REQUESTS = {
    "deviation": r"deviations?|waivers?|concessions?",
    "interface": r"interfaces?",
    "clarification": r"clarifications?|technical quer(?:y|ies)|requests? for information",
    "change": r"change (?:orders?|requests?|management|control)|management of change|variations?",
    "document submission": r"submittals?|submissions?|transmittals?|document control|documentation (?:requirements|procedure)",
    "correspondence": r"correspondence",
    "nonconformance": r"non-?\s?conformances?|non-?\s?conformity|corrective actions?",
    "inspection": r"inspection (?:requests?|notifications?|and test plans?)|requests? for inspection",
}
_REQUEST = {k: re.compile(rf"\b(?:{v})\b", re.I) for k, v in REQUESTS.items()}
#: Words that as often name a part of the plant or a test as a request: a sentence on them says nothing on requests.
NAMED_BY = 3  # a paper rules a request when this many papers send it there; one sentence in one paper is a rule of its own part
_ALSO_THINGS = {"interface", "inspection"}
_RULES_ONE = re.compile(r"\b(?:procedures?|plans?|instructions?|process|management|schedules?|manual|guidelines?|obtaining)\b", re.I)
_FOLLOW = re.compile(r"\b(?:shall follow|follow(?:ing)?|in accordance with|as per|per|according to|refer to|governed by|using|through)\b", re.I)


def request_of(words: str) -> str | None:
    """The kind of request a person's words name ("waiver" is a deviation); None when they name none."""
    return next((k for k, rx in _REQUEST.items() if words.casefold() == k or rx.search(words)), None)


def follows_of(pages: list[tuple[int, str]], short: frozenset[str] = frozenset()) -> list[dict]:
    """[{"request", "number", "page"}]: "any deviation shall follow ABCD-302" sends a kind of request to a numbered paper."""
    found: dict[tuple[str, str], dict] = {}
    for page, text in pages:
        flat = " ".join((text or "").split())
        for sentence in re.split(r"(?<=[.;])\s+(?=[A-Z0-9])", flat):
            if len(sentence) > 420 or not (follow := _FOLLOW.search(sentence)):
                continue
            numbers = _numbers_in(sentence[follow.end() :], short)
            for kind, rx in _REQUEST.items():
                if kind in _ALSO_THINGS:
                    continue
                if len(numbers) == 1 and rx.search(sentence[: follow.start()]) and re.search(r"\bshall\b|\bmust\b", sentence):
                    found.setdefault((kind, number_key(numbers[0])), {"request": kind, "number": numbers[0], "page": page})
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


def store(conn, document_id: str, pages: list[tuple[int, str]], scans: frozenset[int], scope: tuple[str, int, bool] | None, short: frozenset[str]) -> None:
    """Keep the facts of one paper, in the caller's transaction (`paper_covers.read`)."""
    from . import paper_covers as covers

    clause = None
    if scope:
        by_page = dict(pages)
        lines = covers._lines(by_page.get(scope[1]))
        after = covers._lines(by_page.get(scope[1] + 1))
        at = covers.scope_line(lines)
        clause = scope_clause(lines, at, after) if at is not None else scope[0]
    page = scope[1] if scope else None
    tables = [{**t, "guessed": t["page"] in scans} for t in tables_of(pages)]
    follows = [{**f, "guessed": f["page"] in scans} for f in follows_of(pages, short)]
    clauses = clauses_on(covers._contents(conn, document_id))  # of every paper: its role may be set or corrected later
    conn.execute("INSERT OR REPLACE INTO paper_governs VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (document_id, clause, page, int(bool(scope and (scope[2] or page in scans))), json.dumps(tables), json.dumps(follows), json.dumps(clauses)))  # fmt: skip


def governs(document_ids, *, allowed) -> dict[str, dict]:
    """{document id: {"read", "governs", "excludes", "tables", "page", "guessed"}} for the asked papers the caller may read. `read` False
    (not read yet, or the switch is off) has None for each list: not known is never said as none. An empty `governs` or `excludes` means code
    found no such words in the scope clause, not that there are none: the scope line of `paper_covers.about` still stands. An excluded item's "see" is
    [{"number", "document_ids"}], the held papers of that number the caller may read."""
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
        see = [{"item": x["item"], "see": [{"number": n, "document_ids": [d for d in by_key.get(number_key(n), []) if d != doc]} for n in x["see"]]} for x in left]
        out[doc] = {"read": True, "governs": items, "excludes": see, "tables": json.loads(r["tables_json"]), "page": r["page"], "guessed": bool(r["guessed"])}
    return out


def procedures_for(request: str, *, allowed, limit: int = 8) -> list[dict]:
    """[{"document_id", "request", "why", "page", "guessed", "named_by"}]: the held plans and procedures for a kind of request, the best
    shown first. `why` "title" (the paper's own title says it), "named" (at least `NAMED_BY` papers send that request to it, `named_by` of them) or
    "clause" (a contract paper has a clause headed so, with its page). Empty for a request of no known kind: that is not "there is none"."""
    from . import document_register_shown as shown
    from . import paper_covers as covers
    from .db import connect

    kind = request_of(request)
    conn = connect()
    if kind is None or not covers.enabled() or not covers._made(conn):
        return []
    allowed = frozenset(allowed)
    current = covers._current(conn, allowed)
    by_key = covers._numbers(conn, allowed)[0]
    known = covers.families(conn, allowed)
    rx = _REQUEST[kind]
    papers = {r["id"]: r for r in conn.execute(
        "SELECT d.id, d.filename, c.title, c.document_role AS role FROM documents d JOIN document_classification c ON c.document_id = d.id"
        " WHERE c.document_role IN ('COMPANY_STANDARD', 'CONTRACT_DOCUMENT')") if r["id"] in allowed}  # fmt: skip
    titles = shown.for_documents(conn, {d: r["filename"] for d, r in papers.items()}, allowed)
    found: dict[str, dict] = {}
    named: dict[str, list] = {}
    headed: dict[str, dict] = {}
    for r in conn.execute("SELECT document_id, follows_json, clauses_json FROM paper_governs WHERE follows_json LIKE ? OR clauses_json LIKE ?", (f'%"{kind}"%',) * 2):
        doc = r["document_id"]
        if doc not in current:
            continue
        headed.update({doc: h for h in json.loads(r["clauses_json"]) if h["request"] == kind})
        for f in json.loads(r["follows_json"]):
            if f["request"] == kind and covers._told(f["number"], known):
                for d in by_key.get(number_key(f["number"]), []):
                    if d != doc:
                        named.setdefault(d, []).append(f["guessed"])
    for doc, r in papers.items():
        title = " ".join((r["title"] or (titles.get(doc, {}).get("title") or ("",))[0] or re.sub(r"\.\w{2,4}$", "", r["filename"]).replace("_", " ")).split())
        says = rx.search(title) and _RULES_ONE.search(f"{title} {r['filename'].replace('_', ' ')}")
        count = len(named.get(doc, ()))
        count = count if count >= NAMED_BY else 0
        row = {"document_id": doc, "request": kind, "why": None, "page": 1, "guessed": True, "named_by": count}
        if says:
            found[doc] = {**row, "why": "title", "guessed": r["title"] is None}
        elif count:
            found[doc] = {**row, "why": "named", "guessed": all(named[doc])}
        elif r["role"] == "CONTRACT_DOCUMENT" and (head := headed.get(doc)):
            found[doc] = {**row, "why": "clause", "page": head["page"], "clause": head["clause"], "guessed": head["guessed"]}
    order = {"title": 0, "named": 1, "clause": 2}
    ranked = sorted(found.values(), key=lambda f: (-(f["named_by"] > 2), order[f["why"]], -f["named_by"], f["document_id"]))
    return ranked[:limit]
