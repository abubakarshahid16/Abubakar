"""THE CRS EDITOR PASS, the app's side (owner's acceptance targets for the client comment sheet, 7 Dec 2026). The model's side and
every check of a grouping are `aim_review.crs_editor`. The model only GROUPS rows; code writes every word (REVIEW.md, 7 Dec 2026).

  * WHEN: at the end of a general review that finished (`aim_review_jobs._done`), only on the connected Claude app (MCP, USD 0;
    under the run's API bar and its own send gate). A review on the Claude API does not run it (no paid call for it) and its calls
    say so; a Local only run, a review that stopped early, or the way-back switch off (CRS_EDITOR_PASS_ENABLED): nothing is written.
    A failed or refused call changes nothing, is shown in the run's calls ("not applied") and never makes a row more confident.
  * WHAT IT SEES: the draft client rows only (`aim_review_contractor._issued`), never a row an engineer has decided and never a row
    resting on a rule book the starter may not open (counted); their ids, part, class, fields, pages and request, and for a row of
    several points each point's own words. Every document a row's words come from (its rule book by the stored id, the other papers
    its stored line names) is declared to the send gate, and a row with one the gate or the starter's access does not let go is
    not offered (counted).
  * WHAT IS STORED: the accepted groupings with the run (`aim_runs.editor_json`) as the points they take and make, with the words
    code wrote for each row made (so a row an engineer decided keeps them); counts of what code refused (reasons only).
  * HOW IT IS SHOWN (card rule `aim_review_card.RULE_EDITOR_PASS`; a review signed before it keeps its files byte for byte), after
    every other grouping (`regroup`): a JOIN is one row of the kept row's own words, then each other row's own words, whole, unless
    they are already there word for word (`joined_words`); a MOVE attaches points of a code-composed list of blank values to the
    row already asking their field (its words unchanged) and the list is composed again by the same code from what is left
    (`aim_review_one_finding._blank_card`). A group an engineer decided is never regrouped; a row decided as the pass showed it
    keeps those words whatever the switch says later. The team file says on each changed row what the pass did (`team_words`).
  * COUNTS: every point stays in exactly one row (a join is a union, a move a partition), so N, M and K are unchanged and the rows
    are the decisions; the completeness check and the client sheet's read-back run on the edited rows as on any other.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import UTC, datetime

from .aim_review import crs_editor as E

log = logging.getLogger(__name__)

STEP = E.STEP
VERSION = 2
APPLIED, FAILED, SKIPPED = "applied", "failed", "skipped"
DECIDED = "decided by an engineer while the editor was asked"
SIGNED_WORDS = "the review was signed while the editor was asked"
LOCAL_WORDS = "a Local only review: the editor pass needs Claude"
API_WORDS = "the editor pass runs only on the connected Claude app (no paid call), and this review was not answered by it"
STOPPED_WORDS = "the review stopped before its end"
OFF_WORDS = "switched off"
COMPANY_WORDS = "a paper the COMPANY issued has no client sheet"
NOT_SENT = (
    "not offered: a document the send gate or the starter's access does not let go"
)
HIDDEN = "not offered: it rests on a rule book the starter may not open"
PAPER_REFUSED = "gate_closed"
#: The longest the editor call may wait for the connected app (seconds): the run already shows done, so a slow app must not hold
#: the review lane for the whole step limit of a review (`aim_mcp_host_timeout_seconds`).
EDITOR_SECONDS = 300.0
EDITED = "Edited by the review's editor pass"
KEPT_HIDDEN = "it names a rule book you may not open"


def on() -> bool:
    from .config import settings

    return bool(getattr(settings, "crs_editor_pass_enabled", True))


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _key(c: dict) -> tuple[int, ...]:
    return tuple(sorted(c.get("lines") or [c["n"]]))


def _fold(text) -> str:
    """Spaces folded, nothing else (case and every character kept): two texts are the same only word for word."""
    return " ".join(str(text or "").split())


# ------------------------------------------------------------------ the words code writes


def own_words(c: dict, by_n: dict, rules=()) -> dict:
    """{"title", "we_ask", "lead"}: a row's own words as its card takes them before its class words (`aim_review_card.own_ask`, under
    the run's card rules: the one count's exact-repeat rule when it holds)."""
    from .aim_review_card import OWN_WORDS, RULE_ISSUED_ONE_COUNT, own_ask, title

    members = [by_n[n] for n in _key(c) if n in by_n] or [c]
    lead = c.get("joined_lead")
    first = next((m for m in members if m["n"] == lead), members[0])
    return {
        "title": (c.get(OWN_WORDS) or {}).get("title") or title(first),
        "we_ask": own_ask(c, members, RULE_ISSUED_ONE_COUNT in tuple(rules or ())),
        "lead": first["n"],
    }


def _with_also(texts: list[str]) -> str:
    """Texts joined as one "We ask": the first, then each other WHOLE after "Also:", unless its whole text equals the whole text or a
    part of one already there (`aim_review_card._whole`: spaces folded, one trailing full stop ignored, case kept; never
    containment: "6 bar." is not said by "Head is 17.6 bar."). The ONE exact-repeat rule of the card (`joined_ask`)."""
    from .aim_review_card import ALSO_ASKED, _whole

    kept: list[str] = []
    said: set[str] = set()
    for text in texts:
        if not str(text or "").strip() or _whole(text) in said:
            continue
        kept.append(text)
        said |= {_whole(text)} | _parts_of(text)
    return (
        "\n".join([kept[0], *(f"{ALSO_ASKED} {t}" for t in kept[1:])]) if kept else ""
    )


def _parts_of(text: str) -> set[str]:
    """The whole text of each part of a "We ask" (its first line, each "Also:" line), as `_whole` gives it."""
    from .aim_review_card import ALSO_ASKED, _whole

    out = set()
    for line in str(text or "").splitlines():
        line = line.strip()
        out.add(
            _whole(line[len(ALSO_ASKED) :] if line.startswith(ALSO_ASKED) else line)
        )
    return {x for x in out if x}


def _field_names(c: dict, by_n: dict) -> list[str]:
    return [by_n[n].get("field") for n in _key(c) if n in by_n and by_n[n].get("field")]


def joined_words(rows: list[dict], by_n: dict, rules=()) -> dict:
    """The words of rows joined into one (the kept row first): the kept row's own words, then each other row's own words WHOLE after
    "Also:" (`_with_also`). The kept row's lead; its title when every row has the same fields, else a title code composes from every
    row's field names as written, " / " between them, in row order. No word is written that a row did not hold."""
    from .aim_review_one_finding import field_of

    words = [own_words(r, by_n, rules) for r in rows]
    keys = [
        frozenset(field_of({"field": f}) for f in _field_names(r, by_n)) for r in rows
    ]
    title = words[0]["title"]
    if len(set(keys)) > 1:
        names = [f for r in rows for f in _field_names(r, by_n)]
        title = " / ".join(dict.fromkeys(names)) or title
    return {
        "title": title,
        "we_ask": _with_also([w["we_ask"] for w in words]),
        "lead": words[0]["lead"],
    }


