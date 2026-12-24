"""A held book is never "not held" (owner, 18 Nov 2026 after live: four held company books were listed "not held" by the valve and
vessel reviews and never used). The AI's "needed, not in the catalog"
names are resolved by the identifier inside the name, with THE app's lookup (`applicability.find_standard`, which reads family,
number and part; no new number reader, no name shape): a held rule book on the shown list is used; a held one not on the list is
counted as "held, not on the list" (the next plan lists it); only a name no held book answers stays "not held". Read by code;
nothing is sent."""

from __future__ import annotations

import logging
import re

from . import kept_out_books as KO
from . import library as L

log = logging.getLogger(__name__)

#: A name the AI gives may carry several identifiers ("QX-D-1 / QX-D-2 vessel design"): each part is looked up.
_PARTS = re.compile(r"\s*(?:/|;|,|\band\b|\bor\b)\s*", re.IGNORECASE)


def held_book(lib: list[dict], name: str) -> dict | None:
    """The held RULE BOOK a name answers (`library.is_rule_book`), by the whole name, else by each of its parts; or None."""
    from app import applicability

    books = [e for e in lib if L.is_rule_book(e)]
    for part in [name, *(p for p in _PARTS.split(str(name or "")) if p.strip())]:
        found = applicability.find_standard(books, part)
        if found is not None:
            return found
    return None


def sort_needed(
    conn,
    paper_id: str,
    rows: list[dict],
    allowed: frozenset[str],
    kind: str | None,
    gate_ok,
) -> tuple[list[str], list[str], list[dict]]:
    """The AI's needed names split three ways: (held ids on the shown list that may serve, held ids NOT on the list, the rows no
    held book answers: "not held"). A held book serves when it is usable, its role applies to the kind and the send gate allows
    it; else it is held but not usable here (counted with "not on the list", never "not held")."""
    lib = L.library(conn, exclude=frozenset({str(paper_id)}))
    use: list[str] = []
    unlisted: list[str] = []
    not_held: list[dict] = []
    for row in rows:
        e = held_book(lib, str(row.get("name") or ""))
        if e is None:
            not_held.append(row)
        elif (
            e["id"] in allowed
            and L.usable(e)
            and L.role_applies(e, kind)
            and not gate_ok(e["id"])
        ):
            if e["id"] not in use:
                use.append(e["id"])
        elif e["id"] not in unlisted:
            unlisted.append(e["id"])
    return use, unlisted, not_held


def last_run_type(conn, paper_id: str) -> str | None:
    """The equipment type the paper's newest ENDED general review named (S1), when the app stores none: the plan then puts the
    books governing that type first. A recorded reading of the app's own run; None when there is none or it is not a known type."""
    import json

    from app import aim_review_store

    try:
        run = aim_review_store.latest_run(conn, str(paper_id), ended=True)
    except Exception as exc:  # noqa: BLE001 - no stored run is no hint
        log.info("general review plan: last run unreadable (%s)", type(exc).__name__)
        return None
    try:
        etype = (json.loads((run or {}).get("identity_json") or "{}") or {}).get(
            "equipment_type"
        )
    except (TypeError, ValueError):
        return None
    return etype if etype in L.type_ids() else None


def as_chosen(conn, ids: list[str], cat: list[dict], why: str) -> list[dict]:
    """The chosen-book lines (`checklist._chosen`'s shape) of held books the AI named as needed: their catalog line when the
    catalog holds one, else a text-only line (the book's pages are read, as for a cited book with no labelled rule)."""
    by_cat = {c["book"]: c for c in cat}
    by_id = {e["id"]: e for e in L.library(conn, within=frozenset(ids))}
    out = []
    for b in ids:
        # a book with no rule for this type is not in the catalog: it gets the next alias (S3 maps every chosen book by alias)
        line = by_cat.get(b) or {"book": b, "identifier": L.identifier_of(by_id[b]) if b in by_id else b,
                                 "committee": (by_id.get(b) or {}).get("committee") or "", "rules": 0, "tagged": 0,
                                 "subjects": [], "text_only": True, "required": False,
                                 "alias": f"B{len(cat) + 1 + sum(1 for x in out if x['book'] not in by_cat):02d}"}  # fmt: skip
        out.append({**line, "why": why, "chosen_subjects": "all"})
    return out


