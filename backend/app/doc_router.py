"""The document-type router (W5b-02, #526).

WHAT A DOCUMENT IS decides how it is read and reviewed. Only datasheet-shaped
documents were routed; a procedure, a study, a report, a FEED document or a
letter was treated as if it were one, or not at all (275 of 283 documents of
the live library showed "Awaiting a type").

The router scores each kind from cues in the FILE NAME, the TITLE lines, the
BODY of the first three pages and the SHAPE of the text (label/value rows,
numbered steps, a salutation and a sign-off...), using the generic cues in
`reference/document_kinds.json`. Then it does the thing this project insists
on:

  * ONE KIND CLEARLY LEADS (score at least `min_score`, ahead of the runner-up
    by at least `min_margin`): the kind is stored as a SUGGESTION. It is a
    guess, shown as a guess, and confirmed by a person before anything may rely
    on it (rule 4).
  * OTHERWISE the kind is left EMPTY and the document is marked
    `needs_engineer`: "an unknown type asks the engineer instead of guessing".
    The two best candidates and their scores are kept as evidence so the
    engineer sees what the router saw. No kind is invented, and no default is
    stored as if it were a finding.
  * A kind a person CONFIRMED is never overwritten by a later routing run.

The evidence is cue ids and locations ("title: cue 1"), never document text, so
it can be shown and logged. Nothing here opens a socket or calls a model.
Classification is not access control (rule 5): this changes what a document is
called, never who may read it.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from .db import connect

log = logging.getLogger(__name__)

CUES_PATH = Path(__file__).parent / "reference" / "document_kinds.json"

STATE_SUGGESTED = "suggested"
STATE_NEEDS_ENGINEER = "needs_engineer"
STATE_CONFIRMED = "confirmed"
STATES = (STATE_SUGGESTED, STATE_NEEDS_ENGINEER, STATE_CONFIRMED)

#: Lines of page 1 read as the title area; pages read for body cues.
TITLE_LINES = 12
BODY_PAGES = 3
#: Lines examined for the structural features (a long document is not scanned whole).
FEATURE_LINES = 400


@lru_cache(maxsize=4)
def _load(path: str, mtime: float) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def vocabulary() -> dict:
    """The cue file. Re-read when it changes on disk."""
    return _load(str(CUES_PATH), CUES_PATH.stat().st_mtime)


def _confirmable() -> dict:
    """The kinds a person may choose, from THE ONE LIST (`kind_list`), each with its sorter cues when it has any: the routed kinds, plus
    "Test record" and "Calculation" with PAPER_KIND_FIRST_ENABLED on (owner order 11 Nov step 2 and K1b: paper kinds of the closed
    list; no cues, so routing never suggests them). Off: as on main."""
    from . import kind_list
    from .config import settings

    cues = vocabulary()["kinds"]
    return {
        k: {**cues.get(k, {"cues": []}), "label": kind_list.label_of(k), "family": kind_list.family_of(k)}
        for k in kind_list.confirmable_kinds(with_switch_kinds=settings.paper_kind_first_enabled)
    }


def _refuse_unless_confirmable(kind: str) -> None:
    if kind not in _confirmable():
        raise UnknownKind(f"unknown document kind {kind!r}")


def kinds() -> list[dict]:
    """The kinds a person may choose, in the kind list's order: [{"id", "label", "family"}]."""
    return [{"id": k, "label": v["label"], "family": v["family"]} for k, v in _confirmable().items()]


# ------------------------------------------------------------------ features

_LABEL_VALUE = re.compile(r"^[A-Za-z][\w /().%,&-]{1,45}\s*(?::|\s\|\s)\s*\S")
_NUMBERED = re.compile(r"^\s*(?:\d+(?:\.\d+)*[.)]?|[a-z]\)|\(\d+\))\s+\S")
_MODAL = re.compile(r"\b(?:shall|must|should)\b", re.I)
_SALUTATION = re.compile(r"^\s*(?:dear\b|to whom it may concern)", re.I | re.M)
_SIGNOFF = re.compile(
    r"^\s*(?:yours\s+(?:sincerely|faithfully|truly)|kind regards|best regards|regards|sincerely)\b",
    re.I | re.M)