def _froms(ch: dict) -> list[tuple[str, tuple[int, ...]]]:
    return [(p, tuple(k)) for p, k in zip(ch["from_parts"], ch["from"], strict=True)]


def made(ch: dict, present: dict, by_n: dict, rules) -> list[dict]:
    """The rows a grouping makes, each {"part", "lines", "words", "mark", "rest" (what is left of a list)}, from the rows it takes as
    they stand (`present`: {(part, points): row}): a join, one row (`joined_words`); a move, each target with its OWN words and the
    moved points attached, then what is left of the list composed again by the same code (`aim_review_one_finding._blank_card`)."""
    from . import aim_review_one_finding as one_finding

    rows = [present[f] for f in _froms(ch)]
    if ch["kind"] == "join":
        return [
            {
                "part": ch["part"],
                "lines": list(ch["lines"]),
                "words": joined_words(rows, by_n, rules),
                "mark": None,
            }
        ]
    out = []
    for p in ch["parts"]:
        if p.get("rest"):
            card = one_finding._blank_card([by_n[n] for n in p["lines"]], tuple(rules))
            words = {**card[one_finding.OWN_WORDS], "lead": card["joined_lead"]}
            out.append(
                {
                    "part": p["part"],
                    "lines": list(p["lines"]),
                    "words": words,
                    "mark": one_finding.BLANKS,
                    "rest": True,
                }
            )
        else:
            target = present[(p["part"], tuple(p["keep"]))]
            words = own_words(target, by_n, rules)
            # each moved point's own request stays readable: ALWAYS the same composer's sentence for it after "Also:" (a whole-text
            # repeat is dropped by `_with_also`; at worst one sentence more, never a point that nothing asks for)
            need = [by_n[n] for n in p["lines"] if n not in p["keep"]]
            if need:
                card = one_finding._blank_card(need, tuple(rules))
                words = {
                    **words,
                    "we_ask": _with_also(
                        [words["we_ask"], card[one_finding.OWN_WORDS]["we_ask"]]
                    ),
                }
            out.append({"part": p["part"], "lines": list(p["lines"]), "words": words,
                        "mark": target.get(one_finding.MARK)})  # fmt: skip
    return out