def apply_needed(
    conn,
    paper_id: str,
    out: dict,
    result: dict,
    want: dict,
    cat,
    allowed,
    kind,
    gate_ok,
) -> None:
    """S2's answer, after the chosen books: the AI's "needed, not in the catalog" names sorted by `sort_needed`: held books on the
    list join the chosen books, held ones not on the list join "unlisted", only the rest are "not held" (with the table's
    not-held names, `checklist.wanted`)."""
    needed = [{"name": str(r.get("name") or "")[:80], "why": str(r.get("why") or "")[:80], "source": "AI: needed, not in the catalog"}
              for r in out.get("not_held_needed") or [] if isinstance(r, dict) and str(r.get("name") or "").strip()]  # fmt: skip
    use, unlisted, not_held = sort_needed(
        conn, paper_id, needed, allowed, kind, gate_ok
    )
    have = {c["book"] for c in result["books"]}
    result["books"] += as_chosen(
        conn, [b for b in use if b not in have], cat, "AI: needed; held"
    )
    result["unlisted"] = list(dict.fromkeys([*result["unlisted"], *unlisted]))
    result["not_held"] = want["not_held"] + not_held


def paper_cited(conn, paper_id: str, within: frozenset[str]) -> frozenset[str]:
    """The held books the paper's own stored citations name (resolved by code, `library.resolve`; ids only, as the plan lists them
    "cited by the paper"), among `within`: never cut by the checklist's book cap."""
    found = (
        e for e, _n in L.cited_rule_books(conn, str(paper_id))
    )  # rule books only, before the reader's narrowing
    return frozenset(e["id"] for e in found if e and e["id"] in within)


def resort_saved(
    conn, paper_id: str, not_held, allowed, kind, gate_ok
) -> tuple[list[str], list[str], list[dict]]:
    """A SAVED checklist's not-held list, sorted again for this paper (a checklist saved before the held-name rule, or before a
    book was held): (held ids on the shown list that may serve now: then the checklist is built again, not reused; held ids not
    on the list; the rows that stay "not held": the table's names as saved, and the AI's names no held book answers)."""
    from . import checklist as CL

    rows = [r for r in not_held or [] if isinstance(r, dict)]
    table = [r for r in rows if r.get("source") in CL.WANTED_SOURCES]
    ai = [r for r in rows if r.get("source") not in CL.WANTED_SOURCES]
    use, unlisted, still = sort_needed(conn, paper_id, ai, allowed, kind, gate_ok)
    return use, unlisted, table + still


def new_required(
    conn, paper_id: str, saved: dict, listed, cited, allowed, kind, gate_ok, ident=None
) -> list[str]:
    """The books this run requires that a SAVED checklist does not rest on (then it is built again, not reused): the type's
    governing and method books on the shown list (`listed`), and the held books the paper cites (the job's ids, `cited`, and
    the paper's own stored citations), each usable here, its role applying to the kind and the send gate allowing it, so a
    book the build itself would leave out never forces a build again. 18 Nov 2026: a newly uploaded company book that a paper
    cites, never named in the tables or by the AI, was not used while a saved checklist of the type was reused. 8 Dec 2026 (review
    of #2198): a book the saved checklist holds only as reference practice (saved `other_owner`: built for a paper of another owner)
    does not count as held there when this run requires it AND this paper's own build would not mark it (`ident`: the type
    identity the build reads; the same catalog mark, `_reference_only`), so a rebuild never repeats for the same paper. Switch
    off (`book_owner.on`), no `ident` or a fault: as before."""
    lib = {
        e["id"]: e
        for e in L.library(
            conn, exclude=frozenset({str(paper_id)}), within=frozenset(allowed)
        )
    }
    want = (
        set(listed or ())
        | set(cited or ())
        | set(paper_cited(conn, paper_id, frozenset(lib)))
    )
    have = set(L.saved_books(saved)) - _reference_only(
        conn, paper_id, saved, lib, cited, allowed, ident
    )
    return sorted(
        b
        for b in want - have
        if b in lib
        and L.usable(lib[b])
        and L.role_applies(lib[b], kind)
        and not gate_ok(b)
    )


def _reference_only(conn, paper_id, saved, lib, cited, allowed, ident) -> set[str]:
    """The books a saved checklist holds as reference practice only (`other_owner` saved by its build) that THIS paper's build would
    not mark (the catalog's own mark: `book_owner.other_owner_ids` with the same evidence). Empty when the switch is off, with no
    `ident`, or on any fault."""
    from . import book_owner as BO

    marked = {
        str(b.get("book") or "")
        for b in (saved or {}).get("books") or []
        if isinstance(b, dict) and b.get("other_owner")
    }
    if not BO.on() or ident is None or not marked:
        return set()
    try:
        would = BO.other_owner_ids(
            lib,
            marked,
            BO.cited_ids(conn, paper_id, lib, cited),
            BO.catalog_families(conn, paper_id, ident, allowed),
        )
    except Exception as exc:  # noqa: BLE001 - as before: the saved checklist counts as is
        log.info("saved reference books not read (%s)", type(exc).__name__)
        return set()
    return marked - would