_SUBJECT = re.compile(r"^\s*(?:subject|re)\s*:", re.I | re.M)
_TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")


def features(pages: list[str]) -> dict[str, float]:
    """Measured shapes of the first pages. All numbers, no text."""
    text = "\n".join(pages[:BODY_PAGES])
    lines = [ln for ln in text.splitlines() if ln.strip()][:FEATURE_LINES]
    n = len(lines) or 1
    return {
        "label_value_ratio": sum(1 for ln in lines if _LABEL_VALUE.match(ln.strip())) / n,
        "numbered_steps": float(sum(1 for ln in lines if _NUMBERED.match(ln))),
        "modal_verbs": float(len(_MODAL.findall(text))),
        "salutation": float(bool(_SALUTATION.search(text))),
        "signoff": float(bool(_SIGNOFF.search(text))),
        "subject_line": float(bool(_SUBJECT.search(text))),
        "table_rows": float(sum(1 for ln in lines if _TABLE_ROW.match(ln))),
    }


# --------------------------------------------------------------------- score


@dataclass
class Routing:
    kind: str | None
    state: str
    #: {kind: score}, best first - kept so an engineer sees what the router saw.
    scores: dict[str, int] = field(default_factory=dict)
    #: cue locations that fired for the leading kinds: "datasheet: title (3)".
    evidence: list[str] = field(default_factory=list)
    reason: str = ""
    #: who suggested it, when it is not the cue scores ("page_shape": the drawing page test). Such a suggestion is a guess: it
    #: decides nothing (no rule set, no equipment, no kind path) until an engineer confirms it.
    by: str = ""

    def as_json(self) -> str:
        out = {"scores": self.scores, "evidence": self.evidence, "reason": self.reason}
        if self.by:  # a cue routing's record is exactly as before
            out.update(by=self.by, guess=True)
        return json.dumps(out, sort_keys=True)


#: The suggestion made from page shapes (update 13): `procedure_text.document_kind` and the kind readers treat it as a guess.
BY_PAGE_SHAPE = "page_shape"
_NOT_A_DRAWING_ROLE = frozenset({"COMPANY_STANDARD", "CONTRACT_DOCUMENT"})


def _drawing_by_shape(document_id: str, routing: Routing, role: str | None) -> Routing:
    """The router could not tell: when the pages pass the drawing page test (`aim_review.drawing_pages.looks_drawn`), SUGGEST
    "drawing" for an engineer to confirm. Never confirms; a standard or a contract document is never suggested. Never raises."""
    if routing.kind is not None or role in _NOT_A_DRAWING_ROLE:
        return routing
    try:
        from . import agent_review_pages
        from .aim_review import drawing_pages
        from .config import settings

        conn = connect()
        row = conn.execute("SELECT stored_path, filename FROM documents WHERE id = ?", (document_id,)).fetchone()
        if row is None or not str(row["filename"] or "").lower().endswith(".pdf"):
            return routing
        pages = {r["page_no"]: r["text"] or "" for r in conn.execute(
            "SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no", (document_id,))}
        path = agent_review_pages.pdf_path({"stored_path": row["stored_path"]}, settings.data_dir)
        passed, of = drawing_pages.page_test(pages, path)
    except Exception as exc:  # noqa: BLE001 - an upload never fails on a suggestion: the router's own answer stands, logged
        log.warning("drawing page test for %s not run (%s)", document_id, type(exc).__name__)
        return routing
    if not (of > 0 and 2 * passed > of):
        return routing
    return Routing(
        drawing_pages.DRAWING_KIND, STATE_SUGGESTED, routing.scores,
        [*routing.evidence, f"drawing: page shape ({passed} of {of} pages hold a title block and are drawn)"],
        f"looks like a drawing: {passed} of {of} pages hold a title block and are drawn over a quarter of the page; "
        "an engineer confirms the kind", by=BY_PAGE_SHAPE)