def _dress(r: dict, m: dict, facts: dict) -> dict:
    """A rebuilt row given the words code wrote for it, its lead and its shape mark."""
    from .aim_review_card import OWN_WORDS
    from .aim_review_one_finding import MARK

    r[OWN_WORDS] = {"title": m["words"]["title"], "we_ask": m["words"]["we_ask"]}
    r["joined_lead"] = m["words"]["lead"]
    r.pop(MARK, None)
    if m.get("mark"):
        r[MARK] = m["mark"]
    r["editor"] = facts
    return r


# ------------------------------------------------------------------ the stored record and what it may change


def _applied(run: dict) -> dict | None:
    """The run's stored record when the pass applied it, else None (whatever the card rule or the switch says)."""
    rec = run.get("editor")
    if rec is None and run.get("editor_json"):
        try:
            rec = json.loads(run["editor_json"])
        except (TypeError, ValueError):
            rec = None
    return rec if isinstance(rec, dict) and rec.get("status") == APPLIED else None


def record_of(conn, run: dict, rules) -> dict | None:
    """The run's applied record when the card rule applies to this review (a signed review: only one it recorded, and only a record
    made BEFORE that sign-off, never in the same second); else None."""
    from .aim_review_card import RULE_EDITOR_PASS

    rec = _applied(run)
    if RULE_EDITOR_PASS not in (rules or ()) or rec is None:
        return None
    signed = _signed(conn, run["run_id"])
    if signed is not None and str(rec.get("at") or "") >= str(signed["signed_at"]):
        return None
    return rec


def _signed(conn, run_id: str):
    from . import aim_review_signoff

    return (
        aim_review_signoff.latest(conn, run_id)
        if aim_review_signoff._has(conn)
        else None
    )


def _decided(conn, run_id: str) -> dict[str, list[set[int]]]:
    """{part: [the points of each group an engineer decided]}, whatever shape it was decided in: never regrouped."""
    from .aim_review_store import DECISIONS

    out: dict[str, list[set[int]]] = {}
    sql = f"SELECT part, comment_key FROM {DECISIONS} WHERE run_id = ? GROUP BY part, comment_key"
    try:
        rows = conn.execute(sql, (run_id,)).fetchall()
    except sqlite3.Error:  # no decision table yet: nothing was decided
        return out
    for r in rows:
        lines = {
            int(n) for n in str(r["comment_key"]).split(",") if n.strip().isdigit()
        }
        out.setdefault(r["part"], []).append(lines)
    return out


def _on_editor_rows(conn, run_id: str) -> dict[str, set[tuple[int, ...]]]:
    """{part: {the points of each group whose latest decision (up to the sign-off, if signed) was made on a row the pass made}}
    (`aim_review_decisions.SHOWN_EDITED`): such a row keeps the pass's words whatever the switch or the card rule says later."""
    from .aim_review_decisions import SHOWN_EDITED, marked
    from .aim_review_store import DECISIONS

    try:
        signed = _signed(conn, run_id)
        until = signed["signed_at"] if signed is not None else None
        rows = conn.execute(
            f"SELECT part, comment_key, original FROM {DECISIONS} WHERE run_id = ?"
            + (" AND decided_at <= ?" if until is not None else "")
            + " ORDER BY decided_at, rowid",
            (run_id, until) if until is not None else (run_id,),
        ).fetchall()
    except sqlite3.Error:  # no decision table yet: nothing was decided
        return {}
    latest: dict[tuple[str, str], object] = {}
    for r in rows:
        latest[(r["part"], str(r["comment_key"]))] = r["original"]
    out: dict[str, set[tuple[int, ...]]] = {}
    for (part, key), original in latest.items():
        if marked(original, SHOWN_EDITED):
            out.setdefault(part, set()).add(
                tuple(sorted(int(n) for n in key.split(",") if n.strip().isdigit()))
            )
    return out


