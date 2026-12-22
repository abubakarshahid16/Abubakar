"""THE REVIEW AUDIT: a standing check of ONE finished general review, any kind of paper (owner, 16 Dec 2026 night: "check
everything for every kind of document ... comments, to confirm, all points, how the review was made, pages, CRS, how many pages
were actually read and understood, the name of the paper, whether the right rule books were picked, each point, the second look at
faults, the counts - and do this in the future too, and CRS quality as well").

TWO PARTS.
  * What CODE can decide (`audit`): each check says PASS, FAIL, WARN (worth a look, code cannot be sure), CANNOT CHECK (the record
    it needs is not stored) or INFO (a count, no verdict), with the evidence as ids: point numbers, comment numbers, pages, the
    ids of documents the caller may open. Groups: pages, name, rule books, points, comments, how it was made, counts, the CRS file.
  * What only a READER can judge (KEEP / WEAK / WRONG per point, missed issues, the wording of the CRS) is NOT run here:
    `assessor_pack` writes the material for an independent AI assessor (`scripts/review_audit.py`; brief: docs/review-audit.md).

READ-ONLY. It reads the run through the page's own builder (`aim_review_view.build`, which refuses a sealed run outside a request
granted in full), the stored lines, the run's calls and the library; it builds the team file in memory (`aim_review_completeness`)
or reads a downloaded one; it writes nothing (no review table, no audit row, no file). No model, no network.

RULE 5. The view is the caller's own (a book the caller may not open is already masked there); a held document this audit finds
by name is NAMED (title and id) only when the caller may open it, otherwise COUNTED (`withheld`), never named.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
from collections import Counter
from io import BytesIO

from . import (
    aim_review_completeness,
    aim_review_contractor,
    aim_review_pages,
    aim_review_sheet,
    aim_review_signoff,
    aim_review_store,
    aim_review_view,
    paper_issuer,
    review_shown,
)
from .aim_review import LABELS, READERS_DIFFER, TWO_READERS_AGREE, unread
from .crs_completeness import CUT_MARK

log = logging.getLogger(__name__)

PASS, FAIL, WARN, CANNOT, INFO = "PASS", "FAIL", "WARN", "CANNOT CHECK", "INFO"
STATUSES = (PASS, FAIL, WARN, CANNOT, INFO)
#: At most this many ids per evidence list (the count is always whole).
EVIDENCE_MAX = 25

#: Steps that are code's own bookkeeping, never a model's reasoning.
BOOKKEEPING_STEPS = frozenset(
    {
        "ledger",
        unread.STEP,
        unread.CHECK_STEP,
        unread.PICTURES_STEP,
        "aim_read_pages",
        "aim_check_coverage",
    }
)
APP_ENGINE, LOCAL_ENGINE = "claude_mcp", "local"
#: The steps of a review that look again at its findings: the second reader, the checking engineer (attack, check, observations,
#: items, pages, resolve) and the quote-support reader.
CHECKING_STEPS = frozenset({"aim_second_read", "aim_attack", "aim_check", "aim_check_observations", "aim_check_items",
                            "aim_check_pages", "aim_resolve", "aim_quote_support"})  # fmt: skip
#: The words a cost row must carry when the connected app does not report its tokens.
NOT_REPORTED = "not reported by the app"

#: An ask addressed to the other party: never on a paper the COMPANY issued (outside quotation marks).
_AUDIENCE = re.compile(
    r"\b(vendors?|contractors?|suppliers?|manufacturers?|subcontractors?)\b",
    re.IGNORECASE,
)
_VENDOR = re.compile(r"\b(vendors?|suppliers?|manufacturers?)\b", re.IGNORECASE)
#: An issued row whose own words say there is nothing to fix (owner's audit of a real CRS, 16 Dec 2026). A flag, never a verdict.
_NO_DEFECT = re.compile(
    r"\b(no defect|not a defect|covered elsewhere|covered (?:in|by) (?:another|other|a separate)|already covered|"
    r"no action (?:is )?required|no further action|no issue (?:found|here|raised))\b",
    re.IGNORECASE,
)
_POSSESSIVE = re.compile(r"\b\w+['\u2019]s\b")
_FILLER = frozenset({"the", "a", "an", "of", "and", "applicable", "relevant", "latest", "standard", "standards", "code", "codes",
                     "spec", "specification", "specifications", "edition", "rev", "revision", "part", "series", "practice"})  # fmt: skip
_FAMILY = frozenset({"api", "asme", "ansi", "iso", "nace", "saes", "samss", "saip", "sabp", "saic", "satr", "iogp", "dep", "gb",
                     "hi", "aramco", "institute", "en", "bs", "din", "iec", "ieee", "astm", "aws", "nfpa", "tema", "mss", "ul"})  # fmt: skip
_EXT = re.compile(r"\.(pdf|docx?|xlsx?|txt|md)$", re.IGNORECASE)
_POINTS_REVIEWED = re.compile(
    r"(?<!\d)(\d{1,7}) points? reviewed"
)  # anchored: linear on a long run of digits
#: The library's class (`document_classification.doc_class`, a chip) as a review kind, where the two name the same thing.
_LISTED_BOOKS = re.compile(r"Of the (\d+) rule books? listed")
_LISTED_ANY = re.compile(r"Of the (\d+) (rule books?|other documents?) listed")
#: A not-held name that is a project document number (starts with a digit, three or more parts): never a rule book's name.
_PROJECT_NUMBER = re.compile(r"\d[A-Za-z0-9.]*(?:[-_][A-Za-z0-9.]+){2,}")
#: Letters and a number run together with no space ("ABCD1234"): how a scan reads a name, not how a rule book is written.
_GLUED = re.compile(r"[A-Za-z]{4,}\d{3,}[A-Za-z]?")
#: The note the checking reader or the quote check leaves on a point it doubts (`comment_bar.CHECKER_NO_DEFECT`, `support`).
_NOT_SHOWN = re.compile(r"quote support: the quote does not show the claim")
#: Correspondence and submittals are never the rule book or specification a name stands for.
_NOT_A_BOOK = frozenset({"tq", "cfc", "iq", "letter"})
#: A material specification's number, written as one word ("A193", "SA516", "B148N") or as a letter and a number ("SA 516").
_MAT_SPEC = re.compile(r"s?[ab]\d{2,4}[a-z]?")
_MAT_NUMBER = re.compile(r"\d{2,4}[a-z]?")
#: Words that mark a material grade written as a not-held name ("A193 Gr B7", "A216 WCB", "UNS S32750"): a grade, not a rule book.
_GRADE_WORDS = frozenset({"gr", "grade", "uns", "wcb", "wcc", "lcb", "lcc", "cf8m", "cf3m", "cf8", "cf3", "b7", "b7m", "2h", "2hm",
                          "tp316", "tp316l", "tp304", "tp304l", "lf2", "f316", "f51", "f53", "f55"})  # fmt: skip
#: A point's stored source that labels a basis other than a held rule book (engineering knowledge, judgement, practice, a contract).
_LABELLED_BASIS = re.compile(
    r"knowledge|judg|practice|contract|not from a held standard|listed paper|cross.document",
    re.IGNORECASE,
)
#: Stored severity of the focused review (`aim_review.focused`), carried in the line's code note.
_STORED_SEVERITY = re.compile(
    r"(?:^|;\s*)severity: (must fix|should fix|clarification)\b"
)
_CLASS_KIND = {"datasheet": "datasheet", "specification": "specification", "calculation": "calculation",
               "procedure": "procedure", "contract": "contract", "drawing": "drawing", "pid": "drawing", "hazopreport": "hazop"}  # fmt: skip


# ------------------------------------------------------------------ small helpers


def norm(text) -> str:
    """A name folded for comparison: lower case, file extension dropped, only letters and digits ("API-520 Pt.1.pdf" -> "api520pt1")."""
    return re.sub(r"[^a-z0-9]", "", _EXT.sub("", str(text or "").strip().lower()))


def _same_name(a, b) -> bool:
    """Two names of ONE document: equal when folded, or one folded name inside the other when the shorter holds a digit and at
    least six characters ("api520part1" in "api520part12014"), so a bare family word never matches."""
    x, y = norm(a), norm(b)
    if not x or not y:
        return False
    if x == y:
        return True
    short, long_ = (x, y) if len(x) <= len(y) else (y, x)
    return (
        len(short) >= 6 and any(c.isdigit() for c in short) and long_.startswith(short)
    )


_REV_TOKEN = re.compile(r"^(?:rev\d*|r\d+|\d{1,2})$")
_ID_TOKEN = re.compile(r"^(?:[a-z]|[ivx]{1,5}|[a-z]*\d[a-z0-9]*)$")


#: A word after a matched name that makes the title a PART of the named document ("Section Q Attachment IV" is not "Section Q").
_PART_WORDS = frozenset(
    {
        "attachment",
        "attachments",
        "att",
        "attch",
        "attchment",
        "exhibit",
        "appendix",
        "annex",
        "addendum",
        "part",
        "pt",
    }
)


def _tokens(text) -> list[str]:
    """A name as words: lower case, possessive and file extension dropped, curly quotes and punctuation as spaces."""
    t = _EXT.sub("", str(text or "").strip().lower())
    t = re.sub(r"['\u2019]s\b", "", t)
    return re.findall(r"[a-z0-9]+", t)


def _names_doc(name, title) -> bool:
    """Does a cited NAME name a held document's TITLE (file name, shown name, title or number)? Folded equality (`_same_name`), or
    the name's words (two or more) standing together in the title's words, when the name holds an identifier (a single letter, a
    roman numeral, a number: "Section K", "Attachment IX") or the title ENDS with them (revision words aside: "Work Description"
    in "Section J Work Description Rev 06"). A bare description with no identifier matches only a title's end."""
    if _same_name(name, title):
        return True
    n, t = _tokens(name), _tokens(title)
    if len(n) < 2 or len(t) < len(n):
        return False
    while t and _REV_TOKEN.match(t[-1]) and len(t) > len(n):
        t = t[:-1]
    ident = any(_ID_TOKEN.match(w) for w in n)
    for i in range(len(t) - len(n) + 1):
        after = t[i + len(n)] if i + len(n) < len(t) else ""
        if t[i : i + len(n)] == n and (ident or not after) and after not in _PART_WORDS:
            return True
    return False


def _listed(run: dict) -> list[dict]:
    """The run's own record of the papers listed beside the paper (`listed_papers_json`): id, pages held and given, per paper."""
    rows = run.get("listed_papers")
    rows = rows if isinstance(rows, list) else _json(run.get("listed_papers_json"), [])
    return [r for r in rows or [] if isinstance(r, dict) and r.get("id")]


def _plan(conn, run: dict) -> dict | None:
    """The plan shown before the start (`review_engine_choice.plan_json`), or None for a review that stored none."""
    with contextlib.suppress(Exception):
        row = conn.execute(
            "SELECT plan_json FROM review_engine_choice WHERE run_id = ?",
            (run["run_id"],),
        ).fetchone()
        got = _json(row["plan_json"], None) if row else None
        return got if isinstance(got, dict) else None
    return None


def _ids(values) -> list:
    out = list(values)
    return out[:EVIDENCE_MAX]


def _check(
    cid: str, group: str, name: str, status: str, words: str, **evidence
) -> dict:
    assert status in STATUSES
    return {"id": cid, "group": group, "name": name, "status": status, "words": words,
            "evidence": {k: (_ids(v) if isinstance(v, (list, tuple, set, frozenset)) else v) for k, v in evidence.items()}}  # fmt: skip


def _lookup(failed: list[str], what: str, read):
    """`read()`, or None with `what` added to `failed` when it raised: the check then says CANNOT CHECK, never PASS."""
    try:
        return read()
    except Exception as exc:  # noqa: BLE001 - logged and recorded in `failed`; the check says what it could not read
        log.warning("review audit: a lookup could not run (%s)", type(exc).__name__)
        failed.append(f"{what} ({type(exc).__name__})")
        return None


def _contract_ids(conn, ids) -> set[str]:
    """The ids among `ids` that are contract papers: a name match to one does not know the project, so it is a WARN, never a FAIL."""
    ids = [str(i) for i in ids]
    if not ids:
        return set()
    rows = conn.execute(f"SELECT document_id FROM document_classification WHERE document_id IN ({','.join('?' for _ in ids)})"
                        " AND (document_role = 'CONTRACT_DOCUMENT' OR register_kind = 'contract')", ids).fetchall()  # fmt: skip
    return {str(r[0]) for r in rows}


def _company(conn, run: dict) -> tuple[str | None, bool]:
    """(the COMPANY that issued the paper or None, whether that could be read): a failed lookup is never "a contractor's paper"."""
    try:
        return paper_issuer.company_issued(conn, run["paper_document_id"]), True
    except Exception as exc:  # noqa: BLE001 - the caller says CANNOT CHECK
        log.warning("review audit: a check could not run (%s)", type(exc).__name__)
        return None, False


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _json(text, default):
    try:
        got = json.loads(text) if isinstance(text, str) else text
    except ValueError:
        return default
    return default if got is None else got


def _may_read(scope, doc_id: str) -> bool:
    return scope is None or scope.may_read(doc_id)


def _issued_rows(view: dict) -> list[tuple[str, dict]]:
    return [("comment", c) for c in view.get("comments") or []] + [
        ("confirmation", c) for c in view.get("confirmations") or []
    ]


