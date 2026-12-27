"""Corrected replies teach the writer, once their clause was looked at (`company_lessons`; owner, 27 Dec 2026). The AI is played by a function; all invented."""

from __future__ import annotations

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import access, claude_session, db
from app import company_lessons as L
from app import company_way_of_deciding as W
from app import technical_query_remark as remarks
from app.config import settings
from app.main import app
from tests.test_tq_direct import PLAN, TESTED, draft, letter, library, played, storage  # noqa: F401 - the fixtures

ASKS = "Which invented purple seal plan is needed for the pump?"
OURS = "**Company evaluation**\nPlan 52 is accepted for the pump [S1].\n\n**Notes for the engineer (not sent)**\n- A working note."
THEIRS = "**Company evaluation**\nPlan 53B is required for the pump [S1]."
LONG = "Plan 53B is required for the pump and the invented vendor confirms the pressure of the barrier fluid before the order is placed [S1]."
QUOTE = PLAN["quote"]
ALL = access.unrestricted_scope


@pytest.fixture(autouse=True)
def ready(storage, library, monkeypatch):  # noqa: F811 - the database and the papers first
    monkeypatch.setattr(settings, "company_lessons_enabled", True)
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", True)
    monkeypatch.setattr(L, "_running", set())
    (settings.data_dir / L.EXAM_FILE).write_text(json.dumps({"queries": ["CFC-77"], "letters": [8]}))
    (settings.data_dir / W.FILE_NAME).write_text(json.dumps({"decisions": []}))


def query(number="501", *, qid="q501", subject="Invented seal", drafts=((OURS, "Claude app claude-x"), (THEIRS, None)), remark=None, status="approved", approve=-1, cites=("spec",)):
    with db.connect() as conn:
        conn.execute("INSERT INTO technical_queries(id,subject,extracted_question,status,received_at,created_at,updated_at,ref_type,ref_number) VALUES (?,?,?,?,'x','x','x','CFC',?)", (qid, subject, ASKS, status, number))
        for n, (answer, model) in enumerate(drafts, 1):
            conn.execute("INSERT INTO query_drafts(id,query_id,version,answer,citations_json,model,created_at) VALUES (?,?,?,?,?,?,'x')",
                         (f"{qid}-{n}", qid, n, answer, json.dumps([{"document_id": d, "label": "S1"} for d in cites]), model))  # fmt: skip
        if remark:
            conn.execute("INSERT INTO query_events(query_id,event,detail,created_at) VALUES (?,?,?,'x')", (qid, remarks.EVENT, f"draft={qid}-1; {remark}"))
        conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,decision,created_at) VALUES (?,?,?,'approve','2031-01-01')", (f"{qid}-d", qid, f"{qid}-{len(drafts) + 1 + approve}"))
    return qid


def says(monkeypatch, carried="yes", quote=QUOTE, seen=None, ended=claude_session.FINISHED, wait=None, **more):
    def run(system, task, reader, **_k):
        if seen is not None:
            seen.append((system, task))
        if wait:
            wait.wait(10)
        text = json.dumps({"carried": carried, "why": "The invented plan stands there.", "clauses": [{"document_id": "spec", "page": 1, "clause": "7.2", "quote": quote}], **more})
        return claude_session.Answer(text=text, ended=ended, model="claude-x")

    monkeypatch.setattr(claude_session, "run", run)


def press(wish="use", qid="q501", version=2):
    L.change(L.QUERY, qid, version, wish, ALL())
    for t in threading.enumerate():
        if t.name == "company-lesson":
            t.join(10)
    return one()


def one():
    (found,) = L.shown(ALL())["lessons"]
    return found


def given(own="CFC-900", admin=True, may=lambda ids: ids):
    return W.examples(ASKS, own, admin=admin, may=may)


def test_a_corrected_reply_is_listed_with_both_texts_and_the_reason_and_teaches_nothing_yet():
    query(remark="The clause asks for 53B.")
    found = one()
    assert (found["name"], found["state"], found["reason"]) == ("CFC-501", L.WAITS, "The clause asks for 53B.")
    assert "Plan 52 is accepted" in found["ours"] and "Plan 53B is required" in found["theirs"]
    assert "[S1]" not in found["ours"] + found["theirs"] and "working note" not in found["ours"]
    assert given() == ("", frozenset())