def regroup(
    conn,
    run: dict,
    rules,
    comments: list[dict],
    confirmations: list[dict],
    points: list[dict],
    build,
):
    """The record's groupings applied after every other grouping (while the card rule applies, `record_of`). A grouping applies only
    when every row it takes is still a row of exactly those points (in its part) and none shares a point with a group an engineer
    decided; each row it makes is `build(members)` (the signed groups' own rebuild; what is left of a list: the list's own composer)
    with the words code writes (`made`). Then a row decided as the pass made it keeps the words stored for it, whatever the switch
    says, unless it rests on a rule book this viewer may not open (its masked words stay). Returns (comments, confirmations)."""
    from . import aim_review_one_finding as one_finding

    stored = _applied(run)
    if stored is None:
        return comments, confirmations
    frozen, by_n = _decided(conn, run["run_id"]), {p["n"]: p for p in points}
    out = {"comment": list(comments), "confirmation": list(confirmations)}
    if record_of(conn, run, rules) is not None:
        for ch in stored.get("changes") or []:
            out = _apply(ch, out, frozen, by_n, rules, build, one_finding)
    _keep_decided_words(conn, run, stored, out, by_n)
    return out["comment"], out["confirmation"]


def _apply(
    ch: dict, out: dict, frozen: dict, by_n: dict, rules, build, one_finding
) -> dict:
    if ch.get("kind") not in ("join", "move"):
        return out
    froms = _froms(ch)
    present = {(part, _key(r)): r for part, rows in out.items() for r in rows}
    if not all(f in present for f in froms) or any(
        set(k) & d for part, k in froms for d in frozen.get(part, [])
    ):
        return out
    rows = made(ch, present, by_n, rules)
    if not all(n in by_n for m in rows for n in m["lines"]):
        return out
    taken = {id(present[f]) for f in froms}
    new = {part: [r for r in rs if id(r) not in taken] for part, rs in out.items()}
    facts = {"kind": ch["kind"], "from": [list(k) for _p, k in froms]}
    for m in rows:
        members = [by_n[n] for n in m["lines"]]
        r = (
            one_finding._blank_card(members, tuple(rules))
            if m.get("rest")
            else build(members)
        )
        new[m["part"]].append(_dress(r, m, dict(facts)))
    return {part: sorted(rs, key=lambda g: g["n"]) for part, rs in new.items()}


def _keep_decided_words(conn, run: dict, stored: dict, out: dict, by_n: dict) -> None:
    from .aim_review_view import HIDDEN_BOOK_WORDS

    edited = _on_editor_rows(conn, run["run_id"])
    if not edited:
        return
    for ch in stored.get("changes") or []:
        facts = {"kind": ch.get("kind"), "from": [list(k) for _p, k in _froms(ch)]}
        for m in ch.get("made") or []:
            key = tuple(sorted(m["lines"]))
            if key not in edited.get(m["part"], set()):
                continue
            for r in out.get(m["part"], []):
                if _key(r) != key or "editor" in r:
                    continue
                if any(
                    by_n.get(n, {}).get("standard") == HIDDEN_BOOK_WORDS for n in key
                ):
                    r["editor"] = {**facts, "kept": KEPT_HIDDEN}
                else:
                    _dress(r, m, dict(facts))


def team_words(p: dict) -> str | None:
    """The team file's note on a row the pass made: what it did (its words are the rows' own, as code joined them)."""
    facts = p.get("editor")
    if not isinstance(facts, dict):
        return None
    froms = "; ".join(", ".join(map(str, k)) for k in facts.get("from") or [])
    did = {
        "join": f"rows covering points {froms} were joined into this one decision; their own words are kept, each once",
        "move": f"points of a list of blank values were attached to the row already asking them (rows covering points {froms}); "
        "the row's own words are unchanged",
    }.get(str(facts.get("kind")), "rows were grouped")
    if facts.get("kept"):
        return f"{EDITED}: {did}; its words are as drafted ({facts['kept']})."
    return f"{EDITED}: {did}."


