"""Corrective action 4: contract part names from the first pages. Invented page texts only."""

from __future__ import annotations

import pytest

from app import contract_part_names as N
from app import db, document_names, merged_names
from app.config import settings
from app.db import connect

NOW = "2026-12-02T00:00:00Z"


def test_schedule_and_title_on_next_line():
    f = N.find(["SCHEDULE B\nScope of Supply\nsome body text follows here"])
    assert f.name == "Schedule B - Scope of Supply"
    assert f.evidence[0] == (1, "SCHEDULE B")


def test_schedule_number_with_title_on_same_line():
    assert N.find(["Schedule 3 - Payment Milestones\nbody"]).name == "Schedule 3 - Payment Milestones"


def test_attachment_to_schedule():
    f = N.find(["ATTACHMENT 2 TO SCHEDULE B\nINSPECTION AND TEST PLAN\nbody"])
    assert f.name == "Schedule B, Attachment 2 - Inspection and Test Plan"
    assert (f.schedule, f.attachment) == ("Schedule B", "Attachment 2")


def test_appendix_alone():
    assert N.find(["Appendix 4\nSite Access Rules\nbody"]).name == "Appendix 4 - Site Access Rules"


def test_running_header_is_ignored():
    text = "Example Project Contract Package\nSCHEDULE C\nSafety Requirements\nbody"
    running = frozenset({merged_names._key("Example Project Contract Package")})
    assert N.find([text], running).name == "Schedule C - Safety Requirements"
    # a running header is never taken as the title either
    only = "SCHEDULE C\nExample Project Contract Package\nbody"
    assert N.find([only], running).name == "Schedule C"


def test_contents_page_gives_nothing():
    contents = "Table of Contents\nSchedule A ........ 3\nSchedule B ........ 9\nSchedule C ........ 14"
    assert N.find([contents]) is None
    leaders = "Schedule A ........ 3\nSchedule B ........ 9\nSchedule C ........ 14"
    assert N.find([leaders]) is None


def test_revision_is_picked_up():
    f = N.find(["SCHEDULE D - Quality Plan\nRev. 2\nbody"])
    assert f.revision == "2"
    assert f.name == "Schedule D - Quality Plan - Rev 2"


def test_document_number_and_revision_without_a_label():
    f = N.find(["Document No: ABC-100-7\nRev 3\nTechnical Description of Works\nbody"])
    assert f.name == "Technical Description of Works - ABC-100-7 - Rev 3"


def test_ocr_one_letter_noise_is_tolerated():
    assert N.find(["SCHEDULF E\nCommercial Terms\nbody"]).name == "Schedule E - Commercial Terms"
    assert N.find(["ATTACHMNT 1 TO SCHEDULE E\nPrice Breakdown\nbody"]).name == "Schedule E, Attachment 1 - Price Breakdown"


def test_never_invents():
    assert N.find([""]) is None
    assert N.find(["The schedule B shall apply to all work.\nPayment is due monthly."]) is None
    assert N.find(["Schedule b shall be read with the clauses of this contract"]) is None
    assert N.find(["Some plain prose about the works and their programme."]) is None


def test_merged_names_uses_the_finder():
    assert merged_names.from_page("SCHEDULE F\nSite Rules\nbody") == "Schedule F - Site Rules.pdf"


# ------------------------------------------------------------ the controlled update

@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    c = connect()
    pages = {
        "d1": ("Part 1 - merged pages 1-9.pdf", "SCHEDULE B\nSCOPE OF SUPPLY\nbody"),
        "d2": ("Part 2 - merged pages 10-19.pdf", "ATTACHMENT 2 TO SCHEDULE B\nTEST PLAN FORM\nbody"),
        "d3": ("Part 3 - merged pages 20-29.pdf", "SCHEDULE C\nSafety Terms\nbody"),
        "d4": ("Part 4 - merged pages 30-39.pdf", "plain prose with no heading at all"),
    }
    with c:
        for i, (name, text) in pages.items():
            c.execute("INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,uploaded_at)"
                      " VALUES (?,?,?,?,?,'ready',?)", (i, name, f"sha-{i}", 1, f"/x/{i}", NOW))
            c.execute("INSERT INTO pages (document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,?)",
                      (i, 1, text, len(text), 0))
        c.execute("UPDATE documents SET display_name = 'Our Safety Schedule' WHERE id = 'd3'")
    yield c
    db.reset_connection()