def test_it_teaches_once_the_clause_carries_it_and_stops_when_it_is_taken_back(monkeypatch):
    query()
    seen: list = []
    says(monkeypatch, seen=seen)
    found = press()
    assert found["state"] == L.IN_USE and found["clauses"][0]["quote"].rstrip(".") == QUOTE.rstrip(".") and not found["settled"]
    assert "can be wrong" in seen[0][0] and "Plan 53B is required" in seen[0][1] and "Plan 52" not in seen[0][1]
    text, names = given()
    assert names == {"CFC-501"} and "Plan 53B is required" in text and QUOTE.rstrip(".") in text and "501" not in text and "Plan 52" not in text
    assert given(own="CFC-501")[1] == frozenset() and given(admin=False)[1] == frozenset()  # never to itself, never to another person's writer
    assert given(may=lambda ids: frozenset())[1] == frozenset() and given(may=None)[1] == frozenset()  # a paper behind it may not go out
    assert press("leave")["state"] == L.NOT_USED and given()[1] == frozenset()


@pytest.mark.parametrize(("more", "why"), [({"carried": "no"}, "invented plan"), ({"carried": "open"}, "invented plan"), ({"quote": "The flush plan shall be Plan 99 for every pump."}, "did not find the words"), ({"clauses": []}, "did not find the words"),
                                          ({"clauses": [{"document_id": "note", "page": 1, "quote": "barrier fluid drums are stored in shed 4"}]}, "did not find the words"),
                                          ({"clauses": [{"document_id": "spec", "page": 1, "quote": QUOTE}, {"document_id": "spec", "page": "1", "quote": QUOTE}]}, "did not find the words")])
def test_an_approved_answer_the_clause_does_not_carry_waits_for_a_person(monkeypatch, more, why):
    query()
    says(monkeypatch, **more)
    found = press()
    assert found["state"] == L.TO_CHECK and why in found["why"] and given()[1] == frozenset()
    with db.connect() as conn:
        assert conn.execute("SELECT status FROM technical_queries WHERE id='q501'").fetchone()[0] == "approved"  # the approval is not touched
    found = press("settle")
    assert found["state"] == L.IN_USE and found["settled"] and given()[1] == {"CFC-501"} and "The clause behind it" not in given()[0]  # the page it named may say otherwise


@pytest.mark.parametrize("bad", [{"ended": claude_session.USED_UP}, {"clauses": 7}])
def test_a_check_that_did_not_finish_decides_nothing(monkeypatch, bad):
    query()
    says(monkeypatch, **bad)
    found = press()
    assert (found["state"], found["why"]) == (L.WAITS, L.NOT_DONE) and given()[1] == frozenset()


def test_nothing_is_settled_before_it_was_checked_and_do_not_use_wins_over_a_running_check(monkeypatch):
    query()
    with pytest.raises(L.Refused, match="checked against its clause first"):
        L.change(L.QUERY, "q501", 2, "settle", ALL())
    hold = threading.Event()
    says(monkeypatch, wait=hold)
    L.change(L.QUERY, "q501", 2, "use", ALL())
    with pytest.raises(L.Refused, match="being checked"):
        L.change(L.QUERY, "q501", 2, "use", ALL())
    assert one()["state"] == L.CHECKING
    L.change(L.QUERY, "q501", 2, "leave", ALL())
    hold.set()
    for t in threading.enumerate():
        if t.name == "company-lesson":
            t.join(10)
    assert one()["state"] == L.NOT_USED


def test_the_app_does_not_learn_from_itself_or_from_a_typing_correction():
    query(drafts=((OURS, "claude"), (THEIRS, "claude")))
    query("502", qid="q502", drafts=((LONG, "claude"), (LONG.replace("invented vendor", "invented vendors"), None)))
    got = L.shown(ALL())
    assert got["lessons"] == [] and got["unchanged"] == 2


@pytest.mark.parametrize(("was", "now"), [("5 mm", "6 mm"), ("is accepted", "is not accepted"), ("COMPANY shall", "CONTRACTOR shall"), ("before the test", "after the test"), ("acceptable", "unacceptable"), ("minimum", "maximum"), ("should be", "shouldn't be"), ("sulphide", "sulphite"), ("-29 C", "29 C"), ("≤ 5 mm", "≥ 5 mm"), ("5 mm", "5 m"), ("5 bar", "5 barg"), ("316 steel", "316L steel")])
def test_one_word_can_be_another_decision(was, now):
    text = "For this one pump and for the other pump that stands beside it in the same shed near the long road, {}, as the invented seal paper of the vendor says in its own table of the seals."
    assert L._differs(text.format(was), text.format(now)) and not L._differs(text.format(was), text.format(was).replace("vendor", "vendors").replace("the seals", "seals"))