# ------------------------------------------------------------------ the rows the editor sees


def _named(conn, run_id: str) -> dict[int, list[str] | None]:
    """{point n: the ids of the books and other papers its STORED line names: its rule book (`book_document_id`) and `named_books`
    (the page's points of a viewer who may not open the book do not carry them)}; None for a line that compares this paper with
    another (`tag_cross`, `cross_doc`, `cross_doc_meaning`) but stores no id of it."""
    from . import aim_review_store, cross_doc, cross_doc_meaning, tag_cross

    cross = {tag_cross.SOURCE, cross_doc.SOURCE, cross_doc_meaning.SOURCE}
    out: dict[int, list[str] | None] = {}
    for n, d in enumerate(aim_review_store.lines(conn, run_id), start=1):
        named = [
            str(b.get("id"))
            for b in d.get("named_books") or []
            if isinstance(b, dict) and b.get("id")
        ]
        other = d.get("source") in cross or str(d.get("code_note") or "").startswith(
            tag_cross.NOTE
        )
        book = [str(d["book_document_id"])] if d.get("book_document_id") else []
        out[n] = None if other and not named else book + named
    return out


def rows_for(
    view: dict, decided: dict | None = None, named: dict | None = None
) -> tuple[list[dict], int]:
    """(the draft client rows, how many were not offered because they rest on a rule book the viewer may not open). Only rows the
    contractor would get that no engineer has decided: a row with a decision, or sharing a point with any group an engineer decided
    (`decided`, `_decided`), is never offered. Each row's `docs`: the books and other papers its words come from (`named`, the
    stored lines: `_named`), None when it names another paper whose id is not stored. `blank_list`: a code-composed list of blank
    values (`aim_review_one_finding.BLANKS`), the only row a move may take points from."""
    from . import aim_review_client_crs as X
    from . import aim_review_contractor as C
    from . import aim_review_one_finding as one_finding
    from .aim_review_view import HIDDEN_BOOK_WORDS

    by_n = {p["n"]: p for p in view.get("points") or []}
    rows, hidden = [], 0
    for part, c in C._issued(view)[0]:
        if (
            c.get("decision")
            or c.get("to_confirm")
            or any(set(_key(c)) & d for d in (decided or {}).get(part, []))
        ):
            continue
        members = [by_n[n] for n in _key(c) if n in by_n] or [c]
        if any(m.get("standard") == HIDDEN_BOOK_WORDS for m in members):
            hidden += 1
            continue
        request = _request_of(c)
        docs: set[str] | None = set()
        for m in members:
            other = (named or {}).get(m.get("n"), [])
            if other is None or docs is None:
                docs = None
                continue
            docs |= {str(m["book_document_id"])} if m.get("book_document_id") else set()
            docs |= set(other) | {
                str(b.get("id"))
                for b in m.get("named_books") or []
                if isinstance(b, dict) and b.get("id")
            }
        rows.append({
            "id": f"R{len(rows) + 1}", "part": part, "key": list(_key(c)), "row": c, "docs": docs,
            "class": X.honest_class(c, members, part == "confirmation")[0], "compared": any(X.compared(m) for m in members),
            "fields": list(dict.fromkeys(m.get("field") or "" for m in members if m.get("field"))),
            "pages": sorted({m["page"] for m in members if m.get("page") is not None}),
            "refs": _refs_of(members), "request": request,
            "blank_list": c.get(one_finding.MARK) == one_finding.BLANKS,
            "lines": [{"n": m["n"], "field": m.get("field") or "", "page": m.get("page"), "ask": m.get("comment") or "",
                       "page_row": _valued(m.get("quote")), "quote": _fold(m.get("quote"))} for m in members],
        })  # fmt: skip
    return rows, hidden