def _snapshot(c):
    return [tuple(r) for r in c.execute("SELECT id,filename,sha256,display_name FROM documents ORDER BY id")], \
        c.execute("SELECT COUNT(*) FROM document_name_history").fetchone()[0]


def test_dry_run_writes_nothing(lib):
    before = _snapshot(lib)
    rows = {r["id"]: r for r in N.propose(lib, ["d1", "d2", "d3", "d4"])}
    assert rows["d1"]["status"] == "will rename" and rows["d1"]["proposed"] == "Schedule B - Scope of Supply"
    assert rows["d1"]["evidence"][0] == {"page": 1, "words": "SCHEDULE B"}
    assert rows["d2"]["proposed"] == "Schedule B, Attachment 2 - Test Plan Form"
    assert rows["d4"]["status"] == "no reliable name found" and rows["d4"]["reason"]
    assert _snapshot(lib) == before


def test_hand_set_name_is_never_overwritten(lib):
    rows = {r["id"]: r for r in N.propose(lib, ["d3"])}
    assert rows["d3"]["status"] == "kept: set by hand"
    N.apply(lib, ["d3"])
    assert lib.execute("SELECT display_name FROM documents WHERE id='d3'").fetchone()[0] == "Our Safety Schedule"
    # a name an engineer set after a finder rename is also kept
    N.apply(lib, ["d1"])
    document_names.rename("d1", "Engineer Choice", "someone")
    assert {r["id"]: r for r in N.propose(lib, ["d1"])}["d1"]["status"] == "kept: set by hand"


def test_apply_records_history_with_old_name_and_keeps_identity(lib):
    before = {r[0]: r for r in lib.execute("SELECT id,filename,sha256 FROM documents")}
    out = N.apply(lib, ["d1", "d2", "d4"])
    assert [r["status"] for r in out] == ["renamed", "renamed", "no reliable name found"]
    h = document_names.history("d1")
    assert len(h) == 1
    assert h[0]["old_name"] == "Part 1 - merged pages 1-9.pdf"
    assert h[0]["new_name"] == "Schedule B - Scope of Supply"
    assert h[0]["renamed_by"] == N.FINDER and h[0]["renamed_by_name"] == "the name finder"
    assert lib.execute("SELECT display_name FROM documents WHERE id='d2'").fetchone()[0] == \
        "Schedule B, Attachment 2 - Test Plan Form"
    after = {r[0]: r for r in lib.execute("SELECT id,filename,sha256 FROM documents")}
    assert after == before  # file names and ids stay
    # run again: nothing more changes, the finder may refresh its own name
    assert N.apply(lib, ["d1"])[0]["status"] == "already named"
    assert len(document_names.history("d1")) == 1


def test_a_good_current_name_is_kept(lib):
    with lib:
        lib.execute("UPDATE documents SET filename = 'Schedule B - Scope of Supply.pdf' WHERE id = 'd1'")
    assert N.propose(lib, ["d1"])[0]["status"] in ("already named", "kept: the current name already says enough")
    with lib:
        lib.execute("UPDATE documents SET filename = 'Schedule B - Scope of Supply Rev 4.pdf' WHERE id = 'd1'")
    row = N.propose(lib, ["d1"])[0]
    assert row["status"] == "kept: the current name already says enough" and row["proposed"] is None


# ------------------------------------------------------------ review round: never lose what the old name says

def test_a_label_tail_that_is_a_label_is_the_attachment():
    f = N.find(["SCHEDULE B \u2013 ATTACHMENT V\nRev. 07\nbody"])
    assert (f.schedule, f.attachment) == ("Schedule B", "Attachment V")
    assert f.name == "Schedule B, Attachment V - Rev 07"
    g = N.find(["SCHEDULE B - ATTACHMENT V - Pipe Supports\nbody"])
    assert g.name == "Schedule B, Attachment V - Pipe Supports"
    assert N.find(["Attachment 2 to the contract\nbody"]).title is None


def _one(c, doc, filename, text, display=None):
    with c:
        c.execute("INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,uploaded_at,display_name)"
                  " VALUES (?,?,?,?,?,'ready',?,?)", (doc, filename, f"sha-{doc}", 1, f"/x/{doc}", NOW, display))
        c.execute("INSERT INTO pages (document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,?)",
                  (doc, 1, text, len(text), 0))