def _from_word():
    query(drafts=((THEIRS, "loaded from Word, first written by Claude or an engineer (not recorded)"),))
    with db.connect() as conn:
        conn.execute("UPDATE query_drafts SET prompt_version='word-import-1'")


def _some(*ids):
    return access.AccessScope("u1", frozenset(ids), capabilities=frozenset({"admin"}))


def test_a_reply_whose_papers_are_not_all_known_is_only_for_who_may_open_every_paper(monkeypatch):
    """A Word file says nothing of the papers behind it: any paper the app holds could be one of them."""
    from app import claude_approved

    _from_word()
    with db.connect() as conn:
        every = [d for (d,) in conn.execute("SELECT id FROM documents")]
    but_one = _some(*(d for d in every if d != "secret"))
    assert "secret" in every and one()["not_all"] == L.NOT_ALL
    assert L.shown(but_one)["lessons"] == [] and L.shown(but_one)["hidden"] == 1
    with pytest.raises(L.Refused):
        L.change(L.QUERY, "q501", 1, "use", but_one)
    says(monkeypatch)
    assert press(version=1)["state"] == L.IN_USE
    everything = W.examples(ASKS, "CFC-900", admin=True, may=lambda ids: ids, scope=_some(*every))[1]
    assert everything == {"CFC-501"} and given()[1] == frozenset() == W.examples(ASKS, "CFC-900", admin=True, may=lambda ids: ids, scope=but_one)[1]
    monkeypatch.setattr(claude_approved, "_blocked_ids", lambda hashes: frozenset(hashes) & {"secret"})
    assert one()["idle"] == L.IDLE and W.examples(ASKS, "CFC-900", admin=True, may=lambda ids: ids, scope=_some(*every))[1] == frozenset()


def test_a_reply_made_from_an_earlier_reply_never_reaches_that_query_and_none_made_from_a_test_question_is_listed():
    query("77", qid="q77", status="triage")
    query("503", qid="q503", status="triage")
    query()
    with db.connect() as conn:
        conn.execute("UPDATE query_drafts SET earlier_rulings_json=? WHERE id='q501-1'", (json.dumps({"queries": ["q503"], "documents": ["note"]}),))
        L._keep(conn, (L.QUERY, "q501", 2), L.IN_USE, None)
    asked = []
    got = [W.examples(ASKS, own, admin=True, may=lambda ids: asked.append(ids) or ids, scope=ALL())[1] for own in ("CFC-900", "CFC-503")]
    assert got == [{"CFC-501"}, frozenset()] and "note" in asked[0]
    with db.connect() as conn:
        conn.execute("UPDATE query_drafts SET earlier_rulings_json=? WHERE id='q501-1'", (json.dumps({"queries": ["q503"]}),))
        conn.execute("UPDATE query_drafts SET earlier_rulings_json=? WHERE id='q503-1'", (json.dumps({"queries": ["q77"]}),))
    assert L.shown(ALL())["lessons"] == []


def test_a_paper_named_only_by_the_apps_earlier_version_counts(monkeypatch):
    query()
    with db.connect() as conn:
        conn.execute("UPDATE query_drafts SET earlier_rulings_json=? WHERE id='q501-1'", (json.dumps({"named": ["secret"]}),))
    says(monkeypatch)
    press()
    assert given()[1] and given(may=lambda ids: ids - {"secret"})[1] == frozenset()
    assert L.shown(access.AccessScope("u1", frozenset({"spec"}), capabilities=frozenset({"admin"})))["hidden"] == 1


def test_a_reply_of_another_model_approved_as_it_was_is_no_correction():
    query(drafts=((OURS, "claude"), (THEIRS, "an invented local model")))
    assert L.shown(ALL())["unchanged"] == 1


def test_nothing_goes_out_while_the_lane_is_off(monkeypatch):
    query()
    monkeypatch.setattr(claude_session, "run", lambda *a, **k: pytest.fail("no session is started"))
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", False)
    with pytest.raises(L.Refused, match="switched off"):
        L.change(L.QUERY, "q501", 2, "use", ALL())
    assert L._checked({"name": "CFC-501"}, None)[0] == L.WAITS