def _valued(quote) -> str:
    """The point's quoted page line (spaces folded) when it states a value (a number with its unit, read by `claims`), else ""."""
    from . import claims

    text = _fold(quote)
    found = any(
        m.raw_unit
        for sentence in (claims.split_sentences(text) or [text])
        for m in claims.extract_measurements(sentence)
    )
    return text if found else ""


def _request_of(c: dict) -> str:
    """A client row's request as the editor reads it (the contractor's words, spaces folded; its title when it has none)."""
    from . import aim_review_contractor as C

    request = "\n".join(
        x for x in (_fold(ln) for ln in str(C._ask(c) or "").splitlines()) if x
    )
    return request or _fold(c.get("title"))


def _refs_of(members: list[dict]) -> list[str]:
    return sorted(
        {
            str(m.get(k) or "")
            for m in members
            for k in ("standard", "clause")
            if m.get(k)
        }
    )


def sheet_for(
    view: dict, rows: list[dict], identity=()
) -> list[tuple[str, frozenset[str]]]:
    """Every row of the page's comments and confirmations with its marks (`crs_editor.marks`: its anchors and the quoted page lines
    it rests on): issued, decided, rejected, waiting to be confirmed and hidden rows alike (the safe side: a mark another row also
    holds never joins; the paper's tag, its number, a material named on many rows, a "TBA" line). `view`: the UNMASKED page (built
    without a viewer, read locally, never sent). An offered row keeps its own id; the others are named by their part and points."""
    by_n = {p["n"]: p for p in view.get("points") or []}
    offered = {(r["part"], tuple(r["key"])): r["id"] for r in rows}
    out = []
    every = [
        *(("comment", c) for c in view.get("comments") or []),
        *(("confirmation", c) for c in view.get("confirmations") or []),
    ]
    for part, c in every:
        key = (part, _key(c))
        members = [by_n[n] for n in key[1] if n in by_n] or [c]
        row = {
            "request": _request_of(c),
            "refs": _refs_of(members),
            "lines": [{"quote": _fold(m.get("quote"))} for m in members],
        }
        out.append((offered.get(key) or f"{part}:{key[1]}", E.marks(row, identity)))
    return out


def identity_of(conn, paper_id: str) -> tuple[str, ...]:
    """The paper's own names: its file name, shown name, title, document number and submittal number (none of their tokens is an
    anchor; read locally, never sent)."""
    row = conn.execute(
        "SELECT d.filename, d.display_name, c.title, c.document_number, c.transmittal_number FROM documents d"
        " LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id = ?",
        (paper_id,),
    ).fetchone()
    return tuple(str(v) for v in (tuple(row) if row else ()) if v)


def rows_after(rows_before: int, changes: list[dict]) -> int:
    return rows_before + sum(
        len(ch.get("made") or []) - len(ch["from"]) for ch in changes
    )


# ------------------------------------------------------------------ the pass


def _store(conn, run_id: str, rec: dict, calls: list[dict], settle=None) -> None:
    """The record and the run's call lines, in ONE write that holds the database's write lock from its first read (`settle`, given
    the record, runs inside it and returns more call lines: no decision or sign-off can land between its check and the write)."""
    from .aim_review_store import RUNS

    with conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        if settle is not None:
            calls = [*calls, *settle(rec)]
        row = conn.execute(
            f"SELECT calls_json FROM {RUNS} WHERE run_id = ?", (run_id,)
        ).fetchone()
        try:
            before = json.loads(row["calls_json"] or "[]") if row else []
        except (TypeError, ValueError):
            before = []
        conn.execute(
            f"UPDATE {RUNS} SET editor_json = ?, calls_json = ? WHERE run_id = ?",
            (json.dumps(rec), json.dumps([*before, *calls]), run_id),
        )


def _note(words: str, ok: bool) -> dict:
    """A line of the run's calls with no model and no cost: what the pass did, or why it did not run ("<step> not applied: why")."""
    from .aim_review.engine import CallRecord

    code = words if ok else f"{STEP} not applied: {words}"
    return CallRecord(
        step=STEP, model="code", prompt_chars=0, ok=ok, code=code
    ).as_dict()


def _skip(conn, run_id: str, why: str) -> dict:
    rec = {"version": VERSION, "at": _now(), "status": SKIPPED, "why": why}
    _store(conn, run_id, rec, [_note(why, False)])
    return rec


