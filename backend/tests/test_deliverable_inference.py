from __future__ import annotations

from app import db, deliverables


def test_requirement_passage_infers_expected_deliverable_and_is_idempotent(tmp_path, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "data_dir", tmp_path); monkeypatch.setattr(settings, "db_path", tmp_path / "infer.sqlite")
    db.reset_connection(); db.init_db(); deliverables.ensure_schema()
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES ('req','requirements.pdf','x',1,'x','ready','2026-01-01')")
        conn.execute("INSERT INTO chunks(id,document_id,filename,ordinal,page_start,page_end,section,kind,token_count,content_hash,text,retrievable) VALUES ('c','req','requirements.pdf',0,1,1,'1.2','prose',10,'h','WBS 1.2 shall submit a complete IFC drawing for approval.',1)")
    first = deliverables.infer_expectations()
    second = deliverables.infer_expectations()
    assert first and first[0]["inferred"] == 1
    assert len(deliverables.expected_missing()) == 1
    assert second
    row = deliverables.expected_missing()[0]
    # V2: the row is named by where it came from (file and page), not only "Inferred ... requirement"
    assert row["source_name"] == "requirements.pdf" and row["source_page"] == 1
    assert row["source_document_id"] == "req"
    # walk of 24 Dec 2026: the suggestion says in the paper's words what is asked for; nothing is made up when the text was not read
    assert row["asks"] == "WBS 1.2 shall submit a complete IFC drawing for approval."
    monkeypatch.setattr(deliverables, "_asked", {})
    assert deliverables.expected_missing()[0]["asks"] is None
    db.reset_connection()


def test_the_asking_sentence_is_the_one_that_names_the_section_and_a_cut_is_marked():
    text = "Reports are kept on site. Submit the log daily.\nThe files of section 4.2 shall be submitted in two copies. Nothing else."
    assert deliverables._asking(text) == "The files of section 4.2 shall be submitted in two copies."
    long = deliverables._asking("Section 4.2 shall submit " + "many papers " * 60)
    assert len(long) <= deliverables._SENTENCE + 2 and long.endswith(" …")