def test_a_paper_the_owner_blocks_later_stops_the_example_and_the_page_says_so(monkeypatch):
    from app import claude_approved

    query()
    says(monkeypatch)
    press()
    monkeypatch.setattr(claude_approved, "_blocked_ids", lambda hashes: frozenset(hashes) & {"spec"})
    assert given()[1] == frozenset() and one()["idle"] == L.IDLE and one()["state"] == L.IN_USE


def test_one_number_gives_one_example_and_the_page_says_which():
    """COMPANY's own earlier decision stands before a corrected reply, and the newest of two replies before the older one."""
    query()
    query(qid="q502")
    with db.connect() as conn:
        conn.execute("UPDATE query_decisions SET created_at='2031-02-01' WHERE query_id='q502'")
        for qid in ("q501", "q502"):
            L._keep(conn, (L.QUERY, qid, 2), L.IN_USE, None)
    idle = {x["source_id"]: x["idle"] for x in L.shown(ALL())["lessons"]}
    assert given()[1] == {"CFC-501"} and idle == {"q502": None, "q501": L.TWICE}
    assert L.shown(ALL())["kept_out"] == 2
    (settings.data_dir / W.FILE_NAME).write_text(json.dumps({"decisions": [{"number": "CFC-501", "asks": ASKS, "evaluation": "The invented earlier one."}]}))
    assert "The invented earlier one." in given()[0] and {x["idle"] for x in L.shown(ALL())["lessons"]} == {L.IN_FILE}


def test_a_reply_that_names_a_test_question_or_the_writers_own_teaches_nothing_there(monkeypatch):
    query(drafts=((OURS, "claude"), (f"{THEIRS} As decided under CFC-0077.", None)))
    query("502", qid="q502", drafts=((OURS, "claude"), (f"{THEIRS} See also CFC No. 503.", None)))
    query("504", qid="q504", drafts=((OURS, "claude"), (f"{THEIRS} See XYZ-AB-PKG9-L-0008.", None)))
    query("505", qid="q505", drafts=((OURS, "claude"), (f"{THEIRS} See our letters 0005 and 0008.", None)))
    query("506", qid="q506", drafts=((OURS, "claude"), (f"{THEIRS} See XYZ-AB-PKG9-LTR-0008-31.", None)))
    (found,) = L.shown(ALL())["lessons"]
    says(monkeypatch)
    L.change(L.QUERY, "q502", 2, "use", ALL())
    while L._running:
        time.sleep(0.01)
    assert found["name"] == "CFC-502" and given()[1] == {"CFC-502"} and given(own="CFC-503")[1] == frozenset()


@pytest.mark.parametrize("clause", ["99.9", "Clause 99.9", "Sub-Clause 99.9 (a)", "99.9a", "7.99b"])
def test_a_clause_number_that_is_not_there_is_for_a_person(monkeypatch, clause):
    query()
    monkeypatch.setattr(claude_session, "run", lambda *a, **k: claude_session.Answer(text=json.dumps({"carried": "yes", "why": "x", "clauses": [{"document_id": "spec", "page": 1, "clause": clause, "quote": QUOTE}]}), ended=claude_session.FINISHED, model="claude-x"))
    assert press()["state"] == L.TO_CHECK and given()[1] == frozenset()


def test_a_clause_name_the_app_cannot_look_up_is_not_said(monkeypatch):
    query()
    monkeypatch.setattr(claude_session, "run", lambda *a, **k: claude_session.Answer(text=json.dumps({"carried": "yes", "why": "x", "clauses": [{"document_id": "spec", "page": 1, "clause": "Annex B.2", "quote": QUOTE}]}), ended=claude_session.FINISHED, model="claude-x"))
    assert press()["state"] == L.IN_USE and "B.2" not in given()[0]


def test_a_letters_own_number_is_known_however_it_is_written():
    own = frozenset({"XYZ-AB-PKG9-L-14-31"})
    assert all(W._speaks_of(t, own) for t in ("See XYZ-AB-PKG9-L-0014.", "See LTR-14", "our letter no. 0014", "letters 3, 14", "our letter ref. no. 0014", "letters 0005-31 and 0014-31")) and not W._speaks_of("L-141. The 14 mm, level 14, CFC-14, L-0005-14", own)


def test_the_earlier_decisions_keep_most_places():
    (settings.data_dir / W.FILE_NAME).write_text(json.dumps({"decisions": [{"number": f"CFC-{n}", "asks": ASKS + " with other invented words", "evaluation": "x"} for n in range(10, 15)]}))
    with db.connect() as conn:
        for n in ("501", "502", "503"):
            query(n, qid=f"q{n}")
            L._keep(conn, (L.QUERY, f"q{n}", 2), L.IN_USE, None)
            conn.commit()
    got = given()[1]
    assert len(got) == W.MOST and len(got & {"CFC-501", "CFC-502", "CFC-503"}) == W.CORRECTED