#: Why a standard the paper cites is on the not-held list (it was read by the AI on the paper and verified by code there).
WHY_CITED_NOT_HELD = "cited by the paper; not held"
#: The same for a book the library holds but keeps out of reviews (`kept_out_books.say_kept_out`).
WHY_CITED_KEPT_OUT = f"cited by the paper; {KO.NOT_AVAILABLE}"
WHY_CITED = (WHY_CITED_NOT_HELD, WHY_CITED_KEPT_OUT)
#: The source of a cited standard's stored line, and of one the library holds but keeps out of reviews.
SOURCE_NOT_HELD = "cited by the paper (book not held)"
SOURCE_KEPT_OUT = f"cited by the paper (book {KO.NOT_AVAILABLE})"


def with_cited_not_held(conn, paper_id: str, cited, not_held: list[dict]) -> list[dict]:
    """The run's not-held list, plus each standard the paper ITSELF cites that no held document answers (18 Nov 2026: a paper
    citing a book with a new numbering three times never named it "cited, not held": the not-held list came only from the type's
    tables and the book choice, which never sees the paper). A cited name counts only when S1's quote naming it was found by code
    on its page (`verified`) AND the name stands in that quote (no name-shape rule: the paper's own words decide); it is said once.
    A held paper counts only when its whole name IS the cited name (`cited_papers`); no other paper is ever named here."""
    lib = L.library(conn, exclude=frozenset({str(paper_id)}))
    have = {
        L._fold(str(n.get("name") or "")) for n in not_held or [] if isinstance(n, dict)
    }
    out = list(not_held or [])
    from . import cited_sheets
    from .cited_papers import Held

    held_paper = Held(
        conn, paper_id
    )  # a held schedule, attachment or specification the paper names (16 Dec 2026)
    for c in [*(cited or []), *cited_sheets.citation_evidence(conn, paper_id)]:
        if not isinstance(c, dict) or not c.get("verified"):
            continue
        name = " ".join(
            str(c.get("name") or "").split()
        )  # whole: never cut without a mark
        folded = L._fold(name)
        if (
            len(folded) < 3
            or folded not in L._fold(str(c.get("quote") or ""))
            or folded in have
        ):
            continue
        if (
            L.resolve(lib, name) is not None or held_paper(name)
        ):  # held (a rule book, a paper of another role, or a part of the package by its labels): never "not held"
            continue
        page = c.get("page") if isinstance(c.get("page"), int) else None
        out.append({"name": name, "why": WHY_CITED_NOT_HELD, "source": "the paper cites it (read on the paper, verified)",
                    "page": page, "quote": str(c.get("quote") or "")})  # whole (a verified quote)  # fmt: skip
        have.add(folded)
    return out


def cited_points(not_held: list[dict]) -> list[dict]:
    """One point per standard the paper cites that is not held (lead 4, 18 Nov 2026: "the check left open"): a Question on All
    points, "Cited by the paper (page N); the book is not held, so its requirements were not checked.", with the verified quote
    and its page; never a sent comment (`CITED_NOT_HELD` is a not-sent note), so the contractor sees no noise. Completeness
    counts it like any point."""
    from . import CITED_NOT_HELD

    out = []
    for n, nh in enumerate(
        [
            x
            for x in not_held or []
            if isinstance(x, dict) and x.get("why") in WHY_CITED
        ],
        1,
    ):
        page = nh.get("page")
        kept = nh.get("why") == WHY_CITED_KEPT_OUT
        where = f" (page {page})" if page else ""
        # a bare family word stays a standard name (the first sheet's "named without a number" line, W37); its point says so
        kind = FAMILY_ONLY if family_only(nh["name"]) else reference_kind(nh["name"])
        kind = (
            STANDARD if kept else kind
        )  # the library holds it: a rule book, whatever its name looks like
        # every reference that is no rule book says what it is (independent assessor, 22 Dec 2026: project document numbers and
        # material grades were said as "the book is not held")
        said = (
            f"Cited by the paper{where}; {KIND_WORDS[kind]}: no rule book is missing, nothing was checked against it."
            if kind in (FAMILY_ONLY, FORM, MATERIAL)
            else f"Cited by the paper{where}; {KIND_WORDS[kind]}: not a rule book; it is not held in the library, so nothing was"
            " checked against it (ask for it if it is needed)."
            if kind in KIND_WORDS
            else f"Cited by the paper{where}; the book is {KO.NOT_AVAILABLE if kept else 'not held'}, so its requirements were not checked."
        )
        topic = "Cited standard" if kind == STANDARD else "Cited reference"
        out.append({"item_id": f"CNH{n:02d}", "label": "Question", "field": nh["name"], "page": page, "quote": nh.get("quote") or "",
                    "comment": said,
                    "standard": nh["name"], "source": SOURCE_KEPT_OUT if kept else SOURCE_NOT_HELD, "topic": f"{topic} {nh['name']}",
                    "code": CITED_NOT_HELD, "code_compare": None, "deferred": False, "ask": ""})  # fmt: skip
    return out