def _title_text(pages: list[str]) -> str:
    first = pages[0] if pages else ""
    return "\n".join([ln for ln in first.splitlines() if ln.strip()][:TITLE_LINES])


def score(filename: str, pages: list[str], role: str | None = None) -> tuple[dict[str, int], dict[str, list[str]]]:
    """Per-kind score and the cues that fired. Body cues are capped per kind so
    a long document that merely mentions many words does not outvote a title."""
    vocab = vocabulary()
    cap = int(vocab.get("body_cue_cap", 3))
    stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", filename or "")
    title = _title_text(pages)
    body = "\n".join(pages[:BODY_PAGES])
    feats = features(pages)
    scores: dict[str, int] = {}
    fired: dict[str, list[str]] = {}
    for kind, spec in vocab["kinds"].items():
        total, body_total, notes = 0, 0, []
        for i, cue in enumerate(spec.get("cues", []), start=1):
            where, weight = cue["where"], int(cue.get("weight", 1))
            hit = False
            if where == "classification":
                hit = role is not None and role == cue.get("role")
            elif where == "feature":
                hit = feats.get(cue["feature"], 0.0) >= float(cue.get("min", 1))
            else:
                subject = {"filename": stem, "title": title, "body": body}[where]
                hit = re.search(cue["pattern"], subject, re.I) is not None
            if not hit:
                continue
            if where == "body":
                if body_total >= cap:
                    continue
                weight = min(weight, cap - body_total)
                body_total += weight
            total += weight
            notes.append(f"{kind}: {where} cue {i} ({weight})")
        scores[kind], fired[kind] = total, notes
    return scores, fired


def route(filename: str, pages: list[str], role: str | None = None) -> Routing:
    """Decide a kind, or ask. `pages` are the page texts in order (page 1 first).
    `role` is the document's recorded role (`document_classification.document_role`),
    one cue among the others: a document already classified COMPANY_STANDARD is
    a standard, and was suggested as a procedure before it counted (#693)."""
    vocab = vocabulary()
    min_score, min_margin = int(vocab.get("min_score", 4)), int(vocab.get("min_margin", 2))
    if not any((p or "").strip() for p in pages):
        return Routing(None, STATE_NEEDS_ENGINEER, {}, [],
                       "no text could be read, so the router has nothing to go on")
    scores, fired = score(filename, [p or "" for p in pages], role)
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    (best, best_score), (second, second_score) = ranked[0], ranked[1]
    shown = dict(ranked[:3])
    if best_score >= min_score and best_score - second_score >= min_margin:
        return Routing(best, STATE_SUGGESTED, shown, fired[best],
                       f"{best} leads ({best_score} against {second_score})")
    why = (f"nothing is clear enough: best is {best} at {best_score}"
           if best_score < min_score else
           f"{best} ({best_score}) and {second} ({second_score}) are too close")
    return Routing(None, STATE_NEEDS_ENGINEER, shown, fired[best] + fired[second], why)


# ------------------------------------------------------------------- storage


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _pages_of(document_id: str) -> list[str]:
    rows = connect().execute(
        "SELECT page_no, text FROM pages WHERE document_id = ? AND page_no <= ? ORDER BY page_no",
        (document_id, BODY_PAGES)).fetchall()
    return [r["text"] or "" for r in rows]


def _keeps_contract(stored_kind: str | None, role: str | None) -> bool:
    """A stored kind the router must not replace: "contract", or any kind of a paper whose role is a contract document."""
    return (
        str(stored_kind or "").strip().lower() == "contract"
        or role == "CONTRACT_DOCUMENT"
    )