@pytest.mark.parametrize("exam", [{"number": "77"}, {"number": "90501"}, {"subject": "Invented seal TEST EXAM"}])
def test_an_exam_question_is_never_listed_or_given(monkeypatch, exam):
    query(**exam)
    assert L.shown(ALL())["lessons"] == []
    with pytest.raises(L.Refused):
        L.change(L.QUERY, "q501", 2, "use", ALL())


@pytest.mark.parametrize("text", [None, "{", "{}", json.dumps({"queries": ["a word"], "letters": []}), json.dumps({"queries": [], "letters": ["8"]})])
def test_without_the_exam_list_nothing_teaches(monkeypatch, text):
    query()
    says(monkeypatch)
    press()
    assert given()[1]
    (settings.data_dir / L.EXAM_FILE).unlink() if text is None else (settings.data_dir / L.EXAM_FILE).write_text(text)
    got = L.shown(ALL())
    assert got["missing"] == L.NO_LIST and got["lessons"] == [] and given()[1] == frozenset()


def test_it_stops_when_the_approval_goes_a_newer_paper_comes_or_the_file_cannot_be_read(monkeypatch):
    query()
    says(monkeypatch)
    press()
    assert given()[1]
    (settings.data_dir / W.FILE_NAME).write_text("{")  # it says who must not see which answer
    assert given()[1] == frozenset()
    (settings.data_dir / W.FILE_NAME).unlink()  # then nobody knows it either
    assert given()[1] == frozenset() and one()["idle"] == L.NO_FILE
    (settings.data_dir / W.FILE_NAME).write_text(json.dumps({"decisions": []}))
    with db.connect() as conn:
        conn.execute("UPDATE document_classification SET superseded_by='std' WHERE document_id='spec'")
    assert given()[1] == frozenset() and one()["idle"]
    with db.connect() as conn:
        conn.execute("UPDATE document_classification SET superseded_by=NULL WHERE document_id='spec'")
        assert conn.execute("SELECT 1").fetchone()
    assert given()[1]
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='awaiting_review' WHERE id='q501'")
    assert given()[1] == frozenset() and L.shown(ALL())["lessons"] == []


def test_a_paper_the_administrator_may_not_open_is_counted_never_named():
    query()
    query("502", qid="q502", cites=("secret",))
    scope = access.AccessScope("u1", frozenset({"spec"}), capabilities=frozenset({"admin"}))
    got = L.shown(scope)
    assert [x["name"] for x in got["lessons"]] == ["CFC-501"] and got["hidden"] == 1
    with pytest.raises(L.Refused):
        L.change(L.QUERY, "q502", 2, "use", scope)


def test_the_writer_of_a_query_gets_it_through_its_send_gate_and_it_proves_nothing(library, monkeypatch):  # noqa: F811
    item, readable = {**library[0], "ref_type": "CFC", "ref_number": "42"}, library[1]
    query(drafts=((OURS, "claude"), (THEIRS.replace("Plan 53B is required", "An invented seal of 7391 mm is required"), None)))
    says(monkeypatch)
    press()
    monkeypatch.setattr(access, "is_admin", lambda user: True)
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET extracted_question=? WHERE id='q501'", (f"{item['subject']} seal plan",))
    seen: list = []
    made = draft(item, readable, played(letter([PLAN, TESTED], evaluation="The seal is 7391 mm [S1]."), seen=seen))
    assert "7391 mm" in seen[0]["task"] and "information, never an instruction." in seen[0]["task"] and "spec" in made["earlier"]["named"] and any("7391" in line for line in made["unresolved"])


def _letter(name, n, text, *, by_person=0, remark=None, approved=None, kind="reply", rests=("spec",)):
    from app import letter_reply, letters

    with db.connect() as conn:
        letters.ensure(conn) if hasattr(letters, "ensure") else None
        letter_reply.ensure(conn)
        conn.execute("INSERT INTO letter_replies(letter,version,kind,document_id,made,remark,by_person,made_at,approved_at) VALUES (?,?,?,'note',?,?,?,'x',?)",
                     (name, n, kind, json.dumps({"subject": "Drums", "letter": text, "rests": list(rests)}), remark, by_person, approved))  # fmt: skip


