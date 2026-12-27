"""How replies are approved: Individual / Bulk / Optional (owner, 22 Dec 2026), end to end through the REAL routes (TestClient), with
invented queries, people and sources. Formal COMPANY authorisation (the Query reviewer role) stays separate in every mode; nothing is
ever marked approved without a person's approval and its own audit row; nothing is sent."""

from __future__ import annotations

import io
import json
import threading
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app import access, db
from app import technical_queries as tq
from app import technical_query_approval as approval
from app.access import AccessScope
from app.config import settings
from app.main import app
from tests.test_technical_queries import envelope

DOC = "lib-src-1"
ANSWER = "The design pressure limit is 12 bar [S1]."
REVIEWER = frozenset({tq.REVIEWER_CAPABILITY})


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "approval.sqlite")
    monkeypatch.setattr(settings, "technical_queries_enabled", True)
    monkeypatch.setattr(settings, "tq_approval_modes_enabled", True)
    monkeypatch.setattr(tq, "_READY_FOR", None)
    monkeypatch.setattr("app.technical_query_jobs.AUTO_START", False)
    monkeypatch.setattr("app.gmail_import_jobs.AUTO_START", False)
    db.reset_connection()
    db.init_db()
    with db.connect() as conn:
        for uid, name in (("rev1", "Rita Reviewer"), ("rev2", "Rob Reviewer"), ("mem1", "Mo Member"), ("adm1", "Ada Admin"),
                          ("other", "Otto Other")):  # fmt: skip
            conn.execute("INSERT INTO users(id,email,display_name,password_hash,created_at) VALUES (?,?,?,?,?)",
                         (uid, f"{uid}@example.test", name, "x", "2026-01-01T00:00:00Z"))  # fmt: skip
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,?,?,'ready',?)",
                     (DOC, "spec-invented.pdf", "ab" * 32, 1, "spec-invented.pdf", "2026-01-01T00:00:00Z"))  # fmt: skip
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,needs_ocr,batch_no) VALUES (?,?,?,?,?,?)",
                     (DOC, 1, "The design pressure limit is 12 bar.", 36, 0, 1))  # fmt: skip
    tq.ensure_schema()
    yield
    app.dependency_overrides.pop(access.current_scope, None)
    db.reset_connection()


REV = AccessScope("rev1", frozenset({DOC}), capabilities=REVIEWER)
REV2 = AccessScope("rev2", frozenset({DOC}), capabilities=REVIEWER)
MEM = AccessScope("mem1", frozenset({DOC}))
ADM = AccessScope("adm1", frozenset({DOC}), capabilities=frozenset({"admin"}))
BLIND = AccessScope("rev1", frozenset(), capabilities=REVIEWER)  # a reviewer who may not read the source


def as_(scope: AccessScope) -> TestClient:
    app.dependency_overrides[access.current_scope] = lambda: scope
    return TestClient(app)


def waiting(n: int = 0, *, owner: str = "rev1", assignee: str | None = "mem1", model: str | None = None,
            unresolved: list[str] | None = None, answer: str = ANSWER) -> dict:  # fmt: skip
    """An invented query with one kept, current source and a reply waiting for approval."""
    item, _ = tq.import_message({**envelope(f"msg-{owner}-{n}"), "provider_thread_id": f"thread-{owner}-{n}",
                                 "subject": f"TQ-9{n:04d} Invented valve query"}, owner)  # fmt: skip
    if assignee:
        with db.connect() as conn:
            conn.execute("UPDATE technical_queries SET assignee_user_id=? WHERE id=?", (assignee, item["id"]))
    added = tq.add_evidence(item["id"], DOC, "The design pressure limit is 12 bar.", 1, 1, None, frozenset({DOC}), owner, False, False, owner)
    evidence_id = added["evidence"][-1]["id"]
    tq.update_evidence(item["id"], evidence_id, "verified", "current", None, owner, owner, False, False, reviewer=True)
    cites = [{"evidence_id": evidence_id, "label": "S1", "document_id": DOC, "page": 1, "exact_quote": "The design pressure limit is 12 bar."}]
    drafted = tq.add_draft(item["id"], answer, [], unresolved or [], owner, owner, False, False, citations=cites, model=model)
    assert drafted["status"] == "awaiting_review"
    return drafted


def latest_id(item: dict) -> str:
    return item["drafts"][-1]["id"]


def rows(query_id: str | None = None, kind: str | None = None) -> list[dict]:
    with db.connect() as conn:
        sql, args = "SELECT * FROM query_approvals WHERE 1=1", []
        if query_id:
            sql, args = sql + " AND query_id=?", [*args, query_id]
        if kind:
            sql, args = sql + " AND kind=?", [*args, kind]
        return [dict(r) for r in conn.execute(sql + " ORDER BY created_at, rowid", args)]


def status(query_id: str) -> str:
    with db.connect() as conn:
        return conn.execute("SELECT status FROM technical_queries WHERE id=?", (query_id,)).fetchone()["status"]


def set_mode(mode: str) -> None:
    r = as_(ADM).put("/api/technical-query-approval/mode", json={"mode": mode})
    assert r.status_code == 200, r.text


def word_xml(content: bytes, part: str = "word/document.xml") -> str:
    with ZipFile(io.BytesIO(content)) as z:
        return z.read(part).decode()


def approve_one(item: dict, scope: AccessScope = REV):
    return as_(scope).post(f"/api/technical-queries/{item['id']}/decisions", json={"decision": "approve", "draft_id": latest_id(item)})


# ---------------------------------------------------------------- the way back and Individual (today)