def with_cited_knowledge(
    model,
    conn,
    paper_id: str,
    ident: dict,
    checklist: dict,
    not_held: list[dict],
    lead: str,
) -> dict:
    """A CITED BOOK WE DO NOT HOLD IS CHECKED WITH ENGINEERING KNOWLEDGE (owner directive "goals first", 6 Dec 2026): the checklist
    the judge uses, plus the existing knowledge step's items (`checklist.s3_knowledge`: no paper, source `KNOWLEDGE_NOT_HELD`, no
    clause quote or number, never Met or Not met: an AI opinion, labelled) for each standard the paper cites that is not held
    (`WHY_CITED_NOT_HELD`) and that no knowledge item of the checklist already stands in for. The saved checklist of the type is
    not changed (these items are this paper's own); a failed call or an empty answer adds nothing and the run's calls say so."""
    from . import checklist as CL

    items = list((checklist or {}).get("items") or [])
    covered = {
        L.identifier_key(str(it.get("stands_in_for") or ""))
        for it in items
        if it.get("source") == CL.KNOWLEDGE_NOT_HELD
    }
    want = [
        str(n["name"])
        for n in not_held or []
        if isinstance(n, dict) and n.get("why") in WHY_CITED and n.get("name")
        and L.identifier_key(str(n["name"])) not in covered
        and reference_kind(n["name"]) == STANDARD  # a project document number or a cut-off fragment is no book (W37)
    ]  # fmt: skip
    if not want:
        return checklist
    sel = {"not_held": [{"name": n} for n in want], "books": []}
    made = CL.s3_knowledge(CL.NoPaper(model, conn, paper_id), CL.type_identity(ident), sel, {"items": items}, lead)  # fmt: skip
    added = list(made.get("items") or [])[len(items) :]
    if not added:
        return checklist
    top = max(
        (int(m.group(1)) for it in items if (m := re.fullmatch(r"C(\d+)", str(it.get("id") or "")))),
        default=0,
    )  # fmt: skip
    # never the id of an item already on the checklist
    for n, it in enumerate(added, top + 1):
        it["id"] = f"C{n:03d}"
    return {**checklist, "items": items + added}


#: What a cited reference is (`reference_kind`).
STANDARD, PROJECT_DOCUMENT, CUT_OFF, DESCRIBED = (
    "standard",
    "project_document",
    "cut_off",
    "described",
)
#: A family of standards named with no number ("the applicable ABC's", "XYZ standards"), and a form or a series of forms the paper
#: names ("Form QZ-12", "QZ-700 series forms"): neither is a missing rule book (16 Dec 2026, owner's screens of a contract review).
FAMILY_ONLY, FORM = "family_only", "form"
#: A material grade the paper names ("SA 999 Gr 70N", "ASTM A 999 Grade 5", "SB 999 UNS N99999"): the material it is made of, never a
#: rule book missing for this review (independent assessor, 22 Dec 2026: grades were listed as "cited standards not held").
MATERIAL = "material"
#: Words for each kind that is not a rule book (plain, for the page and the files).
KIND_WORDS = {
    PROJECT_DOCUMENT: "project document number",
    CUT_OFF: "cut-off reference",
    DESCRIBED: "document named by description",
    FAMILY_ONLY: "family mentioned, no specific standard named",
    FORM: "form named by the paper",
    MATERIAL: "material grade named by the paper",
}