def _outside_quotes(text: str) -> str:
    """The words of `text` outside quotation marks (a quote of the paper keeps the paper's own words)."""
    from .aim_review_quotes import _quoted_spans

    text = str(text or "")
    spans = _quoted_spans(text) or []
    out, at = [], 0
    for start, end in spans:
        out.append(text[at:start])
        at = end
    out.append(text[at:])
    return " ".join(out)


# ------------------------------------------------------------------ pages


def _pages(conn, run: dict, view: dict, scope) -> list[dict]:
    g = "pages"
    out = []
    try:
        conn.execute(
            "SELECT 1 FROM pages WHERE document_id = ? LIMIT 1",
            (run["paper_document_id"],),
        ).fetchone()
        pages = aim_review_pages.build(conn, run, scope)
    except Exception as exc:  # noqa: BLE001 - said, never a failed audit
        log.warning("review audit: a check could not run (%s)", type(exc).__name__)
        return [
            _check(
                "pages_read",
                g,
                "Pages read",
                CANNOT,
                f"The page-by-page record could not be built ({type(exc).__name__}).",
            )
        ]
    t = pages["totals"]
    # the Pages screen counts only Comments: a page that holds an issued please-confirm row must not read "no comment comes from it"
    from .aim_review_to_confirm import waiting

    apart = {id(c) for c in waiting(view)}
    by_n = {p["n"]: p for p in view["points"]}
    asked: set = set()
    for c in view.get("confirmations") or []:
        if id(c) in apart:
            continue
        for n in c.get("lines") or [c.get("n")]:
            pg = (by_n.get(n) or {}).get("page")
            if isinstance(pg, int):
                asked.add(pg)
    silent = sorted(
        p_["page"]
        for p_ in pages["pages"]
        if not p_.get("comments") and p_["page"] in asked
    )
    out.append(_check("pages_screen_rows", g, "The Pages screen counts every issued row", FAIL if silent else PASS,
                      f"{_plural(len(silent), 'page')} read 'no comment comes from it' on the Pages screen, though each holds an issued "
                      "please-confirm row." if silent else "Every page that holds an issued row says so on the Pages screen.", pages=silent))  # fmt: skip
    listed = {
        int(i["where"].split()[1])
        for i in unread.from_calls(view.get("calls") or [])
        if i["where"].startswith("page ")
    }
    not_read = [
        p["page"] for p in pages["pages"] if p["how"] == aim_review_pages.NOT_READ
    ]
    silent = [n for n in not_read if n not in listed]
    if pages["record"] == unread.NOT_RECORDED:
        out.append(_check("pages_read", g, "Pages read", CANNOT,
                          f"This review did not record which pages it could not read; the library holds a reading for {t['read']} "
                          f"of {t['pages']} pages.", pages=t["pages"], read_by_library=t["read"]))  # fmt: skip
    elif silent:
        out.append(_check("pages_read", g, "Pages read", FAIL,
                          f"{_plural(len(silent), 'page')} had no reading, and the review's own list of pages not read does not "
                          f"name {'it' if len(silent) == 1 else 'them'}: {t['read']} of {t['pages']} pages read.",
                          pages_not_read_not_listed=silent, pages=t["pages"], read=t["read"]))  # fmt: skip
    elif not_read:
        out.append(_check("pages_read", g, "Pages read", WARN,
                          f"{t['read']} of {t['pages']} pages read; {_plural(len(not_read), 'page')} not read, each named by the "
                          "review with its reason.", pages_not_read=not_read, pages=t["pages"], read=t["read"]))  # fmt: skip
    else:
        out.append(_check("pages_read", g, "Pages read", PASS, f"All {t['pages']} pages were read (text or a picture reading came back).",
                          pages=t["pages"], read=t["read"], read_by=t["read_by"]))  # fmt: skip
    unread_set = set(not_read)
    sent = {n for _p, c in _issued_rows(view) for n in (c.get("lines") or [c.get("n")])}
    from_unread = [
        p["n"] for p in view["points"] if p["n"] in sent and p.get("page") in unread_set
    ]
    out.append(_check("comments_from_unread_pages", g, "Comments from pages not read",
                      FAIL if from_unread else PASS,
                      f"{_plural(len(from_unread), 'issued point')} cite a page that was not read (an unread page is never the "
                      "author's omission)." if from_unread else "No issued point cites a page that was not read.",
                      points=from_unread))  # fmt: skip
    last = t["pages"]
    outside = [
        p["n"]
        for p in view["points"]
        if isinstance(p.get("page"), int)
        and (p["page"] < 1 or (last and p["page"] > last))
    ]
    out.append(_check("points_page_in_paper", g, "Point pages inside the paper", FAIL if outside else PASS,
                      f"{_plural(len(outside), 'point')} cite a page the paper does not have (it has {last})." if outside
                      else f"Every point's page is a page of the paper ({last} pages).", points=outside))  # fmt: skip
    cited = Counter(
        p.get("page") for p in view["points"] if isinstance(p.get("page"), int)
    )
    out.append(_check("pages_with_points", g, "Pages points come from", INFO,
                      f"Points come from {_plural(len(cited), 'page')} of {last}.", pages=sorted(cited)))  # fmt: skip
    record = _listed(run)
    if record:
        short = [p for p in record if isinstance(p.get("pages_given"), int) and isinstance(p.get("pages_held"), int)
                 and 0 < p["pages_given"] < p["pages_held"]]  # fmt: skip
        named = [str(p["id"]) for p in short if _may_read(scope, str(p["id"]))]
        out.append(_check("supporting_pages_given", g, "Pages of the other papers given", FAIL if short else PASS,
                          f"{_plural(len(short), 'paper')} on the list shown before the start {'was' if len(short) == 1 else 'were'} given "
                          f"only part of {'its' if len(short) == 1 else 'their'} pages ("
                          + ", ".join(f"{p['pages_given']} of {p['pages_held']}" for p in short)
                          + "): the pages left out were not read for this review." if short
                          else f"Each of the {_plural(len(record), 'other paper')} listed was given whole (or not at all: see below).",
                          documents=named, not_named=len(short) - len(named)))  # fmt: skip
    return out


# ------------------------------------------------------------------ the name of the paper


def _name(conn, run: dict, view: dict) -> list[dict]:
    g = "name"
    shown = (view.get("identity") or {}).get("kind")
    stored = (_json(run.get("identity_json"), {}) or {}).get("kind")
    if not shown:
        return [
            _check(
                "paper_named",
                g,
                "The paper's kind",
                FAIL,
                "The review did not name the paper's kind.",
            )
        ]
    out = [
        _check(
            "paper_named", g, "The paper's kind", PASS, f"Named: {shown}.", kind=shown
        )
    ]
    paper = run["paper_document_id"]
    problems, warn, notes = [], [], []
    if stored and norm(stored) != norm(shown):
        problems.append(f"shown as {shown}, stored as {stored}")
    failed: list[str] = []
    got = _lookup(failed, "the library's role and class", lambda: conn.execute(
        "SELECT document_role, doc_class FROM document_classification WHERE document_id = ?", (paper,)).fetchone())  # fmt: skip
    role, doc_class = (got["document_role"], got["doc_class"]) if got else (None, None)
    kind_row = _lookup(failed, "the library's kind", lambda: conn.execute(
        "SELECT kind, state, confirmed_by FROM document_kinds WHERE document_id = ?", (paper,)).fetchone())  # fmt: skip
    contract = _lookup(
        failed,
        "whether it is a part of a contract",
        lambda: paper_issuer.contract_part(conn, paper),
    )
    if contract and norm(shown) != norm(paper_issuer.CONTRACT_KIND):
        problems.append(
            f"the app decides it is a part of a contract ({contract}) but the review names it {shown}"
        )
    if role == "CONTRACTOR_SUBMITTAL" and norm(shown) == norm(
        paper_issuer.CONTRACT_KIND
    ):
        problems.append(
            "its role is a contractor submittal but the review names it a contract"
        )
    cls_kind = _CLASS_KIND.get(norm(doc_class))
    if cls_kind and cls_kind != norm(shown):
        problems.append(
            f"the library's class is {doc_class}, the review names it {shown}"
        )
    if kind_row is not None:
        if kind_row["kind"] and norm(kind_row["kind"]) != norm(shown):
            problems.append(
                f"the library's {'engineer-confirmed' if kind_row['confirmed_by'] else 'automatic'} kind is {kind_row['kind']}"
            )
        elif not kind_row["kind"]:
            (
                notes if kind_row["state"] in ("needs_engineer", "suggested") else warn
            ).append(
                f"the library's kind is empty ({kind_row['state'] or 'not decided'})"
            )
    if kind_row is None and _CLASS_KIND.get(norm(doc_class)) is None and not failed:
        failed.append("the library's kind (the library holds none for this paper)")
    status = (
        FAIL
        if problems
        else CANNOT
        if failed
        else WARN
        if warn
        else INFO
        if notes
        else PASS
    )
    out.append(_check("kind_consistent", g, "One kind everywhere", status,
                      "; ".join(problems + warn + notes) or (f"Could not read {', '.join(failed)}, so the kind could not be compared." if failed
                      else f"The review, the run record, the role, the class and the library agree on {shown}."),
                      role=role, library_class=doc_class, library_kind=kind_row["kind"] if kind_row is not None else None))  # fmt: skip
    plan = _plan(conn, run)
    if isinstance(plan, dict) and plan.get("kind"):
        same = norm(plan["kind"]) == norm(shown)
        out.append(_check("plan_kind", g, "The plan before the start names the same kind", PASS if same else FAIL,
                          f"The plan shown before the start says {plan['kind']}" + (" (a guess)" if plan.get("kind_guess") else "")
                          + (", as the review." if same else f"; the review says {shown}."), plan_kind=plan["kind"]))  # fmt: skip
    else:
        out.append(_check("plan_kind", g, "The plan before the start names the same kind", CANNOT, "No plan is stored for this review."))  # fmt: skip
    return out


# ------------------------------------------------------------------ rule books


def _material_grade(toks: list[str]) -> bool:
    """A grade word ("Gr", "WCB", "UNS") AFTER a material specification's number ("A193", "SA 516", "B 16"): a material grade.
    A grade word with no material number before it ("API 2H", "INV-GR-100", "UNS Guide 5") is a rule book's name."""
    for i, t in enumerate(toks):
        if t in _GRADE_WORDS:
            before = toks[:i]
            if any(_MAT_SPEC.fullmatch(b) for b in before) or any(
                before[j] in ("a", "sa", "b", "sb")
                and _MAT_NUMBER.fullmatch(before[j + 1])
                for j in range(len(before) - 1)
            ):
                return True
    return False


def _repeat(a: str, b: str) -> bool:
    """One book named twice: equal when folded, or one name plus a part ("INV-X-027" and "INV-X-027 Pt. 1&2"). A dash number is a
    different book ("INV 70001" and "INV 70001-1" are not repeats)."""
    x, y = norm(a), norm(b)
    if not x or not y:
        return False
    short, long_ = (x, y) if len(x) <= len(y) else (y, x)
    if x == y or (
        long_.startswith(short)
        and re.match(r"(?:pt|part)", long_[len(short) :]) is not None
    ):
        return True
    # one name with its family word, the other without ("ABC B31.4" and "B31.4"); two families are two books
    ta, tb = _tokens(a), _tokens(b)
    bare, full = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    head = full[: len(full) - len(bare)]
    return bool(bare) and bare[0] not in _FAMILY and full[len(head):] == bare and bool(head) and all(w in _FAMILY for w in head) \
        and any(ch.isdigit() for ch in "".join(bare))  # fmt: skip


def _short_name(value: str) -> list[str] | None:
    """A paper's short name: its first words up to the first identifier ("SCHEDULE B JOB SPEC.pdf" -> schedule b); None if none."""
    toks = _tokens(value)[:6]
    for i, t in enumerate(toks):
        if i and _ID_TOKEN.match(t):
            return toks[: i + 1]
    return None


def _says(text: str, key: list[str]) -> bool:
    """`text` names `key` (a plural first word counts: "Schedules B")."""
    toks, n = _tokens(text[:4000]), len(key)
    return any(
        toks[j].rstrip("s") == key[0].rstrip("s") and toks[j + 1 : j + n] == key[1:]
        for j in range(len(toks) - n + 1)
    )


def _overlap(a, b) -> float:
    """The share of words two asks have in common (words of three letters or more)."""
    x, y = (
        set(re.findall(r"[a-z0-9]{3,}", str(t or "").lower()[:4000])) for t in (a, b)
    )
    return len(x & y) / len(x | y) if x | y else 0.0


def _parts(name: str) -> list[str]:
    """A name and, when it joins several with a slash ("ABC 1 / DE 2"), each of them."""
    got = [p.strip() for p in re.split(r"\s*/\s*", name[:300]) if p.strip()]
    return [name] + (got if len(got) > 1 else [])


def _junk_name(name: str) -> str | None:
    text = str(name or "").strip()
    if not text:
        return "empty"
    if _POSSESSIVE.search(text):
        return "a possessive, not a rule book's name"
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _FILLER]
    if not any(c.isdigit() for c in text) and (
        not words or all(w in _FAMILY for w in words)
    ):
        return "a bare family word, no number"
    if not any(c.isdigit() for c in text) and not any(
        _ID_TOKEN.match(w) for w in _tokens(text)
    ):
        return "a description with no number, not a rule book's name"
    short = text[:200]
    if _material_grade(_tokens(short)):
        return "a material grade, not a rule book's name"
    if "not readable" in short.lower():
        return "a name the scan did not read, not a rule book's name"
    if _PROJECT_NUMBER.fullmatch(short):
        return "a project document number, not a rule book's name"
    if short[-1] in "-/_":
        return "a name cut short"
    if _GLUED.fullmatch(short):
        return "letters and a number run together, as a scan reads them"
    return None