def test_switch_off_is_individual_only_and_every_new_write_refuses(monkeypatch):
    monkeypatch.setattr(settings, "tq_approval_modes_enabled", False)
    item = waiting()
    got = as_(ADM).get("/api/technical-query-approval/mode").json()
    assert got["enabled"] is False and got["mode"] == "individual" and got["can_change"] is False
    assert as_(ADM).put("/api/technical-query-approval/mode", json={"mode": "bulk"}).status_code == 409
    bulk = as_(REV).post("/api/technical-query-approval/bulk", json={"items": [{"query_id": item["id"], "draft_id": latest_id(item)}]})
    assert bulk.status_code == 409 and approval.OFF_WORDS in bulk.text
    assert as_(REV).post(f"/api/technical-query-approval/{item['id']}/release.docx").status_code == 409
    assert as_(MEM).post(f"/api/technical-query-approval/{item['id']}/check", json={"draft_id": latest_id(item)}).status_code == 409
    assert status(item["id"]) == "awaiting_review" and rows() == []
    # the individual approval works as before, and now leaves its own audit row
    assert approve_one(item).json()["status"] == "approved"
    [row] = rows(item["id"])
    assert (row["kind"], row["mode"], row["actor_user_id"], row["draft_version"]) == ("approved", "individual", "rev1", 1)
    assert row["answer_sha256"] == approval.sha(ANSWER)


def test_individual_mode_files_and_answers_are_the_same_as_with_the_switch_off(monkeypatch):
    """Individual (the default) changes nothing a person sees: the same item, the same team copy and the same approved letter."""
    seen = {}
    for on in (False, True):
        monkeypatch.setattr(settings, "tq_approval_modes_enabled", on)
        item = waiting(1 if on else 2)
        team = as_(REV).get(f"/api/technical-queries/{item['id']}/response.docx")
        decided = approve_one(item).json()
        letter = as_(REV).get(f"/api/technical-queries/{item['id']}/response.docx")
        strip = lambda x: x.replace(item["id"], "ID").replace("TQ-90001", "N").replace("TQ-90002", "N")  # noqa: E731
        seen[on] = (strip(word_xml(team.content)), strip(word_xml(letter.content)), sorted(decided), decided["status"])
    assert seen[False] == seen[True]
    assert approval.DRAFT_LINE not in seen[True][0] + seen[True][1]


def test_individual_mode_refuses_bulk_and_release():
    item = waiting()
    assert as_(REV).get("/api/technical-query-approval/mode").json()["mode"] == "individual"
    r = as_(REV).post("/api/technical-query-approval/bulk", json={"items": [{"query_id": item["id"], "draft_id": latest_id(item)}]})
    assert r.status_code == 409 and approval.NOT_IN_MODE["bulk"] in r.text
    r = as_(REV).post(f"/api/technical-query-approval/{item['id']}/release.docx")
    assert r.status_code == 409 and approval.NOT_IN_MODE["optional"] in r.text
    assert status(item["id"]) == "awaiting_review" and rows() == []


# ---------------------------------------------------------------- the mode setting


def test_mode_change_is_admin_only_audited_and_never_touches_an_approval():
    approved = waiting(1)
    approve_one(approved)
    open_one = waiting(2)
    before = (rows(), status(approved["id"]), status(open_one["id"]))
    for who in (REV, MEM, AccessScope(None, frozenset(), unrestricted=True)):  # a reviewer, a member, the unnamed dev scope
        assert as_(who).put("/api/technical-query-approval/mode", json={"mode": "bulk"}).status_code == 403
    for mode in ("bulk", "optional", "individual", "optional"):
        set_mode(mode)
    assert as_(ADM).put("/api/technical-query-approval/mode", json={"mode": "automatic"}).status_code == 422
    with db.connect() as conn:
        changes = [(r["from_mode"], r["to_mode"], r["actor_user_id"]) for r in conn.execute(
            "SELECT * FROM query_approval_mode_changes ORDER BY created_at, rowid")]  # fmt: skip
        audit = conn.execute("SELECT COUNT(*) FROM audit_events WHERE action='technical_query_approval_mode_changed'").fetchone()[0]
    assert changes == [("individual", "bulk", "adm1"), ("bulk", "optional", "adm1"), ("optional", "individual", "adm1"),
                       ("individual", "optional", "adm1")]  # fmt: skip
    assert audit == 4
    got = as_(MEM).get("/api/technical-query-approval/mode").json()
    assert got["mode"] == "optional" and got["changed_by"] == "Ada Admin" and got["changed_at"] and got["can_change"] is False
    assert (rows(), status(approved["id"]), status(open_one["id"])) == before  # nothing approved, nothing withdrawn


# ---------------------------------------------------------------- Bulk