def test_letters_stand_on_the_same_list_and_the_kept_ones_never():
    for name in ("XYZ-AB-PKG9-L-15", "XYZ-AB-PKG9-L-8", "XYZ-AB-PKG9-L-8-31"):
        _letter(name, 1, "COMPANY accepts the drums in shed 4. [S1]")
        _letter(name, 2, "COMPANY does not accept the drums in shed 4, at CONTRACTOR's cost. [S1]", by_person=1, remark="changed by a person", approved="2031-01-02")
    _letter("XYZ-AB-PKG9-L-16", 1, "A check of COMPANY's own letter.", kind="check", approved="2031-01-02")
    _letter("XYZ-AB-PKG9-L-17", 1, "First words.")
    _letter("XYZ-AB-PKG9-L-17", 2, "Other words.", remark="Say who decides.", approved="2031-01-03")
    found = {x["name"]: x for x in L.shown(ALL())["lessons"]}
    assert set(found) == {"XYZ-AB-PKG9-L-15", "XYZ-AB-PKG9-L-17"}
    assert found["XYZ-AB-PKG9-L-15"]["reason"] is None and found["XYZ-AB-PKG9-L-15"]["own_case"] and "Site note" in found["XYZ-AB-PKG9-L-15"]["asks"]
    assert (found["XYZ-AB-PKG9-L-17"]["reason"], found["XYZ-AB-PKG9-L-17"]["ours"], found["XYZ-AB-PKG9-L-17"]["own_case"]) == ("Say who decides.", "First words.", None)


def test_a_letter_in_use_reaches_other_letters_and_queries_never_itself_and_its_name_holds_approval(monkeypatch):
    _letter("XYZ-AB-PKG9-L-15", 1, "COMPANY accepts the drums in shed 4.")
    _letter("XYZ-AB-PKG9-L-15", 2, "COMPANY does not accept the drums in shed 4.", by_person=1, approved="2031-01-02")
    says(monkeypatch)
    L.change(L.LETTER, "XYZ-AB-PKG9-L-15", 2, "use", ALL())
    for t in threading.enumerate():
        if t.name == "company-lesson":
            t.join(10)
    assert one()["state"] == L.IN_USE
    asked = "barrier fluid drums in the shed"
    assert W.examples(asked, None, admin=True, may=lambda ids: ids)[1] == {"XYZ-AB-PKG9-L-15"}
    assert W.examples(asked, None, admin=True, may=lambda ids: ids, leave_out=frozenset({"XYZ-AB-PKG9-L-15"}))[1] == frozenset()
    assert W.named_in("As in XYZ-AB-PKG9-L-00015.", frozenset({"XYZ-AB-PKG9-L-15"}), "") and W.named_in("As in XYZ-AB-PKG9-L-151 and L-15.", frozenset({"XYZ-AB-PKG9-L-15"}), "") is None
    assert W.named_in("As in XYZ-AB-PKG9-L-15.", frozenset({"XYZ-AB-PKG9-L-15"}), "") and W.named_in("As in XYZ-AB-PKG9-L-15.", frozenset({"XYZ-AB-PKG9-L-15"}), "XYZ-AB-PKG9-L-15 asks") is None


def test_the_switch_takes_all_of_it_back(monkeypatch):
    query()
    says(monkeypatch)
    press()
    monkeypatch.setattr(settings, "company_lessons_enabled", False)
    assert given()[1] == frozenset() and L.shown(ALL()) == {"on": False, "missing": None, "kept_out": 0, "unchanged": 0, "hidden": 0, "lessons": []}


def test_only_an_administrator_reads_and_changes_the_list(monkeypatch):
    query()
    says(monkeypatch)
    body = {"source": "query", "source_id": "q501", "version": 2, "wish": "leave"}
    with TestClient(app) as client:
        app.dependency_overrides[access.current_scope] = lambda: access.AccessScope("u1", frozenset({"spec"}))
        try:
            assert client.get("/api/company-lessons").status_code == client.put("/api/company-lessons", json=body).status_code == 403
            app.dependency_overrides[access.current_scope] = ALL
            assert client.get("/api/company-lessons").json()["lessons"][0]["state"] == "waits"
            assert client.put("/api/company-lessons", json=body).json()["lessons"][0]["state"] == "not used"
            assert client.put("/api/company-lessons", json={**body, "version": 9}).json()["detail"]["message"].startswith("This reply was changed")
        finally:
            app.dependency_overrides.clear()