def _held_matches(conn, run: dict, names: list[str]) -> dict[str, list[str]]:
    """{not-held name: [held document ids that answer it]}: the app's own lookup of a rule book (`book_names.held_book`), and the
    folded name against every held document's file name, shown name, title and number, and the papers listed for the run."""
    from .aim_review import book_names
    from .aim_review import library as L

    paper = str(run["paper_document_id"])
    lib = L.library(
        conn, exclude=frozenset({paper})
    )  # a failure is the caller's CANNOT CHECK, never a quiet fallback
    rows = [r for r in conn.execute(
        "SELECT d.id, d.filename, d.display_name, c.title, c.document_number, c.document_role, c.register_kind FROM documents d"
        " LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id <> ?", (paper,)).fetchall()
        if norm(r["register_kind"]) not in _NOT_A_BOOK and r["document_role"] != "CONTRACTOR_SUBMITTAL"]  # fmt: skip
    out: dict[str, list[str]] = {}
    for name in names:
        hits: list[str] = []
        e = book_names.held_book(lib, name)
        if e is not None:
            hits.append(str(e["id"]))
        for r in rows:
            if r["id"] not in hits and any(_names_doc(name, v) for v in (r["filename"], r["display_name"], r["title"], r["document_number"]) if v):  # fmt: skip
                hits.append(str(r["id"]))
        if hits:
            out[name] = hits
    return out


def _cited(conn, run: dict, view: dict, scope, withheld: list) -> list[dict]:
    """The names the paper cites (`identity_json.cited`): each one accounted for on some list; each held one offered on the plan
    shown before the start; and the plan and the result calling the listed documents by the same name and number."""
    g = "books"
    out = []
    paper = str(run["paper_document_id"])
    ident = _json(run.get("identity_json"), {}) or {}
    cited = [
        str(c.get("name") if isinstance(c, dict) else c or "").strip()
        for c in ident.get("cited") or []
    ]
    cited = [c for c in cited if c]
    listed = _listed(run)
    accounted = [
        str(n.get("name") or "")
        for n in view.get("not_held") or []
        if isinstance(n, dict)
    ]
    accounted += [
        str(n.get("name") or "")
        for n in view.get("project_documents_cited") or []
        if isinstance(n, dict)
    ]
    for key in ("unlisted", "references"):
        rows = (
            run.get(key)
            if isinstance(run.get(key), list)
            else _json(run.get(f"{key}_json"), [])
        )
        accounted += [
            str(r.get("name") or r.get("title") or "")
            for r in rows or []
            if isinstance(r, dict)
        ]
    accounted += [
        str(b.get("title") or "")
        for b in view.get("books") or []
        if isinstance(b, dict)
    ]
    accounted += [str(r.get("name") or "") for r in listed]
    accounted = [a for a in accounted if a.strip()]
    gone = [
        c
        for c in cited
        if not any(_names_doc(c, a) or _names_doc(a, c) for a in accounted)
    ]
    spelled: list[str] = []
    if gone:
        try:
            spelled = list(_held_matches(conn, run, gone))
        except Exception as exc:  # noqa: BLE001 - counted as not accounted, the words say the lookup failed
            log.warning("review audit: a check could not run (%s)", type(exc).__name__)
        gone = [c for c in gone if c not in spelled]
    if not cited:
        out.append(_check("cited_accounted", g, "Every name the paper cites is on a list", CANNOT if not ident else PASS,
                          "The review stored no names the paper cites." if not ident else "The paper cites no other document."))  # fmt: skip
    else:
        out.append(_check("cited_accounted", g, "Every name the paper cites is on a list", FAIL if gone else PASS,
                          f"{len(gone)} of the {len(cited)} names the paper cites appear on no list (not held, project papers, listed, "
                          "rule books used, references) and match no held document: they vanished." if gone
                          else f"Each of the {len(cited)} names the paper cites is on a list"
                          + (f" ({len(spelled)} held under another spelling)." if spelled else "."), count=len(gone)))  # fmt: skip
    plan = _plan(conn, run)
    leaving = {
        str(d.get("id"))
        for d in ((plan or {}).get("documents") or {}).get("leaving") or []
        if isinstance(d, dict)
    }
    if plan is None or not cited:
        out.append(_check("plan_offers_cited_held", g, "The plan offered the held papers the paper cites", CANNOT if plan is None else PASS,
                          "No plan is stored for this review." if plan is None else "The paper cites no other document."))  # fmt: skip
    else:
        held = None
        try:
            held = _held_matches(conn, run, cited)
        except Exception as exc:  # noqa: BLE001 - the check says it could not run (CANNOT CHECK), never PASS
            log.warning("review audit: a check could not run (%s)", type(exc).__name__)
            out.append(_check("plan_offers_cited_held", g, "The plan offered the held papers the paper cites", CANNOT,
                              f"The library lookup failed ({type(exc).__name__})."))  # fmt: skip
    if plan is not None and cited and held is not None:
        # a cited name is offered when ANY held document answering it was on the plan; else its first match is the evidence
        lost = [
            ids
            for ids in held.values()
            if paper not in ids and not any(i in leaving for i in ids)
        ]
        contracts = _contract_ids(conn, {i for ids in lost for i in ids})
        only_papers = [ids for ids in lost if all(i in contracts for i in ids)]
        lost = [ids for ids in lost if ids not in only_papers]
        missed = sorted({ids[0] for ids in lost})
        named = [i for i in missed if _may_read(scope, i)]
        withheld.extend(i for i in missed if i not in named)
        out.append(_check("plan_offers_cited_held", g, "The plan offered the held papers the paper cites",
                          FAIL if missed else WARN if only_papers else PASS,
                          f"{_plural(len(lost), 'name')} the paper cites {'answers' if len(lost) == 1 else 'answer'} a held document that was "
                          "not on the plan shown before the start, so the review could not use it." if missed
                          else f"{_plural(len(only_papers), 'name')} the paper cites match only a held contract paper (the match does not "
                          "know the project) that was not on the plan: look at them." if only_papers
                          else "Every held document the paper cites was on the plan shown before the start.",
                          documents=named, not_named=len(missed) - len(named), contract_papers=len(only_papers)))  # fmt: skip
    said = (
        view.get("documents_listed")
        if isinstance(view.get("documents_listed"), dict)
        else None
    )
    if plan is None or said is None:
        out.append(_check("plan_result_same_words", g, "The plan and the result count the same rule books", CANNOT,
                          "No plan or no result sentence about the listed documents is stored."))  # fmt: skip
    else:
        docs = plan.get("documents") or {}
        books = sum(
            1
            for d in docs.get("leaving") or []
            if isinstance(d, dict) and str(d.get("kind")) == "rule book"
        )
        told = docs.get("rule_books_count")
        others = sum(
            1
            for d in docs.get("leaving") or []
            if isinstance(d, dict) and str(d.get("kind")) != "paper"
        )
        sentence = str(said.get("sentence") or "")
        m = _LISTED_ANY.search(sentence)
        problems, words = [], []
        if m is None:
            status = CANNOT
        else:
            n, as_books = int(m.group(1)), m.group(2).startswith("rule book")
            if as_books and n != books:
                problems.append(
                    f"the plan lists {books} rule books; the result says {n} rule books were listed"
                )
            elif not as_books and n != others:
                problems.append(
                    f"the plan lists {others} other documents; the result says {n} were listed"
                )
            if isinstance(told, int) and told and as_books and n == 0:
                problems.append(
                    f"the plan counts {told} rule books that leave; the result says 0 rule books were listed"
                )
            if books and not as_books and not problems:
                words.append(
                    f"the counts agree ({n}); the plan calls {books} of them rule books, the result 'other documents'"
                )
            status = FAIL if problems else INFO if words else PASS
        out.append(_check("plan_result_same_words", g, "The plan and the result count the same rule books", status,
                          "; ".join(problems or words) + "." if problems or words
                          else "The result has no sentence counting the listed documents." if m is None
                          else "The plan and the result count the same rule books.",
                          plan_rule_books=books, plan_says=told))  # fmt: skip
    return out


def _books(conn, run: dict, view: dict, scope, withheld: list) -> list[dict]:
    g = "books"
    out = []
    raw = _json(run.get("books_json"), [])
    used = [
        str(b.get("id") if isinstance(b, dict) else b)
        for b in raw
        if (b.get("id") if isinstance(b, dict) else b)
    ]
    local = bool((view.get("engine") or {}).get("local"))
    shown = None
    with contextlib.suppress(Exception):
        shown = review_shown.shown_ids(conn, run["run_id"])
    if local:
        out.append(_check("books_on_list", g, "Rule books on the list shown before the start", PASS,
                          "A local-only review: nothing was sent, so no list binds it."))  # fmt: skip
    elif shown is None:
        out.append(_check("books_on_list", g, "Rule books on the list shown before the start", CANNOT,
                          "No list shown before the start is stored for this review."))  # fmt: skip
    else:
        off = [b for b in used if b not in shown]
        named = [b for b in off if _may_read(scope, b)]
        withheld.extend(b for b in off if b not in named)
        out.append(_check("books_on_list", g, "Rule books on the list shown before the start", FAIL if off else PASS,
                          f"{_plural(len(off), 'rule book')} used {'was' if len(off) == 1 else 'were'} not on the list shown before "
                          "the start." if off else f"All {len(used)} rule books used were on the list shown before the start.",
                          documents=named, not_named=len(off) - len(named)))  # fmt: skip
    no_why = [
        b for b in raw if not (isinstance(b, dict) and str(b.get("why") or "").strip())
    ]
    out.append(_check("books_reason", g, "Why each rule book was picked", FAIL if no_why else PASS if used else INFO,
                      f"{_plural(len(no_why), 'rule book')} used {'has' if len(no_why) == 1 else 'have'} no recorded reason." if no_why
                      else f"Each of the {len(used)} rule books used has its reason." if used else "No rule book was used.",
                      count=len(no_why)))  # fmt: skip
    names = [
        str(n.get("name") or "")
        for n in view.get("not_held") or []
        if isinstance(n, dict)
    ]
    junk = [(n, why) for n in names if (why := _junk_name(n))]
    seen: list[str] = []
    for n in names:  # the same book named twice ("API 520" and "API 520 Part 1", "X 1 / Y 2" and "Y 2", "ABC B31.4" and "B31.4")
        if any(_repeat(x, m) for x in _parts(n) for m in seen) and not any(
            n == j for j, _ in junk
        ):
            junk.append((n, "a repeat of a name already on the list"))
        seen.extend(_parts(n))
    out.append(_check("not_held_names", g, "Names of rule books not held", FAIL if junk else PASS,
                      "; ".join(f"'{n}' is {why}" for n, why in junk) if junk
                      else f"{_plural(len(names), 'name')} of books not held, each a rule book's name.", names=[n for n, _ in junk]))  # fmt: skip
    try:
        held = _held_matches(conn, run, names)
    except Exception as exc:  # noqa: BLE001 - the check says it could not run (CANNOT CHECK), never a failed audit
        log.warning("review audit: a check could not run (%s)", type(exc).__name__)
        out.append(_check("not_held_is_held", g, "A book called not held that is held", CANNOT, f"The library lookup failed ({type(exc).__name__})."))  # fmt: skip
        held = None
    if held is not None:
        listed = {str(p["id"]) for p in _listed(run)}
        found, hidden, closed, papers = [], 0, 0, []
        contracts = _contract_ids(conn, {i for ids in held.values() for i in ids})
        for name, ids in held.items():
            if all(
                i in contracts for i in ids
            ):  # only contract papers answer it: maybe another project's schedule
                papers.append(name if any(_may_read(scope, i) for i in ids) else None)
                withheld.extend(i for i in ids if not _may_read(scope, i))
                continue
            readable = [i for i in ids if _may_read(scope, i)]
            hidden += len(ids) - len(readable)
            withheld.extend(i for i in ids if i not in readable)
            if readable:
                found.append(
                    {
                        "name": name,
                        "documents": readable,
                        "given_in_this_run": sorted(set(readable) & listed),
                    }
                )
            elif ids:
                closed += 1  # every match is one the caller may not open: counted, the name not written
        shown_papers = [n for n in papers if n]
        if papers and not found and not closed:
            out.append(_check("not_held_is_held", g, "A book called not held that is held", WARN,
                              f"{_plural(len(papers), 'name')} called not held match a held contract paper by name "
                              f"({', '.join(repr(n) for n in shown_papers) or 'counted only'}); the match does not know the project: look at them.",
                              contract_papers=shown_papers, not_named=len(papers) - len(shown_papers)))  # fmt: skip
        else:
            out.append(_check("not_held_is_held", g, "A book called not held that is held", FAIL if found or closed else PASS,
                          ("; ".join(f"'{f['name']}' is held" + (" and was given in this run" if f["given_in_this_run"] else "")
                                     for f in found) + (f"; {_plural(closed, 'more name')} match only documents you may not open (counted only)"
                                                        if closed else ""))
                          if found or closed else "No book called not held matches a held document or a paper given in this run.",
                          matches=found, not_named=hidden, names_not_shown=closed))  # fmt: skip
    cites_missing = []
    for part, c in _issued_rows(view):
        if any(
            _same_name(n, c.get("standard")) or _same_name(c.get("standard"), n)
            for n in names
            if c.get("standard")
        ):
            cites_missing.append(f"{part} {c['n']}")
    out.append(_check("row_cites_not_held", g, "Issued rows citing a book called not held", FAIL if cites_missing else PASS,
                      f"{_plural(len(cites_missing), 'issued row')} cite a rule book the Summary calls not held." if cites_missing
                      else "No issued row cites a rule book called not held.", rows=cites_missing))  # fmt: skip
    eq = (view.get("identity") or {}).get("equipment_type")
    if not eq:
        out.append(
            _check(
                "books_subject",
                g,
                "Subject of the books used",
                CANNOT,
                "The paper's equipment type is not recorded.",
            )
        )
    else:
        differ = []
        why = {
            str(b.get("id")): str(b.get("why") or "")
            for b in raw
            if isinstance(b, dict)
        }
        for b in used:
            if not _may_read(scope, b):
                continue
            row = conn.execute(
                "SELECT equipment_type FROM document_classification WHERE document_id = ?",
                (b,),
            ).fetchone()
            if (
                row is not None
                and row["equipment_type"]
                and norm(row["equipment_type"]) != norm(eq)
                and "cited" not in why.get(b, "")
            ):
                differ.append(b)
        out.append(_check("books_subject", g, "Subject of the books used", WARN if differ else PASS,
                          f"{_plural(len(differ), 'rule book')} recorded for another equipment type, not cited by the paper." if differ
                          else f"No rule book used is recorded for an equipment type other than {eq}.", documents=differ))  # fmt: skip
    n_unlisted = (view.get("unlisted_books") or {}).get("count") or 0
    if n_unlisted:
        out.append(_check("books_found_during_review", g, "Books found only during the review", WARN,
                          (view.get("unlisted_books") or {}).get("sentence") or "", count=n_unlisted))  # fmt: skip
    return out


