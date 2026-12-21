# ruff: noqa: F811
"""A contract review's fixes of 16 Dec 2026 (owner's live review of a contract schedule's attachment), on INVENTED papers only:

1. a cited part held under another spelling (quotes, short forms, a revision suffix) is held, never "not held"; a part that names
   only a lower part takes the paper's own higher part; the plan OFFERS each held cited part, unticked, and never names one the
   caller may not read;
2. a contract paper's checklist carries the contract-drafting checks (its own checklist method, way back
   AIM_CONTRACT_DRAFTING_ENABLED); every other kind is unchanged;
3. a point the checker removed is HELD for the engineer with the reason (never lost); a point with the writer's own action asks
   something (never "asks nothing");
(a) a family named with no number and a form are not missing rule books.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import aim_review, db
from app.aim_review import asks, book_names, updates
from app.aim_review import cited_papers as CP
from app.aim_review import focused_prompts as FP
from app.aim_review import prompts as P
from app.config import settings
from app.main import app
from tests.test_g2_review_list import papers, real_roles  # noqa: F401 - fixtures
from tests.test_p3_review_jobs import _doc, _user, temp_storage  # noqa: F401 - fixtures

# ------------------------------------------------------------------ 1. the matcher (pure)


def test_a_cited_part_matches_its_held_title_whatever_the_spelling():
    held = CP.chain(
        CP._stem("22c - SCHEDULE W - Att VIII - Packing Rules - Rev 03.docx")
    )
    assert held == {("schedule", "W"), ("attachment", "VIII")}
    assert CP.chain("SCHEDULE “W”, Attachment VIII") == held
    assert CP.chain("schedule w attachment viii") == held
    # a lower part of the held one is never the part itself
    assert CP.chain(CP._stem("SCHEDULE W - Attachment VIII Exhibit I.pdf")) != held


def test_a_lower_part_alone_takes_the_papers_own_higher_part():
    own = CP.chain("SCHEDULE W - Attachment XII")
    assert CP.completed(CP.chain("Attachment VIII"), own) == {
        ("schedule", "W"),
        ("attachment", "VIII"),
    }
    assert CP.completed(CP.chain("Schedule R"), own) == {("schedule", "R")}


def test_an_unlabelled_name_matches_only_a_whole_name():
    assert (
        CP._words("31 - SCHEDULE K - Work Specification - Rev 02.pdf")
        == "work specification"
    )
    assert CP._words("Work Specification") == "work specification"
    assert CP._words("Field Specification") != "work specification"


def _put(doc_id, filename, role=None, title=None):
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at)"
            " VALUES (?,?,?,1,'/x','ready',1,'2026-12-16T10:00:00Z')",
            (doc_id, filename, f"sha-{doc_id}"),
        )
        conn.execute(
            "INSERT INTO document_classification (document_id,suggested_by,document_role,title) VALUES (?,?,?,?)",
            (doc_id, "test", role, title),
        )


def _grant(*ids):
    with db.connect() as conn:
        for i in ids:
            conn.execute(
                "INSERT OR IGNORE INTO document_role_access (document_id, role_id, granted_at) VALUES (?, 'r-adm', '2026-12-16T10:00:00Z')",
                (i,),
            )


def _pages(doc_id: str, text: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, 1, ?, ?, 0)",
            (doc_id, text, len(text)),
        )


PAPER_TEXT = (
    "1. GENERAL\nMaterial shall be packed per Attachment VIII of this schedule.\n"
    'Spare parts per SCHEDULE "W" and the Work Specification.\n'
)


def _world(ids):
    with db.connect() as conn:
        conn.execute(
            "UPDATE documents SET filename = 'SCHEDULE W - Attachment XII.pdf' WHERE id = ?",
            (ids["contract"],),
        )
    _pages(ids["contract"], PAPER_TEXT)
    _put("doc_o14_att4", "22c - SCHEDULE W - Att VIII - Packing Rules - Rev 00.docx")
    _put("doc_o14_att4b", "SCHEDULE W - Attachment VIII.pdf", "CONTRACT_DOCUMENT")
    _put("doc_o14_parent", "SCHEDULE W - Site Supplies.pdf", "CONTRACT_DOCUMENT")
    _put("doc_o14_hidden", "SCHEDULE W - Att VIII - Rev 01.pdf", "CONTRACT_DOCUMENT")
    _put(
        "doc_o14_spec",
        "31 - SCHEDULE K - Work Specification - Rev 02.pdf",
        "CONTRACT_DOCUMENT",
    )
    _grant("doc_o14_att4", "doc_o14_att4b", "doc_o14_parent", "doc_o14_spec")
    return ids


def test_held_cited_papers_are_held_whatever_the_suffix(real_roles):
    ids = _world(real_roles)
    with db.connect() as conn:
        held = CP.Held(conn, ids["contract"])
        assert set(held.ids("Attachment VIII")) == {
            "doc_o14_att4",
            "doc_o14_att4b",
            "doc_o14_hidden",
        }
        assert held.ids('SCHEDULE "W"') == ["doc_o14_parent"]
        # an unlabelled name never matches a labelled title: not held, the labelled title is near (review A of #2315)
        assert held.ids("Work Specification") == []
        assert held.near("Work Specification") == ["doc_o14_spec"]
        assert not held("Field Specification") and not held("Attachment IX")
        assert not held("Attachment XII")  # the paper itself


def test_the_plan_offers_each_held_cited_part_and_names_none_the_caller_may_not_read(
    real_roles,
):
    ids = _world(real_roles)
    r = TestClient(app).get(
        "/api/reviews/plan",
        params={"submittal_document_id": ids["contract"], "engine": "claude"},
        headers=ids["admin"],
    )
    assert r.status_code == 200, r.text
    docs = r.json()["documents"]
    offered = {o["id"]: o for o in docs.get("offered") or []}
    assert {"doc_o14_att4", "doc_o14_att4b", "doc_o14_parent"} <= set(offered)
    assert "doc_o14_hidden" not in offered  # not readable: counted, never named
    assert all(
        not o["ticked"] for o in offered.values()
    )  # an offer is never sent until ticked
    assert (
        CP.SEVERAL in offered["doc_o14_att4"]["part"]
    )  # two readable copies: the engineer chooses
    assert "doc_o14_hidden" not in r.text
    # contract papers are not counted as rule books on the plan
    assert all("SCHEDULE" not in t for t in docs.get("rule_books") or [])


# ------------------------------------------------------------------ 1b. exact identity only; a near name is labelled (review A of #2315)

#: (cited, held) pairs that are NOT the same paper but near it; tried both ways.
NEAR_PAIRS = [
    ("Schedule B", "Schedule B-1"),
    ("Attachment 2", "Attachment 2.1"),
    ("Appendix A", "Appendix A/1"),
    ("Schedule B", "Schedule B Amendment 3"),
    ("Schedule B", "Schedule B Part 2"),
    ("Schedule B", "Draft Schedule B"),
    ("Schedule B", "Schedule B (superseded)"),
    ("Appendix A", "Appendix A (Part 2)"),
    ("Work Specification", "31 - SCHEDULE K - Work Specification - Rev 02.pdf"),
    ("Scope of Work", "Schedule B Scope of Work"),
    ("Attachment 1 Appendix 2", "Appendix 2 Attachment 1"),
    ("Schedule W Site Supplies", "Schedule W Spare Parts"),
]
#: (cited, held) pairs that are neither held nor near.
APART_PAIRS = [
    ("Att 2", "Attachment 12"),
    ("Schedule W Att III", "Schedule W"),
    ("Schedule B", "Schedule B1"),
    ("Appendix I", "Appendix II"),
    ("Annex 1", "Appendix 1"),
    ("Work Specification", "Field Specification"),
]
#: (cited, held) pairs that ARE the same paper (spelling, quotes, short forms, sequence number, extension, revision tail).
EXACT_PAIRS = [
    (
        "Schedule W Attachment VIII",
        "22c - SCHEDULE W - Att VIII - Packing Rules - Rev 03.docx",
    ),
    ('SCHEDULE "W"', "SCHEDULE W - Site Supplies.pdf"),
    ("Schedule B-1", "Schedule B-1 - Rev 2.pdf"),
    ("Attachment 2.1", "Attachment 2.1.pdf"),
    ("Schedule B Amendment 3", "Sched. B - Amendment 3 (Rev B)"),
    ("Work Specification", "Work Specification - Rev 1.pdf"),
]


def test_only_an_exact_whole_name_is_held_and_a_near_one_is_labelled_not_held():
    for a, b in NEAR_PAIRS:
        for c, h in ((a, b), (b, a)):
            cited, held = CP.name_of(c), CP.name_of(h)
            assert not CP.exact(cited, held), (c, h)
            assert CP.near(cited, held), (c, h)
    for a, b in APART_PAIRS:
        for c, h in ((a, b), (b, a)):
            cited, held = CP.name_of(c), CP.name_of(h)
            assert not CP.exact(cited, held) and not CP.near(cited, held), (c, h)
    for a, b in EXACT_PAIRS:
        for c, h in ((a, b), (b, a)):
            assert CP.exact(CP.name_of(c), CP.name_of(h)), (c, h)
    # a label's own suffix is part of it
    assert CP.chain("Schedule B-1") == {("schedule", "B-1")}
    assert CP.chain("Attachment 2.1") == {("attachment", "2.1")}
    # a name longer than the cap is never exact
    long = "Schedule B " + "x" * 300
    assert not CP.exact(CP.name_of(long), CP.name_of(long))


def _near_world(ids):
    _world(ids)
    _put(
        "doc_o14_near",
        "SCHEDULE W - Attachment IX Amendment 2.pdf",
        "CONTRACT_DOCUMENT",
    )
    _put("doc_o14_near_hidden", "SCHEDULE W - Attachment IX-1.pdf", "CONTRACT_DOCUMENT")
    _grant("doc_o14_near")
    return ids


def test_a_near_held_paper_is_not_held_and_named_only_when_readable(real_roles):
    ids = _near_world(real_roles)
    with db.connect() as conn:
        held = CP.Held(conn, ids["contract"])
        assert not held("Attachment IX") and held.ids("Attachment IX") == []
        assert set(held.near("Attachment IX")) == {
            "doc_o14_near",
            "doc_o14_near_hidden",
        }
        assert (
            held.near("Attachment VIII") == []
        )  # an exact one is held: nothing near is said
        titles, hidden = held.similar_titles("Attachment IX", {"doc_o14_near"})
        assert titles == ["SCHEDULE W - Attachment IX Amendment 2.pdf"] and hidden == 1
        said = book_names.similar_of(held, "Attachment IX", {"doc_o14_near"})["similar"]
        assert (
            "SCHEDULE W - Attachment IX Amendment 2.pdf" in said and "IX-1" not in said
        )
        assert (
            said.endswith("engineer to check")
            and "1 held paper(s) you may not open" in said
        )
        assert book_names.similar_of(held, "Attachment VIII", {"doc_o14_near"}) == {}
        offered, hidden = CP.offers(
            conn, ids["contract"], ["Schedule W Attachment IX"], {"doc_o14_near"}
        )
        assert [(o.doc_id, o.why) for o in offered] == [
            ("doc_o14_near", CP.WHY_SIMILAR)
        ]
        assert CP.SIMILAR in offered[0].name and hidden == 1


def test_the_cited_not_held_line_keeps_the_gap_and_says_a_similar_paper_is_held(
    real_roles,
):
    from app import aim_review_to_confirm as TC

    ids = _near_world(real_roles)
    cited = [{"name": "Schedule W Attachment IX", "verified": True, "page": 3,
              "quote": "packed per Schedule W Attachment IX and"}]  # fmt: skip
    with db.connect() as conn:
        out = book_names.with_cited_not_held(
            conn, ids["contract"], cited, [], allowed={"doc_o14_near"}
        )
    assert [n["name"] for n in out] == ["Schedule W Attachment IX"]  # the gap stays
    assert "Attachment IX Amendment 2" in out[0]["similar"]
    pts = book_names.cited_points(out)
    assert "the book is not held" in pts[0]["comment"]
    assert "A similar paper is held: " in pts[0]["comment"]
    rows = TC.cited_list([{**pts[0], "n": 1}])
    assert rows[0]["similar"].startswith("a similar paper is held: ")
    team = TC.cited_lines(rows, team=True)
    assert any(
        t.startswith(
            "Cited by the paper, not held: Schedule W Attachment IX: a similar"
        )
        for t in team
    )
    assert not any(
        "similar" in t for t in TC.cited_lines(rows)
    )  # the issued files never name a library title


def test_a_standard_whose_name_holds_form_stays_a_rule_book():
    assert book_names.reference_kind("ISO 99999 Form and fit") == book_names.STANDARD
    assert book_names.reference_kind("API 9999 forms") == book_names.STANDARD
    assert book_names.reference_kind("Form QZ-12") == book_names.FORM


def test_every_pattern_of_the_matcher_is_linear_on_long_texts():
    import time

    texts = [
        "-" * 50_000,
        " " * 50_000,
        "a" * 50_000,
        '"' * 50_000,
        "schedule " * 6_000,
        "rev " * 12_500,
        ". " * 25_000,
    ]
    for base in texts:
        for text in (base, base + "x"):
            for pattern in CP.PATTERNS:
                t0 = time.perf_counter()
                pattern.sub(" ", text)
                pattern.search(text)
                took = time.perf_counter() - t0
                assert took < 0.2, (pattern.pattern[:40], text[:12], took)
            t0 = time.perf_counter()
            CP.name_of(text)
            CP.chain(text)
            CP._stem(text)
            assert time.perf_counter() - t0 < 0.2


# ------------------------------------------------------------------ (a) family words and forms


def test_a_family_without_a_number_and_a_form_are_no_missing_rule_book():
    # a bare family word stays a standard name for the first sheet's "named without a number" line (W37); its point says so
    assert book_names.reference_kind("API's") == book_names.STANDARD
    assert book_names.family_only("API's")
    assert book_names.family_only("the applicable ASME standards")
    assert book_names.reference_kind("Form QZ-12") == book_names.FORM
    assert book_names.reference_kind("QZ-700 Series forms") == book_names.FORM
    assert book_names.reference_kind("API 600") == book_names.STANDARD
    fam = book_names.cited_points(
        [{"name": "API's", "why": book_names.WHY_CITED_NOT_HELD, "page": 1}]
    )
    assert "no rule book is missing" in fam[0]["comment"]
    pts = book_names.cited_points(
        [{"name": "Form QZ-12", "why": book_names.WHY_CITED_NOT_HELD, "page": 2}]
    )
    assert "no rule book is missing" in pts[0]["comment"]


# ------------------------------------------------------------------ 2. the contract checklist


def test_a_contract_checklist_asks_the_drafting_checks_and_no_other_kind_does(
    monkeypatch,
):
    monkeypatch.setattr(settings, "aim_contract_drafting_enabled", True)
    ask = P.kind_ask("contract")
    for words in (
        '"shall"',
        "response time",
        "as otherwise required",
        "milestone",
        "liability",
        "revision",
        "clause numbers",
    ):
        assert words in ask
    for kind in ("datasheet", "procedure", "specification", None):
        assert P.kind_ask(kind) == ""
        assert updates.checklist_method(kind) == updates.checklist_method()
    assert updates.checklist_method("contract").endswith(
        updates.CONTRACT_DRAFTING_METHOD
    )
    assert 'at\n  least a "should fix"' in FP.bar_rules()
    monkeypatch.setattr(settings, "aim_contract_drafting_enabled", False)
    assert P.kind_ask("contract") == "" and FP.bar_rules() == FP.BAR_RULES
    assert updates.checklist_method("contract") == updates.checklist_method()


# ------------------------------------------------------------------ 3. label, never block


def test_a_point_the_checker_removed_is_held_for_the_engineer_on_every_kind():
    for kind_label in ("Question", "AI opinion"):
        line = {
            "label": kind_label,
            "code_note": f"severity: should fix; {aim_review.CHECKER_REMOVED}: rests on outside knowledge",
        }
        assert aim_review.sendable(line) and aim_review.held_for_engineer(line)
    old = {
        "label": "Question",
        "code_note": "edited: removed after the checking engineer's challenge - x",
    }
    assert not aim_review.sendable(old)  # an older run stays as it was stored


def test_an_editorial_point_with_an_action_asks_something(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(
        settings, "aim_contract_drafting_enabled", True
    )  # off by default (review of #2315)
    line = {
        "label": "Question",
        "ask": "confirm",
        "comment": "Clause 4.7 appears twice.",
        "action": "Renumber the second 4.7.",
    }
    assert not asks.asks_nothing(line)
    assert asks.asks_nothing({**line, "action": ""})


# ------------------------------------------------------------------ (p) paper says is never blank


def test_paper_says_says_why_when_nothing_is_quoted():
    from app import aim_review_card as C
    from app import aim_review_wording as W

    missing = [
        {"n": 1, "field": "Response time", "page": 2, "quote": "", "label": "Question"}
    ]
    assert C.paper_says(missing) == W.NO_QUOTE_WORDS
    assert C.paper_says([]) == ""  # no point: nothing to say