#: Words of a bare material name ("SS316L", "WCB", "Gr B7", "UNS S99999", "duplex", "F51"), besides the audit's grade words.
_MATERIAL_WORDS = frozenset(
    {"ss", "stainless", "steel", "duplex", "superduplex", "super", "type", "tp"}
)
#: Words that alone do not make a name a material ("Grade", "Type", "Super").
_MATERIAL_WEAK = frozenset({"steel", "super", "type", "tp", "gr", "grade"})
#: A material's own number: a stainless type ("316L", "SS316L", "TP304"), a UNS number ("S31803"), a forging or cast grade ("F51",
#: "LF2", "WCB", "CF8M").
_MATERIAL_TOKEN = re.compile(
    r"(?:ss|tp|f)?3[0-4]\d[lhn]?|[a-z]\d{5}|f\d{1,3}[a-z]?|lf\d|wc[a-z]|lc[a-z]|cf\d{1,2}m?"
)
#: The value after a grade word ("Gr B", "Grade 70", "Type 316", "Gr X52").
_GRADE_VALUE = re.compile(r"[a-z]?\d{0,3}[a-z]{0,2}")
#: The words a grade value may follow.
_GRADE_LEAD = frozenset({"gr", "grade", "type", "tp"})


def material_grade(name) -> bool:
    """A BARE material name: every word of it is a material word ("SS316L", "WCB", "Gr B7", "UNS S99999", "Super Duplex", "F51")
    and no standard is cited in it. A name that names a material SPECIFICATION ("A999 Gr B", "SA-999 Gr 70", "A999") or any
    other standard family ("INV 99 Grade X52", "INV-A-999 (UNS S99999)") is a standard: the specification stays on the not-held
    list (lead decision of 22 Dec 2026, reviews A and B of #2334). Any word outside the material words ("INV-GR-100") keeps it a
    standard: a shape rule may only keep a book, never drop one."""
    from app import standard_ids as S
    from app.aim_review_audit import _GRADE_WORDS, _tokens

    text = str(name or "")[:200]
    toks = _tokens(text)
    if not toks or S.find_citations(text):
        return False
    marked = False
    for i, t in enumerate(toks):
        if t in _GRADE_WORDS or t in _MATERIAL_WORDS or _MATERIAL_TOKEN.fullmatch(t):
            marked = marked or t not in _MATERIAL_WEAK
            continue
        if (
            i
            and toks[i - 1] in _GRADE_LEAD
            and len(t) <= 4
            and _GRADE_VALUE.fullmatch(t)
        ):
            continue
        return False  # a word that is no material word (a specification's number, a family, a title): a standard
    return marked


#: "Form", "forms": a form is filled in, it is no rule book.
_FORM = re.compile(r"\bforms?\b", re.IGNORECASE)
#: Words that only qualify a family name ("the applicable ABC standards").
_FAMILY_FILLER = frozenset({
    "applicable", "relevant", "latest", "the", "all", "standards", "standard", "specifications", "specification", "codes", "code",
})  # fmt: skip


def family_only(text: str) -> bool:
    """The name is ONE issuing family word (the vocabulary's bodies, `_FAMILY_WORDS`), possibly possessive or plural, with no number
    ("ABC's", "ABCs", "the applicable ABC standards"): a family is mentioned, no standard is named."""
    from app import standard_ids as S

    if any(ch.isdigit() for ch in text):
        return False
    words = re.findall(r"[A-Za-z]+", re.sub("[\u2019']s\\b", "", text))
    words = [w for w in words if w.lower() not in _FAMILY_FILLER]
    if len(words) != 1:
        return False
    word = words[0].upper()
    bodies = {
        b.upper() for b in S.vocabulary().get("citation_bodies") or []
    } | _FAMILY_WORDS
    return word in bodies or (word.endswith("S") and word[:-1] in bodies)