# ------------------------------------------------------------------ points


def _paper_pages(conn, run: dict):
    from .aim_review.paper import load_paper

    try:
        paper = load_paper(conn, run["paper_document_id"])
    except Exception as exc:  # noqa: BLE001 - no page text to check against: the quote check says CANNOT CHECK
        log.warning("review audit: a check could not run (%s)", type(exc).__name__)
        return None
    return paper if paper.pages else None


def _points(conn, run: dict, view: dict, rules) -> list[dict]:
    from .aim_review.verify import find_page, quote_in

    g = "points"
    points = view["points"]
    out = []
    no_page = [
        p["n"]
        for p in points
        if p.get("page") is None and not str(p.get("code_note") or "").strip()
    ]
    out.append(_check("point_page", g, "Every point has its page", FAIL if no_page else PASS,
                      f"{_plural(len(no_page), 'point')} have no page and no note saying why." if no_page
                      else "Every point has its page, or a note saying why not.", points=no_page))  # fmt: skip
    no_basis = [p["n"] for p in points if not str(p.get("standard") or "").strip()
                and not _LABELLED_BASIS.search(str(p.get("source") or ""))]  # fmt: skip
    out.append(_check("point_basis", g, "Every point has a rule book or labelled knowledge", FAIL if no_basis else PASS,
                      f"{_plural(len(no_basis), 'point')} name no rule book and are not labelled as engineering knowledge."
                      if no_basis else "Every point names its rule book or is labelled engineering knowledge.", points=no_basis))  # fmt: skip
    paper = _paper_pages(conn, run)
    quoted = [p for p in points if str(p.get("quote") or "").strip()]
    if paper is None:
        out.append(_check("quote_on_page", g, "The paper's words found on the page", CANNOT if quoted else PASS,
                          "No page text of the paper is stored to check the quotes against." if quoted else "No point quotes the paper."))  # fmt: skip
    else:
        wrong_page, missing, readings = [], [], []
        pictures = {
            n: json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
            for n, v in (paper.readings or {}).items()
        }
        for p in quoted:
            q, page = p["quote"], p.get("page")
            if isinstance(page, int) and quote_in(
                q, paper.pages.get(page, ""), loose=False
            ):
                continue
            other = find_page(q, paper.pages)
            if other is not None:
                wrong_page.append({"point": p["n"], "page": page, "found_on": other})
            elif any(quote_in(q, t, loose=False) for t in pictures.values()):
                readings.append(p["n"])
            else:
                missing.append(p["n"])
        bad = len(wrong_page) + len(missing)
        words = (f"{len(quoted) - bad - len(readings)} of {len(quoted)} quotes found word for word on their page"
                 + (f"; {len(wrong_page)} found on another page" if wrong_page else "")
                 + (f"; {len(missing)} not found in the paper" if missing else "")
                 + (f"; {len(readings)} found only in an AI reading of a picture (to be checked)" if readings else "") + ".")  # fmt: skip
        out.append(_check("quote_on_page", g, "The paper's words found on the page", FAIL if bad else WARN if readings else PASS,
                          words, wrong_page=wrong_page, not_found=missing, picture_reading=readings))  # fmt: skip
    unverified = [p["n"] for p in points if p.get("quote_unverified")]
    out.append(_check("quote_unverified", g, "Quotes code did not find", INFO,
                      f"{_plural(len(unverified), 'point')} carry words the AI gave as a quote that code did not find (shown apart, never as a quote).",
                      points=unverified))  # fmt: skip
    bad_class = [
        p["n"]
        for p in points
        if p.get("label") not in LABELS or not str(p.get("shown_label") or "").strip()
    ]
    out.append(_check("result_class", g, "Every point has its result class", FAIL if bad_class else PASS,
                      f"{_plural(len(bad_class), 'point')} have no known result class." if bad_class else "Every point has its result class.",
                      points=bad_class))  # fmt: skip
    counts = view["counts"]
    by_label, by_shown = (
        counts.get("by_label") or {},
        counts.get("by_shown_label") or {},
    )
    n = counts["points"]
    sums = [sum(by_label.values()), sum(by_shown.values())]
    out.append(_check("class_counts_add_up", g, "The counts by class add up", PASS if sums == [n, n] and n == len(points) else FAIL,
                      " + ".join(str(v) for v in by_shown.values()) + f" = {sums[1]} by shown class, {sums[0]} by label; {n} points"
                      + ("" if sums == [n, n] else ": they differ"), by_shown_label=by_shown))  # fmt: skip
    out += _severity(view, rules)
    out += _checklist(conn, run, view)
    sent = {m for _p, c in _issued_rows(view) for m in (c.get("lines") or [c.get("n")])}
    silent = [p["n"] for p in points if p["n"] not in sent and p.get("label") in ("Not met", "Question", "AI opinion")
              and not str(p.get("code_note") or "").strip() and not p.get("compared")]  # fmt: skip
    out.append(_check("not_sent_with_reason", g, "Points kept off the comments say why", FAIL if silent else PASS,
                      f"{_plural(len(silent), 'finding')} are in no comment and carry no reason." if silent
                      else "Every finding kept off the comments carries its reason (or is a Met, a Does not apply, or compared by code).",
                      points=silent))  # fmt: skip
    out.append(_quote_support(view))
    return out


def _severity(view: dict, rules) -> list[dict]:
    from . import aim_review_ai_first as F
    from . import aim_review_card as K

    rows = _issued_rows(view)
    by = view["counts"].get("by_severity") or {}
    problems = []
    if sum(by.values()) != len(rows):
        problems.append(
            f"the tiles count {sum(by.values())} comments and confirmations, the page holds {len(rows)}"
        )
    tiles = Counter(c.get("severity") for _p, c in rows)
    for k, v in by.items():
        if v and tiles.get(k, 0) != v:
            problems.append(f"{k}: tile {v}, rows {tiles.get(k, 0)}")
    rows_off = []
    # the class the card itself gives (`aim_review_ai_first.card`); also how far a stored "should fix" may be shown
    stored_rule = K.RULE_STORED_SEVERITY in (rules or ())
    if K.RULE_AI_FIRST in (rules or ()):
        by_n = {p["n"]: p for p in view["points"]}
        for part, c in rows:
            if part != "comment" or c.get(F.AS_DECIDED):
                continue
            members = [by_n[m] for m in sorted(c.get("lines") or [c["n"]]) if m in by_n]
            want = (
                min(
                    (F.severity_of(m, stored=stored_rule) for m in members),
                    key=K.SEVERITIES.index,
                )
                if members
                else None
            )
            if want and c.get("severity") != want:
                rows_off.append(
                    {
                        "comment": c["n"],
                        "shown": c.get("severity"),
                        "stored_label_gives": want,
                    }
                )
    if rows_off:
        problems.append(
            f"{_plural(len(rows_off), 'comment')} shown in another class than the AI's own label gives"
        )
    downgraded, with_stored = [], 0
    by_point = {p["n"]: p for p in view["points"]}
    for c in view.get("comments") or []:
        stored = [m.group(1) for n in (c.get("lines") or [c["n"]]) if n in by_point
                  for m in [_STORED_SEVERITY.search(str(by_point[n].get("code_note") or ""))] if m]  # fmt: skip
        if not stored:
            continue
        with_stored += 1
        top = (
            "must fix"
            if "must fix" in stored
            else "should fix"
            if "should fix" in stored
            else None
        )
        if _below_stored(K, top, c.get("severity"), stored_rule):
            downgraded.append(
                {"comment": c["n"], "stored": top, "shown": c.get("severity")}
            )
    if downgraded:
        problems.append(
            f"{_plural(len(downgraded), 'comment')} stored as a defect (must fix or should fix) shown and exported as "
            + " or ".join(sorted({str(d["shown"]) for d in downgraded}))
        )
    rows_off += downgraded
    comments = len(view.get("comments") or [])
    unknown = (
        bool(comments) and not with_stored
    )  # no comment keeps the AI's stored severity: a downgrade cannot be seen
    status = FAIL if problems else CANNOT if unknown else PASS
    words = ("; ".join(problems) if problems else
             f"The {len(rows)} rows' classes match the tiles, but none of the {comments} comments keeps the AI's stored severity "
             "(must fix / should fix), so a defect shown as advice cannot be checked." if unknown
             else f"The {len(rows)} rows' classes match the tiles"
             + (" and the AI's own labels" if K.RULE_AI_FIRST in (rules or ()) else "")
             + f"; {with_stored} comments keep their stored severity, none shown below it.")  # fmt: skip
    return [_check("severity_stored_shown", "points", "Severity stored = severity shown", status, words, rows=rows_off,
                   comments_with_stored_severity=with_stored), *_confirm_severity(view, by_point)]  # fmt: skip


def _below_stored(K, top: str | None, shown, stored_rule: bool) -> bool:
    """A comment shown below the AI's stored severity. "must fix" is shown only as Must fix. Under the card rule
    `stored_severity` a "should fix" is shown as Should fix or higher (`K.SEVERITIES` order); without it (an older signed
    review, which has no Should fix class) it may not be shown as a Recommendation or a Clarification."""
    if top == "must fix":
        return shown != K.MUST_FIX
    if top != "should fix":
        return False
    if not stored_rule:
        return shown in (K.RECOMMEND, K.CLARIFY)
    return shown not in K.SEVERITIES or K.SEVERITIES.index(shown) > K.SEVERITIES.index(
        K.SHOULD_FIX
    )


def _confirm_severity(view: dict, by_point: dict) -> list[dict]:
    """Please-confirm rows whose point the AI stored as a defect (must fix / should fix). A please-confirm row is a question to
    the engineer by design (a value left open, a hold), so its class is not compared with the stored one: CANNOT CHECK, counted."""
    held = []
    for c in view.get("confirmations") or []:
        notes = [
            str(by_point[n].get("code_note") or "")
            for n in (c.get("lines") or [])
            if n in by_point
        ]
        found = {
            m.group(1) for t in notes for m in [_STORED_SEVERITY.search(t)] if m
        } & {"must fix", "should fix"}
        if found:
            held.append(
                {
                    "confirmation": c.get("n"),
                    "stored": "must fix" if "must fix" in found else "should fix",
                }
            )
    if not held:
        return []
    return [_check("severity_confirm_rows", "points", "Stored defects shown as please-confirm", CANNOT,
                   f"{_plural(len(held), 'please-confirm row')} hold a point the AI stored as a defect; a please-confirm row "
                   "is a question by design, so its class is not compared (cannot check).", rows=held)]  # fmt: skip


def _coverage(view: dict) -> dict | None:
    """The run's own account of its checklist (`focused_items.record`: "items N; raised R; no_defect D; not_applicable A; not_judged
    K"), or None for a review that kept none."""
    from .aim_review.focused_items import COVERAGE_STEP

    for c in view.get("calls") or []:
        if (
            isinstance(c, dict)
            and c.get("step") == COVERAGE_STEP
            and c.get("code") == "coverage"
        ):
            got = {
                k: int(v)
                for k, v in re.findall(r"(\w+) (\d+)", str(c.get("note") or ""))
            }
            if "items" in got:
                return got
    return None