def test_bulk_approves_n_replies_with_n_audit_rows_of_one_batch():
    set_mode("bulk")
    items = [waiting(n) for n in range(3)]
    r = as_(REV).post("/api/technical-query-approval/bulk", json={"items": [{"query_id": i["id"], "draft_id": latest_id(i)} for i in items]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["approved"] == 3 and out["left_out"] == out["refused"] == out["failed"] == out["may_not_open"] == 0
    assert [x["outcome"] for x in out["rows"]] == ["approved"] * 3
    made = rows(kind="approved")
    assert len(made) == 3 and {m["query_id"] for m in made} == {i["id"] for i in items}
    assert {m["batch_id"] for m in made} == {out["batch_id"]} and {m["mode"] for m in made} == {"bulk"}
    assert all(m["answer_sha256"] == approval.sha(ANSWER) and m["actor_user_id"] == "rev1" for m in made)
    assert all(status(i["id"]) == "approved" for i in items)
    with db.connect() as conn:  # the same decision rows as approving each one on its own page
        assert conn.execute("SELECT COUNT(*) FROM query_decisions WHERE decision='approve'").fetchone()[0] == 3


def test_outside_bulk_mode_no_waiting_query_is_opened(monkeypatch):
    item = waiting(1)
    from app.api import technical_query_approval as routes

    real, opened = routes._open, []
    monkeypatch.setattr(routes, "_open", lambda q, scope: opened.append(q) or real(q, scope))
    for mode in approval.MODES:
        set_mode(mode)
        opened.clear()
        out = as_(REV).get("/api/technical-query-approval/waiting").json()
        assert out["mode"] == mode and (opened, len(out["rows"])) == (([item["id"]], 1) if mode == approval.BULK else ([], 0))


def test_bulk_leaves_out_rows_with_warnings_unless_asked():
    set_mode("bulk")
    plain = waiting(1)
    warned = waiting(2, model="local-model-invented")  # the Claude app was not used for this reply
    body = {"items": [{"query_id": i["id"], "draft_id": latest_id(i)} for i in (plain, warned)]}
    out = as_(REV).post("/api/technical-query-approval/bulk", json=body).json()
    assert [(x["query_id"], x["outcome"]) for x in out["rows"]] == [(plain["id"], "approved"), (warned["id"], "left_out")]
    assert "Claude app was not used" in out["rows"][1]["reason"]
    assert status(warned["id"]) == "awaiting_review" and rows(warned["id"]) == []
    listed = as_(REV).get("/api/technical-query-approval/waiting").json()["rows"]
    assert [x["query_id"] for x in listed] == [warned["id"]] and listed[0]["warnings"]
    out = as_(REV).post("/api/technical-query-approval/bulk", json={**body, "include_warnings": True}).json()
    assert [(x["query_id"], x["outcome"]) for x in out["rows"]] == [(plain["id"], "refused"), (warned["id"], "approved")]
    assert status(warned["id"]) == "approved" and len(rows(warned["id"], "approved")) == 1


def test_bulk_counts_never_names_a_query_the_person_may_not_open():
    set_mode("bulk")
    mine = waiting(1)
    theirs = waiting(2, owner="other", assignee=None)  # not the reviewer's query
    hidden_source = waiting(3)
    with db.connect() as conn:  # this one rests on a source the reviewer below may not read
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES "
                     "('lib-closed','closed.pdf',?,1,'closed.pdf','ready','2026-01-01T00:00:00Z')", ("cd" * 32,))  # fmt: skip
        conn.execute("UPDATE query_evidence SET document_id='lib-closed' WHERE query_id=?", (hidden_source["id"],))
    body = {"items": [{"query_id": i["id"], "draft_id": latest_id(i)} for i in (mine, theirs, hidden_source)]}
    r = as_(REV).post("/api/technical-query-approval/bulk", json=body)
    out = r.json()
    assert out["approved"] == 1 and out["may_not_open"] == 2
    assert theirs["id"] not in r.text and hidden_source["id"] not in r.text and "TQ-90002" not in r.text and "TQ-90003" not in r.text
    assert status(theirs["id"]) == status(hidden_source["id"]) == "awaiting_review"
    waiting_list = as_(REV).get("/api/technical-query-approval/waiting")
    assert hidden_source["id"] not in waiting_list.text and waiting_list.json()["not_shown"] == 1


def test_bulk_cap_and_partial_failure_report_exactly_what_happened():
    set_mode("bulk")
    too_many = [{"query_id": f"q-{n}", "draft_id": "d"} for n in range(approval.BULK_CAP + 1)]
    r = as_(REV).post("/api/technical-query-approval/bulk", json={"items": too_many})
    assert r.status_code == 409 and str(approval.BULK_CAP) in r.text
    good, stale, unsure = waiting(1), waiting(2), waiting(3)
    with db.connect() as conn:  # a source of this one is not yet decided by a reviewer
        conn.execute("UPDATE query_evidence SET evidence_state='needs_review' WHERE query_id=?", (unsure["id"],))
    body = {"items": [{"query_id": good["id"], "draft_id": latest_id(good)}, {"query_id": stale["id"], "draft_id": "an-older-draft"},
                      {"query_id": unsure["id"], "draft_id": latest_id(unsure)}]}  # fmt: skip
    out = as_(REV).post("/api/technical-query-approval/bulk", json=body).json()
    assert [(x["query_id"], x["outcome"]) for x in out["rows"]] == [
        (good["id"], "approved"), (stale["id"], "refused"), (unsure["id"], "refused")]
    assert "latest draft" in out["rows"][1]["reason"] and "reviewer" in out["rows"][2]["reason"]
    assert [r["query_id"] for r in rows(kind="approved")] == [good["id"]]


def test_bulk_by_a_person_without_the_reviewer_role_records_checked_never_approved():
    set_mode("bulk")
    item = waiting(1)
    out = as_(MEM).post("/api/technical-query-approval/bulk", json={"items": [{"query_id": item["id"], "draft_id": latest_id(item)}]}).json()
    assert out["approved"] == 0 and out["checked"] == 1 and "not approved by COMPANY" in out["rows"][0]["reason"]
    assert status(item["id"]) == "awaiting_review"
    [row] = rows(item["id"])
    assert row["kind"] == "checked" and row["actor_role"] == approval.ROLE_MEMBER and row["batch_id"] == out["batch_id"]
    page = as_(MEM).get(f"/api/technical-query-approval/{item['id']}").json()
    assert page["state"] == "draft" and "Approved" not in page["words"] and page["checks"][0]["by"] == "Mo Member"
    # an administrator is not a Query reviewer either
    out = as_(ADM).post("/api/technical-query-approval/bulk", json={"items": [{"query_id": item["id"], "draft_id": latest_id(item)}]}).json()
    assert out["checked"] == 1 and status(item["id"]) == "awaiting_review"
    assert rows(item["id"])[-1]["actor_role"] == approval.ROLE_ADMIN


def test_marking_checked_on_the_page_is_recorded_by_role_in_every_mode():
    item = waiting(1)
    for mode in ("individual", "bulk", "optional"):
        set_mode(mode)
        r = as_(MEM).post(f"/api/technical-query-approval/{item['id']}/check", json={"draft_id": latest_id(item)})
        assert r.status_code == 200 and r.json()["state"] == "draft"
    assert [(x["kind"], x["mode"]) for x in rows(item["id"])] == [("checked", m) for m in ("individual", "bulk", "optional")]
    assert status(item["id"]) == "awaiting_review"
    assert as_(MEM).post(f"/api/technical-query-approval/{item['id']}/check", json={"draft_id": "old"}).status_code == 409


# ---------------------------------------------------------------- Optional


def test_optional_release_marks_the_file_a_draft_and_audits_each_file():
    set_mode("optional")
    item = waiting(1, model="claude-opus (through MCP)")
    for _ in range(2):
        r = as_(MEM).post(f"/api/technical-query-approval/{item['id']}/release.docx")
        assert r.status_code == 200, r.text
    body = word_xml(r.content)
    import re

    texts = re.findall(r"<w:t[^>]*>([^<]*)</w:t>", body)
    assert texts[0] == "DRAFT: not approved by COMPANY. AI, to be checked."  # the very first line of the file, before the title
    assert texts[1].startswith(approval.DRAFT_LINE)  # and the title
    assert approval.DRAFT_LINE in word_xml(r.content, "word/header1.xml") and approval.DRAFT_LINE in word_xml(r.content, "word/footer1.xml")
    assert "Team note" not in body and "Evidence for each sentence" not in body
    assert status(item["id"]) == "awaiting_review"
    released = rows(item["id"], "released_without_approval")
    assert len(released) == 2 and all(x["answer_sha256"] == approval.sha(ANSWER) and x["actor_user_id"] == "mem1" for x in released)
    page = as_(MEM).get(f"/api/technical-query-approval/{item['id']}").json()
    assert page["state"] == "draft" and page["words"] == "Draft (not approved by COMPANY)." and page["released_without_approval"] == 2
    assert page["ai_written"] is True
    # a real approval removes the line: the normal approved letter; the draft download is no longer offered
    assert approve_one(item).json()["status"] == "approved"
    letter = as_(REV).get(f"/api/technical-queries/{item['id']}/response.docx")
    assert approval.DRAFT_LINE not in word_xml(letter.content) and "DRAFT" not in word_xml(letter.content, "word/header1.xml")
    assert as_(MEM).post(f"/api/technical-query-approval/{item['id']}/release.docx").status_code == 409
    assert as_(REV).get(f"/api/technical-query-approval/{item['id']}").json()["words"].startswith("Approved by COMPANY: Rita Reviewer")


def test_optional_release_still_refuses_a_reply_that_fails_its_own_checks():
    set_mode("optional")
    item = waiting(1)
    with db.connect() as conn:
        conn.execute("UPDATE query_evidence SET evidence_state='needs_review' WHERE query_id=?", (item["id"],))
    r = as_(MEM).post(f"/api/technical-query-approval/{item['id']}/release.docx")
    assert r.status_code == 409 and rows(item["id"]) == []


def test_optional_release_is_refused_while_a_hold_or_label_stands():
    """A reply that still carries a "to be checked" label is never released as a clean letter: the release asks
    `technical_query_auto.letter_may_be_released`, writes no audit row and no file, and the page does not offer it."""
    set_mode("optional")
    item = waiting(1, answer=ANSWER + " The seat is soft (not confirmed in the sources - to be checked).",
                   model="claude-opus (through MCP)")  # fmt: skip
    r = as_(MEM).post(f"/api/technical-query-approval/{item['id']}/release.docx")
    assert r.status_code == 409 and rows(item["id"]) == []
    assert not list((settings.data_dir / "query_responses").glob("*draft-not-approved*"))
    assert as_(MEM).get(f"/api/technical-query-approval/{item['id']}").json()["can_release"] is False


def test_optional_release_asks_the_one_release_check_itself(monkeypatch):
    """Planted fault: even when every approval check passes, a False from `letter_may_be_released` refuses the release (the route
    calls the one check, it does not rely on the approval checks happening to agree)."""
    from app import technical_query_auto

    set_mode("optional")
    item = waiting(1)
    monkeypatch.setattr(technical_query_auto, "letter_may_be_released", lambda query: False)
    r = as_(MEM).post(f"/api/technical-query-approval/{item['id']}/release.docx")
    assert r.status_code == 409 and approval.HELD_WORDS in r.text and rows(item["id"]) == []
    assert as_(MEM).get(f"/api/technical-query-approval/{item['id']}").json()["can_release"] is False


def test_optional_release_is_refused_to_a_person_who_may_not_open_the_query():
    set_mode("optional")
    item = waiting(1)
    assert as_(BLIND).post(f"/api/technical-query-approval/{item['id']}/release.docx").status_code == 404
    stranger = AccessScope("other", frozenset({DOC}))
    assert as_(stranger).post(f"/api/technical-query-approval/{item['id']}/release.docx").status_code == 404
    assert rows(item["id"]) == []


# ---------------------------------------------------------------- in every mode


def test_the_sources_are_kept_or_left_out_together_or_not_at_all():
    """One request for all sources before an approval (74 single requests took a minute, 25 Dec 2026), under the same rights and locks."""
    item = waiting(1)
    first = item["evidence"][0]["id"]
    added = tq.add_evidence(item["id"], DOC, "The design pressure limit is 12 bar", 1, 1, None, frozenset({DOC}), "rev1", False, False, "rev1")
    second = next(e["id"] for e in added["evidence"] if e["id"] != first)
    url = f"/api/technical-queries/{item['id']}/evidence"
    before = {e["id"]: e["evidence_state"] for e in tq.get(item["id"], "rev1", False, False)["evidence"]}

    def ask(*pairs, scope=REV):
        return as_(scope).patch(url, json={"decisions": [{"evidence_id": i, "evidence_state": s, "supersession_state": "current"} for i, s in pairs]})

    states = lambda: {e["id"]: e["evidence_state"] for e in tq.get(item["id"], "rev1", False, False)["evidence"]}  # noqa: E731
    other = waiting(2)["evidence"][0]["id"]
    assert ask((first, "rejected"), (other, "verified")).status_code == 404 and states() == before  # a source of another query: nothing is saved
    assert ask((first, "rejected"), (second, "approved")).status_code == 422 and states() == before
    assert ask((second, "verified"), scope=MEM).status_code == 403 and states() == before
    assert as_(REV).patch(url, json={"decisions": []}).status_code == 422
    assert ask((first, "verified"), (second, "rejected")).status_code == 200
    assert states() == {first: "verified", second: "rejected"}
    with db.connect() as conn:
        told = [r["detail"] for r in conn.execute("SELECT * FROM query_events WHERE query_id=? AND event='evidence_classified' ORDER BY rowid", (item["id"],))]
    assert len([t for t in told if second in t]) == 1  # each source has its own line in the history
    assert approve_one(item).json()["status"] == "approved"
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='sent' WHERE id=?", (item["id"],))
    assert ask((first, "rejected")).status_code == 409 and states()[first] == "verified"


@pytest.mark.parametrize("mode", ["individual", "bulk", "optional"])
def test_changing_the_reply_after_approval_withdraws_it(mode):
    set_mode(mode)
    item = waiting(1)
    approved = approve_one(item).json()
    assert approved["status"] == "approved"
    evidence_id = approved["evidence"][0]["id"]
    r = as_(REV).patch(f"/api/technical-queries/{item['id']}/evidence/{evidence_id}",
                       json={"evidence_state": "verified", "supersession_state": "superseded"})  # fmt: skip
    assert r.status_code == 200 and r.json()["status"] == "changes_requested"
    assert [x["kind"] for x in rows(item["id"])] == ["approved", "approval_withdrawn"]
    page = as_(REV).get(f"/api/technical-query-approval/{item['id']}").json()
    assert page["state"] == "draft" and "Approved" not in page["words"]
    team = word_xml(as_(REV).get(f"/api/technical-queries/{item['id']}/response.docx").content)
    assert "DRAFT - AI, to be checked" in team
    # a new reply may be written now; it waits for its own approval (the old approval row names the old version only)
    revised = tq.add_draft(item["id"], ANSWER + " Revised.", [], [], "rev1", "rev1", False, False,
                           citations=json.loads(approved["drafts"][-1]["citations_json"]))  # fmt: skip
    assert revised["status"] == "awaiting_review"
    assert rows(item["id"], "approved")[0]["draft_id"] != latest_id(revised)


def test_words_changed_in_place_after_approval_are_never_shown_as_approved_by_company():
    """No route edits an approved reply's words; if they change anyway (a repair by hand), the page does not call them approved."""
    item = waiting(1)
    approve_one(item)
    with db.connect() as conn:
        conn.execute("UPDATE query_drafts SET answer=? WHERE id=?", (ANSWER + " Changed.", latest_id(item)))
    page = as_(REV).get(f"/api/technical-query-approval/{item['id']}").json()
    assert page["state"] == "changed_since_approval" and "not approved by COMPANY" in page["words"]


def test_two_people_approving_the_same_reply_at_once_make_one_approval(monkeypatch):
    item = waiting(1)
    gate = threading.Barrier(2, timeout=10)
    real = tq._approval_checks

    def both_pass_the_checks_first(current, latest):
        real(current, latest)
        gate.wait()  # both readers have seen "awaiting_review" before either writes

    monkeypatch.setattr(tq, "_approval_checks", both_pass_the_checks_first)
    results: list[str] = []

    def approve(user):
        try:
            tq.decide(item["id"], "approve", user, None, latest_id(item), user, True, False, reviewer=True)
            results.append("approved")
        except ValueError as exc:
            results.append(str(exc))
        finally:
            db.reset_connection()

    threads = [threading.Thread(target=approve, args=(u,)) for u in ("rev1", "rev2")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert sorted(results) == sorted(["approved", "this reply changed or was decided by someone else a moment ago; open it again"])
    assert len(rows(item["id"], "approved")) == 1
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM query_decisions WHERE query_id=? AND decision='approve'", (item["id"],)).fetchone()[0] == 1


def test_a_hostile_client_cannot_approve_or_change_the_mode():
    set_mode("bulk")
    item = waiting(1)
    one = {"query_id": item["id"], "draft_id": latest_id(item)}
    assert as_(REV).post("/api/technical-query-approval/bulk", json={"items": [one], "approved": True}).status_code == 422
    assert as_(REV).post("/api/technical-query-approval/bulk", json={"items": [{**one, "status": "approved"}]}).status_code == 422
    assert as_(MEM).post(f"/api/technical-queries/{item['id']}/decisions",
                         json={"decision": "approve", "draft_id": latest_id(item), "approved": True}).status_code == 403  # fmt: skip
    as_(MEM).post(f"/api/technical-queries/{item['id']}/triage", json={"priority": "high", "status": "approved"})
    assert as_(MEM).put("/api/technical-query-approval/mode", json={"mode": "optional"}).status_code == 403
    assert as_(ADM).put("/api/technical-query-approval/mode", json={"mode": "optional", "approve_all": True}).status_code == 422
    assert as_(MEM).post(f"/api/technical-query-approval/{item['id']}/check", json={"draft_id": latest_id(item), "kind": "approved"}).status_code == 422
    assert status(item["id"]) == "awaiting_review" and rows(item["id"]) == []
    assert as_(MEM).get("/api/technical-query-approval/mode").json()["mode"] == "bulk"


# ---------------------------------------------------------------- the whole-state invariant


APPROVED_STATES = {"approved", "sent", "awaiting_confirmation", "resolved"}


def _scan(value, found: list) -> None:
    if isinstance(value, dict):
        if value.get("status") in APPROVED_STATES and value.get("id"):
            found.append(value["id"])
        for v in value.values():
            _scan(v, found)
    elif isinstance(value, list):
        for v in value:
            _scan(v, found)


def test_approved_never_appears_without_a_persons_approval_row_on_any_route():
    """After every mode's acts (individual and bulk approvals, checks by people without the role, releases without approval, a
    withdrawal), every route that shows queries is scanned: a query shown as approved has a Query reviewer's approval row for the
    version it shows, and a page says "Approved by COMPANY" only then."""
    individual, bulk_a, bulk_b, checked, released, withdrawn = (waiting(n) for n in range(6))
    approve_one(individual)
    approve_one(withdrawn)
    evidence_id = tq.get(withdrawn["id"], None, True, False)["evidence"][0]["id"]
    as_(REV).patch(f"/api/technical-queries/{withdrawn['id']}/evidence/{evidence_id}",
                   json={"evidence_state": "verified", "supersession_state": "superseded"})  # fmt: skip
    set_mode("bulk")
    as_(REV).post("/api/technical-query-approval/bulk", json={"items": [{"query_id": i["id"], "draft_id": latest_id(i)} for i in (bulk_a, bulk_b)]})
    as_(MEM).post("/api/technical-query-approval/bulk", json={"items": [{"query_id": checked["id"], "draft_id": latest_id(checked)}]})
    waiting_list = as_(ADM).get("/api/technical-query-approval/waiting").json()  # read in Bulk mode: in the others it is empty
    assert waiting_list["rows"]
    set_mode("optional")
    as_(MEM).post(f"/api/technical-query-approval/{released['id']}/release.docx")
    set_mode("individual")
    client = as_(ADM)
    outputs = [client.get("/api/technical-queries").json(), waiting_list]
    every = [individual, bulk_a, bulk_b, checked, released, withdrawn]
    outputs += [client.get(f"/api/technical-queries/{i['id']}").json() for i in every]
    pages = {i["id"]: client.get(f"/api/technical-query-approval/{i['id']}").json() for i in every}
    shown: list[str] = []
    _scan(outputs, shown)
    assert set(shown) == {individual["id"], bulk_a["id"], bulk_b["id"]}
    for query_id in set(shown):
        item = tq.get(query_id, None, True, False)
        latest = item["drafts"][-1]
        assert [r for r in rows(query_id, "approved") if r["draft_id"] == latest["id"] and r["answer_sha256"] == approval.sha(latest["answer"])
                and r["actor_role"] == approval.ROLE_REVIEWER]  # fmt: skip
    for query_id, page in pages.items():
        assert ("Approved by COMPANY" in page["words"]) == (query_id in shown)
    with db.connect() as conn:  # and nothing else in the database reads approved
        held = {r["id"] for r in conn.execute("SELECT id FROM technical_queries WHERE status IN ('approved','sent','awaiting_confirmation','resolved')")}
    assert held == set(shown)


def test_no_code_path_sets_approved_except_a_persons_decision():
    """Source guard: the only writes of an approved status are `decide` (a reviewer's act, with its audit row) and the send
    reconciliation (only after an uncertain send, which no code can make: sending is off)."""
    import re
    from pathlib import Path

    root = Path(tq.__file__).parent
    found = []
    for path in sorted(root.rglob("*.py")):
        text = path.read_text()
        for m in re.finditer(r"UPDATE technical_queries SET status\s*=\s*(\?|'[a-z_]+')", text):
            if m.group(1) == "?":
                start = text.rfind("\ndef ", 0, m.start())
                found.append((path.name, text[start + 5: text.index("(", start)]))
            else:
                assert m.group(1) != "'approved'", path.name
    # #2329's redraft run puts a query it took back to its earlier state, only out of 'drafting' and only a state read from a query
    # that was eligible (drafting / awaiting_review / changes_requested, never approved or closed): pinned below
    assert sorted(set(found)) == [("technical_queries.py", "decide"), ("technical_queries.py", "reconcile_send"),
                                  ("technical_query_redraft.py", "_put_back")]  # fmt: skip
    redraft = (root / "technical_query_redraft.py").read_text()
    assert "status IN ('drafting','awaiting_review','changes_requested')" in redraft
    assert "x.decision IN ('approve','close')" in redraft
    assert "WHERE id=? AND status='drafting'\", (prev_status, query_id)" in redraft


def _dump() -> list[str]:
    with db.connect() as conn:
        return list(conn.iterdump())


def test_reading_the_approval_routes_writes_nothing():
    """The GET routes only read (the release is a POST: it records each file produced)."""
    for mode in ("bulk", "optional"):
        set_mode(mode)
        item = waiting(1 if mode == "bulk" else 2, model="local-model-invented")
        before = _dump()
        for who in (REV, MEM, ADM):
            client = as_(who)
            assert client.get("/api/technical-query-approval/mode").status_code == 200
            assert client.get("/api/technical-query-approval/waiting").status_code == 200
            assert client.get(f"/api/technical-query-approval/{item['id']}").status_code == 200
        assert _dump() == before


def test_an_approval_of_a_version_replaced_in_the_meantime_is_refused(monkeypatch):
    """A reply typed while a reviewer approves the older one: the approval names a version that is no longer the latest, so it is
    refused and nothing is written."""
    item = waiting(1)
    real = tq._approval_checks

    def a_new_version_arrives(current, latest):
        real(current, latest)
        tq.add_draft(item["id"], ANSWER + " Typed again.", [], [], "rev1", "rev1", False, False,
                     citations=json.loads(latest["citations_json"]))  # fmt: skip

    monkeypatch.setattr(tq, "_approval_checks", a_new_version_arrives)
    with pytest.raises(ValueError, match="decided by someone else"):
        tq.decide(item["id"], "approve", "rev1", None, latest_id(item), "rev1", True, False, reviewer=True)
    assert status(item["id"]) == "awaiting_review" and rows(item["id"]) == []


# ---------------------------------------------------------------- the one approval truth, the reply email, no approval without the role


def test_the_page_follows_the_one_approval_check_and_never_widens_it():
    """`summary` reads `technical_query_return.is_approved_version` (the check the reply files and the reply email use) and only
    narrows it: a query closed with no approval of its latest version is never "Approved by COMPANY", whatever its status."""
    from app.technical_query_return import is_approved_version

    closed = waiting(1)
    with db.connect() as conn:  # closed by an answered mail: an approved-family status with no approving decision
        conn.execute("UPDATE technical_queries SET status='resolved' WHERE id=?", (closed["id"],))
    item = tq.get(closed["id"], None, True, False)
    assert not is_approved_version(item)
    page = as_(REV).get(f"/api/technical-query-approval/{closed['id']}").json()
    assert page["state"] == "not_approved" and "not approved by COMPANY" in page["words"] and "Approved by" not in page["words"]
    approved = waiting(2)
    approve_one(approved)
    assert is_approved_version(tq.get(approved["id"], None, True, False))
    assert as_(REV).get(f"/api/technical-query-approval/{approved['id']}").json()["state"] == "approved"


def test_an_approval_row_without_the_reviewer_role_never_reads_approved():
    """Even a stored approval row is not enough: it must be a Query reviewer's, for this version, with the same sha256."""
    item = waiting(1)
    approve_one(item)
    with db.connect() as conn:
        conn.execute("UPDATE query_approvals SET actor_role=? WHERE query_id=?", (approval.ROLE_MEMBER, item["id"]))
    page = as_(REV).get(f"/api/technical-query-approval/{item['id']}").json()
    assert page["state"] != "approved" and "Approved by COMPANY" not in page["words"]


def test_only_a_query_reviewer_approves_in_every_mode():
    """The individual Approve keeps refusing a person without the role (403) in every mode, an administrator included; nothing reads
    approved."""
    for n, mode in enumerate(("individual", "bulk", "optional")):
        set_mode(mode)
        item = waiting(n)
        for who in (MEM, ADM):
            assert approve_one(item, who).status_code == 403
        assert status(item["id"]) == "awaiting_review" and rows(item["id"], "approved") == []
        page = as_(MEM).get(f"/api/technical-query-approval/{item['id']}").json()
        assert page["state"] == "draft" and page["can_approve"] is False


@pytest.mark.parametrize("mode", ["individual", "bulk", "optional"])
def test_the_reply_email_file_is_refused_until_a_query_reviewer_approves_in_every_mode(monkeypatch, mode):
    """Optional mode never makes a reply email: the .eml route keeps refusing unless `is_approved_version` (after a draft download
    released without approval too)."""
    from app import technical_query_eml as E

    monkeypatch.setattr(settings, "tq_eml_export_enabled", True)
    set_mode(mode)
    item = waiting(1)
    if mode == "optional":
        assert as_(MEM).post(f"/api/technical-query-approval/{item['id']}/release.docx").status_code == 200
    for who in (REV, MEM):
        r = as_(who).get(f"/api/technical-queries/{item['id']}/reply-email.eml")
        assert r.status_code == 409 and E.NOT_APPROVED_WORDS in r.text
        shown = as_(who).get(f"/api/technical-queries/{item['id']}/returned-document").json()
        assert shown["approved"] is False and shown["email_ready"] is False
    assert status(item["id"]) == "awaiting_review" and rows(item["id"], "approved") == []


# ---------------------------------------------------------------- review A of #2328 (ccc63211): M1, M2, S1-S4


def _hidden_coverage(query_id: str) -> None:
    """A looked-up line resting on a document only some people may open (invented book and clause)."""
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES "
                     "('lib-closed','closed-invented.pdf',?,1,'closed-invented.pdf','ready','2026-01-01T00:00:00Z')", ("cd" * 32,))  # fmt: skip
        coverage = {"line": "Searched 3 documents. Looked up first, as the form cites them: BOOK-INVENTED-77 clause 9.9.",
                    "cited_first": ["BOOK-INVENTED-77 clause 9.9"], "cited_first_docs": [["lib-closed"]]}  # fmt: skip
        conn.execute("UPDATE technical_queries SET evidence_coverage=? WHERE id=?", (json.dumps(coverage), query_id))


def test_m1_the_optional_draft_carries_only_this_viewers_looked_up_lines_and_each_viewer_has_their_own_file():
    set_mode("optional")
    item = waiting(1)
    _hidden_coverage(item["id"])
    narrow = AccessScope("mem1", frozenset({DOC}))
    wide = AccessScope("rev1", frozenset({DOC, "lib-closed"}), capabilities=REVIEWER)
    team = word_xml(as_(narrow).get(f"/api/technical-queries/{item['id']}/response.docx").content)
    assert "BOOK-INVENTED-77" not in team  # the team copy already leaves it out for this viewer
    narrow_file = as_(narrow).post(f"/api/technical-query-approval/{item['id']}/release.docx")
    assert narrow_file.status_code == 200, narrow_file.text
    assert "BOOK-INVENTED-77" not in word_xml(narrow_file.content)
    wide_file = as_(wide).post(f"/api/technical-query-approval/{item['id']}/release.docx")
    assert wide_file.status_code == 200 and "BOOK-INVENTED-77" in word_xml(wide_file.content)
    made = sorted(p.name for p in (settings.data_dir / "query_responses").glob(f"{item['id']}-*draft-not-approved.docx"))
    assert len(made) == 2  # one file per viewer, never one file two viewers write
    # and the narrow viewer's file, asked again after the wide one, still holds nothing of the closed book
    assert "BOOK-INVENTED-77" not in word_xml(as_(narrow).post(f"/api/technical-query-approval/{item['id']}/release.docx").content)


def test_m2_a_query_closed_without_an_approval_gets_the_team_copy_never_the_clean_letter():
    item = waiting(1, model="claude-opus (through MCP)")
    with db.connect() as conn:  # closed by an answered mail: no approving decision
        conn.execute("UPDATE technical_queries SET status='resolved' WHERE id=?", (item["id"],))
    body = word_xml(as_(REV).get(f"/api/technical-queries/{item['id']}/response.docx").content)
    assert "DRAFT" in body and "AI, to be checked" in body and "our response" not in body
    assert "DRAFT" in word_xml(as_(REV).get(f"/api/technical-queries/{item['id']}/response.docx").content, "word/header1.xml")
    # a real approval of that version gives the clean letter, as before
    other = waiting(2)
    approve_one(other)
    letter = word_xml(as_(REV).get(f"/api/technical-queries/{other['id']}/response.docx").content)
    assert "our response" in letter and "DRAFT" not in letter


def test_s1_with_sign_in_off_nothing_is_approved_or_checked_without_a_person():
    set_mode("bulk")
    item = waiting(1)
    dev = AccessScope(None, frozenset({DOC}), unrestricted=True)
    r = as_(dev).post("/api/technical-query-approval/bulk", json={"items": [{"query_id": item["id"], "draft_id": latest_id(item)}]})
    assert r.status_code == 403 and "Sign in first" in r.text
    r = as_(dev).post(f"/api/technical-query-approval/{item['id']}/check", json={"draft_id": latest_id(item)})
    assert r.status_code == 403
    assert status(item["id"]) == "awaiting_review" and rows(item["id"]) == []


def test_s2_an_approval_with_no_row_reads_approved_only_when_it_was_decided_before_recording_began():
    item = waiting(1)
    approve_one(item)
    with db.connect() as conn:
        conn.execute("DELETE FROM query_approvals WHERE query_id=?", (item["id"],))
    page = as_(REV).get(f"/api/technical-query-approval/{item['id']}").json()
    assert page["state"] == "approval_unrecorded" and "not approved by COMPANY" in page["words"]
    with db.connect() as conn:  # the same decision, made before versions were kept with approvals (an older approval)
        conn.execute("UPDATE query_decisions SET created_at='2020-01-01T00:00:00Z' WHERE query_id=?", (item["id"],))
    page = as_(REV).get(f"/api/technical-query-approval/{item['id']}").json()
    assert page["state"] == "approved_unrecorded" and "Approved by COMPANY" not in page["words"]


def test_s3_a_fault_on_one_bulk_row_is_reported_with_every_other_rows_result(monkeypatch):
    import sqlite3

    set_mode("bulk")
    first, second, third = waiting(1), waiting(2), waiting(3)
    real = tq.decide

    def busy_on_the_second(query_id, *args, **kwargs):
        if query_id == second["id"]:
            raise sqlite3.OperationalError("database is locked")
        return real(query_id, *args, **kwargs)

    monkeypatch.setattr(tq, "decide", busy_on_the_second)
    r = as_(REV).post("/api/technical-query-approval/bulk",
                      json={"items": [{"query_id": i["id"], "draft_id": latest_id(i)} for i in (first, second, third)]})  # fmt: skip
    assert r.status_code == 200, r.text
    out = r.json()
    assert [x["outcome"] for x in out["rows"]] == ["approved", "failed", "approved"]
    assert out["rows"][1]["reason"].startswith("This reply could not be approved") and "locked" not in out["rows"][1]["reason"]
    assert status(second["id"]) == "awaiting_review" and rows(second["id"]) == []


def test_s4_a_follow_up_mail_that_reopens_an_approved_reply_writes_approval_withdrawn():
    item = waiting(1)
    approve_one(item)
    tq.import_message({**envelope("msg-follow-up-1"), "provider_thread_id": "thread-rev1-1", "subject": "TQ-90001 Invented valve query"},
                      "rev1")  # fmt: skip
    assert status(item["id"]) == "triage"
    assert [x["kind"] for x in rows(item["id"])] == ["approved", "approval_withdrawn"]
    assert rows(item["id"], "approval_withdrawn")[0]["detail"] == "follow_up_received"
    # a follow-up on a reply never approved writes no withdrawal
    other = waiting(2)
    tq.import_message({**envelope("msg-follow-up-2"), "provider_thread_id": "thread-rev1-2", "subject": "TQ-90002 Invented valve query"},
                      "rev1")  # fmt: skip
    assert status(other["id"]) == "triage" and rows(other["id"]) == []


def test_an_approval_is_taken_back_to_correct_the_reply():
    item = waiting(77)
    assert approve_one(item).json()["status"] == "approved"
    url = f"/api/technical-queries/{item['id']}/decisions"
    assert as_(MEM).post(url, json={"decision": "request_changes", "draft_id": latest_id(item)}).status_code == 403
    assert as_(REV).post(url, json={"decision": "request_changes", "draft_id": latest_id(item), "comment": "From an old page."}).status_code == 409
    assert status(item["id"]) == "approved"
    back = as_(REV).post(url, json={"decision": "request_changes", "draft_id": latest_id(item)})
    assert back.status_code == 200 and back.json()["status"] == "awaiting_review"
    assert [r["kind"] for r in rows(item["id"])] == ["approved", "approval_withdrawn"]
    typed = tq.add_draft(item["id"], ANSWER + " Corrected.", [], [], "rev1", "rev1", False, False,
                         citations=json.loads(back.json()["drafts"][-1]["citations_json"]))  # fmt: skip
    assert typed["status"] == "awaiting_review" and latest_id(typed) != latest_id(item)
    assert approve_one(typed).json()["status"] == "approved"