#: A reference with no space whose parts are joined by dashes, at least three parts ("99-AB-4567", "ABC-DAS-E-9912"): the shape of
#: the project's own document numbers, never of a standard's name (a standard is written with a space, or with two parts; a
#: body's own dashed form is read by `standard_ids`).
_PROJECT_SHAPE = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+){2,}")
#: A reference that stops on a dash or slash: it was cut off, so no standard (or document) can be named from it.
_DANGLING = re.compile(r"[-/,;:(&]\s*$")
#: Words that make a reference a DESCRIPTION of a document ("approved QA/QC Plan", "vendor standard", "manufacturer's procedure"):
#: the paper names a document by who made it or what it is, with no standard's number. It must BEGIN with one of these words, and
#: hold no issuing body or family word (`_names_a_body`) and no "code": "Saudi Aramco Engineering Procedure" and "Relevant ASME
#: code" stay standards. Words such as "applicable", "relevant" and "latest" are never here: they qualify real standards.
_DESCRIPTION_WORDS = frozenset({
    "approved", "vendor", "vendors", "manufacturer", "manufacturers", "supplier", "suppliers", "contractor", "contractors",
    "plan", "plans", "procedure", "procedures", "manual", "manuals",
})  # fmt: skip
#: Issuing families written in code (their own shapes in `standard_ids`) besides the vocabulary's `citation_bodies`.
_FAMILY_WORDS = frozenset({"API", "ASME", "ANSI", "ISO", "NACE", "SAES", "SAMSS", "SAIP", "SABP", "SAIC", "SATR", "IOGP", "DEP", "GB", "HI", "ARAMCO", "INSTITUTE", "CODE"})  # fmt: skip


def _names_a_body(text: str) -> bool:
    """The text holds an issuing body or family word (the vocabulary's bodies, `_FAMILY_WORDS`): then it names a standard."""
    from app import standard_ids as S

    words = set(re.findall(r"[A-Z]+", text.upper()))
    bodies = {b.upper() for b in S.vocabulary().get("citation_bodies") or []}
    return bool(words & (bodies | _FAMILY_WORDS))


def _cites_a_standard(text: str) -> bool:
    """`standard_ids` reads a standard of a named family in the name (a citation, or a family's own shape; never the general
    shape alone, which reads "Form QZ-12" too)."""
    from app import standard_ids as S

    if S.find_citations(text):
        return True
    found = S.parse_all(text)
    return bool(found) and found[0].family in S.SPECIFIC_FAMILIES


def _reads_a_standard(text: str) -> bool:
    """`standard_ids` reads an identifier in a reference NAME: found as a citation, or read by a family's own shape, or by the general
    shape from the start with nothing but digits left after it ("HI 1.6"; but "AB1234-XYZ-A" is a project number: letters follow)."""
    from app import standard_ids as S

    if _cites_a_standard(text):
        return True
    if not S.parse_all(text):
        return False
    clean = S._clean(text)
    m = S._GENERIC.match(clean)
    return m is not None and not re.search(r"[A-Z]", clean[m.end() :])


def reference_kind(name) -> str:
    """STANDARD, MATERIAL, FORM, PROJECT_DOCUMENT, CUT_OFF or DESCRIBED for a cited reference, by its SHAPE only (no list of numbers).
    MATERIAL: a bare material name with no specification or other standard read in it (`material_grade`). When in doubt:
    STANDARD (a real book dropped from "not held" would hide a missing rule book), and always STANDARD when `standard_ids` reads an
    identifier in it. CUT_OFF: it ends on a dash or slash AND no standard is read in it.
    PROJECT_DOCUMENT: no space, three or more dash-joined parts, the FIRST part holds a digit, and no standard is read in it.
    DESCRIBED: no standard is read, no issuing body or family word stands in it, and it begins with a word of `_DESCRIPTION_WORDS`
    ("approved QA/QC Plan")."""
    text = " ".join(str(name or "").split())
    if not text:
        return STANDARD
    if material_grade(text):
        return MATERIAL  # a bare material name: every word a material word, no citation read; no rule book
    # first: a standard of a named family whose name holds "form" stays a rule book (review A of #2315)
    if _cites_a_standard(text):
        return STANDARD
    if _FORM.search(text):
        return FORM
    if _reads_a_standard(text):
        return STANDARD
    if _DANGLING.search(text):
        return CUT_OFF
    if _PROJECT_SHAPE.fullmatch(text) and any(
        ch.isdigit() for ch in text.split("-")[0]
    ):
        return PROJECT_DOCUMENT
    first = re.findall(r"[a-z]+", text.lower())[:1]
    if first and first[0] in _DESCRIPTION_WORDS and not _names_a_body(text):
        return DESCRIBED
    return STANDARD


def split_not_held(not_held: list[dict]) -> tuple[list[dict], list[dict]]:
    """(the rule books not held, the project documents, cut-off references and references named only by description the paper cites: not rule books; a described reference gets no engineering-knowledge item either, `with_cited_knowledge`). Read-time: a run
    stored before this rule is split the same way. Each second row carries its `kind`."""
    books, apart = [], []
    for n in not_held or []:
        kind = reference_kind(n.get("name")) if isinstance(n, dict) and not KO.is_kept_out(n) else STANDARD  # fmt: skip
        (books if kind == STANDARD else apart).append(
            n if kind == STANDARD else {**n, "kind": kind}
        )
    return books, apart