def _checklist(conn, run: dict, view: dict) -> list[dict]:
    from .aim_review import NOT_JUDGED
    from .aim_review.focused_items import COVERAGE_STEP

    g = "points"
    body = None
    key, sha = run.get("checklist_key"), run.get("checklist_sha256")
    if key and sha:
        with contextlib.suppress(Exception):
            row = conn.execute(
                f"SELECT body_json FROM {aim_review_store.CHECKLISTS} WHERE key = ? AND sha256 = ?",
                (key, sha),
            ).fetchone()
            body = _json(row["body_json"], None) if row else None
    items = (
        [
            it["id"]
            for it in (body or {}).get("items") or []
            if isinstance(it, dict) and it.get("id")
        ]
        if isinstance(body, dict)
        else []
    )
    account = _coverage(view)
    out = []
    if account is not None:
        k, n = account.get("not_judged", 0), account["items"]
        lines = [p for p in view["points"] if NOT_JUDGED in {x.strip().split(":", 1)[0].strip() for x in str(p.get("code_note") or "").split(";")}
                 or _NJ_GROUP.match(str(p.get("comment") or ""))]  # fmt: skip
        on_page = sum(_items_in(p) for p in lines)
        status = PASS if not k else FAIL if on_page < k else WARN
        out.append(_check("checklist_items_judged", g, "Every item on the list of checks answered", status,
                          f"The review's own account: {n} items; {account.get('raised', 0)} raised, {account.get('no_defect', 0)} no defect, "
                          f"{account.get('not_applicable', 0)} not applicable, {k} not judged"
                          + ("." if not k else f" ({on_page} of them on All points as not judged, left for the engineer)."),
                          items=n, not_judged=k, on_all_points=on_page))  # fmt: skip
    else:
        stored = {v for r in conn.execute(f"SELECT requirement_item_id, item_id FROM {aim_review_store.LINES} WHERE run_id = ?",
                                          (run["run_id"],)) for v in (r["requirement_item_id"], r["item_id"]) if v}  # fmt: skip
        if items and not stored:
            out.append(_check("checklist_items_judged", g, "Every item on the list of checks answered", WARN,
                              f"The stored checklist holds {len(items)} items, but no line carries an item id and no account was kept: "
                              "no item can be traced to an answer.", untraced=len(items)))  # fmt: skip
        elif not items or not stored:
            out.append(_check("checklist_items_judged", g, "Every item on the list of checks answered", CANNOT,
                              "This review kept no account of its checklist items (an older review)."))  # fmt: skip
        else:
            unjudged = [i for i in items if i not in stored]
            out.append(_check("checklist_items_judged", g, "Every item on the list of checks answered", FAIL if unjudged else PASS,
                              f"{len(unjudged)} of {len(items)} items on the list of checks have no line." if unjudged
                              else f"All {len(items)} items on the list of checks have their line.", items=unjudged, total=len(items)))  # fmt: skip
    if account is not None and items:
        same = account["items"] == len(items)
        out.append(_check("checklist_size", g, "One checklist size everywhere", PASS if same else FAIL,
                          f"The checklist holds {len(items)} items (screen and file); the review's account counts {account['items']}"
                          + ("." if same else ": the two numbers stand in one file with no word on the difference."),
                          stored=len(items), account=account["items"]))  # fmt: skip
    else:
        out.append(_check("checklist_size", g, "One checklist size everywhere", CANNOT, "No checklist or no account of it is stored."))  # fmt: skip
    shown_failed = {
        s_["step"] for s_ in view.get("steps_not_applied") or [] if isinstance(s_, dict)
    }
    out.append(_check("items_left_not_a_failed_step", "how", "Items left for the engineer are not called a step that did not run",
                      FAIL if COVERAGE_STEP in shown_failed else PASS,
                      "The items left for the engineer are listed under 'steps that did not run' (the step ran; items were left)."
                      if COVERAGE_STEP in shown_failed else "No item left for the engineer is shown as a step that did not run."))  # fmt: skip
    dropped = (
        [d for d in (body or {}).get("dropped") or [] if isinstance(d, dict)]
        if isinstance(body, dict)
        else []
    )
    no_why = [
        i for i, d in enumerate(dropped, 1) if not str(d.get("why") or "").strip()
    ]
    out.append(_check("dropped_with_reason", g, "Items set aside say why", CANNOT if not isinstance(body, dict) else FAIL if no_why else PASS,
                      "The list of checks this review used is not stored." if not isinstance(body, dict)
                      else f"{len(no_why)} of {len(dropped)} items set aside carry no reason." if no_why
                      else f"{_plural(len(dropped), 'item')} set aside, each with its reason.", set_aside=len(dropped), without_reason=no_why))  # fmt: skip
    return out


def _quote_support(view: dict) -> dict:
    from .aim_review import support

    ran = any(c.get("step") == support.STEP for c in view.get("calls") or [])
    kinds = Counter()
    for p in view["points"]:
        for part in str(p.get("code_note") or "").split(";"):
            part = part.strip()
            if not part.startswith(support.NOTE + ":"):
                continue
            kinds["partial" if "part of the claim" in part else "corrected" if "corrected" in part
                  else "held" if "held" in part else "none" if "does not show" in part else "other"] += 1  # fmt: skip
    if not ran and not kinds:
        return _check(
            "quote_support",
            "points",
            "Does each quote show its claim",
            CANNOT,
            "The quote-support step did not run on this review.",
        )
    return _check("quote_support", "points", "Does each quote show its claim", INFO,
                  f"Stored per point: partial {kinds['partial']}, none {kinds['none'] + kinds['held']} (held {kinds['held']}), "
                  f"corrected {kinds['corrected']}; a quote that shows its claim in full leaves no mark, so 'full' is the rest of the "
                  "points it was asked about.", **dict(kinds))  # fmt: skip


# ------------------------------------------------------------------ comments, to confirm, all points


def _comments(conn, run: dict, view: dict) -> list[dict]:
    g = "comments"
    out = []
    ns = {p["n"] for p in view["points"]}
    stray = [
        f"{part} {c['n']}"
        for part, c in _issued_rows(view)
        if any(m not in ns for m in (c.get("lines") or [c.get("n")]))
    ]
    out.append(_check("rows_on_all_points", g, "Every comment's points are on All points", FAIL if stray else PASS,
                      f"{_plural(len(stray), 'row')} name a point that is not on All points." if stray
                      else "Every comment's and every confirmation's points are on All points.", rows=stray))  # fmt: skip
    try:
        k = aim_review_contractor.counts_of(view)
        adds = (
            k["in_file"] + k["not_issued"] == k["points"]
            and sum(k["reasons"].values()) == k["not_issued"]
        )
        out.append(_check("issued_split", g, "Issued and not issued add up", PASS if adds else FAIL,
                          f"{k['points']} reviewed, {k['in_file']} in the file, {k['not_issued']} not issued"
                          + (": " + "; ".join(f"{v} {r}" for r, v in k["reasons"].items()) if k["reasons"] else "")
                          + ("" if adds else " - they do not add up") + ".", **{x: k[x] for x in ("points", "in_file", "not_issued")}))  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - the check says it could not run (CANNOT CHECK), never a failed audit
        log.warning("review audit: a check could not run (%s)", type(exc).__name__)
        out.append(
            _check(
                "issued_split",
                g,
                "Issued and not issued add up",
                CANNOT,
                f"The count failed ({type(exc).__name__}).",
            )
        )
    company, known = _company(conn, run)
    if not known:
        out.append(_check("audience_words", g, "Words fit who answers the paper", CANNOT,
                          "Who issued the paper could not be read, so the words could not be checked against it."))  # fmt: skip
    elif company:
        contract = norm((view.get("identity") or {}).get("kind")) == norm(
            paper_issuer.CONTRACT_KIND
        )
        # on a contract the parties (contractor, vendors, suppliers) are named by the contract itself: the rows may name them
        wrong = [] if contract else [f"{part} {c['n']}" for part, c in _issued_rows(view)
                 if _AUDIENCE.search(" ".join(_outside_quotes(c.get(f) or "") for f in ("title", "we_ask", "comment", "ask")))]  # fmt: skip
        out.append(_check("audience_words", g, "Words fit who answers the paper", FAIL if wrong else PASS,
                          f"The COMPANY issued this paper ({company}), but {_plural(len(wrong), 'row')} address a vendor or contractor."
                          if wrong else "A contract: the rows may name the parties it names." if contract
                          else "The COMPANY issued this paper and no row addresses a vendor or contractor.", rows=wrong))  # fmt: skip
    else:
        out.append(
            _check(
                "audience_words",
                g,
                "Words fit who answers the paper",
                PASS,
                "A contractor's paper: rows may address the contractor.",
            )
        )
    keys: dict[tuple, list[str]] = {}
    for part, c in _issued_rows(view):
        if str(c.get("standard") or "").strip() and str(c.get("clause") or "").strip():
            keys.setdefault((norm(c["standard"]), norm(c["clause"])), []).append(
                f"{part} {c['n']}"
            )
    dup = [v for v in keys.values() if len(v) > 1]
    out.append(_check("duplicate_clause", g, "Possible duplicates (same clause)", WARN if dup else PASS,
                      f"{_plural(len(dup), 'clause')} cited by more than one issued row: possible duplicate." if dup
                      else "No two issued rows cite the same clause.", groups=dup))  # fmt: skip
    from .aim_review import comment_bar

    by_point = {p["n"]: p for p in view["points"]}
    doubted = []
    for part, c in _issued_rows(view):
        notes = " ".join(
            str((by_point.get(n) or {}).get("code_note") or "")
            for n in c.get("lines") or [c["n"]]
        )
        notes += " " + " ".join(
            str(c.get(f) or "") for f in ("code_note", "team_note", "note")
        )
        if comment_bar.CHECKER_NO_DEFECT in notes or _NOT_SHOWN.search(notes):
            doubted.append(f"{part} {c['n']}")
    out.append(_check("issued_checker_doubts", g, "Issued rows the second reader or the quote check doubts", FAIL if doubted else PASS,
                      f"{_plural(len(doubted), 'issued row')} carry the checker's 'no defect stated' or the quote check's 'the quote does "
                      "not show the claim': issued as a finding though the check doubts it." if doubted
                      else "No issued row carries a doubt from the checker or the quote check.", rows=doubted))  # fmt: skip
    nodefect = [f"comment {c['n']}" for c in view.get("comments") or []
                if _NO_DEFECT.search(" ".join(str(c.get(f) or "") for f in ("title", "we_ask", "comment", "team_note", "note")))]  # fmt: skip
    out.append(_check("issued_says_no_defect", g, "Issued rows that say there is nothing to fix", FAIL if nodefect else PASS,
                      f"{_plural(len(nodefect), 'issued comment')} say in their own words there is no defect or it is covered elsewhere."
                      if nodefect else "No issued comment says there is no defect.", rows=nodefect))  # fmt: skip
    return out


# ------------------------------------------------------------------ how it was made


def _lane(call: dict) -> str:
    engine = str(call.get("engine") or "")
    model = str(call.get("model") or "")
    if call.get("step") in BOOKKEEPING_STEPS or model == "code":
        return "code"
    if engine == APP_ENGINE:
        return "app"
    if engine == LOCAL_ENGINE:
        return "local"
    if model.lower().startswith("claude") and (
        (call.get("usd") or 0) > 0 or (call.get("input_tokens") or 0) > 0
    ):
        return "paid api"
    return "other"


def _record(conn, run: dict, view: dict) -> dict:
    """The run record (`review_runs`: model and outcome) against what the run's own steps and lines say."""
    row = None
    with contextlib.suppress(Exception):
        row = conn.execute(
            "SELECT model_name, outcome_json FROM review_runs WHERE id = ?",
            (run["run_id"],),
        ).fetchone()
    if row is None:
        return _check(
            "run_record_true",
            "how",
            "The run record says what ran",
            CANNOT,
            "No run record is stored.",
        )
    outcome = _json(row["outcome_json"], {}) or {}
    calls = [c for c in view.get("calls") or [] if isinstance(c, dict)]
    app = sorted(
        {str(c.get("model") or "") for c in calls if c.get("engine") == APP_ENGINE}
    )
    reasoning = [c for c in calls if _lane(c) not in ("code", "")]
    models = {str(c.get("model") or "") for c in reasoning}
    problems = []
    named = outcome.get("answer_model")
    if named and reasoning and named not in models:
        problems.append(
            f"it names {named} as the model, but no reasoning step ran on it"
        )
    steps = (
        (outcome.get("engine_ran") or {}).get("claude_steps")
        if isinstance(outcome.get("engine_ran"), dict)
        else None
    )
    if steps is not None and not steps and app:
        problems.append(
            f"it lists no Claude step, but {_plural(sum(1 for c in calls if c.get('engine') == APP_ENGINE), 'step')} ran on the connected Claude app"
        )
    n = outcome.get("points")
    if isinstance(n, int) and n != len(view["points"]):
        problems.append(f"it counts {n} points; the review holds {len(view['points'])}")
    return _check("run_record_true", "how", "The run record says what ran", FAIL if problems else PASS,
                  "The run record (review list): " + "; ".join(problems) + "." if problems else "The run record agrees with the steps and the points.",
                  record_model=named, record_points=n, steps_on_app=len([c for c in calls if c.get("engine") == APP_ENGINE]))  # fmt: skip


