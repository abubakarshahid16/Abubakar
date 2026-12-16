"""THE MCP LANE'S SIZES (restrictions inventory of 6 Dec 2026, rows 4, 5, 9, 14 and "rest"; `aim_review.mcp_sizes`).

On the connected Claude app (USD 0) a review reads more of each rule book (in more batches of the same size), gives the judge the
whole clause, reads every picture page, lists every place of an item in one comment and writes more knowledge items; chat may
make more tool calls and look at more pages. The Claude API and the local model keep every earlier size: their prompts are byte
for byte main's (`ON_MAIN`: computed on main 4c312f1a and eb24a0b7 with this file's own runs). Every cut that remains is
stated in the run.

Invented books only (no client text): rule sentences are made from a fixed word list. No socket, no paid call.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import nullcontext

import pytest

from app import aim_review
from app.aim_review import checklist as CL
from app.aim_review import engine as E
from app.aim_review import host_model
from app.aim_review import material as MT
from app.aim_review import mcp_sizes as MS
from tests.test_aim_method_helpers import (
    BOOK_A,
    BOOK_B,
    PAPER,
    MemoryStore,
    _doc,
    _hex,
    open_aim_db,
)

BIG = "doc_aimbigbook1"
BIG_RULES = 400
_WORDS = (
    "the item shall be stated with its design value and the tested limit for each nozzle flange gasket bolt shell head "
    "support saddle weld joint coupon plate grade class rating margin record report"
).split()


def rule_text(i: int, long_every: int = 25) -> str:
    """An invented rule sentence of a varied length (every `long_every`-th one over 700 characters), the same every run."""
    n = (
        14 + (i * 7) % 34 + (110 if i % long_every == 0 else 0)
    )  # about 214 characters a rule, as the largest held book
    return (
        f"Rule {i} "
        + " ".join(_WORDS[(i * 3 + k * 5) % len(_WORDS)] for k in range(n))
        + "."
    )


def clause_of(i: int) -> str:
    return f"{6 + i // 100}.{(i // 10) % 10 + 1}.{i % 10 + 1}"


def _add_big_book(conn, n: int = BIG_RULES) -> None:
    """An invented public-family rule book of `n` stored rules, 20 to a page, each line led by its clause number."""
    pages: dict[int, str] = {}
    for i in range(n):
        page = 1 + i // 20
        pages[page] = (
            pages.get(page, "Invented part of a big book\n")
            + f"{clause_of(i)} {rule_text(i)}\n"
        )
    with conn:
        _doc(conn, BIG, "ISO 99404.pdf", "COMPANY_STANDARD", pages)
        for i in range(n):
            rid, text = f"req_big_{i:05d}", rule_text(i)
            conn.execute(
                "INSERT INTO standard_requirements (id, standard_document_id, clause, page, requirement_text, source_text,"
                " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'x', 'x')",
                (rid, BIG, clause_of(i), 1 + i // 20, text, text),
            )
            conn.execute(
                "INSERT INTO rule_label (source, rule_ref, paper_kind, state, a_model, a_prompt, a_answer_sha256, b_model,"
                " b_prompt, b_answer_sha256, reading_json, quote_page, quote_sha256, labelled_at) VALUES ('requirement', ?,"
                " 'datasheet', 'ai_approved', 'model-a', 'p', ?, 'model-b', 'p', ?, ?, ?, ?, 'x')",
                (rid, _hex("a" + rid), _hex("b" + rid), json.dumps({"subject": f"subject {i % 3}"}), 1 + i // 20,
                 _hex(rid)),
            )  # fmt: skip


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


@pytest.fixture
def big_db(aim_db):
    _add_big_book(aim_db)
    return aim_db


LISTED = frozenset({BOOK_A, BOOK_B, BIG})


def _run(conn, *, host: bool = False, engine: str = ""):
    model = E.FakeModel(kind="datasheet", subject_key="test_item")
    if engine:
        model.engine = engine
    store = MemoryStore()
    with host_model.host_run() if host else nullcontext():
        r = aim_review.run(conn, run_id="run_mcp_sizes", paper_id=PAPER, allowed_books=LISTED, store=store, max_usd=5.0,
                           model=model)  # fmt: skip
    return r, model, store


def prompts_digest(model) -> str:
    """sha256 of every call's step, prompt and paper block: what was asked, byte for byte (sorted: the judge's batches are
    asked side by side, so their order varies from run to run)."""
    calls = sorted(
        json.dumps([a["step"], a["prompt"], a["cached_text"]], ensure_ascii=False)
        for a in model.asked
    )
    return hashlib.sha256(json.dumps(calls, ensure_ascii=False).encode()).hexdigest()


#: `prompts_digest` of `_run(big_db)` on main (4c312f1a and eb24a0b7: the same), before this change: the Claude API lane and the local model.
ON_MAIN = {
    "claude": "632ec36816ee6315ff135f883e979fc10fe6828f1058b052558cbb8a6c71c044",
    "local": "ba77f07907b8fd1a1d5cf6fd19189e35332e84eed46a2f92d1746c0f314b2bc1",
}


def _cut_words(model) -> list[str]:
    return [c.code for c in model.meter.calls if c.step == MS.CUT_STEP]


# ------------------------------------------------------------------ the Claude API and the local model: unchanged


def test_api_lane_prompts_are_byte_identical_to_main(big_db):
    """CLAUDE.md "Claude reviews unchanged": the whole run's prompts on the Claude API lane are main's, byte for byte."""
    _r, model, _store = _run(big_db)
    assert prompts_digest(model) == ON_MAIN["claude"]


def test_local_lane_prompts_are_byte_identical_to_main(big_db):
    _r, model, _store = _run(big_db, engine="local")
    assert prompts_digest(model) == ON_MAIN["local"]


# ------------------------------------------------------------------ the checklist: a big book read in more batches


def test_the_mcp_lane_reads_the_whole_big_book_and_the_api_lane_states_its_cut(big_db):
    api, api_model, api_store = _run(big_db)
    mcp, mcp_model, mcp_store = _run(big_db, host=True)
    api_big = next(
        s
        for s in api_store.get(api.checklist_key)["material"]
        if s["identifier"] == "ISO 99404"
    )
    mcp_big = next(
        s
        for s in mcp_store.get(mcp.checklist_key)["material"]
        if s["identifier"] == "ISO 99404"
    )
    assert (
        api_big["cut"]
        and api_big["rules_offered"] < BIG_RULES == api_big["rules_total"]
    )
    assert not mcp_big["cut"] and mcp_big["rules_offered"] == BIG_RULES
    # every cut that remains is stated in the run, "N of M read"; none on the lane that read it whole
    assert _cut_words(api_model) == [f"reading the rule books whole not applied: ISO 99404: {api_big['rules_offered']} of 400 rules read"]  # fmt: skip
    assert _cut_words(mcp_model) == []
    # more material: MORE checklist steps on the lane, each no larger than a batch
    n_api = sum(a["step"] == "aim_checklist" for a in api_model.asked)
    n_mcp = sum(a["step"] == "aim_checklist" for a in mcp_model.asked)
    assert n_mcp > n_api and all(
        len(a["prompt"]) < MT.BATCH_CHARS + 20_000
        for a in mcp_model.asked
        if a["step"] == "aim_checklist"
    )
    # the lane's checklist is saved under its own key: neither lane reuses the other's
    assert mcp.checklist_key == api.checklist_key + "__mcp-material"


def test_the_cut_is_said_in_plain_words_on_the_run_page():
    from app.aim_review_view import steps_not_applied

    calls = [{"step": MS.CUT_STEP, "ok": False, "code": "reading the rule books whole not applied: ISO 99404: 216 of 3,899 rules read"}]  # fmt: skip
    (row,) = steps_not_applied(calls)
    assert "216 of 3,899 rules read" in row["sentence"] and "in part" in row["sentence"]


def _pool(n: int, *, book: str = "b1", tagged_every: int = 0) -> list[dict]:
    return [{"book": book, "subject": f"subject {k % 3}", "tagged": bool(tagged_every and k % tagged_every == 0),
             "page": 1 + k // 20, "clause": clause_of(k), "id": f"{book}-r{k}", "source_text": rule_text(k),
             "requirement_text": ""} for k in range(n)]  # fmt: skip


def _sel(*books: tuple[str, list[dict], str]) -> dict:
    return {
        "_pool": [r for _b, pool, _i in books for r in pool],
        "books": [
            {
                "book": b,
                "alias": f"B{k + 1}",
                "identifier": ident,
                "chosen_subjects": "all",
            }
            for k, (b, _pool, ident) in enumerate(books)
        ],
    }


class _Pages:
    def __init__(self, pages: dict[int, str]) -> None:
        self._p = pages

    def pages(self, _doc):
        return self._p

    def page(self, _doc, n):
        return self._p.get(int(n))


def test_rules_covered_before_and_after_on_invented_big_books():
    """The measure: an invented book the size of the largest held one (3,899 rules, about 214 characters each), a second book
    of 1,200 rules, and a book held only as 300 pages of text. Before (the Claude API's sizes) and after (the MCP lane's)."""
    sel = _sel(
        ("big", _pool(3899, book="big"), "Invented Big Code"),
        ("mid", _pool(1200, book="mid"), "Invented Mid Code"),
    )
    text_book = {
        "book": "pages",
        "alias": "B3",
        "identifier": "Invented Text Book",
        "chosen_subjects": "all",
    }
    sel["books"].append(text_book)
    pages = _Pages(
        dict.fromkeys(
            range(1, 301), "Invented page text of a book with no stored rules. " * 50
        )
    )

    def run(host: bool):
        with host_model.host_run() if host else nullcontext():
            return MT.material(sel, pages)[1]

    before, after = run(False), run(True)
    got = {s["identifier"]: (s.get("rules_offered", s.get("pages_offered")), s.get("rules_total", s.get("pages_total")))
           for s in before}  # fmt: skip
    now = {s["identifier"]: (s.get("rules_offered", s.get("pages_offered")), s.get("rules_total", s.get("pages_total")))
           for s in after}  # fmt: skip
    assert got == {
        "Invented Big Code": (214, 3899),
        "Invented Mid Code": (214, 1200),
        "Invented Text Book": (9, 300),
    }
    assert now == {
        "Invented Big Code": (3899, 3899),
        "Invented Mid Code": (1200, 1200),
        "Invented Text Book": (58, 300),
    }


def test_on_the_lane_a_big_book_is_read_tagged_first_then_by_the_tagged_rules_subjects():
    pool = _pool(300, tagged_every=10)
    for r in pool:
        if r["tagged"]:
            r["subject"] = "subject 2"  # the equipment's own rules share one subject
    sel = _sel(("b1", pool, "Invented Code"))
    with host_model.host_run():
        rows, _stats = MT.material(sel, None)
    order = {r["id"]: r for r in pool}
    got = [order[r["req_id"]] for r in rows]
    assert all(r["tagged"] for r in got[:30]) and not any(r["tagged"] for r in got[30:])
    untagged = [r["subject"] for r in got[30:]]
    assert untagged[: untagged.count("subject 2")] == ["subject 2"] * untagged.count(
        "subject 2"
    )
    rows_api, _ = MT.material(sel, None)
    assert [r["req_id"] for r in rows_api] == [
        r["id"]
        for r in sorted(pool, key=lambda r: (not r["tagged"], r["page"], r["clause"]))
    ][: len(rows_api)]  # the API lane's order, unchanged


def test_a_rule_cut_at_its_size_on_the_lane_is_counted():
    pool = _pool(30)
    pool[0]["source_text"] = (
        "Invented long rule. " * 300
    )  # 6,000 characters: over the lane's 3,000
    with host_model.host_run():
        rows, stats = MT.material(_sel(("b1", pool, "Invented Code")), None)
    assert rows[0]["text"].endswith("[CUT: rule text longer than shown]")
    assert stats[0]["rules_text_cut"] == 1 and stats[0]["rule_chars"] == MS.RULE_CHARS
    assert "Invented Code: 1 rule(s) shown cut at 3,000 characters" in MS.read_in_part(
        stats
    )


# ------------------------------------------------------------------ the attack in parts


class _Attack:
    def __init__(self, fail_part: int | None = None, fail_code: str = "no_json"):
        self.calls, self.fail_part, self.fail_code = [], fail_part, fail_code

    def ask(self, **kw):
        self.calls.append(kw)
        if self.fail_part is not None and len(self.calls) == self.fail_part:
            raise E.StepFailed(f"aim_attack: {self.fail_code}")
        return {"remove": [], "fix": [], "add": []}


def _items(pool: list[dict], every: int) -> dict:
    items = [{"id": f"C{k + 1:03d}", "topic": "t", "what_to_check": "w", "book": "B1", "clause": r["clause"], "page": r["page"],
              "rule_quote": r["source_text"][:40], "applies_when": "always", "paper_fields": [], "kind": "limit",
              "source": "held standard"} for k, r in enumerate(pool[::every])]  # fmt: skip
    items.append({**items[0], "id": f"C{len(items) + 1:03d}", "book": "", "clause": "", "page": None, "rule_quote": "",
                  "source": CL.KNOWLEDGE_NOT_HELD})  # fmt: skip
    return {"items": items}


IDENT = {
    "kind": "datasheet",
    "equipment_type": None,
    "subject": "invented",
    "service": "",
}


def test_a_big_attack_on_the_lane_is_asked_in_parts_each_item_once_with_its_own_rules():
    pool = _pool(3000)
    sel, made = _sel(("b1", pool, "Invented Code")), _items(pool, 25)
    api = _Attack()
    CL.s3_attack(api, IDENT, sel, made, None, "strong")
    assert (
        len(api.calls) == 1 and "THIS IS PART" not in api.calls[0]["prompt"]
    )  # the Claude API: one call, as before
    mcp = _Attack()
    with host_model.host_run():
        rows, _ = MT.material(sel, None)
        parts = MT._batches(rows)
        CL.s3_attack(mcp, IDENT, sel, made, None, "strong")
    assert len(parts) > 1 and len(mcp.calls) == len(parts)
    seen: dict[str, int] = {}
    for k, call in enumerate(mcp.calls):
        assert f"THIS IS PART {k + 1} OF {len(parts)}" in call["prompt"]
        assert len(call["prompt"]) < MS.ATTACK_ONE_CALL
        for item in made["items"]:
            if f'"id": "{item["id"]}"' in call["prompt"]:
                seen[item["id"]] = seen.get(item["id"], 0) + 1
                if item["clause"]:  # its own rule is in the part it is shown with
                    assert (
                        f'"clause": "{item["clause"]}", "page": {item["page"]}, "text"'
                        in call["prompt"]
                    )  # a material line
    assert seen == {it["id"]: 1 for it in made["items"]}  # every item attacked, once
    knowledge = made["items"][-1]["id"]
    assert (
        f'"id": "{knowledge}"' in mcp.calls[0]["prompt"]
    )  # a knowledge item goes with the first part


def test_a_failed_attack_part_is_counted_and_the_others_are_used_a_stop_stops():
    from app.aim_review import faults

    pool = _pool(3000)
    sel, made = _sel(("b1", pool, "Invented Code")), _items(pool, 25)
    calls: list = []
    with faults.recording(calls), host_model.host_run():
        got = CL.s3_attack(_Attack(fail_part=2), IDENT, sel, made, None, "strong")
        assert len(got["items"]) == len(
            made["items"]
        )  # kept as the first engineer wrote them
        assert [c.step for c in calls] == ["aim_attack_cut"]
        with pytest.raises(E.StepFailed):
            CL.s3_attack(
                _Attack(fail_part=2, fail_code="stop host_not_connected"),
                IDENT,
                sel,
                made,
                None,
                "strong",
            )


# ------------------------------------------------------------------ the judge: the whole clause


def _clause_book() -> _Pages:
    body = "\n".join(
        f"Invented line {k} of clause 6.2, its table row {k}: 10 bar at {k} degC."
        for k in range(60)
    )
    return _Pages({
        3: "6.1 Invented first clause\nThe item shall be painted.\n6.2 Invented second clause\n" + body[:2000],
        4: body[2000:] + "\n6.2.1 Invented sub-clause\nThe flange shall be rated.\n6.3 Invented next clause\nOther words.",
    })  # fmt: skip


def _held(clause: str, page: int, quote: str) -> dict:
    return {
        "source": "held standard",
        "book_id": "book",
        "page": page,
        "clause": clause,
        "rule_quote": quote,
    }


def test_on_the_lane_the_judge_gets_the_whole_clause_over_the_page_break_and_its_sub_clauses():
    from app.aim_review import steps as S

    book, it = _clause_book(), _held("6.2", 4, "Invented line 50 of clause 6.2")
    api = S._clause_context(book, it)
    assert len(api) <= 3 * S.CLAUSE_WINDOW // 2 + 1  # the API lane: a window, as before
    with host_model.host_run():
        whole = S._clause_context(book, it)
    assert (
        whole.startswith("6.2 Invented second clause")
        and "Invented line 0 of" in whole
        and "Invented line 59 of" in whole
    )
    assert (
        "6.2.1 Invented sub-clause" in whole
        and "6.3 Invented next clause" not in whole
        and "[CUT" not in whole
    )


def test_a_clause_longer_than_the_lane_allows_is_cut_at_a_line_and_says_so():
    from app.aim_review import clause_text as CT

    long = "\n".join(
        f"Invented requirement line {k} of clause 7.1 for the invented item."
        for k in range(200)
    )
    book = _Pages({5: "7.1 Invented long clause\n" + long + "\n7.2 Next\nx"})
    with host_model.host_run():
        got = CT.clause_context(
            book, _held("7.1", 5, "Invented requirement line 3 of clause 7.1")
        )
    assert (
        len(got) < MS.CLAUSE_CHARS + 200
        and "[CUT: clause 7.1 shown" in got
        and got.endswith("characters, the part that holds the rule]")
    )


def test_a_quote_outside_the_numbered_clause_gets_a_marked_window_around_it():
    from app.aim_review import clause_text as CT

    book = _Pages({2: "Invented words. " * 1000})
    with host_model.host_run():
        got = CT.clause_context(
            book, _held("9.9", 2, "Invented words. Invented words.")
        )
    assert (
        got.endswith("characters of these pages around the rule]")
        and len(got) < MS.CLAUSE_CHARS + 120
    )


# ------------------------------------------------------------------ every place in one comment


def _places(n: int) -> list[dict]:
    return [
        {"label": "Not met", "quote": f"invented quote {k}", "page": k, "code": ""}
        for k in range(1, n + 1)
    ]


def test_on_the_lane_every_place_past_six_is_listed_in_the_one_comment(monkeypatch):
    from app.aim_review import places as PL

    monkeypatch.setattr("app.aim_review.sendable", lambda _l: True)
    monkeypatch.setattr("app.aim_review.two_items_held", lambda _d: False)
    api = PL.one_per_place(_places(9))
    assert (
        len(api) == 6
        and api[0]["code"]
        == "3 more place(s) of this item not listed (at most 6 per item)"
    )
    with host_model.host_run():
        mcp = PL.one_per_place(_places(9))
    assert len(mcp) == 6 and mcp[0]["code"] == (
        '3 more place(s) of this item, listed in this comment: page 7 ("invented quote 7") | page 8 ("invented quote 8") | '
        'page 9 ("invented quote 9")'
    )


def test_on_the_lane_the_judge_is_asked_for_every_place():
    from app.aim_review import prompts as P

    assert "(at most 6)" in P.s4_task()
    with host_model.host_run():
        lane = P.s4_task()
    assert "(at most 6)" not in lane and "(every such place, however many)" in lane


# ------------------------------------------------------------------ knowledge items, picture pages, the key


def test_more_knowledge_items_on_the_lane_only():
    assert MS.knowledge(40, 6) == (40, 6)
    with host_model.host_run():
        assert MS.knowledge(40, 6) == (MS.KNOWLEDGE_MOST, MS.KNOWLEDGE_PER_BOOK)


def test_every_picture_page_on_the_lane_with_an_honest_time_note():
    from app.aim_review import figure_pages as F

    assert (
        F.review_pages() == F.MAX_PAGES == 20
    )  # also the idle-time library pass's limit, unchanged
    with host_model.host_run():
        assert F.review_pages() == MS.PICTURE_PAGES
    assert MS.picture_minutes(30) == (
        " Reading them takes about 5 minutes (about 10 seconds a page on earlier reviews; a slow answer takes longer)."
    )
    assert MS.picture_minutes(0) == ""


def test_the_review_reads_every_picture_page_on_the_lane_past_twenty(
    aim_db, tmp_path, monkeypatch
):
    from app.aim_review import figure_pages as F
    from app.aim_review.engine import Meter

    class _Host:
        engine = "claude_mcp"

        def __init__(self):
            self.meter, self.asked = Meter(cap=0.0), []

        def ask(self, **kw):
            self.asked.append(kw)
            return {
                "kind": "drawing",
                "reading": "Box A to Box B (invented)",
                "not_understood": "",
            }

    monkeypatch.setattr(
        F, "candidates", lambda *a, **k: [(n, F.DRAWN) for n in range(1, 31)]
    )
    monkeypatch.setattr(F, "_png", lambda _p, _n: b"\x89PNG invented")

    class _Paper:
        def __init__(self):
            self.pages: dict = {}

    off, host = _Host(), _Host()
    unread_off = F.read(
        aim_db, PAPER, tmp_path / "x.pdf", _Paper(), off, "sha-off", True
    )
    assert (
        len(off.asked) == 20 and len(unread_off) == 10
    )  # off the lane's run: 20 a review, the rest named as not read
    with host_model.host_run():
        unread = F.read(aim_db, PAPER, tmp_path / "x.pdf", _Paper(), host, "sha", True)
    assert len(host.asked) == 30 and unread == []


def test_the_lane_keeps_its_checklists_apart_and_the_type_name_is_the_same():
    from app.aim_review import library as L

    assert L.cited_key("datasheet__valve", frozenset()) == "datasheet__valve"
    with host_model.host_run():
        key = L.cited_key("datasheet__valve", frozenset({"doc_x"}))
    assert key.startswith("datasheet__valve__cited-") and key.endswith(L.MCP_MARK)
    assert (
        L.base_key(key)
        == "datasheet__valve"
        == L.base_key("datasheet__valve" + L.MCP_MARK)
    )


# ------------------------------------------------------------------ chat: more tool calls and pages through the app


def test_chat_on_the_app_may_make_more_tool_calls_and_look_at_more_pages(monkeypatch):
    from app import chat_coverage as CC
    from app import claude_host
    from app import reasoning_provider as rp
    from app.config import settings

    monkeypatch.setattr(settings, "chat_tool_max_calls", 6)
    api = rp.ClaudeProvider("invented-model", step="chat")
    host = claude_host.HostProvider(claude_host.CHAT, step="chat")
    assert (
        CC.lane_tool_cap(api, frozenset()) == 6
        and CC.lane_tool_cap(api, frozenset({"a", "b", "c"})) == 6
    )
    assert CC.lane_tool_cap(host, frozenset()) == CC.MCP_TOOL_CALLS == 16
    assert CC.lane_tool_cap(host, frozenset(f"d{k}" for k in range(12))) == 26
    assert (
        CC.lane_tool_cap(host, frozenset(f"d{k}" for k in range(20)))
        == CC.MCP_MAX_TOOL_CALLS
    )
    # a whole readable library is no selection: the lane's base, never a count of every document
    assert (
        CC.lane_tool_cap(host, frozenset(f"d{k}" for k in range(500)))
        == CC.MCP_TOOL_CALLS
    )
    assert CC.pages_used(api) == [] and not hasattr(CC.pages_used(api), "limit")
    assert CC.pages_used(host).limit == CC.MCP_PAGES == 12


def test_the_page_limit_is_read_from_the_turns_own_list(monkeypatch):
    from app import chat_coverage as CC
    from app import chat_tools as T
    from app.config import settings

    monkeypatch.setattr(
        T, "_readable", lambda *_a, **_k: {"id": "d1", "stored_path": "/nowhere"}
    )
    monkeypatch.setattr(settings, "chat_vision_max_pages_per_answer", 4)
    full = CC.PagesUsed(12)
    full += [("d1", n) for n in range(12)]
    run, image = T.run_look_at_page(
        {"document_id": "d1", "page": 1},
        allowed_document_ids=frozenset({"d1"}),
        pages_used=full,
    )
    assert image is None and run.note == "page limit reached (12 per answer)"
    api = [("d1", n) for n in range(4)]
    run, _ = T.run_look_at_page(
        {"document_id": "d1", "page": 1},
        allowed_document_ids=frozenset({"d1"}),
        pages_used=api,
    )
    assert (
        run.note == "page limit reached (4 per answer)"
    )  # the Claude API: the setting, word for word as before


# ------------------------------------------------------------------ the review of #2137: failed parts, Stop, cuts, places


def test_a_checklist_an_attack_part_failed_on_is_not_saved_for_reuse():
    from app.aim_review import faults

    pool = _pool(3000)
    sel, made = _sel(("b1", pool, "Invented Code")), _items(pool, 25)
    calls: list = []
    with faults.recording(calls), host_model.host_run():
        lost = CL.s3_attack(_Attack(fail_part=2), IDENT, sel, made, None, "strong")
        whole = CL.s3_attack(_Attack(), IDENT, sel, made, None, "strong")
        assert not E._lost_knowledge(whole, {"not_held": []}, "r1")
        assert E._lost_knowledge(
            lost, {"not_held": []}, "r1"
        )  # used for this run, never saved
    assert lost["attack"]["parts_failed"] == 1 and "parts_failed" not in whole["attack"]
    said = [c.code for c in calls if c.step == "aim_checklist_save"]
    assert said == [
        "saving the checklist not applied: an attack part failed"
    ]  # the run page says it was not saved


def test_off_the_lane_an_attack_over_the_one_call_size_is_still_one_call():
    from app.aim_review import attack_parts as AP
    from app.aim_review import material as M

    with (
        host_model.host_run()
    ):  # the lane's material rows: far past ATTACK_ONE_CALL characters
        rows, _ = M.material(_sel(("b1", _pool(3000), "Invented Code")), None)
    assert sum(len(M._material_line(r)) for r in rows) > MS.ATTACK_ONE_CALL
    asked: list = []

    def ask_one(part, shown, note):
        asked.append((len(part), note))
        return {"remove": [], "fix": [], "add": []}

    AP.ask(ask_one, rows, [])
    assert asked == [
        (len(rows), "")
    ]  # the Claude API and the local model: one call, as before
    asked.clear()
    with host_model.host_run():
        AP.ask(ask_one, rows, [])
    assert len(asked) > 1 and all(note for _n, note in asked)


def test_the_runs_stop_is_asked_between_checklist_batches_and_attack_parts():
    from app.aim_review import faults

    assert not faults.stop_asked()  # outside a run: no Stop
    pool = _pool(3000)
    sel, made = _sel(("b1", pool, "Invented Code")), _items(pool, 25)
    token = faults._CANCELLED.set(lambda: True)
    try:
        mcp = _Attack()
        with host_model.host_run(), pytest.raises(E.StepFailed) as attack:
            CL.s3_attack(mcp, IDENT, sel, made, None, "strong")
        with pytest.raises(E.StepFailed) as batch:
            CL._answers(None, IDENT, sel, pool[:10], True, set(), "lead")
    finally:
        faults._CANCELLED.reset(token)
    assert mcp.calls == [] and attack.value.stops_run and batch.value.stops_run

    def unreadable():
        raise RuntimeError("invented")

    token = faults._CANCELLED.set(unreadable)
    try:
        assert not faults.stop_asked()  # a Stop that cannot be read is not a Stop
    finally:
        faults._CANCELLED.reset(token)


def test_a_rule_quote_past_the_lanes_room_is_shown_with_both_cuts_marked():
    from app.aim_review import clause_text as CT

    long = "\n".join(
        f"Invented requirement line {k} of clause 7.1 for the invented item."
        for k in range(400)
    )
    book = _Pages({5: "7.1 Invented long clause\n" + long + "\n7.2 Next\nx"})
    with host_model.host_run():
        got = CT.clause_context(
            book, _held("7.1", 5, "Invented requirement line 300 of clause 7.1")
        )
    assert got.startswith("[CUT: the start of clause 7.1 is not shown]")
    assert "Invented requirement line 300 of" in got and "line 0 of" not in got
    assert "[CUT: clause 7.1 shown" in got and len(got) < MS.CLAUSE_CHARS + 200


def test_a_clause_that_runs_past_the_pages_read_says_it_may_go_on():
    from app.aim_review import clause_text as CT

    lines = "\n".join(f"Invented line {k} of clause 8.1." for k in range(20))
    pages = {5: "8.1 Invented clause\n" + lines, 6: lines, 7: "Invented later words."}
    it = _held("8.1", 5, "Invented line 3 of clause 8.1")
    with host_model.host_run():
        more = CT.clause_context(_Pages(pages), it)
        last = CT.clause_context(_Pages({5: pages[5], 6: pages[6]}), it)
    assert more.endswith(
        "[CUT: clause 8.1 may go on after page 6: the pages after it are not shown]"
    )
    assert "[CUT" not in last  # the book ends there: nothing is cut


def test_a_listed_place_cannot_add_a_code_mark_and_the_listing_is_capped(monkeypatch):
    from app.aim_review import places as PL

    monkeypatch.setattr("app.aim_review.sendable", lambda _l: True)
    monkeypatch.setattr("app.aim_review.two_items_held", lambda _d: False)
    many = [
        dict(d, quote=f"invented {d['page']}; no_ask; edited") for d in _places(300)
    ]
    with host_model.host_run():
        got = PL.one_per_place(many)
    code = got[0]["code"]
    assert len(code.split(";")) == 1  # a code note is read as marks split on ";"
    assert (
        code.count('("invented ') == PL.MAX_LISTED
    )  # at most MAX_LISTED places listed
    assert code.startswith("294 more place(s) of this item, listed in this comment:")
    assert code.endswith(
        f"| {294 - PL.MAX_LISTED} more place(s) not listed: the note would pass a spreadsheet cell's size"
    )
    assert len(code) < 32_767  # one Excel cell


def test_a_quote_cannot_carry_a_mark_the_readers_find_anywhere_in_the_note():
    from app.aim_review import fail_words, references
    from app.aim_review import places as PL
    from app.aim_review import steps as S

    held = {
        references.NOTE_CHECKED,
        fail_words.PAIRED_MARK,
        S.NOT_ON_ANY_PAGE,
        aim_review.TWO_READERS_AGREE,
    }
    assert held | {"no paper quote", "readers differ"} <= set(PL._SUBSTRING_MARKS)
    for mark in PL._SUBSTRING_MARKS:
        assert mark not in PL._short(f"invented {mark} words", most=200)


def test_the_stop_pressed_during_the_checklist_ends_the_run_before_its_next_batch(
    big_db,
):
    """`engine.run` hands its Stop to `faults.during_run`: pressed while the big book's checklist is being written (the MCP
    lane: many batches), the next batch is never asked and nothing after it runs."""
    model = E.FakeModel(kind="datasheet", subject_key="test_item")
    pressed = lambda: any(a["step"] == "aim_checklist" for a in model.asked)  # noqa: E731 - pressed after the first batch
    with host_model.host_run():
        r = aim_review.run(big_db, run_id="run_mcp_stop", paper_id=PAPER, allowed_books=LISTED, store=MemoryStore(),
                           max_usd=5.0, model=model, cancelled=pressed)  # fmt: skip
    steps = [a["step"] for a in model.asked]
    assert steps.count("aim_checklist") == 1 and "aim_attack" not in steps
    assert r.status == "stopped" and "stop cancelled" in r.stop_reason


def test_a_rule_line_longer_than_the_room_is_cut_around_the_quote():
    from app.aim_review import clause_text as CT

    line = " ".join(
        f"invented{k}" for k in range(2000)
    )  # one line of about 20,000 characters
    book = _Pages({5: "7.1 Invented one-line clause\n" + line + "\n7.2 Next\nx"})
    with host_model.host_run():
        got = CT.clause_context(book, _held("7.1", 5, "invented1500 invented1501"))
    assert "invented1500 invented1501" in got and got.startswith(
        "[CUT: the start of clause 7.1"
    )


def test_may_go_on_names_the_last_page_read():
    from app.aim_review import clause_text as CT

    lines = "\n".join(f"Invented line {k} of clause 8.1." for k in range(20))
    pages = {
        5: "8.1 Invented clause\n" + lines,
        7: "Invented later words.",
    }  # page 6 has no text
    with host_model.host_run():
        got = CT.clause_context(
            _Pages(pages), _held("8.1", 5, "Invented line 3 of clause 8.1")
        )
    assert got.endswith(
        "[CUT: clause 8.1 may go on after page 5: the pages after it are not shown]"
    )


def test_the_role_record_finds_a_whole_clause_over_two_pages_in_its_books_pages():
    from app.aim_review import roles

    a = "\n".join(f"Invented record line {k} of clause 4.2." for k in range(10))
    b = "\n".join(f"Invented record line {k} of clause 4.2." for k in range(10, 20))
    pages = {3: (a, " ".join(a.split())), 4: (b, " ".join(b.split()))}

    class Held(roles.Books):
        def rules(self, doc):
            return {}

        def pages(self, doc):
            return pages

    sent = (
        a
        + "\n"
        + b
        + "\n[CUT: clause 4.2 may go on after page 4: the pages after it are not shown]"
    )
    request = json.dumps({"source": "held standard", "clause_text": sent})
    mine = roles._book_pieces("book", roles.probes(request), Held())
    assert sorted({p for p, _x in mine}) == [3, 4] and all(x in sent for _p, x in mine)
    rows, unmatched = roles.reads_of(request, ["book"], None, "aim_judge", Held())
    assert (
        unmatched == 0
        and rows[0]["pages"] == [3, 4]
        and rows[0]["chars"] == len(a) + len(b)
    )


# ------------------------------------------------------------------ every subject of a chosen book on the lane (16 Dec 2026)


def _one_subject_a_rule(n: int, book: str) -> list[dict]:
    """An invented governing book whose library subjects are nearly one per rule (as held books are: 233 for 297 rules)."""
    pool = _pool(n, book=book)
    for k, r in enumerate(pool):
        r["subject"] = f"invented subject {k}"
    return pool


def test_on_the_lane_a_chosen_book_offers_every_subject_and_the_api_keeps_s2s_list():
    """The root cause of "not asked" measured on the six papers of release f030e9b9: S2's subject list (from a catalog of six
    subjects a book) offered 29 of 4,325 rules of the GOVERNING books. On the lane every rule is offered; off it, as before."""
    gov, other = _one_subject_a_rule(297, "gov"), _one_subject_a_rule(40, "other")
    cat = [
        {"alias": "B01", "book": "gov", "identifier": "Invented Governing Code", "committee": "", "rules": 297, "tagged": 0,
         "subjects": [r["subject"] for r in gov[:6]], "required": True},
        {"alias": "B02", "book": "other", "identifier": "Invented Other Code", "committee": "", "rules": 40, "tagged": 0,
         "subjects": [r["subject"] for r in other[:6]], "required": False},
    ]  # fmt: skip
    out = {"books": [{"alias": "B01", "subjects": [r["subject"] for r in gov[:5]]},
                     {"alias": "B02", "subjects": [r["subject"] for r in other[:2]]}]}  # fmt: skip

    def offered(host: bool) -> dict[str, tuple[int, int]]:
        with host_model.host_run() if host else nullcontext():
            books = CL._chosen(out, cat, {"gov": "governs"})
            _rows, stats = MT.material({"_pool": gov + other, "books": books}, None)
        return {s["identifier"]: (s["rules_offered"], s["rules_total"]) for s in stats}

    assert offered(False) == {
        "Invented Governing Code": (5, 5),
        "Invented Other Code": (2, 2),
    }
    assert offered(True) == {
        "Invented Governing Code": (297, 297),
        "Invented Other Code": (40, 40),
    }


def _lane_checklist_steps(conn, store, run_id: str, host: bool = True) -> int:
    model = E.FakeModel(kind="datasheet", subject_key="test_item")
    with host_model.host_run() if host else nullcontext():
        aim_review.run(conn, run_id=run_id, paper_id=PAPER, allowed_books=LISTED, store=store, max_usd=5.0, model=model)  # fmt: skip
    return sum(a["step"] == "aim_checklist" for a in model.asked)


def _narrow_saved(store, key: str) -> None:
    """The saved checklist as one built from S2's subject list: its first book read two subjects only."""
    (sha, saved), *_ = store.saved[key][-1:]
    books = [dict(b) for b in saved["books"]]
    books[0]["chosen_subjects"] = ["subject 1", "subject 2"]
    store.saved[key].append((sha + "n", {**saved, "books": books}))


