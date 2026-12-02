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
        "d1": ("Part 1 - merged pages 1-9.pdf", "SCHEDULE B\nScope of Supply\nbody"),
        "d2": ("Part 2 - merged pages 10-19.pdf", "ATTACHMENT 2 TO SCHEDULE B\nTest Plan Form\nbody"),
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
    assert rows["d4"]["status"] == "no reliable name found"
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
    assert N.propose(lib, ["d1"])[0]["status"] in ("already named", "kept: current name already says it")