def _how(view: dict, run: dict) -> list[dict]:
    g = "how"
    calls = [c for c in view.get("calls") or [] if isinstance(c, dict)]
    out = []
    steps = list(dict.fromkeys(str(c.get("step") or "") for c in calls))
    out.append(_check("steps_recorded", g, "Every step's record", PASS if calls else FAIL,
                      f"{_plural(len(steps), 'step')} recorded with {_plural(len(calls), 'call')}." if calls
                      else "The review holds no record of its steps.", steps=steps))  # fmt: skip
    shown = {s["step"] for s in view.get("steps_not_applied") or []}
    failed = [s for s in steps if s and any(c.get("ok") is False for c in calls if c.get("step") == s)
              and not any(c.get("ok") is not False for c in calls if c.get("step") == s)]  # fmt: skip
    hidden = [s for s in failed if s not in shown and not run.get("stop_reason")]
    out.append(_check("failed_steps_shown", g, "A failed step is shown as not run", FAIL if hidden else PASS,
                      f"{_plural(len(hidden), 'step')} failed and the page does not say so." if hidden
                      else f"{_plural(len(failed), 'step')} failed, each shown." if failed else "No step failed.",
                      steps=hidden, shown_not_run=sorted(shown)))  # fmt: skip
    from .aim_review.second_read import OFFERED_LABELS

    offered = [p for p in view["points"] if p.get("label") in OFFERED_LABELS and not p.get("compare_kind") and not p.get("compared")
               and not p.get("deferred") and "provisional" not in str(p.get("code_note") or "")]  # fmt: skip
    marked = [
        p
        for p in view["points"]
        if TWO_READERS_AGREE in str(p.get("code_note") or "")
        or READERS_DIFFER in str(p.get("code_note") or "")
    ]
    checking = [
        c for c in calls if c.get("step") in CHECKING_STEPS and c.get("ok") is not False
    ]
    ran = sorted({str(c.get("step")) for c in checking})
    if not offered and not marked and not checking:
        out.append(_check("second_look", g, "The second look at faults", PASS, "No finding needed a second look (none the AI alone decided)."))  # fmt: skip
    elif not checking and not marked:
        out.append(_check("second_look", g, "The second look at faults", FAIL,
                          f"{_plural(len(offered), 'finding')} the AI alone decided, and no checking step ran.",
                          points=[p["n"] for p in offered]))  # fmt: skip
    else:
        out.append(_check("second_look", g, "The second look at faults", PASS,
                          f"Checking steps that ran: {', '.join(ran) or 'none'}; {len(marked)} findings carry the second reader's mark.",
                          steps=ran))  # fmt: skip
    # the page's own sentence (HowReviewMade.tsx): it counts only the second reader's step
    if checking and not any(c.get("step") == "aim_second_read" for c in calls):
        out.append(_check("second_look_shown", g, "The page tells the second look truly", FAIL,
                          f"The page says 'No second look is recorded for this review', though {_plural(len(ran), 'checking step')} ran "
                          f"({', '.join(ran)}): it counts only the second reader's step.", steps=ran))  # fmt: skip
    else:
        out.append(_check("second_look_shown", g, "The page tells the second look truly", PASS,
                          "The page's second-look sentence rests on the steps that ran."))  # fmt: skip
    lanes: dict[str, set] = {}
    for c in calls:
        lanes.setdefault(_lane(c), set()).add(str(c.get("step") or ""))
    no_model = sorted(
        {
            str(c.get("step"))
            for c in calls
            if not str(c.get("model") or "").strip() and _lane(c) != "code"
        }
    )
    bad = sorted(lanes.get("local", set()) | lanes.get("paid api", set()))
    out.append(_check("model_per_step", g, "Which AI ran each step", FAIL if bad or no_model else PASS,
                      ("Steps that reasoned on this computer or on the paid Claude service: " + ", ".join(bad) + ". " if bad else "")
                      + ("Steps that do not name the AI that ran them: " + ", ".join(no_model) + "." if no_model else "")
                      or "Every reasoning step ran on the connected Claude app (or Claude) and names the AI.",
                      lanes={k: sorted(v) for k, v in lanes.items()}))  # fmt: skip
    return out


# ------------------------------------------------------------------ counts and the CRS file


def _cells(ws) -> list[list]:
    return [list(r) for r in ws.iter_rows(values_only=True)]


def _table(ws) -> tuple[list[str], list[list]]:
    rows = _cells(ws)
    top = next(
        (i for i, r in enumerate(rows) if r and r[0] == aim_review_sheet.FIRST_HEADER),
        None,
    )
    if top is None:
        return [], []
    head = [str(h or "") for h in rows[top]]
    return head, [r for r in rows[top + 1 :] if any(c is not None for c in r)]


def _blank(v) -> bool:
    return v is None or str(v).strip() == ""


def _heading_only(v) -> bool:
    """A "We ask" cell that holds only the contract-gap heading (and punctuation): no request of its own."""
    text = str(v or "")
    head = paper_issuer.contract_gap()
    return head in text and not re.sub(r"[\W_]+", "", text.replace(head, ""))


def _crs(conn, run: dict, view: dict, data: bytes | None, given: bool) -> list[dict]:
    from openpyxl import load_workbook

    from .crs_export import HEADERS as CLIENT_HEADERS

    g = "crs"
    src = "the downloaded file" if given else "the team file as built now"
    out = []
    if data is None:
        return [
            _check(
                "crs_file", g, "The CRS file", CANNOT, "No file could be built or read."
            )
        ]
    try:
        wb = load_workbook(BytesIO(data), read_only=False)
    except Exception as exc:  # noqa: BLE001 - the check says it could not run (CANNOT CHECK), never a failed audit
        log.warning("review audit: a check could not run (%s)", type(exc).__name__)
        return [
            _check(
                "crs_file",
                g,
                "The CRS file",
                FAIL,
                f"{src} cannot be opened ({type(exc).__name__}).",
            )
        ]
    if "CRS" in wb.sheetnames and aim_review_sheet.SUMMARY not in wb.sheetnames:
        return _client_crs(wb["CRS"], view, src, CLIENT_HEADERS)
    points, comments, confirmations = (
        view["points"],
        view.get("comments") or [],
        view.get("confirmations") or [],
    )
    summary_text = (
        " ".join(
            str(c)
            for r in _cells(wb[aim_review_sheet.SUMMARY])
            for c in r
            if c is not None
        )
        if aim_review_sheet.SUMMARY in wb.sheetnames
        else ""
    )
    m = _POINTS_REVIEWED.search(summary_text)
    out.append(_check("first_sheet_statement", g, "The first sheet states the counts",
                      PASS if m and int(m.group(1)) == len(points) else FAIL,
                      f"{src}: '{m.group(0)}' for {len(points)} points." if m else f"{src}: the first sheet states no 'N points reviewed'."))  # fmt: skip
    clash = [
        f"'{x.group(0)}' (the {int(x.group(1)) - int(x.group(2))} rows beyond the comments are please-confirm rows and points not issued, "
        "which the line leaves out)"
        for x in _AS_COMMENTS.finditer(summary_text)
        if int(x.group(1)) != int(x.group(2))
    ]
    company_paper = _company(conn, run)[0]
    # on a COMPANY-issued paper "the internal file" is a different file from this one: only "in this file" counts
    files = sorted(
        {
            int(x.group(1))
            for x in (_THIS_FILE if company_paper else _IN_FILE).finditer(summary_text)
        }
    )
    if len(files) > 1:
        clash.append(
            "the first sheet gives "
            + " and ".join(str(n) for n in files)
            + " as the rows in the file"
        )
    out.append(_check("first_sheet_consistent", g, "The first sheet's lines agree with each other", FAIL if clash else PASS,
                      f"{src}: " + "; ".join(clash) + ": a reader cannot tell how many rows the file holds." if clash
                      else f"{src}: the first sheet's count lines agree.", lines=len(clash)))  # fmt: skip
    confirm_name = aim_review_sheet.confirm_sheet(view)
    tabs = (
        (aim_review_sheet.COMMENTS, len(comments)),
        (confirm_name, len(confirmations)),
        (aim_review_sheet.ALL_POINTS, len(points)),
    )
    got = {
        name: (len(_table(wb[name])[1]) if name in wb.sheetnames else None)
        for name, _n in tabs
    }
    off = [f"{name}: {got[name]} rows, page {n}" for name, n in tabs if got[name] != n]
    out.append(_check("rows_per_tab", g, "Rows per tab = the page", FAIL if off else PASS,
                      f"{src}: " + ("; ".join(off) if off else ", ".join(f"{name} {n}" for name, n in tabs)) + ".", rows=got))  # fmt: skip
    blanks, whole = [], []
    for name in (aim_review_sheet.COMMENTS, confirm_name):
        if name not in wb.sheetnames:
            continue
        head, rows = _table(wb[name])
        for r in rows:
            why_no_book = any(
                _KNOWLEDGE_ROW.search(str(r[head.index(c)] or ""))
                for c in ("Rule says", "Basis")
                if c in head
            )
            for col in (
                "Severity",
                "We ask",
                "Page",
                "Standard",
                "Paper says",
                "Comment",
            ):
                if col == "Standard" and why_no_book:
                    continue
                if col in head and _blank(r[head.index(col)]):
                    blanks.append(f"{name} row {r[0]}: {col}")
                elif (
                    col == "We ask"
                    and col in head
                    and _heading_only(r[head.index(col)])
                ):
                    blanks.append(f"{name} row {r[0]}: {col} (only the heading)")
    eq_row = (
        next(
            (
                r
                for r in _cells(wb[aim_review_sheet.SUMMARY])
                if r and r[0] == "Equipment type"
            ),
            None,
        )
        if aim_review_sheet.SUMMARY in wb.sheetnames
        else None
    )
    if (
        eq_row is not None
        and _blank(eq_row[1] if len(eq_row) > 1 else None)
        and str((view.get("identity") or {}).get("equipment_type") or "").strip()
    ):
        blanks.append("Summary: Equipment type")
    out.append(_check("cells_filled", g, "No blank cell where a reader needs a value", FAIL if blanks else PASS,
                      f"{src}: {_plural(len(blanks), 'blank cell')} with no word saying why." if blanks
                      else f"{src}: every issued row has its class, ask, page, the paper's words and its standard (or says why none).",
                      cells=blanks))  # fmt: skip
    if aim_review_sheet.ALL_POINTS in wb.sheetnames:
        head, rows = _table(wb[aim_review_sheet.ALL_POINTS])
        db = dict(enumerate(aim_review_store.lines(conn, run["run_id"]), 1))
        by_n = {p["n"]: p for p in points}
        differ = []
        for r in rows:
            n = r[0]
            p = by_n.get(n)
            if p is None:
                continue
            ln = db.get(n) or {}
            page_cell = r[head.index("Page")] if "Page" in head else None
            quote_cell = str(r[head.index("Quote")] or "") if "Quote" in head else ""
            if any(CUT_MARK in str(c) for c in r if c is not None):
                whole.append(n)
            if (page_cell if page_cell not in ("",) else None) != ln.get(
                "page"
            ) or quote_cell.strip() != str(ln.get("quote") or "").strip():
                differ.append(n)
        out.append(_check("rows_match_database", g, "Every row's page and quote = the database", FAIL if differ else PASS,
                          f"{src}: {_plural(len(differ), 'row')} on All points differ from the stored line." if differ
                          else f"{src}: every All points row's page and quote equal the stored line.", points=differ))  # fmt: skip
        out.append(_check("no_cut_on_all_points", g, "All points holds every text whole", FAIL if whole else PASS,
                          f"{src}: {_plural(len(whole), 'row')} on All points carry the cut mark." if whole
                          else f"{src}: no text on All points is cut.", points=whole))  # fmt: skip
    failed_steps = [s["step"] for s in view.get("steps_not_applied") or []]
    unjudged = (_coverage(view) or {}).get("not_judged", 0)
    unknown = False
    if _coverage(view) is None:  # an older review: the items with no line of their own
        cl = None
        with contextlib.suppress(Exception):
            cl = next(
                c
                for c in _checklist(conn, run, view)
                if c["id"] == "checklist_items_judged"
            )
        got = cl["evidence"].get("items") if cl else None
        unjudged = len(got) if isinstance(got, list) else 0
        unknown = cl is None or not isinstance(got, list)
    if view.get("status") == "completed" and (failed_steps or unjudged):
        says = (
            ("did not run" in summary_text or "not applied" in summary_text)
            if failed_steps
            else True
        )
        says = says and ("not judged" in summary_text if unjudged else True)
        out.append(_check("completed_says_gaps", g, "A completed review says what it did not do", PASS if says else FAIL,
                          f"{src}: the review is shown completed with {_plural(unjudged, 'item')} not answered and "
                          f"{_plural(len(failed_steps), 'step')} not run; the Summary {'says so' if says else 'does not say so'}."))  # fmt: skip
    elif view.get("status") == "completed" and unknown:
        out.append(_check("completed_says_gaps", g, "A completed review says what it did not do", CANNOT,
                          f"{src}: the checklist's account could not be read, so what the review left undone is not known."))  # fmt: skip
    else:
        out.append(_check("completed_says_gaps", g, "A completed review says what it did not do", PASS,
                          "Nothing left undone to state." if view.get("status") == "completed" else f"The review is {view.get('status')}: its Summary says so."))  # fmt: skip
    company, known = _company(conn, run)
    if not known and confirm_name in wb.sheetnames:
        out.append(_check("confirm_sheet_audience", g, "The To-confirm sheet's header fits who answers", CANNOT,
                          "Who issued the paper could not be read."))  # fmt: skip
    if company and confirm_name in wb.sheetnames:
        head_text = " ".join(
            str(c) for r in _cells(wb[confirm_name])[:3] for c in r if c is not None
        )
        vendor = bool(_VENDOR.search(head_text))
        out.append(_check("confirm_sheet_audience", g, "The To-confirm sheet's header fits who answers", FAIL if vendor else PASS,
                          f"{src}: the COMPANY issued this paper, but the header of {confirm_name} asks the vendor." if vendor
                          else f"{src}: the header of {confirm_name} does not address a vendor."))  # fmt: skip
    out.append(_app_tokens(view, wb, src))
    out.append(_issued_counts(view, wb, src))
    return out