def _model(model, cancelled=None):
    """The connected Claude app's own instance for this one call (on the run's meter, waiting at most `EDITOR_SECONDS`, ending on
    Stop), or None when the review's model is not the connected app (the Claude API: the pass makes no paid call)."""
    from .aim_review import host_model

    host = host_model.host_of(model) if model is not None else None
    if host is None:
        return None
    return host_model.HostModel(
        host.meter, root=host.root, timeout=min(float(host.timeout), EDITOR_SECONDS), run_id=host.run_id, lane=host.lane,
        stop=cancelled,
    )  # fmt: skip


def viewer(scope):
    """The starter's read set as a viewer of the page: the job holds it as a set of document ids (`review_jobs._scope_of`)."""
    if isinstance(scope, (set, frozenset)):
        from .access import AccessScope

        return AccessScope(user_id=None, allowed_document_ids=frozenset(scope))
    return scope


def run_pass(
    conn, run_id: str, model=None, scope=None, *, local: bool = False, cancelled=None
) -> dict:
    """The pass on one finished run; returns its record (stored with the run). Never raises for a model failure. Writes NOTHING for
    a signed review, the way-back switch off, a Local only review or a paper the COMPANY issued (no client sheet). A Stop pressed
    while the editor is asked ends the wait: the review itself has finished and stays "done", and the editor record says "failed"
    with the stop's reason ("stop cancelled"); every row stays as drafted. A starter who may not read the paper gets the same
    refusal as a gate that does not let it go (`PAPER_REFUSED`)."""
    from . import aim_review_store, aim_review_view
    from .aim_review_signoff import card_rules

    run = aim_review_store.run(conn, run_id)
    if run is None:
        raise LookupError("no such general run")
    if _signed(conn, run_id) is not None:
        return {"version": VERSION, "status": SKIPPED, "why": "the review is signed"}
    if not on() or local:
        return {
            "version": VERSION,
            "status": SKIPPED,
            "why": OFF_WORDS if not on() else LOCAL_WORDS,
        }
    view = aim_review_view.build(conn, run, viewer(scope))
    # no client sheet: nothing is written, whatever else holds
    if view.get("company_issued"):
        return {"version": VERSION, "status": SKIPPED, "why": COMPANY_WORDS}
    if run.get("status") != "done":
        return _skip(conn, run_id, STOPPED_WORDS)
    host = _model(model, cancelled)
    if host is None:
        return _skip(conn, run_id, API_WORDS)
    rows, hidden = rows_for(view, _decided(conn, run_id), _named(conn, run_id))
    rec = {"version": VERSION, "at": _now(), "status": APPLIED, "engine": "claude_mcp", "rows_before": len(rows),
           "changes": [], "refused": {HIDDEN: hidden} if hidden else {}}  # fmt: skip
    answer, why, calls, offered = _asked(
        host,
        run_id,
        str(view["paper_document_id"]),
        rows,
        viewer(scope),
        rec,
        cancelled,
    )
    if why is not None:
        rec.update(status=FAILED, why=why[:120])
        _store(conn, run_id, rec, [*calls, _note(why[:120], False)])
        return rec
    identity = identity_of(conn, str(view["paper_document_id"]))
    # the sheet is counted over the WHOLE page, unmasked (read here, never sent): a row the starter may not open holds marks too
    whole = aim_review_view.build(conn, run, None)
    changes, refused = E.checked(
        answer or {}, offered, sheet_for(whole, rows, identity), identity
    )
    by_n = {p["n"]: p for p in view.get("points") or []}
    present = {(r["part"], tuple(r["key"])): r["row"] for r in offered}
    rules = card_rules(conn, run_id)
    for ch in changes:
        ch["made"] = made(ch, present, by_n, rules)
    rec["changes"] = changes
    for k, n in refused.items():
        rec["refused"][k] = rec["refused"].get(k, 0) + n
    _store(conn, run_id, rec, calls, settle=lambda r: _settle(conn, run_id, r))
    return rec


