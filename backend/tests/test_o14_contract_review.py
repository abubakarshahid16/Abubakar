# ruff: noqa: F811
"""A contract review's fixes of 16 Dec 2026 (owner's live review of a contract schedule's attachment), on INVENTED papers only:

1. a cited paper is held ONLY when its whole name (NFKC, casefold, whitespace collapsed) is a held paper's whole name; every
   near name is "not held" with no other title shown; the plan OFFERS each held cited part, unticked, and never names one the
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

# ------------------------------------------------------------------ 1. the matcher (pure): the whole name, nothing else

# (cited name, held whole name) pairs that are NOT the same paper (lead's decision on review A2 of #2315)
NOT_HELD = [
    ("Attachment 1", "Invented Pump Datasheet - Attachment 1 - Rev 0"),
    ("Schedule B", "Schedule B Phase II"),
    ("Schedule B", "Schedule B Version Two"),
    ("Schedule B", "Schedule B Second Edition"),
    ("Schedule B", "Schedule B Updated"),
    ("Schedule B", "Schedule B\uff11"),  # fullwidth digit
    ("Schedule B", "Schedule B\u00b9"),  # superscript
    ("Schedule B", "Schedule B \u2161"),  # a Roman-numeral character
    ("Attachment 2", "Attachment 2 \u0645\u0644\u062d\u0642"),  # an Arabic word ending
    (
        "Schedule W Attachment III",
        "Schedule Q Attachment III",
    ),  # the same label chain of another project
    ("Schedule B", "Schedule B-1"),
    ("Attachment 2", "Attachment 2.1"),
    ("Schedule B", "Schedule B Amendment 3"),
    ("Work Specification", "Schedule B Work Specification"),
    ("Att 2", "Attachment 2"),  # no short forms
]


def test_only_the_whole_name_is_held_and_every_near_name_is_not():
    for cited, held in NOT_HELD:
        assert CP.norm(cited) != CP.norm(held), (cited, held)
        assert CP.norm(held) != CP.norm(cited)
    # the same whole name: case, spacing and compatibility forms only
    assert CP.norm("SCHEDULE  w\tAttachment III") == CP.norm(
        "schedule W attachment iii"
    )
    assert CP.norm("Schedule B\uff11") == CP.norm(
        "Schedule B1"
    )  # NFKC: the same characters
    assert CP.norm("x" * (CP.CAP + 1)) == ""  # an over-long name is never matched


def test_regex_timing_on_long_texts():
    import time

    for ch in ("-", " ", "a", "'", "1", ".", "Schedule "):
        text = ch * 50_000 + "x"
        t0 = time.perf_counter()
        CP.norm(text)
        for pat in CP.PATTERNS:
            pat.search(text)
        assert time.perf_counter() - t0 < 0.2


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
            "UPDATE documents SET filename = 'Attachment XII.pdf' WHERE id = ?",
            (ids["contract"],),
        )
    _pages(ids["contract"], PAPER_TEXT)
    _put("doc_o14_att4", "Attachment VIII.docx")
    _put("doc_o14_att4b", "x-08.pdf", "CONTRACT_DOCUMENT", "attachment  viii")
    _put(
        "doc_o14_near",
        "SCHEDULE W - Attachment VIII - Packing Rules.pdf",
        "CONTRACT_DOCUMENT",
    )
    _put("doc_o14_hidden", "ATTACHMENT VIII.pdf", "CONTRACT_DOCUMENT")
    _put(
        "doc_o14_other",
        "Invented Pump Datasheet - Attachment 1 - Rev 0.pdf",
        "CONTRACT_DOCUMENT",
    )
    _put("doc_o14_spec", "31-k.pdf", "CONTRACT_DOCUMENT", "Work Specification")
    _grant(
        "doc_o14_att4", "doc_o14_att4b", "doc_o14_near", "doc_o14_spec", "doc_o14_other"
    )
    return ids


def test_a_cited_paper_is_held_only_by_its_whole_name(real_roles):
    ids = _world(real_roles)
    with db.connect() as conn:
        held = CP.Held(conn, ids["contract"])
        assert set(held.ids("Attachment VIII")) == {
            "doc_o14_att4",
            "doc_o14_att4b",
            "doc_o14_hidden",
        }  # whole name, any case
        assert held.ids("Work Specification") == ["doc_o14_spec"]  # the recorded title
        assert not held(
            "SCHEDULE W - Attachment VIII"
        )  # not a whole name of any held paper
        assert not held("Attachment 1")  # inside another paper's title: not held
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
    assert {"doc_o14_att4", "doc_o14_att4b"} <= set(offered)
    assert (
        "doc_o14_hidden" not in offered and "doc_o14_hidden" not in r.text
    )  # not readable: counted, never named
    assert "doc_o14_near" not in offered  # a near name is never offered
    assert all(
        not o["ticked"] for o in offered.values()
    )  # an offer is never sent until ticked
    assert (
        CP.SEVERAL in offered["doc_o14_att4"]["part"]
    )  # two readable copies: the engineer chooses
    # a bare label held under the same name may be another contract's paper: offered with a warning, never a plain match
    assert (
        offered["doc_o14_att4"]["warn"] is True
        and offered["doc_o14_att4"]["why"] == CP.WHY_SAME_NAME
    )
    assert all("SCHEDULE" not in t for t in docs.get("rule_books") or [])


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


def test_a_bare_label_is_warned_and_a_named_paper_is_not():
    assert (
        CP.bare("Attachment III") and CP.bare("schedule  B") and CP.bare("Appendix A 2")
    )
    assert not CP.bare("Work Specification")  # no label word
    assert not CP.bare("Schedule B Invented Pipeline Contract")  # names the contract
    assert not CP.bare("Attachment")  # a label word alone
    assert CP.Offer("d", "Attachment III", CP.WHY_SAME_NAME).warn
    assert not CP.Offer("d", "Work Specification").warn
