"""The plans and procedures the held contract itself names are listed by code (invented words only)."""

from app import technical_query_routes as R


def _db(monkeypatch, tmp_path, rows):
    import sqlite3

    from app import db

    path = tmp_path / "r.db"
    c = sqlite3.connect(path)
    c.execute(
        "CREATE TABLE chunks (document_id, filename, ordinal, page_start, text, retrievable)"
    )
    c.executemany("INSERT INTO chunks VALUES (?,?,?,?,?,?)", rows)
    c.commit()
    c.close()

    def connect():
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        return conn

    monkeypatch.setattr(db, "connect", connect)


def test_names_are_counted_and_the_sentence_with_a_duty_is_kept(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path, [
        ("d1", "Invented Scope", 1, 4, "The Widget Handover Plan is mentioned here.", 1),
        ("d1", "Invented Scope", 2, 9, "CONTRACTOR shall submit each request through the Widget Handover Plan. See the Plan.", 1),
        ("d1", "Invented Scope", 3, 10, "A Register of Odd Parts List is kept.", 1),
        ("d1", "Invented Scope", 4, 11, "The Hidden Paint Procedure shall apply.", 0),
        ("d1", "Invented Scope", 5, 12, "Long Paper Manual. Long Paper Manual. Long Paper Manual. Overall Plot Plan.", 1),
        ("d2", "Other paper", 2, 1, "The Widget Handover Plan applies.", 1),
        ("d2", "Other paper", 1, 1, "The Unread Tool Procedure shall apply.", 1),
    ])  # fmt: skip
    got = R.named(["d1"])
    assert [e["name"] for e in R.named(["d1", "d2"])][:1] == [
        "Widget Handover Plan"
    ] and not any("Plot" in e["name"] for e in got)
    plan = next(e for e in got if e["name"] == "Widget Handover Plan")
    assert plan["count"] == 2 and plan["page"] == 9
    told = R.text(got)
    assert "Widget Handover Plan (named 2 times; Invented Scope, page 9)" in told
    assert "Hidden Paint" not in told and "Unread Tool" not in told


def test_one_spelling_and_only_a_way_of_working_is_a_route():
    assert R.key("Inspection & Test  Plan") == R.key("inspection and test plan")
    assert R.governs("Widget Handover Plan") and not R.governs("Widget Development Program") and not R.governs("Spare Parts List")


def test_a_labelled_sign_off_block_lets_more_names_pass_and_nothing_else():
    from app import technical_query_bundle as B

    form = "Confirm the lining.\nPrepared by\nRevised by\nApproved by\nTitle: Lead Engineer /\nProject Manager\nName: A. One /\nB. Two\nThe wall is 8 mm."
    more = form.replace("Project Manager", "Project Manager /\nQuality Manager").replace("B. Two", "B. Two /\nC. Three")
    assert B._prints([more], [form])
    for wrong in (more.replace("8 mm", "9 mm"), more + "\nPlease hold.", more.replace("Quality Manager", "Not accepted"), more.replace("the lining", "the Soft lining")):
        assert not B._prints([wrong], [form])
    plain = form.replace("Title: ", "").replace("Name: ", "")
    assert not B._prints([plain.replace("B. Two", "B. Two\nC. Three")], [plain])  # without the labels only two lines are names


def test_nothing_named_says_nothing(monkeypatch, tmp_path):
    _db(
        monkeypatch,
        tmp_path,
        [("d1", "Invented", 1, 1, "No such paper is planned here.", 1)],
    )
    assert R.named([]) == [] and R.named(["d1"]) == [] and R.text([]) == ""