def _asked(
    host, run_id: str, paper: str, rows: list[dict], scope, rec: dict, cancelled
):
    """(the answer, why it failed or None, the run's call lines, the rows offered) of the ONE editor call, made under the run's own
    lane (the app's API bar and host run, the run's stored list and its Stop). Only the rows every document of which the send gate
    and the starter's access let go are offered (`_sendable`; the others are counted in `rec`)."""
    from . import review_engine
    from .aim_review import engine, faults, host_model

    meter = getattr(host, "meter", None)
    start, calls = len(getattr(meter, "calls", []) or []), []
    answer, why = None, None
    with (
        review_engine.barring(),
        host_model.host_run(),
        faults.during_run(run_id, calls, cancelled),
    ):
        offered, left = _sendable(rows, paper, scope)
        if offered is None:
            why = PAPER_REFUSED
        elif left:
            rec["refused"][NOT_SENT] = left
        if offered:
            carries = {paper} | {d for r in offered for d in r["docs"]}
            try:
                answer = E.ask(host, offered, carries, engine._models()[1])
            except E.StepFailed as exc:
                why = str(exc).split(":", 1)[-1].strip() or "failed"
    made_calls = [c.as_dict() for c in (getattr(meter, "calls", []) or [])[start:]]
    made_calls += [c.as_dict() if hasattr(c, "as_dict") else c for c in calls]
    return answer, why, made_calls, offered or []


def _sendable(rows: list[dict], paper: str, scope) -> tuple[list[dict] | None, int]:
    """(the rows whose every document may go, how many may not); (None, all) when the gate does not let the paper itself go. A
    document goes when the starter may read it and the connected app's send gate lets it go WITH the paper
    (`host_model.gate_refusal`). A row naming another paper whose id is not stored (`docs` None) never goes."""
    from .aim_review import host_model

    if (scope is not None and not scope.may_read(paper)) or host_model.gate_refusal(
        {paper}
    ) is not None:
        return None, len(
            rows
        )  # the starter may not read the paper, or the gate does not let it go
    seen: dict[str, bool] = {}

    def goes(doc: str) -> bool:
        if doc not in seen:
            seen[doc] = (
                scope is None or scope.may_read(doc)
            ) and host_model.gate_refusal({paper, doc}) is None
        return seen[doc]

    kept = [
        r
        for r in rows
        if r["docs"] is not None and all(goes(d) for d in sorted(r["docs"] - {paper}))
    ]
    return kept, len(rows) - len(kept)


def _settle(conn, run_id: str, rec: dict) -> list[dict]:
    """Inside the record's write: a review signed while the editor was asked takes nothing (its record says so); the groupings
    touching a group an engineer decided meanwhile are dropped and counted; the record's time becomes now; the run's calls get the
    pass's line of counts."""
    if _signed(conn, run_id) is not None:
        rec.update(status=SKIPPED, why=SIGNED_WORDS, changes=[])
        return [_note(SIGNED_WORDS, False)]
    decided = _decided(conn, run_id)
    kept = []
    for ch in rec["changes"]:
        if any(set(k) & d for part, k in _froms(ch) for d in decided.get(part, [])):
            rec["refused"][DECIDED] = rec["refused"].get(DECIDED, 0) + 1
        else:
            kept.append(ch)
    rec["changes"], rec["at"] = kept, _now()
    rec["rows_after"] = rows_after(rec["rows_before"], kept)
    kinds = [ch["kind"] for ch in kept]
    said = (f"editor pass applied: {kinds.count('join')} joins, {kinds.count('move')} moves; "
            f"{sum(rec['refused'].values())} rows or proposals refused by code; rows {rec['rows_before']} -> {rec['rows_after']}")  # fmt: skip
    return [_note(said, True)]


def at_end(conn, run_id: str, model, local: bool, scope, cancelled=None) -> None:
    """`run_pass` from the review's job: a fault of the pass never changes the review's end; the run's calls say it did not run."""
    try:
        run_pass(conn, run_id, model, scope, local=local, cancelled=cancelled)
    except Exception as exc:  # noqa: BLE001 - the review stands without the pass, and its calls say so
        log.warning(
            "general review %s: the editor pass did not run (%s)",
            run_id,
            type(exc).__name__,
        )
        try:
            _skip(conn, run_id, f"fault: {type(exc).__name__}")
        except Exception:  # noqa: BLE001 - the run row could not be updated; the log above says why
            log.warning(
                "general review %s: the editor pass's note was not stored", run_id
            )