def route_document(document_id: str) -> Routing | None:
    """Route one document and store the result. A CONFIRMED kind is left alone
    (None is returned), and so is a stored "contract" kind or the kind of a
    contract document (rule 1). Idempotent. Switch on: the paper kind too (`paper_kind`)."""
    from . import paper_kind

    paper_kind.classify_quietly(document_id)
    conn = connect()
    existing = conn.execute(
        "SELECT kind, state, router_version FROM document_kinds WHERE document_id = ?",
        (document_id,),
    ).fetchone()
    if existing is not None and existing["state"] == STATE_CONFIRMED:
        return None
    doc = conn.execute("SELECT filename FROM documents WHERE id = ?", (document_id,)).fetchone()
    if doc is None:
        return None
    recorded = conn.execute("SELECT document_role FROM document_classification WHERE document_id = ?",
                            (document_id,)).fetchone()
    role = recorded["document_role"] if recorded is not None else None
    version = str(vocabulary().get("router_version", "1"))
    if existing is not None and _keeps_contract(existing["kind"], role):
        # Rule 1 (order 14 lane E, review R103): the router has no contract cue, so it never replaces a stored "contract"
        # kind, nor the stored kind of a paper whose role is a contract document. Only a person's confirm changes it. The
        # row is marked as seen by this router version (so `route_unrouted` does not pick it again); its kind is kept.
        with conn:
            conn.execute(
                "UPDATE document_kinds SET router_version = ?, routed_at = ? WHERE document_id = ?"
                " AND state != 'confirmed'",
                (version, _now(), document_id),
            )
        return None
    routing = _drawing_by_shape(document_id, route(doc["filename"], _pages_of(document_id), role), role)
    with conn:
        conn.execute(
            "INSERT INTO document_kinds (document_id, kind, state, evidence, router_version, routed_at)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(document_id) DO UPDATE SET kind = excluded.kind, state = excluded.state,"
            " evidence = excluded.evidence, router_version = excluded.router_version,"
            " routed_at = excluded.routed_at WHERE document_kinds.state != 'confirmed'",
            (document_id, routing.kind, routing.state, routing.as_json(), version, _now()))
    return routing


def route_unrouted(limit: int = 500) -> dict:
    """Route every document that has no routing yet, or whose routing was made
    by an older router version. Returns counts only."""
    version = str(vocabulary().get("router_version", "1"))
    rows = connect().execute(
        "SELECT d.id FROM documents d LEFT JOIN document_kinds k ON k.document_id = d.id"
        " WHERE d.status IN ('ready', 'partially_searchable', 'no_searchable_content')"
        " AND (k.document_id IS NULL OR (k.state != 'confirmed' AND k.router_version != ?))"
        " LIMIT ?", (version, limit)).fetchall()
    counts = {STATE_SUGGESTED: 0, STATE_NEEDS_ENGINEER: 0}
    for r in rows:
        routing = route_document(r["id"])
        if routing is not None:
            counts[routing.state] += 1
    return {"routed": sum(counts.values()), **counts}


class UnknownKind(ValueError):
    pass


def confirm(document_id: str, kind: str, confirmed_by: str | None) -> dict:
    """A person's decision. Sets the kind and `confirmed`. A kind not in the
    vocabulary is refused by name."""
    if kind not in vocabulary()["kinds"]:
        _refuse_unless_confirmable(kind)
    conn = connect()
    now = _now()
    with conn:
        conn.execute(
            "INSERT INTO document_kinds (document_id, kind, state, evidence, router_version,"
            " routed_at, confirmed_by, confirmed_at) VALUES (?, ?, 'confirmed', NULL, ?, ?, ?, ?)"
            " ON CONFLICT(document_id) DO UPDATE SET kind = excluded.kind, state = 'confirmed',"
            " confirmed_by = excluded.confirmed_by, confirmed_at = excluded.confirmed_at",
            (document_id, kind, str(vocabulary().get("router_version", "1")), now, confirmed_by, now))
    from . import paper_kind  # switch on: the confirmed kind decides the paper kind

    paper_kind.after_confirm(document_id)
    from . import admin_only_papers

    admin_only_papers.on_indexed(document_id)  # a person said that it is a contract paper or a letter
    return of_documents([document_id])[document_id]