def unique_not_held(not_held: list[dict]) -> list[dict]:
    """The not-held list with each standard said ONCE, by `library.identifier_key` (the same key as citation matching): one number spelled with or without a dash, a "Pt-2" and a "Part II", a table name and the AI's longer name of the same standard are one;
    the first stays (the tables come first)."""
    seen, out = set(), []
    for n in not_held or []:
        key = (
            L.identifier_key(str((n or {}).get("name") or ""))
            if isinstance(n, dict)
            else ""
        )
        if not key or key not in seen:
            seen.add(key)
            out.append(n)
    return out


def fallback_reasons(
    conn, paper_id: str, ident: dict, allowed_books, cited
) -> dict[str, str]:
    """{book id: the table's reason} (governs the equipment type, method book of the kind, cited by the paper) for the books the type
    requires: the words stored beside a book the scope step gave none for (planner 19 Nov, item 1). Held tables only; no model."""
    from . import checklist as CL

    try:
        want = CL.wanted(conn, paper_id, CL.type_identity(ident), allowed_books, cited)
    except Exception as exc:  # noqa: BLE001 - a reason is never worth a failed review; the run says it was not read
        from . import faults

        faults.record("aim_book_reasons", "the table's reasons for the rule books", exc)
        return {}
    return {str(d): str(w) for d, w in (want.get("listed") or {}).items() if w}


def every_reason(
    why: dict[str, str], fallback: dict[str, str], books, reused: bool
) -> dict[str, str]:
    """A reason for EVERY book the run carried: the scope step's words, else the table's reason, else where the book came from (the saved
    checklist, or the rules of this kind). Nothing is stored as "not recorded" for a book the review used."""
    from . import WHY_RULES, WHY_SAVED

    last = WHY_SAVED if reused else WHY_RULES
    out = dict(why)
    for book in books:
        if not str(out.get(book) or "").strip():
            out[book] = fallback.get(book) or last
    return out


# ------------------------------------------------------------------ the plan of a FIRST review: no stored equipment type yet

#: A first page that names more equipment types than this names none for the plan (a list of contents, a package sheet).
MAX_NAMED_TYPES = 4


def first_page_types(conn, paper_id: str) -> list[str]:
    """The taxonomy ids of the equipment types the paper's FIRST PAGE names, by the app's own vocabulary, the most prominent
    first: the type named on the most lines, then the one named earliest (a sheet's own type stands in its title and its
    headings; equipment it only mentions comes after it). No model; reads the stored page only. [] when it
    names none, or more than `MAX_NAMED_TYPES` (then the page is no evidence of one type)."""
    from app import subject_scope

    from . import library as L

    row = conn.execute(
        "SELECT text FROM pages WHERE document_id = ? ORDER BY page_no LIMIT 1",
        (str(paper_id),),
    ).fetchone()
    named = subject_scope.vocabulary().equipment_in
    seen: dict[str, list[int]] = {}  # type id -> the lines that name it
    for i, line in enumerate(str(row["text"] or "").split("\n") if row else ()):
        for t in {L.type_id_of(n) for n in named(line)} - {None, ""}:
            seen.setdefault(t, []).append(i)
    ids = sorted(seen, key=lambda t: (-len(seen[t]), seen[t][0], t))
    return ids if len(ids) <= MAX_NAMED_TYPES else []