def _app_tokens(view: dict, wb, src: str) -> dict:
    calls = [c for c in view.get("calls") or [] if isinstance(c, dict)]
    zero = [
        str(c.get("step"))
        for c in calls
        if c.get("engine") == APP_ENGINE and not (c.get("input_tokens") or 0)
    ]
    if not zero:
        return _check(
            "app_tokens_reported",
            "crs",
            "Cost columns for the connected Claude app",
            PASS,
            "No call on the connected app shows 0 tokens.",
        )
    how = aim_review_sheet.HOW
    text = (
        " ".join(str(c) for r in _cells(wb[how]) for c in r if c is not None)
        if how in wb.sheetnames
        else ""
    )
    ok = NOT_REPORTED in text
    # the app lane records no input tokens by design (`host_model`: the app reports none; output is an estimate from the answer's
    # length), so a 0 there is an unknown shown as a number: a WARN for the file's wording, not a failed review
    return _check("app_tokens_reported", "crs", "Cost columns for the connected Claude app", PASS if ok else WARN,
                  f"{src}: {_plural(len(zero), 'call')} on the connected Claude app show 0 tokens"
                  + ("; the file says the app does not report them." if ok else f" without saying '{NOT_REPORTED}'."),
                  steps=sorted(set(zero)))  # fmt: skip


def _client_crs(ws, view: dict, src: str, headers: list[str]) -> list[dict]:
    g = "crs"
    rows = _cells(ws)
    top = next((i for i, r in enumerate(rows) if r and r[0] == headers[0]), None)
    if top is None or [str(h) for h in rows[top][: len(headers)]] != list(headers):
        return [
            _check(
                "client_columns",
                g,
                "The seven columns",
                FAIL,
                f"{src}: the seven headers are not found.",
            )
        ]
    data = [r for r in rows[top + 1 :] if any(c is not None for c in r[: len(headers)])]
    blank = [r[0] for r in data if any(_blank(c) for c in r[:5])]
    numbers = [r[0] for r in data]
    want = aim_review_contractor.counts_of(view)["rows"]
    return [
        _check("client_rows", g, "Rows = issued comments and please-confirm questions", PASS if len(data) == want else FAIL,
               f"{src}: {len(data)} rows, {want} issued."),
        _check("client_numbers", g, "Rows numbered 1..N", PASS if numbers == list(range(1, len(data) + 1)) else FAIL,
               f"{src}: rows numbered {numbers[:3]}...{numbers[-1:] if numbers else ''}."),
        _check("client_cells_filled", g, "Every row's columns filled", FAIL if blank else PASS,
               f"{src}: {_plural(len(blank), 'row')} with a blank cell among the first five columns (the contractor's response and the"
               " final resolution are left open by design)." if blank else f"{src}: every row's first five columns are filled.", rows=blank),
    ]  # fmt: skip


# ------------------------------------------------------------------ the all-kinds acceptance audit (16 Dec 2026)

_NJ_GROUP = re.compile(r"^(\d+) checklist items not judged")
_OUTSIDE = re.compile(
    r"outside (?:the )?pages? (\d+)\s*(?:to|-|\u2013)\s*(\d+)", re.IGNORECASE
)
_EDITED = re.compile(r"(?:^|;\s*)(?:edited|merged with)\b", re.IGNORECASE)
_KNOWLEDGE_ROW = re.compile(r"engineering (?:knowledge|advice)", re.IGNORECASE)
_LISTED_QUOTE = "listed paper quote verified"
_AS_COMMENTS = re.compile(r"\b(\d+) in this file, as (\d+) comments")
_IN_FILE = re.compile(r"\b(\d+) in (?:this|the internal) file")
_THIS_FILE = re.compile(r"\b(\d+) in this file")
_RAISED_NO_COMMENT = re.compile(r"reported raised", re.IGNORECASE)
_COVERED_BY = re.compile(r"(?:^|; )(K\d+) (?:covered|added) by ([WE]\d{3})\b")


def _items_in(p: dict) -> int:
    m = _NJ_GROUP.match(str(p.get("comment") or ""))
    return int(m.group(1)) if m else 1


def _issued_counts(view: dict, wb, src: str) -> dict:
    """The issued rows counted three ways: the tiles, the one sentence of what is issued (read back from the first sheet) and the
    rows on the sheets. Any difference is a FAIL."""
    tile = {
        "comments": view["counts"].get("comments"),
        "confirmations": view["counts"].get("confirmations"),
    }
    confirm = aim_review_sheet.confirm_sheet(view)
    sheet = {
        "comments": len(_table(wb[aim_review_sheet.COMMENTS])[1])
        if aim_review_sheet.COMMENTS in wb.sheetnames
        else None,
        "confirmations": len(_table(wb[confirm])[1])
        if confirm in wb.sheetnames
        else None,
    }
    sentence = None
    if aim_review_sheet.SUMMARY in wb.sheetnames:
        for r in _cells(wb[aim_review_sheet.SUMMARY]):
            got = next(
                (
                    x
                    for x in map(aim_review_contractor.parse_issued, r)
                    if x is not None
                ),
                None,
            )
            if got is not None:
                sentence = {
                    "comments": got["comments"],
                    "confirmations": got["confirmations"],
                }
                break
    from .aim_review_to_confirm import waiting

    sides = {
        "tile": tile,
        "sheet": sheet,
        **({"sentence": sentence} if sentence else {}),
    }
    off = [
        k
        for k in ("comments", "confirmations")
        if len({str(v[k]) for v in sides.values()}) > 1
    ]
    words = "; ".join(
        f"{k}: " + ", ".join(f"{name} {v[k]}" for name, v in sides.items())
        for k in ("comments", "confirmations")
    )
    held = len(
        waiting(view)
    )  # rows waiting for the engineer: on the sheet, counted as not issued by the sentence
    explained = sentence is not None and off == ["confirmations"] and sentence["confirmations"] + held == tile["confirmations"] == sheet["confirmations"]  # fmt: skip
    return _check("issued_counts_agree", "crs", "Issued rows: tile = sentence = sheet", FAIL if explained or off else PASS,
                  f"{src}: {words}" + ("" if sentence else " (no issued sentence on the first sheet to compare)")
                  + (f"; the difference is {_plural(held, 'row')} waiting for the engineer: on the sheet, counted as not issued"
                     if explained else "") + ".", waiting_rows=held, **sides)  # fmt: skip


def _all_kinds(conn, run: dict, view: dict, scope, withheld: list) -> list[dict]:
    """The checks from the all-kinds acceptance audit of real runs (16 Dec 2026)."""
    from .aim_review import WHY_METHOD, WHY_RULES
    from .aim_review.focused_basis import COVERAGE_STEP
    from .aim_review_to_confirm import waiting

    out = []
    points = view["points"]
    held = {id(c) for c in waiting(view)}  # waiting for the engineer: not issued
    sent = {
        m
        for _p, c in _issued_rows(view)
        if id(c) not in held
        for m in (c.get("lines") or [c.get("n")])
    }
    # a must-check item counted covered only by a point that is not issued
    coverage = [
        c
        for c in view.get("calls") or []
        if isinstance(c, dict) and c.get("step") == COVERAGE_STEP
    ]
    if not coverage:
        out.append(_check("must_check_covered_by_issued", "points", "Must-check items covered by an issued row", CANNOT,
                          "No record of the must-check items' coverage is stored for this review."))  # fmt: skip
    else:
        by_item: dict[str, list[int]] = {}
        for p in points:
            by_item.setdefault(str(p.get("item_id") or ""), []).append(p["n"])
        bad = [f"{k} by {who}" for c in coverage for k, who in _COVERED_BY.findall(str(c.get("note") or ""))
               if not any(n in sent for n in by_item.get(who, []))]  # fmt: skip
        out.append(_check("must_check_covered_by_issued", "points", "Must-check items covered by an issued row", FAIL if bad else PASS,
                          f"{_plural(len(bad), 'must-check item')} counted covered by a point that is not issued." if bad
                          else "Every must-check item counted covered rests on an issued row.", items=bad))  # fmt: skip
    # items whose note says they were reported raised but no comment raises them
    raised = [
        p
        for p in points
        if _RAISED_NO_COMMENT.search(
            " ".join(str(p.get(f) or "") for f in ("comment", "code_note"))
        )
    ]
    n_raised = sum(_items_in(p) for p in raised)
    out.append(_check("raised_but_no_comment", "points", "Findings claimed but never written", FAIL if raised else PASS,
                      f"{_plural(n_raised, 'item')} were reported raised, but no comment raises them." if raised
                      else "No item is said raised without a comment.", points=[p["n"] for p in raised], items=n_raised))  # fmt: skip
    # an item not answered as outside a page range when pages outside it were read
    read: set = set()
    pages_known = True
    try:
        read = {
            p["page"]
            for p in aim_review_pages.build(conn, run, scope)["pages"]
            if p["how"] != aim_review_pages.NOT_READ
        }
    except Exception as exc:  # noqa: BLE001 - CANNOT CHECK below when an item needs the pages
        log.warning("review audit: a check could not run (%s)", type(exc).__name__)
        pages_known = False
    wrong_range = []
    for p in points:
        m = _OUTSIDE.search(str(p.get("comment") or ""))
        if m:
            lo, hi = int(m.group(1)), int(m.group(2))
            if (isinstance(p.get("page"), int) and p["page"] in read) or any(
                n < lo or n > hi for n in read
            ):
                wrong_range.append(p["n"])
    ranged = any(_OUTSIDE.search(str(p.get("comment") or "")) for p in points)
    if not pages_known and ranged:
        out.append(_check("not_judged_outside_range", "points", "Items left as outside the pages reviewed", CANNOT,
                          "Items are left as outside a page range, but the pages read could not be listed."))  # fmt: skip
    else:
        out.append(_check("not_judged_outside_range", "points", "Items left as outside the pages reviewed", FAIL if wrong_range else PASS,
                      f"{_plural(len(wrong_range), 'item')} left unanswered as outside a page range, though the review read pages outside it."
                      if wrong_range else "No item is left as outside a page range that was read.", points=wrong_range))  # fmt: skip
    # the counts the run stored when it ended (`crs_completeness`) against the same counts built today
    comp = _json(run.get("completeness_json"), None)
    if not isinstance(comp, dict):
        out.append(_check("stored_counts_today", "crs", "Counts stored at the end = counts today", CANNOT,
                          "The run stored no counts when it ended."))  # fmt: skip
    else:
        today = {"page": view["counts"].get("points"), "comments": view["counts"].get("comments"),
                 "confirmations": len(view.get("confirmations") or [])}  # fmt: skip
        drift = [
            f"{k}: {comp[k]} then, {v} now"
            for k, v in today.items()
            if isinstance(comp.get(k), int) and comp[k] != v
        ]
        out.append(_check("stored_counts_today", "crs", "Counts stored at the end = counts today", FAIL if drift else PASS,
                          "The counts stored when the run ended differ from today's: " + "; ".join(drift) + "." if drift
                          else "The counts stored when the run ended equal today's.", differ=drift))  # fmt: skip
    # a paper on the list shown before the start given 0 pages
    zero = [str(p["id"]) for p in _listed(run) if p.get("pages_given") == 0]
    no_record = _json(run.get("listed_papers_json"), None) is None
    zero_named = [i for i in zero if _may_read(scope, i)]
    withheld.extend(i for i in zero if i not in zero_named)
    out.append(_check("listed_paper_no_pages", "pages", "Papers on the list given no page", FAIL if zero else CANNOT if no_record else PASS,
                      f"{_plural(len(zero), 'paper')} on the list shown before the start given 0 pages."
                      if zero else "The run kept no record of the papers given." if no_record else "No paper on the list was given 0 pages.", documents=zero_named, not_named=len(zero) - len(zero_named)))  # fmt: skip
    # two issued rows with the same finding (same clause and same subject)
    keys: dict[tuple, list[str]] = {}
    for part, c in _issued_rows(view):
        if str(c.get("clause") or "").strip() and str(c.get("field") or "").strip():
            keys.setdefault(
                (norm(c.get("standard")), norm(c["clause"]), norm(c["field"])), []
            ).append(f"{part} {c['n']}")
    # two issued rows under one title (a reader sees the same heading twice): to look at, never a FAIL by itself
    titled: dict[str, list[str]] = {}
    for part, c in _issued_rows(view):
        if len(norm(c.get("title"))) >= 8:
            titled.setdefault(norm(c["title"]), []).append(f"{part} {c['n']}")
    same = [v for v in keys.values() if len(v) > 1]
    titles_only = [v for v in titled.values() if len(v) > 1 and v not in same]
    by_n = {p["n"]: p for p in points}
    where: dict[tuple, dict] = {}
    for part, c in _issued_rows(view):
        if id(c) in held:
            continue
        for n in c.get("lines") or [c.get("n")]:
            p = by_n.get(n) or {}
            q = norm(p.get("quote"))
            if len(q) >= 12 and isinstance(p.get("page"), int):
                where.setdefault((p["page"], q), {})[f"{part} {c['n']}"] = c
    twice, shared = [], []
    for rows in where.values():
        if len(rows) < 2:
            continue
        cs = list(rows.values())
        titles = [norm(c.get("title")) for c in cs if norm(c.get("title"))]
        # the same finding: one title, or the asks share at least a fifth of their words (a section heading as the field proves nothing)
        alike = len(set(titles)) < len(titles) or any(
            _overlap(a.get("we_ask") or a.get("comment"), b.get("we_ask") or b.get("comment")) >= 0.2
            for i, a in enumerate(cs) for b in cs[i + 1:])  # fmt: skip
        (twice if alike else shared).append(sorted(rows))
    out.append(_check("same_finding_twice", "comments", "The same finding issued twice", FAIL if twice else WARN if same or shared else PASS,
                      (f"{_plural(len(twice), 'finding')} issued in two rows (the same quote of the same page, the same subject or title)."
                       if twice else "")
                      + (f" {_plural(len(shared), 'group')} of rows quote the same words for different subjects: look at them."
                         if shared else "")
                      + (f" {_plural(len(same), 'group')} of rows share a clause and a subject." if same else "")
                      or "No finding is issued twice.", groups=twice + shared + same, findings=twice, one_title=len(titles_only)))  # fmt: skip
    # a point kept off as "no comment raised" that the checking engineer removed or merged (that is dropping, not "no comment")
    inside = {int(x) for group in (view.get("comments") or [], view.get("confirmations") or [], view.get("rejected_before") or [])
              for c in group for x in (c.get("lines") or [c["n"]])}  # fmt: skip
    from .aim_review import calc_flags, comment_bar

    edited = [p["n"] for p in points if p["n"] not in inside and not calc_flags.is_flag(p)
              and not comment_bar.is_observation(p.get("code_note")) and not aim_review_contractor._not_judged(p)
              and _EDITED.search(str(p.get("code_note") or ""))]  # fmt: skip
    out.append(_check("not_issued_reason_true", "points", "Points kept off the sheet carry the true reason", FAIL if edited else PASS,
                      f"{_plural(len(edited), 'point')} counted 'with no comment raised by the review', though the checking engineer removed or "
                      "merged them (the record says edited)." if edited else "No point removed or merged by the checking engineer is "
                      "counted as 'no comment raised'.", points=edited))  # fmt: skip
    # the basis of each issued row: "engineering knowledge" on a row that rests on a code-verified quote of a listed paper
    knowledge = []
    for part, c in _issued_rows(view):
        says = " ".join(str(c.get(f) or "") for f in ("rule_says", "basis"))
        if not _KNOWLEDGE_ROW.search(says):
            continue
        if any(
            _LISTED_QUOTE in str((by_n.get(n) or {}).get("code_note") or "")
            for n in c.get("lines") or [c.get("n")]
        ):
            knowledge.append(f"{part} {c['n']}")
    out.append(_check("basis_matches_evidence", "comments", "Each row's basis is its evidence", FAIL if knowledge else PASS,
                      f"{_plural(len(knowledge), 'issued row')} say 'engineering knowledge, no held rule book', though they rest on a quote "
                      "of a listed paper that code verified." if knowledge
                      else "No issued row calls a verified listed-paper quote engineering knowledge.", rows=knowledge))  # fmt: skip
    # the contract-gap heading on a paper that is not a contract
    contract = None
    with contextlib.suppress(Exception):
        contract = paper_issuer.contract_part(conn, run["paper_document_id"])
    head = paper_issuer.contract_gap()
    is_contract = bool(contract) or norm(
        (view.get("identity") or {}).get("kind")
    ) == norm(paper_issuer.CONTRACT_KIND)
    gap = [] if is_contract else [f"{part} {c['n']}" for part, c in _issued_rows(view)
                                  if any(str(c.get(f) or "").lstrip().startswith(head) for f in ("we_ask", "comment", "ask"))]  # fmt: skip
    out.append(_check("contract_gap_on_contract_only", "comments", "Contract-gap wording only on a contract", FAIL if gap else PASS,
                      f"{_plural(len(gap), 'row')} begin '{head}' on a paper that is not a contract." if gap
                      else "The contract-gap wording stands only on a contract.", rows=gap))  # fmt: skip
    # the paper listed as a rule book it lacks
    names = [
        str(n.get("name") or "")
        for n in view.get("not_held") or []
        if isinstance(n, dict)
    ]
    own = conn.execute(
        "SELECT d.filename, d.display_name, c.title, c.document_number FROM documents d"
        " LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id = ?", (run["paper_document_id"],)).fetchone()  # fmt: skip
    itself = [
        n
        for n in names
        if own is not None and any(_same_name(n, v) for v in tuple(own) if v)
    ]
    own_vals = [str(v) for v in (tuple(own) if own is not None else ()) if v]
    own_names = [n for v in own_vals for n in [norm(_EXT.sub("", v))] if len(n) >= 6]
    keys = [k for v in own_vals if (k := _short_name(v))]
    asks = [f"{part} {c['n']}" for part, c in _issued_rows(view)
            if "not held" in (text := " ".join(str(c.get(f) or "") for f in ("standard", "we_ask", "comment", "title"))).lower()
            and (any(o in norm(text) for o in own_names) or any(_says(text, k) for k in keys))]  # fmt: skip
    out.append(_check("not_held_is_the_paper", "books", "The paper called a rule book not held", FAIL if itself or asks else PASS,
                      " ".join(x for x in (f"{_plural(len(itself), 'name')} of books not held name the paper under review itself." if itself else "",
                                           f"{_plural(len(asks), 'issued row')} ask for the paper under review as a book not held." if asks else "") if x)
                      or "The paper is not listed or asked for as a rule book it lacks.", names=itself, rows=asks))  # fmt: skip
    # rule books picked by kind with no subject match and no point
    gave = {
        str(r.get("book_document_id"))
        for r in aim_review_store.lines(conn, run["run_id"])
        if r.get("book_document_id")
    }
    eq = norm((view.get("identity") or {}).get("equipment_type"))
    idle = []
    for b in _json(run.get("books_json"), []):
        if (
            not isinstance(b, dict)
            or str(b.get("why") or "") not in (WHY_RULES, WHY_METHOD)
            or str(b.get("id")) in gave
        ):
            continue
        row = conn.execute(
            "SELECT equipment_type FROM document_classification WHERE document_id = ?",
            (str(b.get("id")),),
        ).fetchone()
        if not (eq and row is not None and norm(row["equipment_type"]) == eq):
            idle.append(str(b.get("id")))
    named = [i for i in idle if _may_read(scope, i)]
    withheld.extend(i for i in idle if i not in named)
    total = len([b for b in _json(run.get("books_json"), []) if isinstance(b, dict)])
    most = (
        len(idle) >= 5 and 2 * len(idle) > total
    )  # most of the books sent were picked by kind alone and gave nothing
    unused = [
        str(b.get("id"))
        for b in _json(run.get("books_json"), [])
        if isinstance(b, dict) and b.get("id") and str(b.get("id")) not in gave
    ]
    unused_named = [i for i in unused if _may_read(scope, i)]
    withheld.extend(i for i in unused if i not in unused_named)
    out.append(_check("books_used_gave_no_point", "books", "Rule books used that gave no point", WARN if unused else PASS,
                      f"{_plural(len(unused), 'held rule book')} sent to the review gave no point, whatever the reason recorded: was it read?"
                      if unused else "Every rule book used gave at least one point.", documents=unused_named,
                      not_named=len(unused) - len(unused_named)))  # fmt: skip
    out.append(_check("books_by_kind_unused", "books", "Books picked by kind that gave nothing", FAIL if most else WARN if idle else PASS,
                      f"{_plural(len(idle), 'rule book')} picked only by the paper's kind, with no subject match and no point."
                      if idle else "Every book picked by kind matches the subject or gave a point.",
                      documents=named, count=len(idle)))  # fmt: skip
    return out