def test_the_old_schedule_letter_is_carried_over(lib):
    _one(lib, "e1", "SCHEDULE N.pdf", "ATTACHMENT III\nWIDGET MOUNTING NOTES\nbody")
    row = N.propose(lib, ["e1"])[0]
    assert row["status"] == "will rename" and row["proposed"] == "Schedule N, Attachment III - Widget Mounting Notes"


def test_the_old_revision_is_carried_over_and_a_conflict_is_kept(lib):
    _one(lib, "e2", "SCHEDULE C Rev 07.pdf", "SCHEDULE C\nSafety Terms\nbody")
    assert N.propose(lib, ["e2"])[0]["proposed"] == "Schedule C - Safety Terms - Rev 07"
    _one(lib, "e3", "SCHEDULE K Rev 07.pdf", "SCHEDULE M\nSafety Terms\nbody")
    row = N.propose(lib, ["e3"])[0]
    assert row["status"].startswith("kept: the new name would lose") and "Schedule M" in row["reason"]
    _one(lib, "e4", "TQ-00012 reply.pdf", "SCHEDULE M\nSafety Terms\nbody")
    assert N.propose(lib, ["e4"])[0]["status"].startswith("kept")


def test_only_weak_names_are_proposed(lib):
    for name in ("Part 26 - merged pages 662-1096.pdf", "XYZ-1234-0001.pdf", "1234.pdf", "SCHEDULE J.pdf"):
        assert N.is_weak(name), name
    for name in ("Schedule J - Payment Terms.pdf", "Pump Datasheet Final.pdf"):
        assert not N.is_weak(name), name


def test_duplicates_are_flagged_not_renamed(lib):
    _one(lib, "f1", "Part 1 - merged pages 1-3.pdf", "SCHEDULE H\nSite Rules\nbody")
    _one(lib, "f2", "Part 2 - merged pages 4-6.pdf", "SCHEDULE H\nSite Rules\nbody")
    rows = N.apply(lib, ["f1", "f2"])
    assert [r["status"] for r in rows] == ["not renamed: proposed twice in this batch"] * 2
    assert lib.execute("SELECT COUNT(*) FROM document_name_history").fetchone()[0] == 0
    # a name another document already shows
    _one(lib, "f3", "Schedule H - Site Rules.pdf", "plain prose")
    assert N.apply(lib, ["f1"])[0]["status"] == "not renamed: another document already shows this name"


def test_a_title_with_quotes_brackets_and_slashes_is_cleaned():
    f = N.find(["SCHEDULE L\nThe \u201cMain\u201d Pump (Type A/B) & Motor\nbody"])
    assert f.name == "Schedule L - The Main Pump Type A B and Motor"
    document_names.validate(f.name)


def test_sources_for_a_part_with_no_heading(lib, tmp_path):
    import pymupdf

    def pdf(path, pages, toc=None):
        d = pymupdf.open()
        for t in pages:
            d.new_page().insert_text((72, 72), t)
        if toc:
            d.set_toc(toc)
        d.save(path)
        d.close()

    # (a) bookmarks of the merged file
    merged = tmp_path / "m.pdf"
    pdf(str(merged), ["one", "two", "three", "four"], toc=[[1, "Schedule P - Test Rules", 3]])
    _one(lib, "p0", "merged.pdf", "x")
    with lib:
        lib.execute("UPDATE documents SET stored_path = ? WHERE id = 'p0'", (str(merged),))
    _one(lib, "p1", "Part 2 - merged pages 3-4.pdf", "REV DATE DESCRIPTION BY\n0 01-01-2026 ISSUED FOR USE AB")
    with lib:
        lib.execute("INSERT INTO merged_pdf_parts (parent_id,part_no,first_page,last_page,method,title,child_id)"
                    " VALUES ('p0',2,3,4,'outline','x','p1')")
    row = N.propose(lib, ["p1"])[0]
    assert row["proposed"] == "Schedule P - Test Rules" and row["source"] == "bookmark of the merged file"
    assert row["evidence"][0]["page"] == 3
    # (a) contents entry, when there is no bookmark
    merged2 = tmp_path / "m2.pdf"
    pdf(str(merged2), ["Contents\nSchedule Q - Spares ........ 2\nSchedule R - Training ........ 4", "x", "y", "z"])
    _one(lib, "q0", "merged2.pdf", "x")
    with lib:
        lib.execute("UPDATE documents SET stored_path = ? WHERE id = 'q0'", (str(merged2),))
    _one(lib, "q1", "Part 1 - merged pages 2-3.pdf", "NOTES\n1")
    with lib:
        lib.execute("INSERT INTO merged_pdf_parts (parent_id,part_no,first_page,last_page,method,title,child_id)"
                    " VALUES ('q0',1,2,3,'footer','x','q1')")
    got = N.propose(lib, ["q1"])[0]
    assert got["proposed"] == "Schedule Q - Spares" and got["source"] == "contents entry of the merged file"