def of_documents(document_ids: list[str]) -> dict[str, dict]:
    """The stored routing of each given document that has one: {document_kind,
    document_kind_state, document_kind_evidence}. No scope check - callers pass
    ids they have already scoped."""
    ids = list(dict.fromkeys(document_ids))
    out: dict[str, dict] = {}
    conn = connect()
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        marks = ",".join("?" * len(chunk))
        for r in conn.execute(
                f"SELECT document_id, kind, state, evidence FROM document_kinds"
                f" WHERE document_id IN ({marks})", chunk):
            try:
                evidence = json.loads(r["evidence"] or "null")
            except ValueError:
                evidence = None
            out[r["document_id"]] = {
                "document_kind": r["kind"], "document_kind_state": r["state"],
                "document_kind_evidence": evidence if isinstance(evidence, dict) else None}
    return _with_contract_parts(conn, ids, out)


#: Who suggested a kind that is a contract part (`paper_issuer`): the reason is in the evidence; it stays a guess until confirmed.
BY_CONTRACT_PART = "contract_part"


def _with_contract_parts(conn, ids: list[str], out: dict[str, dict]) -> dict[str, dict]:
    """A paper that is a PART OF A CONTRACT (`paper_issuer.contract_parts`, the one decision the review's kind reads too) is shown as
    a contract document, suggested, with the reason: never "type unclear", and never a routed kind of another sort. A confirmed kind
    and a stored "contract" kind are as stored. Its suggested role is a contract document, never a contractor submittal, whatever a
    stored suggestion said (`role_suggestion_guard`, C.5). Nothing is written."""
    from . import paper_issuer
    from . import role_suggestion_guard as G

    def offered(i: str):
        return ((out.get(i) or {}).get("document_kind_evidence") or {}).get("role_suggestion")

    open_ids = [i for i in ids if (out.get(i) or {}).get("document_kind_state") != STATE_CONFIRMED
                and str((out.get(i) or {}).get("document_kind") or "") != "contract"]  # fmt: skip
    asked = [i for i in ids if isinstance(offered(i), dict) and offered(i).get("role") == G.SUBMITTAL]
    parts = paper_issuer.contract_parts(conn, [*open_ids, *asked])
    for doc_id in asked:  # a stored suggestion of a paper served as it is (a confirmed or a stored contract kind)
        if doc_id in parts and doc_id not in open_ids:
            evidence = out[doc_id]["document_kind_evidence"]
            out[doc_id]["document_kind_evidence"] = {**evidence, "role_suggestion": G.guarded(conn, doc_id, offered(doc_id), parts[doc_id])}  # fmt: skip
    for doc_id in open_ids:
        if (why := parts.get(doc_id)) is None:
            continue
        out[doc_id] = {
            "document_kind": "contract", "document_kind_state": STATE_SUGGESTED,
            "document_kind_evidence": {"reason": f"a part of a contract: {why}; an engineer confirms the kind", "by": BY_CONTRACT_PART,
                                       "guess": True, "scores": {}, "evidence": [],
                                       **({} if why == paper_issuer.WHY_ROLE else {"role_suggestion": G.as_contract_part(why, offered(doc_id))})},
        }  # fmt: skip
    return out


def counts(allowed: frozenset[str] | None) -> dict:
    """How many documents, among those a caller may read, have each routing
    state (and how many have none). `allowed` None means every document."""
    conn = connect()
    where, args = "", ()
    if allowed is not None:
        if not allowed:
            return {"total": 0, STATE_SUGGESTED: 0, STATE_NEEDS_ENGINEER: 0, STATE_CONFIRMED: 0,
                    "not_routed": 0}
        where = f" WHERE d.id IN ({','.join('?' * len(allowed))})"
        args = tuple(allowed)
    rows = conn.execute(
        f"SELECT k.state AS state, COUNT(*) AS n FROM documents d"
        f" LEFT JOIN document_kinds k ON k.document_id = d.id{where} GROUP BY k.state", args)
    by = {r["state"]: r["n"] for r in rows}
    total = sum(by.values())
    return {"total": total, STATE_SUGGESTED: by.get(STATE_SUGGESTED, 0),
            STATE_NEEDS_ENGINEER: by.get(STATE_NEEDS_ENGINEER, 0),
            STATE_CONFIRMED: by.get(STATE_CONFIRMED, 0), "not_routed": by.get(None, 0)}