# ------------------------------------------------------------------ the audit


def _guarded(group: str, fn, *args) -> list[dict]:
    """One group of checks; when a lookup inside it raises, the group says CANNOT CHECK and the rest of the audit runs on."""
    try:
        return fn(*args)
    except Exception as exc:  # noqa: BLE001 - logged and said as CANNOT CHECK; one group never stops the audit
        log.warning(
            "review audit: a group of checks could not run (%s)", type(exc).__name__
        )
        return [_check(f"{group}_{getattr(fn, '__name__', 'checks').strip('_<>')}_could_not_run", group, f"The {group} checks", CANNOT,
                       f"These checks could not run ({type(exc).__name__}).")]  # fmt: skip


def audit(conn, run: dict, scope=None, xlsx: bytes | None = None) -> dict:
    """The audit of ONE finished general run for this caller (see the module). `xlsx`: a downloaded team or client file to check
    instead of the team file built now. Raises `aim_review_view.NotFinished` for a run that has not ended (or a sealed one)."""
    from .aim_review import listed_papers

    view = aim_review_view.build(conn, run, scope)
    with contextlib.suppress(Exception):
        view.update(listed_papers.view_entry(conn, run, scope))
    rules = aim_review_signoff.card_rules(conn, run["run_id"])
    withheld: list[str] = []
    checks: list[dict] = []
    checks += _guarded("pages", _pages, conn, run, view, scope)
    checks += _guarded("name", _name, conn, run, view)
    checks += _guarded("books", _books, conn, run, view, scope, withheld)
    checks += _guarded("books", _cited, conn, run, view, scope, withheld)
    checks += _guarded("points", _points, conn, run, view, rules)
    checks += _guarded("comments", _comments, conn, run, view)
    checks += _guarded("how", _how, view, run)
    checks += _guarded("how", lambda: [_record(conn, run, view)])
    checks += _guarded("points", _all_kinds, conn, run, view, scope, withheld)
    data, report = None, None
    try:
        data, report = aim_review_completeness.checked(conn, run, view)
    except Exception as exc:  # noqa: BLE001 - the check says it could not run (CANNOT CHECK), never a failed audit
        log.warning("review audit: a check could not run (%s)", type(exc).__name__)
        checks.append(
            _check(
                "page_db_file",
                "counts",
                "Page = database = file rows",
                CANNOT,
                f"The file could not be built ({type(exc).__name__}).",
            )
        )
    if report is not None:
        checks.append(_check("page_db_file", "counts", "Page = database = file rows",
                             PASS if report.get("ok") else FAIL,
                             report.get("sentence") or f"{report.get('page')} on the page = {report.get('database')} in the database = "
                             f"{report.get('file_rows')} rows on All points.",
                             page=report.get("page"), database=report.get("database"), file_rows=report.get("file_rows")))  # fmt: skip
    checks += _guarded(
        "crs",
        _crs,
        conn,
        run,
        view,
        xlsx if xlsx is not None else data,
        xlsx is not None,
    )
    counts = dict.fromkeys(STATUSES, 0)
    for c in checks:
        counts[c["status"]] += 1
    return {
        "run_id": run["run_id"],
        "paper_document_id": run["paper_document_id"],
        "status": view.get("status"),
        "kind": (view.get("identity") or {}).get("kind"),
        "counts": counts,
        "checks": checks,
        "failing": [
            {"id": c["id"], "name": c["name"], "words": c["words"]}
            for c in checks
            if c["status"] == FAIL
        ],
        "withheld": len(set(withheld)),
        "summary": summary(counts, checks),
        "reader_part": "KEEP / WEAK / WRONG per point, missed issues and the CRS wording are for an independent assessor, not by "
        "this code (scripts/review_audit.py writes the assessor pack; docs/review-audit.md).",
    }


def summary(counts: dict, checks: list[dict]) -> str:
    fails = [c["name"] for c in checks if c["status"] == FAIL]
    head = f"{len(checks)} checks: {counts[PASS]} pass, {counts[FAIL]} fail, {counts[WARN]} to look at, {counts[CANNOT]} cannot be checked."
    return head + (
        " Failing: " + "; ".join(fails) + "." if fails else " Nothing failed."
    )


def audit_run(run_id: str, scope, xlsx: bytes | None = None) -> dict:
    """`audit` of a run by id, with the page's own access (`aim_review_completeness._run_and_view`: `LookupError` for an unknown run
    or one the scope may not read)."""
    conn, run, _view = aim_review_completeness._run_and_view(run_id, scope)
    if not aim_review_store.is_general(conn, run_id):
        raise LookupError("no general review with that id")
    return audit(conn, run, scope, xlsx)


# ------------------------------------------------------------------ the assessor pack (what only a reader can judge)

PAGE_TEXT_MAX = 4000


def assessor_pack(conn, run: dict, scope=None) -> dict:
    """The material an independent AI assessor marks: every point (page, field, class, rule book, clause, quote, comment), every
    issued row, the books, the paper's identity, and the text of each page a point cites (at most `PAGE_TEXT_MAX` characters). It
    holds DOCUMENT TEXT: it is written only to a local folder (`scripts/review_audit.py`), never to git, a log or an outside report."""
    view = aim_review_view.build(conn, run, scope)
    paper = _paper_pages(conn, run)
    cited = sorted(
        {p["page"] for p in view["points"] if isinstance(p.get("page"), int)}
    )
    return {
        "run_id": run["run_id"],
        "paper": view.get("identity"),
        "books": [
            {"title": b.get("title"), "why": b.get("why")}
            for b in view.get("books") or []
        ],
        "not_held": view.get("not_held"),
        "points": [
            {
                k: p.get(k)
                for k in (
                    "n",
                    "page",
                    "field",
                    "label",
                    "shown_label",
                    "standard",
                    "clause",
                    "source",
                    "quote",
                    "comment",
                    "code_note",
                )
            }
            for p in view["points"]
        ],
        "issued_rows": [
            {
                "part": part,
                "n": c.get("n"),
                "lines": c.get("lines"),
                "severity": c.get("severity"),
                "title": c.get("title"),
                "we_ask": c.get("we_ask"),
                "paper_says": c.get("paper_says"),
                "rule_says": c.get("rule_says"),
            }
            for part, c in _issued_rows(view)
        ],
        "page_text": {
            n: (paper.pages.get(n, "")[:PAGE_TEXT_MAX] if paper else "") for n in cited
        },
    }