def test_heading_past_a_revision_table_and_a_title_block(lib):
    c = lib
    _one(c, "h1", "Part 9 - merged pages 5-9.pdf", "REV DATE DESCRIPTION BY\n0 01-01-2026 ISSUED AB")
    with c:
        c.execute("INSERT INTO pages (document_id,page_no,text,char_count,batch_no) VALUES ('h1',2,?,40,0)",
                  ("Pressure Vessel Fabrication Procedure\nbody text of the paper",))
    row = N.propose(c, ["h1"])[0]
    assert row["proposed"] == "Pressure Vessel Fabrication Procedure" and "page 2" in row["source"]
    _one(c, "h2", "Part 10 - merged pages 10-12.pdf",
         "Title: General Arrangement of Skid\nDoc No: DRW-100-2\nRev 3\nSCALE 1:50")
    row = N.propose(c, ["h2"])[0]
    assert row["proposed"] == "General Arrangement of Skid - DRW-100-2 - Rev 3" and "title block" in row["source"]


def test_dry_run_through_the_script_is_read_only(lib, tmp_path):
    import hashlib
    import importlib.util
    from pathlib import Path

    db.reset_connection()
    before = hashlib.sha256((tmp_path / "t.sqlite").read_bytes()).hexdigest()
    spec = importlib.util.spec_from_file_location("cpn", Path(__file__).resolve().parents[2] / "scripts" / "contract_part_names.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.main(["--db", str(tmp_path / "t.sqlite"), "--dry-run", "--ids", "d1"]) == 0
    assert hashlib.sha256((tmp_path / "t.sqlite").read_bytes()).hexdigest() == before
    import sqlite3

    ro = sqlite3.connect(f"file:{tmp_path / 't.sqlite'}?mode=ro", uri=True)
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("CREATE TABLE x (a)")  # the mode the script uses cannot write


def test_a_split_name_has_no_comma_but_keeps_the_attachment():
    assert merged_names.from_page("SCHEDULE B \u2013 ATTACHMENT V\nPipe Supports\nbody") == "Schedule B Attachment V - Pipe Supports.pdf"


# ------------------------------------------------------------ round 3: numbers, annexure, quotes, carry-over

def test_a_reference_number_in_the_old_name_is_never_dropped(lib):
    _one(lib, "r1", "IQ IQ-L-0001 - Reply_to_AB123-IQ-L-0001.pdf", "SCHEDULE C\nSafety Terms\nbody")
    row = N.propose(lib, ["r1"])[0]
    assert row["status"].startswith("kept: the new name would lose") and "IQL0001" in row["reason"]
    _one(lib, "r2", "HQ514-ES18-0042.pdf", "SCHEDULE C\nSafety Terms\nbody")
    assert N.propose(lib, ["r2"])[0]["status"].startswith("kept")
    assert N._refs("Part 26 - merged pages 662-1096.pdf") == []  # a page range is not a number


def test_a_company_or_project_heading_is_no_title(lib):
    _one(lib, "c1", "HQ514-ES18-0042.pdf", "Example Holdings Limited\nbody text of a letter")
    assert N.propose(lib, ["c1"])[0]["status"] == "no reliable name found"
    _one(lib, "c2", "Part 5 - merged pages 5-9.pdf", "Northwind Plant Upgrade\nbody text")
    assert N.propose(lib, ["c2"])[0]["proposed"] is None


def test_annexure_and_short_schedule_words_are_labels(lib):
    assert N._facts("ANNEXURE I.pdf")["attachment"] == ("annexure", "I")
    assert N._facts("Sch. D.pdf")["schedule"] == "D"
    assert N.find(["ANNEXURE II\nCost Breakdown\nbody"]).attachment == "Annexure II"
    _one(lib, "a1", "ANNEXURE I.pdf", "SCHEDULE C - ATTACHMENT V\nPump Data Sheets\nbody")
    row = N.propose(lib, ["a1"])[0]
    assert row["status"].startswith("kept: the new name would lose") and "Annexure I" in row["reason"]


def test_quoted_labels_are_not_doubled(lib):
    f = N.find(["SCHEDULE “K”\nSafety Rules\nbody"])
    assert f.name == "Schedule K - Safety Rules"
    _one(lib, "q1", "Part 4 - merged pages 4-5.pdf", "REV DATE BY\n0 01-01-26 AB\nSCHEDULE \"K\"\nSCHEDULE K\nSafety Rules\nbody")
    assert N.propose(lib, ["q1"])[0]["proposed"] == "Schedule K - Safety Rules"


def test_the_old_attachment_is_carried_but_never_put_under_a_page_only_schedule(lib):
    _one(lib, "k1", "Schedule N - Attachment III.pdf", "SCHEDULE N\nPump Data Sheets\nbody")
    assert N.propose(lib, ["k1"])[0]["proposed"] == "Schedule N, Attachment III - Pump Data Sheets"
    _one(lib, "k2", "Attachment III.pdf", "SCHEDULE N\nPump Data Sheets\nbody")
    row = N.propose(lib, ["k2"])[0]
    assert row["status"].startswith("kept") and "only the page prints" in row["reason"]


def test_a_heading_line_is_for_review_and_applied_only_by_id(lib):
    _one(lib, "v1", "Part 7 - merged pages 7-9.pdf", "Pressure Vessel Fabrication Procedure\nbody text")
    row = N.propose(lib, ["v1"])[0]
    assert row["status"] == N.FOR_REVIEW and row["proposed"] == "Pressure Vessel Fabrication Procedure"
    assert N.apply(lib, ["v1"])[0]["status"] == N.FOR_REVIEW  # a normal run never applies it
    assert N.apply(lib, ["v1"], approve_review=["v1"])[0]["status"] == "renamed"


def test_another_document_already_shows_the_name_in_propose_and_at_apply_time(lib, monkeypatch):
    _one(lib, "t1", "Part 1 - merged pages 1-3.pdf", "SCHEDULE H\nSite Rules\nbody")
    _one(lib, "t2", "Schedule H - Site Rules.pdf", "plain prose")
    assert N.propose(lib, ["t1"])[0]["status"] == "not renamed: another document already shows this name"
    # the apply-time re-check holds even when the proposal step let it through
    monkeypatch.setattr(N, "_flag_duplicates", lambda conn, rows: None)
    assert N.apply(lib, ["t1"], approve_review=["t1"])[0]["status"] == "not renamed: another document already shows this name"
    assert lib.execute("SELECT COUNT(*) FROM document_name_history").fetchone()[0] == 0


def test_the_merged_file_is_found_by_its_relative_stored_path(lib, tmp_path):
    import pymupdf

    (tmp_path / "uploads").mkdir(exist_ok=True)
    d = pymupdf.open()
    for t in ("one", "two", "three"):
        d.new_page().insert_text((72, 72), t)
    d.set_toc([[1, "Schedule T - Test Rules", 2]])
    d.save(str(tmp_path / "uploads" / "merged.pdf"))
    d.close()
    _one(lib, "m0", "merged.pdf", "x")
    with lib:
        lib.execute("UPDATE documents SET stored_path = 'uploads/merged.pdf' WHERE id = 'm0'")
    _one(lib, "m1", "Part 2 - merged pages 2-3.pdf", "REV DATE BY\n0 01-01-26 AB")
    with lib:
        lib.execute("INSERT INTO merged_pdf_parts (parent_id,part_no,first_page,last_page,method,title,child_id)"
                    " VALUES ('m0',2,2,3,'outline','x','m1')")
    assert N.propose(lib, ["m1"])[0]["proposed"] == "Schedule T - Test Rules"


# ------------------------------------------------------------ round 4

def test_every_attachment_type_label_of_the_old_name_is_kept(lib):
    old = N._facts("SCHEDULE Q - Attachment IX Exhibit I.pdf")
    assert old["attachments"] == [("attachment", "IX"), ("exhibit", "I")]
    _one(lib, "x1", "SCHEDULE Q - Attachment IX Exhibit I.pdf", "SCHEDULE Q\nSUPPLY TERMS\nbody")
    row = N.propose(lib, ["x1"])[0]
    assert row["proposed"] == "Schedule Q, Attachment IX, Exhibit I - Supply Terms"
    _one(lib, "x2", "SCHEDULE Q - Attachment IX Exhibit I.pdf", "SCHEDULE Q - ATTACHMENT VII\nSUPPLY TERMS\nbody")
    assert N.propose(lib, ["x2"])[0]["status"].startswith("kept: the new name would lose")


def test_the_title_is_found_past_a_repeated_label_and_a_revision_line():
    f = N.find(["SCHEDULE “H” - Attachment III\nATTACHMENT III\nRev 04\nSAFETY PLAN\nbody"])
    assert f.name == "Schedule H, Attachment III - Safety Plan - Rev 04"
    assert N.find(["SCHEDULE H\nATTACHMENT III\n12 March 2026\nSAFETY PLAN\nbody"]).title == "Safety Plan"


def test_a_mixed_case_title_is_for_review_and_an_all_caps_one_is_not(lib):
    _one(lib, "m1", "Part 1 - merged pages 1-3.pdf", "SCHEDULE M\nSite Rules\nbody")
    assert N.propose(lib, ["m1"])[0]["status"] == N.FOR_REVIEW
    _one(lib, "m2", "Part 2 - merged pages 4-6.pdf", "SCHEDULE P\nSITE RULES\nbody")
    assert N.propose(lib, ["m2"])[0]["status"] == N.WILL
    assert N.apply(lib, ["m1", "m2"])[0]["status"] == N.FOR_REVIEW
    assert lib.execute("SELECT display_name FROM documents WHERE id = 'm1'").fetchone()[0] is None


def test_a_generic_form_heading_is_never_a_title(lib):
    assert N.find(["SCHEDULE R\nOption Description\nbody"]).title is None
    _one(lib, "g1", "Part 3 - merged pages 7-9.pdf", "Option Description\nbody text")
    assert N.propose(lib, ["g1"])[0]["status"] == "no reliable name found"


def test_the_script_applies_a_review_row_only_with_its_own_flag(lib, tmp_path):
    import importlib.util
    from pathlib import Path

    _one(lib, "s1", "Part 1 - merged pages 1-3.pdf", "SCHEDULE M\nSite Rules\nbody")
    db.reset_connection()
    spec = importlib.util.spec_from_file_location("cpn2", Path(__file__).resolve().parents[2] / "scripts" / "contract_part_names.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    base = ["--db", str(tmp_path / "t.sqlite"), "--apply", "--ids", "s1"]
    assert mod.main(base) == 0
    db.reset_connection()
    assert connect().execute("SELECT display_name FROM documents WHERE id = 's1'").fetchone()[0] is None
    db.reset_connection()
    assert mod.main([*base, "--approve-review-ids", "s1"]) == 0
    db.reset_connection()
    assert connect().execute("SELECT display_name FROM documents WHERE id = 's1'").fetchone()[0] == "Schedule M - Site Rules"


# ------------------------------------------------------------ follow-up: one-word titles, stamps, same-line titles

def test_a_single_capital_word_after_the_label_is_the_title():
    f = N.find(["SCHEDULE “A” - APPENDIX 1\nINSURANCES\nRev 03\nbody"])
    assert f.name == "Schedule A, Appendix 1 - Insurances - Rev 03" and f.review is False
    assert N.find(["SCHEDULE B\nCONFIDENTIAL\nbody"]).title is None  # a marking, not a title
    assert N.find(["SCHEDULE B\nSHORT\nbody"]).title is None  # under 6 letters
    assert N.find(["SCHEDULE B\nrandomword\nbody"]).title is None  # not capitals


def test_a_classification_stamp_is_never_a_title():
    f = N.find(["SCHEDULE B\nClassified as Internal Use\nSITE RULES\nbody"])
    assert f.name == "Schedule B - Site Rules"
    assert N.find(["SCHEDULE B\nCompany Confidential\nbody"]).title is None
    assert N.find(["SCHEDULE B\nSecurity Classification: Restricted Area\nbody"]).title is None
    assert merged_names.from_page("Classified as Internal Use\nPump Installation Method\nbody") == "Pump Installation Method.pdf"


def test_a_title_on_the_label_line_is_for_review_when_mixed_case(lib):
    assert N.find(["SCHEDULE B - Site Rules\nbody"]).review is True
    assert N.find(["SCHEDULE B - SITE RULES\nbody"]).review is False
    _one(lib, "z1", "Part 1 - merged pages 1-2.pdf", "SCHEDULE B - Site Rules\nbody")
    assert N.propose(lib, ["z1"])[0]["status"] == N.FOR_REVIEW