def plan_order(conn, paper_id: str, kind, type_id, earlier, store):
    """`library._ordered_books` for the plan: ([(book id, why)], not held). With a stored equipment type, or no kind, exactly that.
    A FIRST review (a kind, no stored type): the books of each equipment type the first page names (`first_page_types`): its
    governing books (why WHY_MAY_GOVERN), method, service, earlier and cited books and the books of that type's saved checklist,
    then, for a named type that has neither governing books nor a saved checklist, the rule books holding rules of the kind
    TAGGED for that type (a type with only tagged rules never loses its own books to another named type). The run names the type itself and then uses only the books
    of that type; a book it needs that is not on this list is still not sent and is counted, as before. No type named on the
    first page: the list by kind alone, as before."""
    from . import WHY_GOVERNS, WHY_MAY_GOVERN, WHY_RULES, WHY_SAVED
    from . import library as L

    types = [] if type_id or not kind else first_page_types(conn, paper_id)
    if not types:
        return L._ordered_books(conn, paper_id, kind, type_id, earlier)
    front, rules, not_held = [], [], []
    by_id = {e["id"]: e for e in L.library(conn, exclude=frozenset({str(paper_id)}))}
    for t in types:
        order, missing = L._ordered_books(conn, paper_id, kind, t, earlier)
        # of the books listed only for their rules of the kind, keep those with a rule TAGGED for this type: a book whose rules
        # are all general is not evidence that it belongs to this paper (17 such books went out with one valve copy)
        tagged = {
            c["book"]
            for c in L.catalog(by_id, L.rule_pool(conn, kind, t, subjects=False))
            if c.get("tagged")
        }
        order = [(d, w) for d, w in order if w != WHY_RULES or d in tagged]
        saved = store.get(L.checklist_key(kind, t)) if store is not None else None
        kept = [(b, WHY_SAVED) for b in L.saved_books(saved) if b != str(paper_id)]
        # the books listed only for their tagged rules are this type's FALLBACK: once the type has governing books or a saved
        # checklist, those are its rule books (as for a paper whose type is stored), and the list stays as short as that paper's
        own = kept or any(w == WHY_GOVERNS for _d, w in order)
        for doc_id, why in order:
            if why == WHY_RULES:
                rules += [] if own else [(doc_id, why)]
            else:
                front.append((doc_id, WHY_MAY_GOVERN if why == WHY_GOVERNS else why))
        front += kept
        not_held += [
            {**r, "why": str(r.get("why") or "").replace(WHY_GOVERNS, WHY_MAY_GOVERN)}
            for r in missing
        ]
    seen: set[str] = set()
    merged = [(d, w) for d, w in [*front, *rules] if not (d in seen or seen.add(d))]
    return merged, not_held


#: Why a rule book of the paper's kind is NOT on a first review's list (recorded with the plan; a count, the books are not named).
WHY_NOT_LISTED = (
    "hold rules for this kind of paper but none for the equipment its first page names, or that equipment has its own governing "
    "books: not listed"
)


def not_listed(
    conn, paper_id: str, kind, type_id, earlier, store, allowed=None
) -> list[dict]:
    """The exclusions of `plan_order`, for the record of the plan: [{"count": n, "why": WHY_NOT_LISTED}] when a first review's list
    leaves out books the list by kind alone would have held, else []. Counts only, and only books the caller may read
    (`allowed`, rule 5: it only narrows). No model, no write."""
    from . import library as L

    if type_id or not kind or not first_page_types(conn, paper_id):
        return []
    by_kind = {d for d, _w in L._ordered_books(conn, paper_id, kind, None, earlier)[0]}
    listed = {d for d, _w in plan_order(conn, paper_id, kind, None, earlier, store)[0]}
    left = by_kind - listed
    left_out = len(left if allowed is None else left & {str(a) for a in allowed})
    return [{"count": left_out, "why": WHY_NOT_LISTED}] if left_out else []


def readable_books(ids):
    """`standard_ids.readable_books` for a review RUN: the books it may use are the ones whose families it reads, so its "not held"
    list holds the names its plan showed (owner, 6 Dec 2026: a missing standard is always disclosed)."""
    from app import standard_ids

    return standard_ids.readable_books(ids)


def held_bodies(lib: list[dict]) -> frozenset[str]:
    """The families of `held_identifiers` (read in a paper's running text by `standard_ids.find_citations`)."""
    from app import standard_ids

    return frozenset(
        f for i in held_identifiers(lib) if (f := standard_ids.held_family(i))
    )


def held_identifiers(lib: list[dict]) -> list[str]:
    """The identifiers whose FAMILY a paper's citations are read with (`standard_ids.cited_with_held`, second reviewer of #2115): only
    the client's own standards (their recorded role) that the CALLER may read (`standard_ids.readable`, set by the plan; rule 5: a
    family held only in a book the caller may not open is never read), and never a family that is an equipment word (an equipment name with a number is a
    tag's shape: the words of the equipment taxonomy)."""
    from app import standard_ids

    readable = standard_ids.readable()
    words = {
        w
        for t in L.taxonomy()
        for w in re.findall(r"[a-z]+", f"{t['id']} {t['name']}".lower())
    }
    out = []
    for e in lib:
        if e.get("document_role") != L.STANDARD_ROLE or e.get("id") not in readable:
            continue
        family = standard_ids.held_family(L.identifier_of(e))
        if family and family.lower() not in words:
            out.append(L.identifier_of(e))
    return out