def test_on_the_lane_a_narrowed_saved_checklist_is_built_again_once_and_one_read_whole_is_reused(
    big_db,
):
    r, _m, store = _run(big_db, host=True)
    assert all(
        b["chosen_subjects"] == "all" for b in store.get(r.checklist_key)["books"]
    )
    assert _lane_checklist_steps(big_db, store, "run_lane_2") == 0  # read whole: reused
    _narrow_saved(store, r.checklist_key)
    assert (
        _lane_checklist_steps(big_db, store, "run_lane_3") > 0
    )  # narrowed: built again
    assert all(
        b["chosen_subjects"] == "all" for b in store.get(r.checklist_key)["books"]
    )
    assert _lane_checklist_steps(big_db, store, "run_lane_4") == 0  # then reused


def test_off_the_lane_a_narrowed_saved_checklist_is_reused_as_before(big_db):
    r, _m, store = _run(big_db)
    _narrow_saved(store, r.checklist_key)
    assert _lane_checklist_steps(big_db, store, "run_api_2", host=False) == 0
    assert not MS.narrowed(store.get(r.checklist_key))


def test_a_checklist_the_lane_built_with_every_subject_is_never_reused_off_the_lane(
    big_db,
):
    r, _m, store = _run(big_db, host=True)
    lane = store.get(r.checklist_key)
    assert lane[MS.ALL_SUBJECTS] is True
    with host_model.host_run():
        assert not MS.narrowed(lane)  # read whole on the lane: reused there
    assert MS.narrowed(
        lane
    )  # off the lane: never reused (the Claude API and the local model keep their own)
    api, _m2, api_store = _run(big_db)
    assert MS.ALL_SUBJECTS not in api_store.get(
        api.checklist_key
    )  # the API's own checklist: unchanged shape
    assert not MS.narrowed(api_store.get(api.checklist_key))
