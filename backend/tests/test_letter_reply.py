"""The app writes the reply to a letter and checks a letter of ours (25 Dec 2026). The AI is played by a function; everything is invented."""

from __future__ import annotations

import io
import json
import re
import threading
import time
import zipfile
from datetime import date

import pytest
from fastapi import HTTPException

from app import access, claude_session, db, letter_reply, letter_reply_checks, letters
from app.api import letters as api
from app.config import settings
from tests.test_letter_reader import MINE, _in, _out
from tests.test_letters import _log, _paper
from tests.test_tq_g_feature_off import storage  # noqa: F401 - the database fixture

ALL = access.unrestricted_scope
CLAUSE = "7.1.9 The CONTRACTOR shall send the pump data sheets before the order is placed. COMPANY reviews them within 11 working days."
KEY = f"{MINE}15"
OURS = "XYZ-AB-PKG9-L-14-31"


def _source(n=1, doc="contract", page=1, quote="shall send the pump data sheets before the order is placed", clause="7.1.9"):
    return {"n": n, "document_id": doc, "page": page, "paper": "Invented Schedule", "clause": clause, "quote": quote}


def _said(letter="COMPANY does not send the data sheets.\n\n1. CONTRACTOR sends them first (7.1.9). [S1]", **more):
    form = {"subject": "Pump data sheets", "references": [f"{MINE}00015, dated 4 November 2031"], "letter": letter, "answers": [{"asked": "the data sheets", "answer": "no", "not_held": ""}], "decide": [], "notes": ["To know: Keep a copy."], "sources": [_source()]}
    return json.dumps({**form, **more})


@pytest.fixture(autouse=True)
def ready(storage, tmp_path, monkeypatch):  # noqa: F811 - the database first
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", True)
    monkeypatch.setattr(settings, "technical_queries_enabled", True)
    for name, new in (("_failed", {}), ("_now", None), ("_worker", None)):
        monkeypatch.setattr(letter_reply, name, new)
    letter_reply._queue.clear()
    _paper("contract", "Invented Schedule B.pdf", CLAUSE)
    _paper("d15", f"{MINE}00015.pdf", _in())
    letters.read_files()
    yield
    _done()


def _done():
    worker = letter_reply._worker
    if worker:
        worker.join(20)


@pytest.fixture
def ai(monkeypatch):
    """The session: opens the contract's page, then answers with the next text (the last one again after that)."""
    seen, answers = [], [_said()]

    def run(system, task, reader, *, stop, heard=None, step="", **_more):
        if step == letter_reply.letter_final.STEP:  # the last check has its own tests (test_letter_final.py); here it finds nothing
            return claude_session.Answer(text="[]", ended=claude_session.FINISHED, model="invented-model")
        seen.append((system, task))
        text = answers[min(len(seen), len(answers)) - 1]
        if callable(text):
            text = text(reader, stop)
        reader.call("read_pages", {"document_id": "contract", "first_page": 1})
        heard(1, 1)
        if isinstance(text, claude_session.Answer):
            return text
        return claude_session.Answer(text=text, ended=claude_session.FINISHED, model="invented-model", seconds=3)

    monkeypatch.setattr(claude_session, "run", run)
    return seen, answers


def _write(letter=KEY, remark=None):
    api.write_draft(letter, api.RemarkIn(remark=remark), ALL())
    _done()
    return api.get_draft(letter, ALL())


def _row(letter=KEY):
    return next(r for r in api.get_letters_rows(ALL()) if r["letter"] == letter) if hasattr(api, "get_letters_rows") else next(r for r in api._list(ALL())["rows"] if r["letter"] == letter)


def _words(data: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()


def test_a_reply_is_written_with_its_sources_and_nothing_else_changes(ai):
    before = _row()
    got = _write()
    text = got["text"]
    assert (got["kind"], got["step"], got["failed"]) == ("reply", None, None)
    assert text["subject"] == "Pump data sheets" and text["letter"].endswith("[S1]") and text["verdict"] is None
    assert text["sources"][0]["found"] == "yes" and text["sources"][0]["document_id"] == "contract"
    assert text["faults"] == [] and text["blanks"] == [] and text["notes"] == ["Keep a copy."]
    after = _row()
    assert (after.pop("step"), before.pop("step")) == (4, 1)  # a text is written: the letter moves to "preparing the reply" by itself
    after.pop("step_name"), before.pop("step_name")
    assert after.pop("draft") == "written" and before.pop("draft") is None and after == before  # still a letter without a reply
    seen, _ = ai
    assert "Please send the pump data sheets." in seen[0][1] and "nothing is sent by you" in seen[0][0]
    with db.connect() as conn:
        assert {r[0] for r in conn.execute("SELECT document_id FROM letter_reply_papers")} >= {"d15", "contract"}


def test_a_quote_that_is_not_on_its_page_and_a_number_nobody_read_are_said(ai):
    ai[1][:] = [_said("COMPANY pays 4,711 dollars. [S1] It confirms this. [S7]", sources=[_source(quote="COMPANY pays every cost of the pump")])]
    faults = " ".join(_write()["text"]["faults"])
    assert "sources S1 and S7 were not found" in faults and "4,711" in faults


def test_points_to_decide_hold_approval_until_settled_and_a_blank_always(ai):
    ai[1][:] = [_said("COMPANY sends them by [COMPANY to fill in: date]. [S1]", decide=["Who pays? For COMPANY: 7.1.9."], notes=["A plain note."])]
    text = _write()["text"]
    assert text["decide"] == ["Who pays? For COMPANY: 7.1.9."] and text["notes"] == ["A plain note."]
    with pytest.raises(HTTPException, match="fill in"):
        api.approve_draft(KEY, api.ApproveIn(version=1, settled=True), ALL())
    text = api.edit_draft(KEY, api.TextIn(version=1, subject=text["subject"], references=text["references"], letter="COMPANY sends them by 9 December 2031. [S1]"), ALL())["text"]
    assert text["blanks"] == [] and text["by_person"] and text["version"] == 2
    with pytest.raises(HTTPException, match="Settle"):
        api.approve_draft(KEY, api.ApproveIn(version=2), ALL())
    with pytest.raises(HTTPException, match="newer"):
        api.approve_draft(KEY, api.ApproveIn(version=1, settled=True), ALL())
    assert api.approve_draft(KEY, api.ApproveIn(version=2, settled=True), ALL())["text"]["approved_at"]
    assert _row()["draft"] == "approved" and _row()["state"] == letters.OPEN  # approved words answer nothing before they go out


def test_a_remark_writes_it_again_from_the_text_that_stands(ai):
    _write()
    ai[1][:] = [_said("COMPANY says no. [S1]")]
    text = _write(remark="Say no first.")["text"]
    assert text["version"] == 2 and "Say no first." in ai[0][1][1] and "COMPANY does not send the data sheets." in ai[0][1][1]


def test_our_own_letter_is_checked_not_answered(ai):
    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    ai[1][:] = [_said(result="wrong", why="It turns the duty round.", findings=["It says that COMPANY sends them; CONTRACTOR does. [S1]"])]
    got = _write(OURS)
    assert got["kind"] == "check" and got["text"]["verdict"].startswith("Wrong") and len(got["text"]["findings"]) == 1
    assert "check a letter COMPANY itself wrote" in ai[0][0][0] and "THE LETTERS THIS ONE ANSWERS" in ai[0][0][1]
    assert _row(OURS)["draft"] == "wrong"
    words = _words(api.get_checks_file(ALL()).body)
    assert "It turns the duty round" in words and "The letter, corrected" in words and "[S1]" not in words.split("The letter, corrected")[1]


def test_a_letter_of_ours_that_did_not_go_out_is_never_named_unsaid(ai):
    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    ai[1][:] = [_said("As COMPANY wrote in XYZ-AB-PKG9-L-0014-31, no. [S1]")]
    got = _write()
    assert "NOT SHOWN AS SENT" in ai[0][0][1] and any("nobody has shown as sent" in f for f in got["text"]["faults"])
    from app import letter_log

    rows, _left = letter_log.read(_log(("XYZ-AB-PKG9-L-0014-31", None, None, "Response", None, None, None, None, None, "Closed"), sheet="OUT"))
    letters.load_log(rows, None)  # the log says that it went out
    assert not any("nobody has shown as sent" in f for f in _write()["text"]["faults"])


def test_the_letter_file_holds_no_note_and_the_notes_file_says_it_is_for_company_only(ai):
    ai[1][:] = [_said(decide=["Our weak point is the date."], notes=[])]
    _write()
    letter, notes = (_words(api.get_draft_file(KEY, part, ALL()).body) for part in ("letter", "notes"))
    assert "weak point" not in letter and "[S1]" not in letter
    # owner, 25 Dec 2026: the letter's file does not call itself a draft; its name says that nobody approved it
    assert "DRAFT" not in letter and "to be checked" not in letter and "Best Regards," in letter
    assert "-not-approved.docx" in api.get_draft_file(KEY, "letter", ALL()).headers["content-disposition"]
    assert "weak point" in notes and "never for the contractor" in notes


@pytest.mark.parametrize(("answer", "words"), [
    ("Here is my view.", "could not be read"),
    (json.dumps({"subject": "A", "letter": "B"}), "could not be read"),
    (_said()[:-40], "could not be read"),
    (claude_session.Answer(ended=claude_session.USED_UP), "allowance is used up"),
])
def test_an_answer_that_is_no_letter_is_said_and_nothing_is_kept(ai, answer, words):
    ai[1][:] = [answer]
    got = _write()
    assert got["text"] is None and words in got["failed"]


def test_all_open_letters_go_into_one_line_and_a_query_goes_first(ai, monkeypatch):
    _paper("d16", f"{MINE}00016.pdf", _in("00016", "REQUEST FOR VALVE DATA"))
    letters.read_files()
    busy = threading.Event()
    busy.set()
    monkeypatch.setattr(letter_reply, "_query_is_written", busy.is_set)
    monkeypatch.setattr(letter_reply, "WAIT", 0.01)
    api.write_letters(api.WriteIn(which="open"), ALL())
    time.sleep(0.1)
    assert ai[0] == [] and {_row()["draft"], _row(f"{MINE}16")["draft"]} == {"waiting"}
    api.stop_draft(f"{MINE}16", ALL())
    busy.clear()
    _done()
    assert _row()["draft"] == "written" and _row(f"{MINE}16")["draft"] is None and len(ai[0]) == 1


def test_stop_ends_the_letter_being_written_and_keeps_nothing(ai):
    def slow(_reader, stop):
        assert stop.wait(10)
        return claude_session.Answer(ended=claude_session.STOPPED)

    ai[1][:] = [slow]
    api.write_draft(KEY, api.RemarkIn(), ALL())
    time.sleep(0.1)
    api.stop_draft(KEY, ALL())
    _done()
    got = api.get_draft(KEY, ALL())
    assert (got["text"], got["failed"], got["step"]) == (None, None, None)


def test_only_an_administrator_and_only_with_the_letters_file(ai):
    other = access.AccessScope(user_id="u9", allowed_document_ids=frozenset({"d15"}), unrestricted=False)
    for call in (lambda: api.get_draft(KEY, other), lambda: api.write_draft(KEY, api.RemarkIn(), other), lambda: api.get_checks_file(other)):
        with pytest.raises(HTTPException) as no:
            call()
        assert no.value.status_code == 403
    assert all(r["draft"] is None for r in api._list(other)["rows"])
    with pytest.raises(HTTPException) as gone:
        api.get_draft(f"{MINE}999", ALL())
    assert gone.value.status_code == 404


def test_a_blocked_paper_is_never_handed_over(ai, monkeypatch):
    from app import claude_approved

    real = claude_approved.refusal
    monkeypatch.setattr(claude_approved, "refusal", lambda: ("BLOCKED", "no") if "contract" in (claude_approved.carried() or ()) else real())
    text = _write()["text"]
    assert text["sources"][0]["found"] == "no" and any("not found" in f for f in text["faults"])
    with db.connect() as conn:
        assert "contract" not in {r[0] for r in conn.execute("SELECT document_id FROM letter_reply_papers")}


@pytest.mark.parametrize("place", ["[COMPANY to fill in: date, see S1]", "[COMPANY to fill in: date [S1]]", "[COMPANY to fill in: name [and title]]", "[COMPANY: fill in the date; S1]",
                                   "[To be filled in by COMPANY]", "[TBC]", "[date, S1]", "[COMPANY to fill in: steel grade S355]", "dated ____", "[COMPANY to fill in: the date", "(COMPANY to fill in: date)", "(COMPANY to confirm the date)", "(COMPANY to confirm)", "by ____"])  # fmt: skip
def test_an_empty_place_in_any_shape_holds_the_approval(ai, place):
    ai[1][:] = [_said(f"CONTRACTOR sends them first. [S1]\n\n2. COMPANY answers {place}")]
    text = _write()["text"]
    assert text["blanks"]
    with pytest.raises(HTTPException, match="fill in"):
        api.approve_draft(KEY, api.ApproveIn(version=1, settled=True), ALL())


def test_a_choice_written_among_the_notes_still_holds_the_approval_and_words_round_the_form_do_no_harm(ai):
    ai[1][:] = ["Here it is:\n```json\n" + _said(notes=["**Decide first:** Who pays?", "Procurement must decide first who orders."]) + "\n```"]
    text = _write()["text"]
    assert text["decide"] == ["Who pays?"] and text["notes"] == ["Procurement must decide first who orders."]
    with pytest.raises(HTTPException, match="Settle"):
        api.approve_draft(KEY, api.ApproveIn(version=1), ALL())


def test_heading_words_in_the_letters_own_text_cut_nothing(ai):
    letter = "COMPANY answers. [S1]\n\nFindings:\n1. The list is short.\n\nNotes:\n2. The date is open."
    ai[1][:] = [_said(letter)]
    assert _write()["text"]["letter"] == letter


def test_no_source_mark_reaches_the_contractors_file_and_each_reference_has_its_line(ai):
    ai[1][:] = [_said("CONTRACTOR sends them first ([S1, S1]).", subject="Pump data sheets [S1]", references=[f"{MINE}00009 [S1, p. 2]", f"{MINE}00015, dated 4 November 2031"])]
    text = _write()["text"]
    assert text["subject"] == "Pump data sheets" and text["references"] == [f"{MINE}00009", f"{MINE}00015, dated 4 November 2031"]
    api.edit_draft(KEY, api.TextIn(version=1, subject="Data sheets", references=["Letter 9 [s1]", ""], letter="They come first [s1] [S 1]."), ALL())
    assert api.get_draft(KEY, ALL())["text"]["references"] == ["Letter 9"]
    assert "[" not in _words(api.get_draft_file(KEY, "letter", ALL()).body).replace("[COMPANY to fill in: ", "")


@pytest.mark.parametrize(("said", "findings", "result"), [
    ("Wrong", ["A date. [S1]"], "wrong"), ("incomplete", ["A date. [S1]"], "incomplete"), ("right", [], "right"),
    ("right", ["A date. [S1]"], "unclear"), ("partly right", [], "unclear"), (None, [], "unclear"),
])  # fmt: skip
def test_a_result_is_never_guessed_as_right(ai, said, findings, result):
    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    ai[1][:] = [_said(result=said, why="One date.", findings=findings)]
    text = _write(OURS)["text"]
    assert text["result"] == result and _row(OURS)["draft"] == result
    assert any("no clear result" in f for f in text["faults"]) == (result == "unclear")


def test_a_number_of_an_earlier_text_proves_nothing_the_second_time(ai):
    ai[1][:] = [_said("COMPANY pays 4,711 dollars. [S1]")]
    _write()
    text = _write(remark="Shorter.")["text"]
    assert "4,711" in ai[0][1][1] and any("4,711" in f for f in text["faults"])


def test_a_blocked_letter_and_a_text_resting_on_a_blocked_paper_stay_here(ai, monkeypatch):
    from app import claude_approved, letter_log

    _paper("d16", f"{MINE}00016.pdf", _in("00016", "A SECRET VALVE MATTER"))
    letters.read_files()
    rows, _left = letter_log.read(_log((f"{MINE}00077", None, None, "ONLY IN THE LOG", None, None, None, None, None, "Open"), sheet="IN"))
    letters.load_log(rows, None)
    _write()
    blocked = {"d16"}
    real = claude_approved.refusal
    monkeypatch.setattr(claude_approved, "refusal", lambda: ("BLOCKED", "no") if blocked & set(claude_approved.carried() or ()) else real())
    _write(remark="Shorter.")
    assert "PAYROLL" not in ai[0][1][1] and "00016" not in ai[0][1][1] and "ONLY IN THE LOG" not in ai[0][1][1]
    blocked.add("contract")
    _write(remark="Shorter still.")
    assert "Shorter still." in ai[0][2][1] and "COMPANY does not send the data sheets." not in ai[0][2][1]


def test_of_two_copies_only_the_words_of_the_one_that_may_go_out_are_named(ai, monkeypatch):
    from app import claude_approved

    _paper("a16", f"{MINE}00016 old.pdf", _in("00016", "A SECRET VALVE MATTER"))
    _paper("b16", f"{MINE}00016.pdf", _in("00016", "VALVE DATA"))
    letters.read_files()
    real = claude_approved.refusal
    monkeypatch.setattr(claude_approved, "refusal", lambda: ("BLOCKED", "no") if "a16" in (claude_approved.carried() or ()) else real())
    _write()
    assert "PAYROLL" not in ai[0][0][1]


def test_an_attachment_already_sent_is_named(ai):
    _paper("a15", f"{MINE}00015 attachment.pdf", "Invented list of pumps.")
    letters.read_files()
    _write()
    assert "Held with it:\n- a15 | " in ai[0][0][1]


def test_when_the_allowance_is_used_up_the_line_ends_and_each_letter_says_so(ai):
    _paper("d16", f"{MINE}00016.pdf", _in("00016", "REQUEST FOR VALVE DATA"))
    letters.read_files()
    ai[1][:] = [claude_session.Answer(ended=claude_session.USED_UP)]
    api.write_letters(api.WriteIn(which="open"), ALL())
    _done()
    assert len(ai[0]) == 1 and {_row()["draft"], _row(f"{MINE}16")["draft"]} == {"failed"}
    said = api.get_draft(f"{MINE}16", ALL())["failed"]
    assert "the AI's allowance is used up" in said and "Claude" not in said


def test_every_reason_is_said_in_the_apps_own_words():
    reasons = [v for k, v in vars(claude_session).items() if k.isupper() and isinstance(v, str) and " " in v and k not in ("KEPT_BACK",)]
    assert [w for w in reasons if "claude" in letter_reply._WHY.get(w, w).lower() and w in (*letter_reply._WHY, *letter_reply._ENDS_ALL)] == []


def test_a_right_taken_back_while_the_letter_waits_stops_it(ai, monkeypatch):
    monkeypatch.setattr(access, "scope_for_user", lambda uid: access.AccessScope(user_id=uid, allowed_document_ids=frozenset({"d15", "contract"}), unrestricted=False))
    letter_reply.start([_row()], "u9")
    _done()
    assert ai[0] == [] and "only an administrator" in letter_reply._failed[KEY]


def test_a_point_parted_into_fields_loses_none_of_them(ai):
    ai[1][:] = [_said(decide=[{"question": "Who pays?", "for COMPANY": "7.1.9"}], notes="To know: Keep a copy.", references=[{"n": 1, "number": "Letter 9", "document_id": "d9", "date": "4 November 2031"}])]
    text = _write()["text"]
    assert text["decide"] == ["question: Who pays?; for COMPANY: 7.1.9"] and text["notes"] == ["Keep a copy."] and text["references"] == ["Letter 9; 4 November 2031"]


def test_of_two_answers_the_last_counts_and_words_beside_it_hold_the_approval(ai):
    ai[1][:] = [_said("The first one. [S1]") + "\nI was wrong, so here it is again:\n" + _said("The second one (S1).", decide=["Who pays?"]) + "\nI could not verify the date in the contractor's letter, so a person has to look at it."]
    text = _write()["text"]
    assert text["letter"] == "The second one [S1]." and text["decide"] == ["Who pays?"] and any("could not verify the date" in f for f in text["faults"])


def test_nothing_is_saved_or_approved_while_the_ai_writes_that_letter(ai):
    _write()
    ai[1][:] = [lambda _reader, stop: stop.wait(10) and claude_session.Answer(ended=claude_session.STOPPED)]
    api.write_draft(KEY, api.RemarkIn(remark="Shorter."), ALL())
    for call in (lambda: api.approve_draft(KEY, api.ApproveIn(version=1, settled=True), ALL()), lambda: api.edit_draft(KEY, api.TextIn(version=1, subject="A", references=[], letter="B"), ALL())):
        with pytest.raises(HTTPException, match="working on this letter"):
            call()
    api.stop_draft(KEY, ALL())
    _done()
    assert api.approve_draft(KEY, api.ApproveIn(version=1, settled=True), ALL())["text"]["approved_at"]


@pytest.mark.parametrize("after", ["Clause 7.1.9 could not be verified.", json.dumps({"subject": "A", "letter": "The corrected one."})])
def test_a_short_remark_or_half_a_correction_beside_the_answer_is_said(ai, after):
    ai[1][:] = [f"Here is the letter:\n{_said()}\n{after}"]
    faults = _write()["text"]["faults"]
    assert len(faults) == 1 and "beside its answer" in faults[0] and "Here is" not in faults[0].split(":")[0]


def test_marks_in_round_brackets_are_read_and_what_stays_is_said(ai):
    ai[1][:] = [_said("They come first (S1; S1). See the sheet (S7, page 2).")]
    text = _write()["text"]
    assert text["letter"].startswith("They come first [S1].") and any("(S7, page 2)" in f for f in text["faults"])


@pytest.mark.parametrize("beside", ["The duty could not be verified.", "This letter must not go out.", "The answer is only half of it:"])
def test_a_remark_that_begins_like_a_heading_is_still_said(ai, beside):
    ai[1][:] = [f"{beside}\n{_said()}"]
    assert any(beside in f for f in _write()["text"]["faults"])


@pytest.mark.parametrize("beside", ["Here is the corrected letter:", "Below is the JSON object:", ""])
def test_plain_words_of_handing_over_hold_nothing(ai, beside):
    ai[1][:] = [f"{beside}\n{_said()}"]
    assert _write()["text"]["faults"] == []


def test_a_grade_of_steel_is_no_source_mark(ai):
    ai[1][:] = [_said("CONTRACTOR uses plate (S355) and sends the sheets first (S1).")]
    assert _write()["text"]["letter"] == "CONTRACTOR uses plate (S355) and sends the sheets first [S1]."


def test_a_reference_given_in_fields_shows_no_field_name(ai):
    ai[1][:] = [_said(references=[{"number": f"{MINE}00015", "date": "4 November 2031"}])]
    assert _write()["text"]["references"] == [f"{MINE}00015; 4 November 2031"]


def test_letters_on_one_matter_are_written_with_the_others_text_in_view(ai, monkeypatch):
    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    ai[1][:] = [_said("COMPANY answers by [COMPANY to confirm: 9 December 2031]. [S1]", decide=["Which date?"])]
    assert "[COMPANY to confirm: 9 December 2031]" in _write()["text"]["blanks"]
    ours = next(r for r in api._list(ALL())["rows"] if r["side"] == "out")["letter"]
    _write(ours)
    task = ai[0][-1][1]
    assert "ON THE SAME MATTER" in task and "9 December 2031" in task and "Which date?" in task and "ON THE SAME MATTER" not in ai[0][0][1]
    refused = letter_reply.Gate._refused
    monkeypatch.setattr(letter_reply.Gate, "_refused", staticmethod(lambda ids: "contract" in ids or refused(ids)))
    _write(ours, "Shorter.")
    assert "ON THE SAME MATTER" not in ai[0][-1][1]  # a paper it rests on may no longer go out


def test_a_number_in_another_text_of_the_app_proves_nothing(ai):
    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    ai[1][:] = [_said("It costs 4,711 dollars. [S1]")]
    _write()
    ours = next(r for r in api._list(ALL())["rows"] if r["side"] == "out")["letter"]
    assert any("4,711" in f for f in _write(ours)["text"]["faults"])


@pytest.fixture
def mailbox(monkeypatch):
    """The owner of the mailbox is an administrator; a letter of ours is held, so that the app knows the two sides."""
    from app import technical_queries

    technical_queries.ensure_schema()
    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out(reference=f"Contractor Letter {MINE}00099, dated 4th November 2031"))
    letters.read_files()
    with db.connect() as conn:
        conn.execute("INSERT INTO users(id,email,display_name,password_hash,created_at) VALUES ('u','a@b.invalid','U','x','t')")
        conn.execute("INSERT INTO gmail_mailboxes(id,owner_user_id,email,last_history_id,connection_state,connected_at,updated_at) VALUES ('m','u','a@b.invalid','1','active','t','t')")
    monkeypatch.setattr(letter_reply.access, "scope_for_user", lambda _u: ALL())
    monkeypatch.setattr(letter_reply.technical_query_inbox, "today", lambda: date(2031, 11, 6))


def _mail(at="2031-11-05T08:00:00+00:00", n="p1", needed=True):
    with db.connect() as conn:
        letters.ensure(conn)
        conn.execute("INSERT OR REPLACE INTO letter_mail(letter,reference,mailbox_id,provider_message_id,received_at,subject,body,left_out,raw_hash,raw_ref,kept_at) VALUES (?,?,?,?,?,?,?,'[]','h','r','t')",
                     (KEY, f"{MINE}00015", "m", n, at, "Letter", "Please find attached."))
    if needed:  # the project team said a reply is needed
        letters.stage(KEY, "u", {"reply_needed": True})


def test_a_new_letter_from_the_mail_is_answered_by_itself_once(ai, mailbox):
    assert letter_reply.for_new_letters() == 0  # loaded by hand: a person presses
    _mail()
    assert letter_reply.for_new_letters() == 1
    _done()
    with db.connect() as conn:
        assert tuple(conn.execute("SELECT version, made_by FROM letter_replies").fetchone()) == (1, "u")
        conn.execute("UPDATE letter_replies SET document_id='contract'")  # its file was replaced: a text is still there
    assert letter_reply.for_new_letters() == 0


def test_an_old_letter_that_is_mailed_again_starts_nothing(ai, mailbox, monkeypatch):
    _mail("2020-01-01T08:00:00+00:00")
    _mail(n="p2")
    assert letter_reply.for_new_letters() == 0
    with db.connect() as conn:
        conn.execute("DELETE FROM letter_mail WHERE provider_message_id='p1'")
    monkeypatch.setattr(letter_reply, "FRESH_DAYS", 1)  # the letter itself is two days old
    assert letter_reply.for_new_letters() == 0


def test_a_new_letter_waits_until_someone_says_a_reply_is_needed(ai, mailbox):
    _mail(needed=False)
    assert letter_reply.for_new_letters() == 0
    letters.stage(KEY, "u", {"reply_needed": False})
    assert letter_reply.for_new_letters() == 0
    letters.stage(KEY, "u", {"reply_needed": True})
    assert letter_reply.for_new_letters() == 1
    _done()


def test_a_new_letter_waits_for_its_attachment(ai, mailbox):
    _mail()
    _paper("a15", f"{MINE}00015 Attachment 1.pdf", "The list.")
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status='processing' WHERE id='a15'")
    assert letter_reply.for_new_letters() == 0
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status='ready' WHERE id='a15'")
    letters.read_files()
    assert letter_reply.for_new_letters() == 1
    _done()
    assert "Held with it:\n- a15 | " in ai[0][0][1]


@pytest.mark.parametrize("why", ["no right", "switched off", "stopped", "failed"])
def test_a_new_letter_is_not_begun(ai, mailbox, monkeypatch, why):
    _mail()
    if why == "no right":
        monkeypatch.setattr(letter_reply.access, "scope_for_user", lambda _u: access.AccessScope(user_id="u", allowed_document_ids=frozenset()))
    elif why == "switched off":
        with db.connect() as conn:
            conn.execute("UPDATE users SET is_active=0")
    elif why == "stopped":
        letter_reply.stop(KEY)
    else:
        letter_reply._fail(letter_reply.Job(KEY, "reply", "d15", None, "u"), "no letter")
        monkeypatch.setattr(letter_reply, "_failed", {})  # as after a restart
    assert letter_reply.for_new_letters() == 0 and ai[0] == []


def test_an_account_switched_off_while_the_letter_waits_ends_it(ai, mailbox, monkeypatch):
    with db.connect() as conn:
        conn.execute("UPDATE users SET is_active=0")
    with pytest.raises(letter_reply.technical_query_direct.NotWritten, match="administrator"):
        letter_reply._write(letter_reply.Job(KEY, "reply", "d15", None, "u"))


def test_a_letter_of_ours_that_was_sent_goes_before_the_apps_correction_of_it(ai):
    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    ours = next(r for r in api._list(ALL())["rows"] if r["side"] == "out")["letter"]
    ai[1][:] = [_said("COMPANY agrees to pay. [S7]", result="wrong", why="It pays.", findings=["It pays. [S1]"])]
    _write(ours)
    assert "TO CHECK, NOT SHOWN AS SENT" in ai[0][-1][1]
    _write()
    assert "The text of COMPANY letter XYZ-AB-PKG9-L-0014-31, a draft, not sent:" in ai[0][-1][1] and "Not proven in it:\n- The words behind source S7" in ai[0][-1][1]
    from app import letter_log

    rows, _left = letter_log.read(_log(("XYZ-AB-PKG9-L-0014-31", None, None, "Response", None, None, None, None, None, "Closed"), sheet="OUT"))
    letters.load_log(rows, None)
    _write()
    assert "XYZ-AB-PKG9-L-0014-31 WAS SENT" in ai[0][-1][1] and "(Wrong: It pays.)" in ai[0][-1][1]
    _write(ours)
    assert "TO CHECK, SHOWN AS SENT" in ai[0][-1][1]


def test_a_field_nobody_asked_for_is_said_and_a_place_in_round_brackets_holds(ai):
    ai[1][:] = [_said("Send it by (COMPANY to confirm: 9 December 2031). [S1]", summary="It must not go out.")]
    text = _write()["text"]
    assert any("It must not go out." in f for f in text["faults"]) and text["blanks"] == ["(COMPANY to confirm: 9 December 2031)"]
    ai[1][:] = [_said("CONTRACTOR writes again (COMPANY to confirm receipt in 3 days). [S1]")]
    assert _write()["text"]["blanks"] == []


@pytest.mark.parametrize(("letter", "notes", "result", "said"), [
    ("COMPANY sends the data sheet.", [], "right", ""),
    ("Totally different words, COMPANY pays within seven days.", [], "right", "other words"),
    ("COMPANY sends the data sheet.", ["Since then: CONTRACTOR withdrew it."], "unclear", "no clear result"),
])
def test_right_holds_only_for_companys_own_words_that_nothing_overtook(ai, letter, notes, result, said):
    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    ours = next(r for r in api._list(ALL())["rows"] if r["side"] == "out")["letter"]
    ai[1][:] = [_said(letter, result="right", why="It holds.", findings=[], notes=notes)]
    text = _write(ours)["text"]
    assert text["result"] == result and (said in " ".join(text["faults"]) if said else text["faults"] == [])


def test_points_a_person_settled_are_not_open_again_for_the_next_letter(ai):
    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    ai[1][:] = [_said(decide=["Who pays?"])]
    _write()
    api.approve_draft(KEY, api.ApproveIn(version=1, settled=True), ALL())
    _write(next(r for r in api._list(ALL())["rows"] if r["side"] == "out")["letter"])
    assert "approved by a person" in ai[0][-1][1] and "Who pays?" not in ai[0][-1][1]


def test_a_fault_of_the_database_while_a_failure_is_noted_does_not_end_the_line(ai, monkeypatch):
    monkeypatch.setattr(letter_reply, "_leave", lambda _x: 1 / 0)
    ai[1][:] = ["no letter", _said()]
    assert _write()["failed"] and letter_reply._worker is None
    assert _write()["text"]["version"] == 1


def test_a_persons_name_in_a_letter_stays_as_it_is():
    from app import ai_words

    body = json.dumps({"text": {"letter": "Claude signs it.", "faults": ["Claude stopped"]}}).encode()
    got = json.loads(ai_words._json(body, ai_words._own_words("/api/letters/x/draft")))
    assert got["text"]["letter"] == "Claude signs it." and "Claude" not in got["text"]["faults"][0]


def test_contract_and_money_come_first_then_the_latest(ai, monkeypatch):
    got = []
    row = {"document_id": "d", "unread": False, "draft": None, "side": "in", "state": letters.OPEN, "dated": None}
    rows = [{**row, "letter": n, "reference": n, "due": None, "kind": k, "days_late": d} for n, k, d in (("a", "technical", 30), ("b", "contract", 0), ("c", "staff", 40), ("d", "contract", 5))]
    monkeypatch.setattr(api, "_list", lambda _s: {"rows": rows})
    monkeypatch.setattr(letter_reply, "start", lambda todo, _u: got.extend(r["letter"] for r in todo))
    api.write_letters(api.WriteIn(which="open"), ALL())
    assert got == ["d", "b", "c", "a"]


def test_a_choice_left_open_at_a_sent_letter_found_right_reaches_the_next_one(ai):
    from app import letter_log

    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    rows, _left = letter_log.read(_log(("XYZ-AB-PKG9-L-0014-31", None, None, "Response", None, None, None, None, None, "Closed"), sheet="OUT"))
    letters.load_log(rows, None)
    ai[1][:] = [_said("COMPANY sends the data sheet.", result="right", why="It holds.", findings=[], decide=["Send a new letter?"])]
    _write(next(r for r in api._list(ALL())["rows"] if r["side"] == "out")["letter"])
    _write()
    assert "found it right: open it.\nStill to decide:\n- Send a new letter?" in ai[0][-1][1] and "does not hold" not in ai[0][-1][1]


@pytest.mark.parametrize(("sentence", "said"), [
    ("CONTRACTOR may submit a change request under Article 9.", True),
    ("If CONTRACTOR considers that more time is due, it notifies COMPANY within 30 days.", True),
    ("Any adjustment of the price is reviewed later.", True),
    ("COMPANY does not accept the claim.", False),
    ("The work is in the scope, so no additional cost is due.", False),
    ("CONTRACTOR submits the drawings under Clause 7.1.9.", False),
    ("COMPANY will state its position on price and time later.", True),
    ("CONTRACTOR gives its notice within the period of Clause 9.2.", True),
    ("CONTRACTOR is free to raise a claim.", True),
    ("CONTRACTOR shall send its priced proposal.", True),
    ("COMPANY will review the cost impact after receipt of details.", True),
    ("The request for additional costs remains open.", True),
    ("COMPANY does not accept more cost until its review is done.", True),
    ("The data sheets are in the scope under Clause 7.1.9, so no additional cost is due.", False),
    ("The pressure adjustment of the valve is done in accordance with the data sheet.", False),
    ("CONTRACTOR submits the variation in wall thickness.", False),
    ("Clause 7.1.9 of Schedule C requires CONTRACTOR to submit the drawings.", False),
    ("The time from 3 to 9 May is CONTRACTOR's own cost under Clause 8.2.", False),
    ("The request for additional cost is rejected.", False),
    ("No additional cost is accepted without a change request under Article 9.", True),
    ("COMPANY has no objection to CONTRACTOR submitting a change request.", True),
    ("The request is rejected and CONTRACTOR may submit a change request.", True),
    ("The claim is rejected and CONTRACTOR may submit it again with proof.", True),
    ("COMPANY will consider the effect on the schedule later.", True),
    ("CONTRACTOR sends the drawings without delay.", False),
    ("COMPANY has no objection to the vendor and accepts no request for additional cost.", False),
    ("No additional cost is due, because Clause 7.1.9 requires CONTRACTOR to submit the drawings.", False),
])
def test_a_sentence_that_may_open_a_way_to_a_claim_is_shown(ai, sentence, said):
    ai[1][:] = [_said(f"{sentence} [S1]")]
    assert any("way to a claim" in f and sentence in f for f in _write()["text"]["faults"]) is said


@pytest.mark.parametrize(("sentence", "said"), [
    ("COMPANY will give its answer after its review of the papers.", True),
    ("After its review of the CV, COMPANY confirms its position.", True),
    ("COMPANY will answer in due course.", True),
    ("COMPANY will answer after its review, by [COMPANY to confirm: 9 December 2031].", False),
    ("COMPANY replies within 10 working days after its review.", False),
    ("CONTRACTOR sends the drawing after its own review.", False),
    ("COMPANY has no objection to the area.", False),
    ("COMPANY will answer after its review of the letter of 3 May 2031.", True),
    ("COMPANY will answer later.", True),
    ("COMPANY will review the CVs and give its answer.", True),
    ("COMPANY will answer within ten working days after its review.", False),
    ("COMPANY confirms that work starts only after review of the method statement by CONTRACTOR.", False),
    ("COMPANY issues the comments when CONTRACTOR submits the document for review.", False),
])
def test_an_answer_promised_without_a_date_is_shown(ai, sentence, said):
    ai[1][:] = [_said(f"{sentence} [S1]")]
    assert any("without a date" in f for f in _write()["text"]["faults"]) is said


def test_a_decision_only_company_can_take_is_a_place_to_fill_in(ai):
    ai[1][:] = [_said("[COMPANY to decide: approved or not approved] [S1]")]
    assert _write()["text"]["blanks"] == ["[COMPANY to decide: approved or not approved]"]
    for brief in letter_reply.BRIEF.values():
        assert "no yes, no no and no" in brief and "after a review" in brief and "COMPANY itself provide" in brief
    keep = "never replaced by a place to decide"
    assert keep in letter_reply.BRIEF[letter_reply.CHECK] and keep not in letter_reply.BRIEF[letter_reply.REPLY]


def test_the_brief_forbids_a_way_to_a_claim():
    for brief in letter_reply.BRIEF.values():
        assert "never shows the contractor a way to a claim" in brief and "softer" in brief


def test_a_refusal_passed_on_to_the_next_letter_is_not_called_unproven(ai):
    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    ai[1][:] = [_said("CONTRACTOR may submit a claim. [S1]")]
    assert any(f.startswith(letter_reply.letter_reply_checks.CLAIM_WAY) for f in _write()["text"]["faults"])
    _write(next(r for r in api._list(ALL())["rows"] if r["side"] == "out")["letter"])
    assert "a draft, not sent:" in ai[0][-1][1] and "Not proven" not in ai[0][-1][1]


def test_a_lost_step_is_handed_to_the_writer_of_the_next_letter_on_the_matter(ai):
    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    ai[1][:] = [_said(notes=["Before this letter goes: The fee in paragraph 3 is a guess."])]
    _write()
    ai[0].clear()
    ai[1][:] = [_said(notes=[])]
    _write(remark="Shorter.")
    ai[0].clear()
    _write(next(r for r in api._list(ALL())["rows"] if r["side"] == "out")["letter"])
    assert f"- {letter_reply.STEP_LOST}The fee in paragraph 3 is a guess." in ai[0][-1][1]


def test_the_pages_of_a_long_letter_that_the_ai_did_not_open_are_named(ai):
    with db.connect() as conn:
        for n in range(2, 15):
            conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('d15',?,?,20,0)", (n, f"Item {n}." if n != 12 else "\n"))
        conn.execute("UPDATE documents SET page_count=14 WHERE id='d15'")
    said = [f for f in _write()["text"]["faults"] if f.startswith("The AI did not open")]
    assert said == [letter_reply.UNOPENED_PAGES.format(n=3, pages="11, 13, 14")]
    with db.connect() as conn:
        conn.execute("UPDATE pages SET needs_ocr=1 WHERE document_id='d15' AND page_no=12")  # a scan that was never read
    ai[0].clear()
    assert letter_reply.UNOPENED_PAGES.format(n=4, pages="11, 12, 13, 14") in _write()["text"]["faults"]
    ai[0].clear()
    ai[1][:] = [lambda reader, _stop: reader.call("read_pages", {"document_id": "d15", "first_page": 11, "last_page": 14}) and _said()]
    assert letter_reply.UNOPENED_PAGES.format(n=1, pages="12") in _write()["text"]["faults"]  # opened as words, and it has none: not seen
    ai[0].clear()
    ai[1][:] = [lambda reader, _stop: reader.call("read_pages", {"document_id": "d15", "first_page": 11, "last_page": 14}) and reader.pictured.add(("d15", 12)) or _said()]
    assert [f for f in _write()["text"]["faults"] if f.startswith("The AI did not open")] == []


def test_a_sentence_that_a_person_added_and_a_new_writing_drops_is_said_until_one_is_approved(ai):
    mine = "CONTRACTOR closes the gate at night."
    text = _write()["text"]
    api.edit_draft(KEY, api.TextIn(version=text["version"], subject=text["subject"], references=text["references"], letter=f"{text['letter']}\n\n2. {mine}"), ALL())
    for _version in (3, 4):
        ai[0].clear()
        text = _write(remark="Shorter.")["text"]
        assert [f for f in text["faults"] if f.startswith(letter_reply.TYPED_LOST)] == [f"{letter_reply.TYPED_LOST}{mine}"]
    letter_reply.approve(_row_now(), text["version"], True, None)
    api.edit_draft(KEY, api.TextIn(version=text["version"], subject="Pump curves", references=text["references"], letter=text["letter"]), ALL())
    ai[0].clear()
    assert not any(f.startswith(letter_reply.TYPED_LOST) for f in _write(remark="Again.")["text"]["faults"])


def test_a_new_writing_that_keeps_a_persons_sentence_says_nothing(ai):
    text = _write()["text"]
    api.edit_draft(KEY, api.TextIn(version=text["version"], subject=text["subject"], references=text["references"], letter=f"{text['letter']}\n\n2. The gate is closed."), ALL())
    ai[0].clear()
    ai[1][:] = [_said("COMPANY does not send the data sheets.\n\n1. The gate is closed. [S1]")]
    assert not any(f.startswith(letter_reply.TYPED_LOST) for f in _write()["text"]["faults"])


def test_a_persons_sentence_that_was_kept_once_and_dropped_later_is_said_and_one_the_person_takes_out_is_not(ai):
    mine = "CONTRACTOR closes the gate at night."
    keeps = _said(f"COMPANY does not send the data sheets.\n\n1. {mine} [S1]")
    text = _write()["text"]
    api.edit_draft(KEY, api.TextIn(version=text["version"], subject=text["subject"], references=text["references"], letter=f"{text['letter']}\n\n2. {mine}"), ALL())
    ai[0].clear()
    ai[1][:] = [keeps]
    text = _write()["text"]
    assert not any(f.startswith(letter_reply.TYPED_LOST) for f in text["faults"])
    ai[0].clear()
    ai[1][:] = [_said()]
    assert f"{letter_reply.TYPED_LOST}{mine}" in _write(remark="Shorter.")["text"]["faults"]
    ai[0].clear()
    ai[1][:] = [keeps]
    text = _write()["text"]
    api.edit_draft(KEY, api.TextIn(version=text["version"], subject=text["subject"], references=text["references"], letter="COMPANY does not send the data sheets."), ALL())
    ai[0].clear()
    ai[1][:] = [_said()]
    assert not any(f.startswith(letter_reply.TYPED_LOST) for f in _write()["text"]["faults"])


@pytest.mark.parametrize("failed", [False, True])
def test_a_scanned_page_that_nobody_could_read_is_named_also_among_the_first_ten(ai, failed):
    with db.connect() as conn:
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no,needs_ocr) VALUES ('d15',2,'',0,0,1)")
        if failed:
            conn.execute("INSERT INTO page_ocr(document_id,page_no,text,char_count,engine,model,dpi,box_count,seconds,recognised_at,batch_no,error) VALUES ('d15',2,'',0,'invented','invented',150,0,1,'2031-12-01',0,'could not be read')")
        conn.execute("UPDATE documents SET page_count=2 WHERE id='d15'")
    assert letter_reply.UNOPENED_PAGES.format(n=1, pages="2") in _write()["text"]["faults"]


@pytest.mark.parametrize("edited", [False, True])
def test_a_persons_sentence_that_stands_in_an_approved_text_is_still_watched(ai, edited):
    mine = "CONTRACTOR closes the gate at night."
    text = _write()["text"]
    api.edit_draft(KEY, api.TextIn(version=text["version"], subject=text["subject"], references=text["references"], letter=f"{text['letter']}\n\n2. {mine}"), ALL())
    ai[0].clear()
    ai[1][:] = [_said(f"COMPANY does not send the data sheets.\n\n1. {mine} [S1]")]
    text = _write()["text"]
    letter_reply.approve(_row_now(), text["version"], True, None)
    if edited:  # only the subject, the sentence still stands
        api.edit_draft(KEY, api.TextIn(version=text["version"], subject="Pump curves", references=text["references"], letter=text["letter"]), ALL())
    ai[0].clear()
    ai[1][:] = [_said()]
    assert f"{letter_reply.TYPED_LOST}{mine}" in _write(remark="Shorter.")["text"]["faults"]


def test_the_writer_hears_how_far_a_letter_of_ours_is_that_only_the_log_knows():
    row = {"document_id": None, "with_question": False, "replies": [], "log_status": None, "in_log": True}
    ours = {**row, "letter": "o1", "reference": "OUR-1", "side": letters.OUT, "state": letters.WRITTEN}
    asked = {**row, "letter": "c1", "reference": "THEIRS-1", "side": "in", "state": letters.OPEN, "replies": [{"letter": "o1"}]}
    told = letter_reply._around([asked, ours], asked, frozenset(), {})
    assert f"OUR-1 | file not held | the log says: {letters.WRITTEN}" in told
    assert "THEIRS-1" not in told


def test_the_shared_way_of_deciding_stands_beside_the_papers_and_an_example_proves_nothing(ai, tmp_path, monkeypatch):
    from app import company_way_of_deciding as way

    monkeypatch.setattr(way.settings, "data_dir", tmp_path)
    (tmp_path / way.FILE_NAME).write_text(json.dumps({"decisions": [{"number": "CFC-901", "asks": "pump data sheets", "evaluation": "The value is 4711 mm.", "resolution": "No cost."}]}))
    ai[1][:] = [_said("The value is 4711 mm, as in CFC-901. [S1]")]
    text = _write()["text"]
    task = ai[0][0][1]
    assert task.startswith(way.WAY) and "4711" in task and "CFC-901" not in task
    assert any("4711" in f for f in text["faults"])  # it stands only in the example
    assert "CFC-901" in text["decide"][0] and any("as examples of how COMPANY decides" in n for n in text["notes"])


@pytest.mark.parametrize("where", [{"subject": "Answer as in CFC-901"}, {"references": ["CFC-901 dated 1 December 2031"]}])
def test_an_example_named_beside_the_letter_is_said_too(ai, tmp_path, monkeypatch, where):
    from app import company_way_of_deciding as way

    monkeypatch.setattr(way.settings, "data_dir", tmp_path)
    (tmp_path / way.FILE_NAME).write_text(json.dumps({"decisions": [{"number": "CFC-901", "asks": "pump data sheets", "evaluation": "No.", "resolution": "No cost."}]}))
    ai[1][:] = [_said(**where)]
    assert "CFC-901" in _write()["text"]["decide"][0]


def test_a_number_that_a_person_takes_over_from_a_choice_is_said_when_no_page_has_it(ai):
    ai[1][:] = [_said(decide=["Which value? Text for yes: The value is 4711 mm."])]
    text = _write()["text"]
    assert not any("4711" in f for f in text["faults"])
    api.edit_draft(KEY, api.TextIn(version=1, subject="A", references=[], letter="The value is 4711 mm. [S1]"), ALL())
    assert any("4711" in f for f in api.get_draft(KEY, ALL())["text"]["faults"])


def test_a_number_only_a_choice_holds_is_not_seen_inside_a_longer_one_of_the_letter(ai):
    ai[1][:] = [_said("The plate is 37.5 mm and weighs 37,500 kg. [S1]", decide=["Give 37 days?"])]
    assert not any(re.search(r"(?<![\w.,])37(?=, |\. )", f) for f in _write()["text"]["faults"])


def test_for_a_letter_the_doubt_on_cost_stays_a_choice(ai):
    _write()
    assert letter_reply.WAY_FOR_LETTERS in ai[0][0][1] and "never a text the app wrote" in letter_reply.BRIEF["reply"]


def test_without_the_file_of_decisions_nothing_is_said_of_examples(ai):
    text = _write()["text"]
    assert "EXAMPLE 1" not in ai[0][0][1] and text["notes"] == ["Keep a copy."]


def test_what_a_prepared_letter_settles_is_not_left_open():
    assert "shows what COMPANY's people decided" in letter_reply.BRIEF["reply"] and "asks whether it was sent" in letter_reply.BRIEF["reply"]


def test_a_firm_answer_beside_a_paper_that_was_not_held_is_said(ai):
    ai[1][:] = [_said(answers=[{"asked": "approval of a coordinator", "answer": "Conditional", "not_held": "the CV"}, {"asked": "a list", "answer": "given", "not_held": "the newest list"}, {"asked": "a date", "answer": "no", "not_held": ""}, {"asked": "a visit", "answer": "open", "not_held": "the plan"}])]
    text = _write()["text"]
    (fault,) = [f for f in text["faults"] if "could change it was not held" in f]
    assert "approval of a coordinator (not held: the CV)" in fault and "a list (not held: the newest list)" in fault and "visit" not in fault and "a date" not in fault
    assert not any("beside its answer" in f for f in text["faults"])


@pytest.mark.parametrize("answers", ["yes", None, [], [None, "no", {"answer": "yes"}], {"asked": "x"}, [{"asked": "x", "answer": "approved"}], [{"asked": "", "answer": "yes"}]])
def test_a_list_of_answers_in_another_shape_loses_no_letter_and_holds_it(ai, answers):
    ai[1][:] = [_said(answers=answers)]
    text = _write()["text"]
    assert text["letter"] and any("did not list its answers in the form" in f for f in text["faults"])


def test_a_paper_that_the_second_writing_no_longer_calls_missing_is_said(ai, second):
    one = {"asked": "the engineer", "answer": "open", "not_held": "the CV"}
    ai[1][:] = [_said(answers=[one]), json.dumps([_point()]), _said(answers=[{**one, "not_held": ""}])]
    assert any("the first said that this was not held: the CV" in f for f in _write()["text"]["faults"])


def test_in_a_long_file_the_attachment_may_stand_behind_the_letter(ai, second, monkeypatch):
    monkeypatch.setattr(letter_reply.letter_papers, "names_one", lambda _t: True)
    monkeypatch.setattr(letter_reply, "_pages_of", lambda _d: 30)
    ai[1][:] = [_said(answers=[{"asked": "approval of the coordinator", "answer": "yes"}]), "[]"]
    text = _write()["text"]
    assert len(ai[0]) == 2 and not any("attachment" in f for f in text["faults"]) and "has 30 page(s)" in ai[0][0][1]


def test_the_letter_answers_what_was_asked_and_leaves_few_choices():
    brief = letter_reply.BRIEF["reply"]
    assert "answers what was asked and stops" in brief and "at most three entries" in brief and brief.index('"answers"') < brief.index('"subject"')
    assert '"asked"' not in letter_reply.BRIEF["check"]


# ------------------------------------------------------------------------------------ the decisions read by a second session


def _point(**more):
    return {"question": "the data sheets", "letter": "COMPANY sends none", "better": "COMPANY decides it", "why": "Nobody asked", "effect": "not asked", "document_id": "contract", "page": 1, "quote": "shall send the pump data sheets before the order is placed", **more}


@pytest.fixture
def second(monkeypatch):
    monkeypatch.setattr(settings, "technical_query_second_reader_enabled", True)


def test_a_point_that_says_less_goes_back_once_and_the_second_letter_is_shown(ai, second):
    ai[1][:] = [_said(), json.dumps([_point()]), _said("[COMPANY to decide: sent or not sent]")]
    text = _write()["text"]
    systems = [s for s, _t in ai[0]]
    assert len(ai[0]) == 3 and systems[1] == letter_reply.letter_second_reader.BRIEF and systems[0] == systems[2] == letter_reply.BRIEF["reply"]
    assert "EXAMPLE 1" not in ai[0][1][1] and "THE CONTRACTOR'S LETTER TO ANSWER" in ai[0][1][1] and "COMPANY does not send the data sheets." in ai[0][1][1]
    assert "COMPANY decides it" in ai[0][2][1] and text["letter"].startswith("[COMPANY to decide")
    assert any("nobody asked about" in p for p in text["sent_back"]) and not any("nobody asked about" in f for f in text["faults"])  # worked on: it stands apart
    assert api.LetterTextOut.model_validate(text).sent_back == text["sent_back"]


@pytest.mark.parametrize("change", [{}, {"notes": ["Page 1 settles it."]}])
def test_a_point_after_which_nothing_changed_still_holds(ai, second, change):
    first = _said()
    ai[1][:] = [first, json.dumps([_point()]), json.dumps({**json.loads(first), "letter": json.loads(first)["letter"].replace(" [S1]", "\n\n[S1]"), **change})]
    text = _write()["text"]
    assert text["sent_back"] == [] and any("nobody asked about" in f and "written again after this point" in f for f in text["faults"])


def test_a_point_that_settles_needs_its_words_on_a_page(ai, second):
    ai[1][:] = [_said(), json.dumps([_point(effect="left open", better="COMPANY sends them", document_id="contract", page=1, quote="words that stand on no page of this contract at all")])]
    text = _write()["text"]
    assert len(ai[0]) == 2 and any("leaves open what a page settles" in f and "did not find the words" in f for f in text["faults"])


def test_no_point_leaves_the_first_letter_and_says_nothing(ai, second):
    ai[1][:] = [_said(), "[]"]
    text = _write()["text"]
    assert len(ai[0]) == 2 and not any("second" in x.lower() for x in [*text["faults"], *text["notes"]])


@pytest.mark.parametrize("answer", ["I agree with it.", claude_session.Answer(ended=claude_session.FAILED), claude_session.Answer(ended=claude_session.USED_UP)])
def test_a_second_reading_that_did_not_finish_keeps_the_letter_and_says_so(ai, second, answer):
    ai[1][:] = [_said(), answer]
    text = _write()["text"]
    assert text["letter"].startswith("COMPANY does not send") and any("second AI reading of the decisions did not finish" in f for f in text["faults"])


@pytest.mark.parametrize("answer", ["no form", claude_session.Answer(ended=claude_session.FAILED)])
def test_a_second_writing_that_fails_keeps_the_first_letter_with_the_point_open(ai, second, answer):
    ai[1][:] = [_said(), json.dumps([_point()]), answer]
    text = _write()["text"]
    assert text["letter"].startswith("COMPANY does not send") and any("nobody asked about" in f for f in text["faults"]) and any("none of these points is repaired" in f for f in text["faults"])


@pytest.mark.parametrize(("first", "then"), [("no", "yes"), ("open", "no")])
def test_an_answer_that_the_second_writing_turns_is_said(ai, second, first, then):
    one = {"asked": "the data sheets", "answer": first, "not_held": ""}
    ai[1][:] = [_said(answers=[one]), json.dumps([_point()]), _said(answers=[{**one, "asked": "The data  sheets", "answer": then}])]
    assert any(f"the data sheets: first {first}, now {then}" in f for f in _write()["text"]["faults"])


def test_a_request_or_a_choice_that_the_second_writing_drops_is_said(ai, second):
    a, b = ({"asked": x, "answer": "open", "not_held": ""} for x in ("the data sheets", "a visit"))
    ai[1][:] = [_said(answers=[a, b], decide=["May they visit? If yes: a day."]), json.dumps([_point()]), _said(answers=[a])]
    faults = _write()["text"]["faults"]
    assert any("a visit: first open, now not in the list" in f for f in faults) and any("no longer asks it, or in quite other words: May they visit?" in f for f in faults)


@pytest.mark.parametrize(("now", "asked"), [
    ("Is the visit of their inspectors in January allowed, and by whom? If yes: a day.", True), ("Which pump is meant? If yes: the first.", False)])  # fmt: skip
def test_a_choice_asked_in_other_words_is_no_dropped_choice(now, asked):
    first = "May their inspectors visit in January? If yes: a day."
    answers = [{"asked": "a visit", "answer": "open", "decided_by": "", "not_held": ""}]
    said = letter_reply.letter_second_reader.changed({"answers": answers, "decide": [first], "letter": ""}, {"answers": answers, "decide": [now], "letter": ""})
    assert (not said) == asked


def _dropped(before, after):
    return letter_reply.letter_second_reader._no_longer_asked([f"{x}? If yes: so." for x in before], [f"{x}? If yes: so." for x in after])


def test_a_choice_that_stays_never_answers_for_a_like_one_that_went():
    assert _dropped(["Does COMPANY approve the pipe supplier", "Does COMPANY approve the cable supplier"], ["Does COMPANY approve the cable supplier"]) == ["Does COMPANY approve the pipe supplier?"]
    assert _dropped(["May crane 12 be used on site"], ["May crane 14 be used on site"]) == ["May crane 12 be used on site?"]
    assert _dropped(["Is the visit in January [S3] allowed"], ["May they visit in January, and is it allowed [S4]"]) == []
    assert _dropped(["Is the visit in January allowed", "Is the list accepted"], ["Is the list accepted", "May they visit in January, and is it allowed"]) == []


def test_a_point_that_code_added_holds_also_when_the_letter_changed(ai, second, monkeypatch):
    point = letter_reply.letter_second_reader.by_code([{"asked": "approval of the plan", "answer": "yes"}], True)
    monkeypatch.setattr(letter_reply.letter_second_reader, "by_code", lambda *_a: point)
    ai[1][:] = [_said(), "[]", _said("Another letter. [S1]", decide=["Send it? If yes: so."])]
    text = _write()["text"]
    assert text["sent_back"] == [] and any("no file of it is held" in f for f in text["faults"])


def test_the_choices_of_the_first_writing_can_be_read_too(ai, second):
    ai[1][:] = [_said(decide=["May they visit? If yes: a day."]), json.dumps([_point()]), _said("Another letter. [S1]")]
    assert "left to a person:\n\nMay they visit?" in _write()["text"]["first_letter"]


def test_a_price_alone_does_not_keep_a_choice_shut_but_a_payment_does():
    def own(question):
        return letter_reply.letter_second_reader.own_choice([_point(effect="too firm", decision=question, question="x")], [f"{question}? If yes: so."])[0]["own"]

    assert own("Is the split of the price accepted") and own("Is the invoice form accepted") and not own("Who bears the fees") and not own("Is the advance payment accepted")


def test_a_second_writing_without_its_list_of_answers_is_said(ai, second):
    ai[1][:] = [_said(answers=[{"asked": "x", "answer": "no", "not_held": ""}]), json.dumps([_point()]), _said(answers=None)]
    assert any("could not compare its answers" in f for f in _write()["text"]["faults"])


def test_the_same_answers_again_are_not_reported_as_changed(ai, second):
    one = [{"asked": "x", "answer": "no", "not_held": ""}]
    ai[1][:] = [_said(answers=one, decide=["Send it? If yes: so."]), json.dumps([_point()]), _said(answers=one, decide=["Send it? If yes: then so."])]
    assert not any("writing" in f for f in _write()["text"]["faults"])


def test_a_fault_in_the_second_reading_never_costs_the_letter(ai, second, monkeypatch):
    monkeypatch.setattr(letter_reply.letter_second_reader, "back", lambda _p: 1 / 0)
    ai[1][:] = [_said(), "[]"]
    text = _write()["text"]
    assert text["letter"].startswith("COMPANY does not send") and any("did not finish" in f for f in text["faults"])


def test_a_letter_of_our_own_is_checked_once_as_before(ai, second):
    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    ai[1][:] = [_said(result="right", why="It holds.", findings=[])]
    _write(OURS)
    assert len(ai[0]) == 1


@pytest.mark.parametrize(("text", "names"), [("Attachment: CV of the engineer", True), ("Please find enclosed the list.", True), ("Attachments: None", False), ("Attachment(s): nil. Regards", False), ("We attach importance to it.", False), ("As in Attachment No. 1.", True), ("Attachments: no.", False)])
def test_a_letter_that_names_an_attachment_is_known(text, names):
    from app import letter_reply_checks as checks

    assert checks.names_attachment(text) is names


def test_a_firm_answer_to_a_letter_whose_attachment_is_not_held_is_said(ai, monkeypatch):
    monkeypatch.setattr(letter_reply.letter_papers, "names_one", lambda _t: True)
    ai[1][:] = [_said(answers=[{"asked": "approval of a person", "answer": "conditional"}, {"asked": "a visit", "answer": "open"}])]
    (fault,) = [f for f in _write()["text"]["faults"] if "names an attachment" in f]
    assert fault.endswith("approval of a person") and "NO FILE OF IT IS HELD" in ai[0][0][1]


_CV = "Please approve the engineer whose CV is attached to this letter for your review. We also ask for a meeting every month with your team."


@pytest.mark.parametrize(("body", "document_id", "quote", "sessions"), [
    (_CV, "d16", "the engineer whose CV is attached to this letter", 3),  # the answer rests on the paper that is not held
    (_CV, "d16", "We also ask for a meeting every month with your team", 2),  # another matter of the same letter
    (_CV, "contract", "shall send the pump data sheets before the order is placed", 2),  # a clause names no missing paper
    (_CV, "form", "the form attached to this contract shall be used for every request", 2),  # an attachment of another paper
    (_CV, "d16", "the engineer whose record is attached to this letter", 2),  # words that do not stand there
    ("Please approve the engineer whose CV we show here for your review.", "d16", "the engineer whose CV we show here for your review", 2),
])  # fmt: skip
def test_too_firm_goes_back_only_where_the_answer_rests_on_the_attachment_not_held(ai, second, body, document_id, quote, sessions):
    _paper("form", "Invented Schedule C.pdf", "3.2 The form attached to this contract shall be used for every request.")
    _paper("d16", f"{MINE}00016.pdf", _in("00016", "ENGINEER", body))
    letters.read_files()
    ai[1][:] = [_said(), json.dumps([_point(effect="too firm", document_id=document_id, quote=quote)]), _said()]
    faults = _write(f"{MINE}16")["text"]["faults"]
    assert any("only COMPANY can decide" in f for f in faults) and len(ai[0]) == sessions and "document_id d16;" in ai[0][1][1]


@pytest.mark.parametrize(("asked", "answer", "sessions"), [("approval of the coordinator", "conditional", 3), ("approval of the coordinator", "no", 2), ("approval of the coordinator", "open", 2), ("a date for the visit", "yes", 2), ("the list of approved steel mills", "yes", 2), ("Send us the list of approved vendors.", "yes", 2), ("update the list of approved mills with mill X", "yes", 3), ("the list of approved mills with mill X", "yes", 3), ("mill X on the list of approved mills", "yes", 3), ("Provide the list of approved vendors including Acme", "yes", 3), ("the list of approved mills naming Acme", "yes", 3), ("list of approved welders deployed offshore", "yes", 3), ("add mill X to the list of approved mills", "yes", 3), ("add vendor X to the approved vendor list", "yes", 3), ("to have the engineer approved before the start", "yes", 3)])
def test_an_approval_beside_an_attachment_not_held_goes_back_by_code(ai, second, monkeypatch, asked, answer, sessions):
    monkeypatch.setattr(letter_reply.letter_papers, "names_one", lambda _t: True)
    ai[1][:] = [_said(answers=[{"asked": asked, "answer": answer}]), "[]", _said(answers=[{"asked": asked, "answer": "open"}])]
    _write()
    assert len(ai[0]) == sessions and ("no file of it is held" in ai[0][-1][1].split("THE POINTS:")[-1]) == (sessions == 3)


def test_a_source_number_with_a_letter_behind_it_is_a_source_of_its_own(ai):
    _paper("other", "Invented Schedule C.pdf", "4.2 The gate opens for persons on the list only.")
    both = [_source(6), {**_source(6, doc="other", quote="gate opens for persons on the list only", clause="4.2"), "n": "6a"}]
    ai[1][:] = [lambda reader, _stop: (reader.call("read_pages", {"document_id": "other", "first_page": 1}), _said("CONTRACTOR sends the data sheets first [S6].\n\nOnly persons on the list enter [S6, S6a].", sources=both, notes=["See [S6a]."]))[1]]
    text = _write()["text"]
    assert text["blanks"] == [] and "[S6][S7]" in text["letter"] and "[S7]" in text["notes"][0]
    assert [(s["n"], s["document_id"], s["found"]) for s in text["sources"]] == [(6, "contract", "yes"), (7, "other", "yes")]


@pytest.mark.parametrize(("words", "shown", "blanks"), [
    ("First [S6a]. Then (S7).", "First [S8]. Then (S7).", []),  # a number that stands anywhere is never given away: "(S7)" is still named
    ("First (S6a).", "First [S7].", []),
    ("First [S6a, p. 3].", "First [S7].", []),
    ("First [S6, 6a].", "First [S6][S7].", []),
    ("All [S5-S6a].", "All [S5-S6a].", ["[S5-S6a]"]),  # which numbers stand between is not known
    ("All [S1a].", "All [S1a].", ["[S1a]"]),  # the list has no such source
    ("Form S6a of steel grade S355N [S6]. [S355N or S355M: COMPANY to confirm]", "Form S6a of steel grade S355N [S6]. [S355N or S355M: COMPANY to confirm]", ["[S355N or S355M: COMPANY to confirm]"]),
])  # fmt: skip
def test_only_a_mark_of_a_source_in_the_list_is_renamed(words, shown, blanks):
    from app import letter_reply_checks as checks

    form = checks._plain_numbers({"subject": "x", "letter": words, "references": [], "decide": [], "notes": [], "sources": [{"n": x} for x in (1, 2, 3, 4, 5, 6, "6a")]})
    said = checks.again({"subject": "x", "references": [], "letter": form["letter"], "findings": [], "decide": [], "sources": []}, [])
    assert (said["letter"], said["blanks"]) == (shown, blanks) and form["sources"][-1]["n"] == (8 if "S7)" in words else 356 if "S355" in words else 7)


def test_a_range_never_takes_in_a_renamed_source():
    from app import letter_reply_checks as checks

    form = checks._plain_numbers({"subject": "x", "letter": "All [S2-S4]. One [S8a].", "references": [], "decide": [], "notes": [], "sources": [{"n": x} for x in (1, 2, 4, 8, "8a")]})
    assert form["letter"] == "All [S2-S4]. One [S9]." and form["sources"][-1]["n"] == 9


def test_the_wrong_source_of_a_clause_is_said_until_the_sentence_changes(ai):
    ai[1][:] = [_said("Permits follow Clause 9.4.2 [S1][S2].\n\nThe rest stands [S1].", sources=[_source(1), _source(2)])]
    first = _write()["text"]
    told = lambda t: any("behind it do" in f for f in t["faults"])  # noqa: E731
    one = api.edit_draft(KEY, api.TextIn(version=first["version"], subject="x", references=[], letter="Permits follow Clause 9.4.2 [S1].\n\nThe rest stands [S1]."), ALL())["text"]
    gone = api.edit_draft(KEY, api.TextIn(version=one["version"], subject="x", references=[], letter="Permits are asked for [S1].\n\nThe rest stands [S1]."), ALL())["text"]
    assert (told(first), told(one), told(gone)) == (True, True, False)


def test_the_id_of_a_paper_proves_no_number(ai, monkeypatch):
    _paper("a1-30-b", f"{MINE}00017.pdf", _in("00017", "ACCESS", "Please open the gate."))
    letters.read_files()
    ai[1][:] = [_said("Reply within 30 days [S1].")]
    assert any("Numbers in the letter" in f and "30" in f for f in _write(f"{MINE}17")["text"]["faults"])


@pytest.mark.parametrize(("sentence", "clause", "told"), [
    ("Permits follow Clause 9.4.2. [S1]", "7.1.9", True),
    ("Permits follow Clause 9.4.2 [S1].", "7.1.9", True),
    ("Permits follow Clause 7.1 [S1].", "", False),  # its part 7.1.9 stands on the page
    ("Permits follow Clause 7.1.91 [S1].", "", True),
    ("Permits follow Clause 9.4.2 in the General Terms [S1].", "7.1.9", True),
    ("Permits follow Clause **9.4.2** of the Contract, Rev. 2 [S1].", "7.1.9", True),
    ("The pipe section 12.5 m long came on (27.12.31) [S1].", "7.1.9", False),
    ("Permits follow Clause 9.4.2 [S9].", "7.1.9", False),  # no such source: said as not found
    ("Permits follow Clause 9.4.2 and Clause 7.1.9 [S1].", "", False),
    ("The data sheets come first (7.1.9). [S1]", "", False),  # it stands on the page
    ("The data sheets come first, Article 9.4.2 [S1].", "9.4.2", False),  # the source is said to be that clause: another check looks whether it is seen
    ("Clause 9.4.2 does not carry this; Clause 7.1.9 governs [S1].", "", False),
    ("Permits follow Clause 9.4.2.", "7.1.9", False),  # no source behind it
    ("The pipe is 1.5 m deep [S1].", "7.1.9", False),
    ("The pipe is deep (1.5 m) and was laid on (27.12.2031) [S1].", "7.1.9", False),
    ("Permits follow Art. 9.4.2 [S1].", "7.1.9", True),
    ("Permits follow Clause No. 9.4.2 [S1].", "7.1.9", True),
])  # fmt: skip
def test_a_clause_whose_source_is_about_something_else_is_said(ai, sentence, clause, told):
    ai[1][:] = [_said(f"COMPANY answers.\n\n1. {sentence}\n\n2. The rest stands [S1].", sources=[_source(clause=clause)])]
    assert any("behind it does not show it" in f for f in _write()["text"]["faults"]) is told


_TWO = ["May the second user enter [S1]? If yes: he may.", "Which day? If yes: Monday."]
_FIRM = ["Is the refusal of the second user right? If yes: it stands. Letter stands: yes"]


@pytest.mark.parametrize(("decision", "more", "decide", "sessions"), [
    ("May the second user enter?", {}, _TWO, 3), ("may the second user enter", {}, _TWO, 3), ("Which day? If yes: Monday.", {}, _TWO, 3),
    ("May the third user enter?", {}, _TWO, 2), ("May the second user enter?", {}, [], 2),  # no such choice
    ("", {}, _TWO, 2), (None, {}, _TWO, 2), (["Which day?"], {}, _TWO, 2), ("?", {}, ["? If yes: x"], 2),
    ("Is the refusal of the second user right?", {}, _FIRM, 2),  # the letter answers, a person only agrees
    ("Is the refusal of the second user right?", {}, ["Is the refusal of the second user right? **Letter stands:** yes"], 2),
    ("May the second user enter?", {"quote": "", "page": None}, _TWO, 2), ("May the second user enter?", {"quote": "words that stand on no page of this contract at all"}, _TWO, 2),
    # refused by the rules while the doubt is listed
    ("Does COMPANY accept the cost?", {}, ["Does COMPANY accept the cost? If no: the letter stays."], 2), ("May the second user enter?", {"question": "more time"}, _TWO, 2),
    ("May the second user enter?", {"question": "to be paid for the crane"}, _TWO, 2),
])  # fmt: skip
def test_a_letter_firmer_than_its_own_open_choice_goes_back_with_a_page(ai, second, decision, more, decide, sessions):
    ai[1][:] = [_said(decide=decide), json.dumps([_point(effect="too firm", decision=decision, **more)]), _said("[COMPANY to decide: the second user]", decide=decide)]
    text = _write()["text"]
    assert len(ai[0]) == sessions and text["letter"].startswith("[COMPANY to decide") == (sessions == 3)
    if sessions == 3:  # the writer is told which choice, and what to do when a clause settles it
        question = "Which day?" if decision.startswith("Which") else "May the second user enter?"
        assert f"settles what its own list leaves to COMPANY: {question}" in ai[0][2][1] and "Only when nothing settles it, the letter holds the place" in ai[0][2][1]
    else:
        assert any("Better: COMPANY decides it" in f for f in text["faults"])


def test_the_second_reader_and_the_writer_know_what_a_firm_letter_may_rest_on():
    brief = letter_reply.letter_second_reader.BRIEF
    assert '"decision": ""' in brief and "nothing settles that matter, copy the question of the entry word for word" in brief
    for text in (brief, letter_reply.letter_second_reader.BACK):
        for ground in ("a clause", "a letter COMPANY has sent", "the query that answers it", "people have prepared", "COMPANY's person wants changed", "a letter on the same request", "accepts no request for more cost or time", "a conditional yes whose papers were read"):
            assert ground in text


def _lists(*lines, number="00016", body="Please approve the persons."):
    return _in(number, "PERSONS", body).replace("Attachment(s):    No", "Attachment(s):    " + "\n".join(lines))


def test_some_attachments_missing_is_told_to_the_writer_the_second_reader_and_the_engineer(ai, second):
    _paper("d16", f"{MINE}00016.pdf", _lists("1. CV of the first person", "2. CV of the second person,", "   with its certificates", "3. Chart"))
    _paper("a16", f"{MINE}00016 CV.pdf", "Invented CV.")
    _paper("u16", f"{MINE}00016 Chart.pdf", "", status="no_searchable_content")
    letters.read_files()
    ai[1][:] = [_said(), "[]"]
    faults = _write(f"{MINE}16")["text"]["faults"]
    (fault,) = [f for f in faults if "lists 3 attachments" in f]
    assert "holds 1 file with it" in fault and "CV of the second person, with its certificates" in fault and "1 more file of this letter is held" in fault and "Chart.pdf" not in fault
    for session in ai[0]:
        assert "THE PAPERS THAT CAME WITH THIS LETTER" in session[1] and "- 2. CV of the second person" in session[1] and "- a16 | " in session[1]


def test_all_attachments_held_or_none_listed_raises_nothing(ai):
    _paper("d16", f"{MINE}00016.pdf", _lists("1. CV of the first person"))
    _paper("a16", f"{MINE}00016 CV.pdf", "Invented CV.")
    letters.read_files()
    assert not any("attachment" in f for f in _write(f"{MINE}16")["text"]["faults"]) and "- 1. CV" in ai[0][0][1]
    ai[0].clear()
    assert not any("attachment" in f for f in _write()["text"]["faults"]) and "THE PAPERS THAT CAME" not in ai[0][0][1]


@pytest.mark.parametrize(("foot", "said"), [
    ("Attachment(s):    No\nReply required:   Yes", []), ("Attachments: N/A", []), ("Attachments:\nReply required: Yes", None), ("Attachment(s):\nReply required:\nReply date:\nYes\nYes\nN/A", None), ("Attachment(s):\nYes\nReply required: No", [letter_reply.letter_papers.UNNAMED]), ("Kind words only", None),
    ("Attachment(s): Vendor list\nReply required: No", ["Vendor list"]),
    ("Attachments:\n\n1. One\n2) Two\nand more\n\nPage 1 of 1", ["1. One", "2) Two and more"]),
    ("Enclosures (s)\nAttachment 1: Plan\nAttachment 2: List\ncc: file", ["Attachment 1: Plan", "Attachment 2: List"]),
    ("The Attachment II of the contract says so.", None), ("as in\nAttachment II\nof the contract", None),
    ("Attachments: No objection form", ["No objection form"]),
    ("Attachment(s):\nNo\nReply required:\nYes", []), ("Attachment(s):\n\nYes\n1. One\n2. Two\nReply required: Yes", ["1. One", "2. Two"]),
    ("Attachments: 1. One\n\n2. Two\n\n3. Three\nReply required: No", ["1. One", "2. Two", "3. Three"]),
    ("Attachments:\n1\nOne\n2.\nTwo\nReply required: No", ["1. One", "2. Two"]),
    ("Attachments:\n1. One\na) part\n- part\n1. inner\n2. Two\nReply required: No", ["1. One a) part - part 1. inner", "2. Two"]),
    ("Attachments:\n(1) One\n(2) Two\nReply required: No", ["(1) One", "(2) Two"]),
    ("Attachments:\nATT1 Plan\nATT2_List\nReply required: No", ["ATT1 Plan", "ATT2_List"]),
    ("Attachments:\n1\n01-One\n2\n01-Two\nReply required: No", ["1. 01-One", "2. 01-Two"]), ("Attachments: 1. 7-One 2. 7-Two", ["1. 7-One", "2. 7-Two"]),
    ("Attachment(s)\n:\n1. One\n2. Two", ["1. One", "2. Two"]), ("Attachments: None attached", []), ("Attachments: Not applicable (N/A)", []), ("Attachments: No, see letter 5", []),
    ("Attachments: No    Reply required: Yes", []), ("Attachments: Yes [ ] No [x]", None), ("Attachments:\ni. One\nii. Two\niii. Three", ["i. One", "ii. Two", "iii. Three"]),
    ("Attachments:\n\u2022One\n\u2022Two", ["\u2022One", "\u2022Two"]),
    ("Attachments: 1. One\n===== page 2\nQUOTATION\nAttachments: None", ["1. One"]), ("Attachments: No\n===== page 2\nQUOTATION\nAttachments: 1. Price 2. Terms", None),
    ("Attachments:\n1. One\n2. Two\nsize 1.25 m\n3.10850-Plan\n4. Four", ["1. One", "2. Two size 1.25 m", "3.10850-Plan", "4. Four"]), ("Attachments: as listed:\n1. One\n2. Two", ["1. One", "2. Two"]),
    ("Attachment(s):\n\u2610 No\n\u2612 Yes\nReply required: No", None), ("Attachments: Yes, Drawing No. 12\n2. CV", ["Drawing No. 12", "2. CV"]), ("Attachments:\nNo.\n1. CV\n2. Chart", ["1. CV", "2. Chart"]),
    ("Attachments\n1. One\n===== page 2\nQUOTATION\nAttachments: None", None), ("===== page 2\nQUOTATION\nAttachments: None", None), ("Attachments\n1. One\n2. Two", ["1. One", "2. Two"]),
    ("Attachments: 1. One 2. Two of 5\nReply required: No", ["1. One", "2. Two of 5"]),
    ("Attachments: as listed below:\n1. One\n2. Two", ["1. One", "2. Two"]),
])  # fmt: skip
def test_the_letters_own_list_is_read(foot, said):
    assert letter_reply.letter_papers.listed(f"Dear Sir,\nPlease read.\nYours faithfully,\n{foot}\n") == said


def test_a_second_copy_of_the_letter_is_no_paper_of_its_list(ai):
    _paper("d16", f"{MINE}00016.pdf", _lists("1. CV of the first person"))
    _paper("w16", f"{MINE}00016.docx", _lists("1. CV of the first person"))
    letters.read_files()
    row = next(r for r in api._list(ALL())["rows"] if r["letter"] == f"{MINE}16")
    assert row["document_id"] == "d16"  # the PDF, not the Word file
    (fault,) = [f for f in _write(f"{MINE}16")["text"]["faults"] if "attachment" in f]  # said once
    assert "holds no files with it" in fault and "The letter itself once more" in ai[0][0][1]


def test_a_file_that_the_caller_may_not_open_is_counted_and_never_named(ai, second):
    _paper("d16", f"{MINE}00016.pdf", _lists("1. CV of the first person"))
    _paper("s16", f"{MINE}00016 PAYROLL.pdf", "", status="no_searchable_content")
    _paper("r16", f"{MINE}00016 DIVORCE.pdf", "Invented words.")
    letters.read_files()
    ai[1][:] = [_said(), "[]"]
    with pytest.MonkeyPatch.context() as m:
        m.setattr(letter_reply, "Gate", type("G", (letter_reply.Gate,), {"__call__": lambda self, ids: super(type(self), self).__call__(frozenset(ids) - {"r16", "s16"})}))
        text = _write(f"{MINE}16")["text"]
    everything = json.dumps(text) + "".join(x[1] for x in ai[0])
    assert "2 more files of this letter are held" in " ".join(text["faults"]) and "PAYROLL" not in everything and "DIVORCE" not in everything


def test_a_second_writing_that_breaks_is_said(ai, second, monkeypatch):
    run = letter_reply._second_read

    def broken(*a, ask, **k):
        return run(*a, ask=lambda brief, *b, **c: 1 / 0 if c["step"] == letter_reply.STEP else ask(brief, *b, **c), **k)

    monkeypatch.setattr(letter_reply, "_second_read", broken)
    ai[1][:] = [_said(), json.dumps([_point()])]
    faults = _write()["text"]["faults"]
    assert any("nobody asked about" in f for f in faults) and any("none of these points is repaired" in f for f in faults)


def test_none_in_a_paper_behind_the_letter_never_takes_the_warning_away(ai):
    text = _in("00016", "PERSONS", "Please approve the persons.\nAttachment(s): 1. CV of A\n2. CV of B").replace("Attachment(s):    No", "")
    _paper("d16", f"{MINE}00016.pdf", text + "\nQUOTATION\nAttachments: None\n")
    letters.read_files()
    assert any("names an attachment that the app does not hold" in f for f in _write(f"{MINE}16")["text"]["faults"]) and "NO FILE OF IT IS HELD" in ai[0][0][1]


def test_a_longer_file_of_the_letter_may_hold_its_papers(ai):
    _paper("d16", f"{MINE}00016.pdf", _lists("1. CV of the first person"))
    _paper("z16", f"{MINE}00016 all.pdf", _lists("1. CV of the first person") + "\nCV")
    with db.connect() as conn:
        conn.execute("UPDATE documents SET page_count = CASE id WHEN 'z16' THEN 12 ELSE 2 END")
    letters.read_files()
    (fault,) = [f for f in _write(f"{MINE}16")["text"]["faults"] if "attachment" in f]
    assert "or in a longer file of this letter" in fault and "See whether" not in fault and "NO FILE OF IT IS HELD" not in ai[0][0][1]


@pytest.mark.parametrize("foot", [
    "Attachment(s):\n\u2610 No\n\u2612 Yes, 2 files", "Attachment(s):\n[ ] No\n[x] Yes: CV of A", "Attachment(s):\n\u2610 None\n\u2612 CV of A", "Attachment(s):\n\u2610 N/A\n\u2612 Yes",
    "Attachments:\nNo.\n1\nCV of A\n2\nChart", "Attachments: No.\nAttachment 1 CV\nAttachment 2 chart", "Attachments: No.\nAttachment I CV of A\nAttachment II CV of B", "Attachments\nNo.\nTitle\n1\nCV of Attachment I", "Enclosures: nil, Attachment I: CV of A",
    "Enclosures: nil, Attachments: CV of A",
    "as per attachment.\nRegards,\nA. Person\nDear Sir,\nOur offer.\nYours faithfully,\nAttachments: None", "Attachment 1: CV of A\nRegards,\nDear Sir,\nYours faithfully,\nAttachments: None",
    "Encl. CV of A\nThanking you,\n===== page 2 =====\nYours faithfully,\nAttachments: None",
])  # fmt: skip
def test_a_foot_that_is_read_wrongly_never_silences_the_old_warning(foot):
    text = f"Dear Sir,\nPlease approve the persons.\n{foot}\nReply required: Yes\n"
    assert letter_reply_checks.names_attachment(text) and letter_reply.letter_papers.names_one(text)


def test_a_copy_of_equal_length_holds_no_papers(ai):
    _paper("d16", f"{MINE}00016.pdf", _lists("1. CV of the first person"))
    _paper("w16", f"{MINE}00016.docx", _lists("1. CV of the first person"))
    with db.connect() as conn:
        conn.execute("UPDATE documents SET page_count = 2")
    letters.read_files()
    faults = " ".join(_write(f"{MINE}16")["text"]["faults"])
    assert "NO FILE OF IT IS HELD" in ai[0][0][1] and "longer file" not in faults and "See whether" in faults


def test_a_list_of_one_very_long_line_is_read_at_once():
    start = time.perf_counter()
    letter_reply.letter_papers.listed("Attachments: " + "." * 50_000 + "a\nattachment" + " " * 50_000 + "x")
    assert time.perf_counter() - start < 1


@pytest.mark.parametrize(("body", "names"), [
    ("As in Attachment II of the contract.", False), ("See Schedule B Attachment IA and Attachment 3 to the Contract.", False), ("We attach great importance to it.", False),
    ("The CV is attached.", True), ("This letter attaches the plan.", True), ("See the attachment and approve.", True), ("Refer to Enclosures.", True), ("Attachment 1 shows the chart.", True), ("As per attachment II of the contract and the attachment.", True),
    *((x, True) for x in ("The attachment is the CV of A.", "We send the attachments via e-mail.", "See the attachment in PDF.", "Refer to Attachment I for the CVs.", "Approve the recovery schedule in attachment.",
                          "The recovery schedule as Attachment 1.", "The schedule and attachments.", "Attachment 1 of the contract claim.", "Attachment 1 to Contract Amendment 3 is for signature.", "x" * 2400 + " the CV is attached.")),
])
def test_a_list_that_says_none_is_believed_unless_the_letter_sends_something(body, names):
    assert letter_reply.letter_papers.names_one(_in(body=body)) is names


def test_an_earlier_and_a_later_letter_of_the_same_sender_are_named(ai):
    _paper("d16", f"{MINE}00016.pdf", _in("00016", "SECOND LETTER", f"We remind COMPANY of our letter {MINE}00015 and of {MINE}00009."))
    _paper("d17", f"{MINE}00017.pdf", _in("00017", "THIRD LETTER", yours=f"{MINE}00016"))
    letters.read_files()
    ai[1][:] = [_said("The first reply. [S1]"), _said()]
    _write()
    _write(f"{MINE}16")
    task = ai[0][1][1]
    names, later = task.index("THAT THIS ONE NAMES"), task.index("THAT NAME THIS ONE")
    assert names < task.index("| document d15", names) < later and f"{MINE}00009 | not among the letters" in task and "document d17" in task[later:]
    assert "The reply to" in task and "The first reply." in task  # so that two letters never say two things


def test_the_letter_stands_before_a_longer_paper_with_its_number(storage):  # noqa: F811
    _paper("z15", f"{MINE}00015 invoice.pdf", _in(subject="ANOTHER SUBJECT"))
    with db.connect() as conn:
        conn.execute("UPDATE documents SET page_count = CASE id WHEN 'z15' THEN 31 ELSE 2 END")
    letters.read_files()
    row = next(r for r in api._list(ALL())["rows"] if r["letter"] == KEY)
    assert row["document_id"] == "d15" == row["read_from"] and row["subject"] == "REQUEST FOR PUMP DATA SHEETS"


def test_a_fault_after_the_second_reading_keeps_its_points(ai, second, monkeypatch):
    monkeypatch.setattr(letter_reply.letter_second_reader, "changed", lambda *_a: 1 / 0)
    ai[1][:] = [_said(), json.dumps([_point()]), _said("Another letter. [S1]")]
    text = _write()["text"]
    assert text["letter"].startswith("COMPANY does not send") and any("nobody asked about" in f for f in text["faults"]) and not any("reading of the decisions did not finish" in f for f in text["faults"])


def test_a_file_that_came_after_the_text_is_said_and_the_first_writing_can_be_read(ai, second):
    ai[1][:] = [_said(), json.dumps([_point()]), _said("Another letter. [S1]")]
    text = _write()["text"]
    assert api.LetterTextOut.model_validate(text).model_dump()["first_letter"] == text["first_letter"]  # the page gets only what the model names
    assert "The first letter:\n\nCOMPANY does not send" in text["first_letter"] and "[S1]" not in text["first_letter"]
    assert not any("came in after" in f for f in text["faults"])
    _paper("n15", f"{MINE}00015 CV.pdf", "Invented CV.")
    letters.read_files()
    row = next(r for r in api._list(ALL())["rows"] if r["letter"] == KEY)
    later = letter_reply.shown(row)["text"]["faults"]
    assert later[0].startswith("1 file of this letter came in after") and later[1:] == text["faults"]
    letter_reply.edit(row, letter_reply.shown(row)["text"]["version"], "S", [], "Changed. [S1]", None, [])
    assert sum("came in after" in f for f in letter_reply.shown(row)["text"]["faults"]) == 1


def _row_now():
    return next(r for r in api._list(ALL())["rows"] if r["letter"] == KEY)


def test_a_second_file_of_the_same_letter_never_takes_the_reply_from_the_page(ai):
    _write()
    row = _row_now()
    letter_reply.edit(row, letter_reply.shown(row)["text"]["version"], "S", [], "A person's words. [S1]", None, [])
    _paper("p15", "Another paper.pdf", "Invented words.")
    _paper("c15", f"{MINE}00015 copy.pdf", _in())
    letters.read_files()
    with db.connect() as conn:
        conn.execute("UPDATE letter_replies SET document_id='p15'")
    assert letter_reply.shown(_row_now())["text"] is None  # a file that is no copy of this letter
    with db.connect() as conn:
        conn.execute("UPDATE letter_replies SET document_id=(SELECT id FROM documents WHERE id IN ('d15','c15') AND id<>?)", (_row_now()["document_id"],))
    text = letter_reply.shown(_row_now())["text"]
    assert text["letter"].startswith("A person's words") and any("another file with the same letter number" in f for f in text["faults"])
    assert letter_reply.states([_row_now()])[KEY] == "written" and letter_reply.kept(_row_now())


def test_a_later_letter_that_the_text_did_not_know_is_said_and_holds(ai, monkeypatch):
    monkeypatch.setattr("app.technical_query_inbox.today", lambda: date(2031, 12, 20))
    _write()
    assert not any("wrote again on this matter" in f for f in letter_reply.shown(_row_now())["text"]["faults"])
    _paper("d16", f"{MINE}00016.pdf", _in("00016", dated="December 12th, 2031", subject=_row_now()["subject"]))
    letters.read_files()
    row = _row_now()
    text = letter_reply.shown(row)["text"]
    assert any("wrote again on this matter" in f and "00016" in f for f in text["faults"])
    with pytest.raises(letter_reply.NotNow):
        letter_reply.approve(row, text["version"], False, None)
    assert not any("wrote again on this matter" in f for f in _write()["text"]["faults"])  # written afresh: now it had it


def test_one_marked_sentence_does_not_cover_a_payment_without_a_source(ai):
    ai[1][:] = [_said("COMPANY does not send the data sheets.\n\n1. CONTRACTOR sends them first (7.1.9). [S1]\n\n2. CONTRACTOR has no right to more time and bears the whole cost.\n\n3. COMPANY pays the invoice in full within 7 days.")]
    fault = next(f for f in _write()["text"]["faults"] if f.startswith(letter_reply_checks.NO_SOURCE))
    assert "bears the whole cost" in fault and "in full within 7 days" in fault and "sends them first" not in fault


def test_a_right_that_the_second_writing_takes_out_and_a_leave_that_it_gives_are_said(ai, second):
    one = "COMPANY agrees when CONTRACTOR sends the pump data sheets first. [S1]"
    ai[1][:] = [_said(f"{one} COMPANY keeps its right to suspend the work. COMPANY welcomes the visit."), json.dumps([_point()]), _said(f"{one} CONTRACTOR may order the valves first. [S1]")]
    text = _write()["text"]
    assert any("took this out, or says it otherwise: COMPANY keeps its right to suspend the work." in f and "visit" not in f for f in text["faults"])
    assert any("newly says this, or says it otherwise: CONTRACTOR may order the valves first." in f for f in text["faults"])
    assert "- COMPANY welcomes the visit." in text["first_letter"]


def _status(document_id, status):
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status=? WHERE id=?", (status, document_id))


def test_an_unrelated_letter_that_is_read_again_does_not_take_a_persons_words_from_the_next_writing(ai):
    _paper("d77", f"{MINE}00077.pdf", _in("00077", dated="October 1st, 2031", subject="PAINT FOR THE GATE HOUSE"))
    letters.read_files()
    _write()
    letter_reply.edit(_row_now(), letter_reply.shown(_row_now())["text"]["version"], "S", [], "A person's own words. [S1]", None, [])
    _status("d77", "processing")
    text = _write(remark="Shorter.")["text"]
    assert "A person's own words." in ai[0][-1][1] and letter_reply.OLD_NOT_GIVEN not in text["faults"]


def test_a_text_whose_own_paper_cannot_be_read_now_is_not_given_and_that_is_said(ai):
    _paper("other", "Invented Schedule C.pdf", "Invented words of another paper.")
    ai[1][:] = [lambda reader, _stop: reader.call("read_pages", {"document_id": "other", "first_page": 1}) and _said()]
    _write()
    _status("other", "processing")
    ai[1][:] = [_said()]
    text = _write(remark="Shorter.")["text"]
    assert "THE TEXT THAT STANDS NOW" not in ai[0][-1][1] and letter_reply.OLD_NOT_GIVEN in text["faults"]


def test_a_letter_that_is_held_but_cannot_be_read_is_named_to_the_person_and_counted_for_the_ai(ai):
    _paper("d12", f"{MINE}00012.pdf", _in("00012", dated="October 1st, 2031", subject="AN EARLIER REQUEST"))
    _paper("d20", f"{MINE}00020.pdf", _in("00020", body=f"We remind of our letter {MINE}00012."))
    letters.read_files()
    _status("d12", "processing")
    text = _write(f"{MINE}20")["text"]
    assert any("held, but the AI could not read them" in f and "00012" in f for f in text["faults"]) and "1 letter(s) that this one names" in ai[0][-1][1]


def test_a_tick_stands_only_for_the_points_that_were_shown(ai):
    ai[1][:] = [_said(decide=["Send it? If yes: so."])]
    text = _write()["text"]
    with pytest.raises(letter_reply.NotNow, match="Something new"):
        letter_reply.approve(_row_now(), text["version"], True, None, seen="another")
    letter_reply.approve(_row_now(), text["version"], True, None, seen=text["points_key"])
    assert letter_reply.shown(_row_now())["text"]["approved_at"]


def test_a_note_that_asks_for_a_decision_holds(ai):
    ai[1][:] = [_said(notes=[f"To know: {x}" for x in ("COMPANY must decide whether the visit goes on.", "Before signing, confirm that the vendor list is the newest.", "Approval of him must be decided by a person first.", "This needs COMPANY's decision.", "The valve is open.", "Drawings must be approved by COMPANY.", "The contract says that COMPANY must approve drawings in 14 days.", "Keep a copy.")])]
    fault = [f for f in _write()["text"]["faults"] if f.startswith(letter_reply_checks.NOTE_DECIDES)]
    assert len(fault) == 1 and "the visit goes on" in fault[0] and "vendor list" in fault[0] and "Approval of him" in fault[0] and "14 days" not in fault[0] and "needs COMPANY's" in fault[0] and "valve" not in fault[0] and "Drawings" not in fault[0] and "copy" not in fault[0]


@pytest.mark.parametrize(("note", "shown", "holds"), [
    ("Before this letter goes: Hold it until the bank has answered.", "Hold it until the bank has answered.", True), ("**Before this letter goes:** The fee in paragraph 3 is a guess.", "The fee in paragraph 3 is a guess.", True),
    ("before this letter goes - Fill in the signatory's name.", "Fill in the signatory's name.", True), ("The fee in paragraph 3 is a guess.", "The fee in paragraph 3 is a guess.", True),
    ("To know: The gate has two locks.", "The gate has two locks.", False), ("**To know:** Also look at: the older drawing.", "Also look at: the older drawing.", False), ("To know: [S1] The gate has two locks.", "[S1] The gate has two locks.", False),
    ("To know: -5 \u00b0C is the lowest value.", "-5 \u00b0C is the lowest value.", False), ("**To know:** \u22655 bar is the limit.", "\u22655 bar is the limit.", False), ("To know \u2013 -5 is the value.", "-5 is the value.", False), ("To know -5 is the value.", "To know -5 is the value.", True),
    ("To know: A manager has to approve the amount.", "A manager has to approve the amount.", True), ("To know whether it fits, ask the bank.", "To know whether it fits, ask the bank.", True)])  # fmt: skip
def test_the_writers_own_mark_says_whether_a_note_holds_and_a_note_without_one_holds(ai, note, shown, holds):
    """The re-check of 28 Dec 2026: 13 of 15 new wordings of a step before the letter goes held nothing."""
    ai[1][:] = [_said(notes=[note])]
    text = _write()["text"]
    assert text["notes"] == [shown] and any(f.startswith(letter_reply_checks.NOTE_DECIDES) and letter_reply_checks.clean(shown) in f for f in text["faults"]) is holds
    assert [f for f in letter_reply.shown(_row_now())["text"]["faults"]] == text["faults"]  # also after it was stored


def test_notes_in_one_text_are_read_line_by_line(ai):
    ai[1][:] = [_said(notes="To know: The gate has two locks.\nThe fee in paragraph 3 is a guess.")]
    text = _write()["text"]
    assert text["notes"] == ["The gate has two locks.", "The fee in paragraph 3 is a guess."] and text["faults"] == [f"{letter_reply_checks.NOTE_DECIDES}The fee in paragraph 3 is a guess."]


STEP = "Before this letter goes: Hold it until the bank has answered."


@pytest.mark.parametrize(("then", "said"), [([], True), (["To know: The bank has not answered yet."], True), (["Before this letter goes: Wait until the bank has answered; hold it."], False), (["Before this letter goes: Fill in the name."], True)])
def test_a_step_that_the_second_writing_or_the_next_version_drops_is_said(ai, second, then, said):
    ai[1][:] = [_said(notes=[STEP]), json.dumps([_point()]), _said("COMPANY keeps the first gate. [S1]", notes=then)]
    assert any(f.startswith(letter_reply.letter_second_reader.STEP_GONE) and "the bank has answered" in f for f in _write()["text"]["faults"]) is said
    ai[0].clear()
    ai[1][:] = [_said(notes=[STEP]), "[]"]
    _write()
    ai[0].clear()
    ai[1][:] = [_said(notes=then), "[]"]
    assert any(f.startswith(letter_reply.STEP_LOST) and "the bank has answered" in f for f in _write(remark="Shorter.")["text"]["faults"]) is said


def test_a_step_that_was_dropped_is_said_again_by_the_versions_after_until_one_is_approved(ai):
    ai[1][:] = [_said(notes=[STEP])]
    _write()
    ai[1][:] = [_said(notes=[])]
    for _version in (2, 3):
        ai[0].clear()
        text = _write(remark="Shorter.")["text"]
        assert any(f.startswith(letter_reply.STEP_LOST) and "the bank has answered" in f for f in text["faults"])
    letter_reply.approve(_row_now(), text["version"], True, None)
    ai[0].clear()
    assert not any(f.startswith(letter_reply.STEP_LOST) for f in _write(remark="Again.")["text"]["faults"])


CHOICE = "Has the bank answered? If not, hold it until the bank has answered."


@pytest.mark.parametrize("read_twice", [False, True])
def test_a_step_that_moved_into_a_choice_is_still_known_the_version_after(ai, request, read_twice):
    if read_twice:
        request.getfixturevalue("second")
    moved = _said(notes=[], decide=[CHOICE])
    ai[1][:] = [_said(notes=[STEP]), json.dumps([_point()]), moved] if read_twice else [_said(notes=[STEP])]
    _write()
    if not read_twice:
        ai[0].clear()
        ai[1][:] = [moved]
        assert not any(f.startswith(letter_reply.STEP_LOST) for f in _write(remark="Shorter.")["text"]["faults"])  # a choice asks it
    ai[0].clear()
    ai[1][:] = [_said(notes=[]), "[]"]
    assert any(f.startswith(letter_reply.STEP_LOST) and "the bank has answered" in f for f in _write(remark="Again.")["text"]["faults"])


def test_a_step_replaced_by_one_much_like_it_is_listed_with_the_first_writing(ai, second):
    ai[1][:] = [_said(notes=["Before this letter goes: The fee in paragraph 3 is a guess."]), json.dumps([_point()]), _said("COMPANY keeps the gate. [S1]", notes=["Before this letter goes: The date in paragraph 3 is a guess."])]
    listed = _write()["text"]["first_letter"]
    assert f"{letter_reply.letter_second_reader.FIRST_STEPS}\n\nThe fee in paragraph 3 is a guess." in listed


def test_a_lost_step_is_said_also_when_the_answers_cannot_be_compared():
    before = {"answers": [], "decide": [], "letter": "", "notes": ["Hold it."], "first": ["Hold it."]}
    said = letter_reply.letter_second_reader.changed(before, {**before, "notes": [], "first": []})
    assert said == [f"{letter_reply.letter_second_reader.STEP_GONE}Hold it.", letter_reply.letter_second_reader.NOT_COMPARED]


def test_the_first_writing_lists_every_change_also_of_the_subject_and_the_references(ai, second):
    ai[1][:] = [_said("COMPANY agrees to the plan. [S1] The crane stays."), json.dumps([_point()]), _said("COMPANY agrees to the visit. [S1] The crane stays.", subject="Pump curves", references=["Invented letter 7"])]
    listed = _write()["text"]["first_letter"].split("The first letter:")[0]
    assert all(f"- {x}" in listed for x in ("COMPANY agrees to the plan.", "COMPANY agrees to the visit.", "Pump data sheets", "Pump curves", "Invented letter 7")) and "crane" not in listed


def test_a_stored_reply_without_marks_is_read_by_its_words(ai):
    said = {"letter": "COMPANY agrees.", "notes": ["A manager has to approve the amount.", "The gate has two locks."]}
    assert letter_reply_checks.steps(said) == ["A manager has to approve the amount."] and letter_reply_checks.steps({**said, "first": [said["notes"][1]]}) == said["notes"]


def test_the_writer_is_told_of_the_two_marks_and_the_checker_is_not():
    assert all(x in letter_reply.BRIEF[letter_reply.REPLY] and x not in letter_reply.BRIEF[letter_reply.CHECK] for x in (letter_reply_checks.BEFORE, letter_reply_checks.KNOW))


@pytest.mark.parametrize(("note", "holds"), [
    ("It is for COMPANY to choose the vendor.", True), ("The vendor is COMPANY's choice.", True), ("A manager has to approve the amount.", True), ("Do not send this before the legal team has seen it.", True),
    ("Verify the date with the planner.", True), ("The date needs the agreement of the manager.", True), ("Someone at COMPANY has to make the choice.", True), ("The bond is old. Make sure that a new one came.", True),
    ("CONTRACTOR should check the valve. COMPANY must confirm the amount before the payment.", True), ("The vendor must check the seal, and COMPANY must confirm the price before the payment.", True), ("The vendor must check the seal. You should check whether the date still fits.", True),
    ("COMPANY and the contractor must check that the amount is right before the payment.", True), ("Both the engineer and the vendor must check that the part fits before the order.", True), ("COMPANY and CONTRACTOR should check whether the price fits before the order.", True),
    *((f"{who} must check that the amount is right before the payment.", True) for who in ("COMPANY as well as the contractor", "COMPANY and its contractor", "COMPANY and the main contractor", "COMPANY/CONTRACTOR", "COMPANY & CONTRACTOR", "COMPANY, with the vendor, and the supplier")),
    ("The contractor must check that the amount is right, and so must COMPANY, before the payment.", True),
    ("Confirm the address before the pass is printed.", False), ("Ask for the status before any order.", False), ("Confirm that the report arrived before point 2 takes it on record.", True), ("Confirm that day before using the text for yes.", True), ("Letter 12 needs its own reply; check it then.", True), ("Letter 12 needs its own reply and a decision.", False), ("The records are old, so have them at hand.", False), ("Confirm the date before this letter goes.", True), ("You should check whether the date still fits.", True), ("If the pass has expired, check whether a new one came.", True), ("COMPANY must confirm the amount before the payment.", True), ("CONTRACTOR must confirm the date in its next letter.", False), ("The site team checked that the area is free.", False), ("The clause was decided in the earlier letter.", False)])  # fmt: skip
def test_a_note_holds_by_who_has_to_do_it(note, holds):
    assert bool(letter_reply_checks.holds(note)) is holds


def test_a_permission_that_the_second_writing_adds_holds_the_approval(ai, second):
    one = "COMPANY agrees when CONTRACTOR sends the pump data sheets first. [S1]"
    ai[1][:] = [_said(one), json.dumps([_point()]), _said(one.replace("first.", "first, and CONTRACTOR may order the pump."))]
    text = _write()["text"]
    assert any("another condition, permission or party" in f and "may order the pump" in f for f in text["faults"])
    with pytest.raises(HTTPException, match="Settle"):
        api.approve_draft(KEY, api.ApproveIn(version=text["version"]), ALL())


def test_todays_checks_reach_a_reply_written_before_them_but_not_an_approved_one(ai):
    ai[1][:] = [_said("CONTRACTOR sends them first (7.1.9). [S1]\n\nThe deviation is granted.", notes=["A manager has to approve the amount."])]
    whole = _write()["text"]["faults"]

    def store(faults, approved=None):
        with db.connect() as conn:
            conn.execute("UPDATE letter_replies SET made=json_set(made,'$.faults',json(?)), approved_at=?", (json.dumps(faults), approved))
        return letter_reply.shown(_row_now())["text"]

    text = store(["An older point."])  # as an older app stored it
    assert text["faults"] == [*whole, "An older point."] and len(whole) == 2
    with pytest.raises(letter_reply.NotNow, match="Settle"):
        letter_reply.approve(_row_now(), text["version"], False, None)
    assert store([f"{letter_reply_checks.NOTE_DECIDES}only this one", *whole])["faults"] == whole  # said once
    assert store([], "2031-12-20T08:00:00Z")["faults"] == []
    text = store([])
    letter_reply.approve(_row_now(), text["version"], True, None)
    assert letter_reply.shown(_row_now())["text"]["faults"] == whole  # what was settled stays readable


@pytest.mark.parametrize(("held", "wrong"), [
    (["a | Pump curve 4711-22.pdf | 2 pages", "b | Data sheet of the pump.pdf | 1 pages"], 0),
    ([f"a | {MINE}00015 Attachment 1.pdf | 2 pages", "b | Attachment 2.pdf | 1 pages"], 0),
    (["a | Paint list.pdf | 2 pages", "b | Gate pass.pdf | 1 pages"], 2)])  # fmt: skip
def test_attachments_are_compared_by_name_not_only_counted(held, wrong):
    from app import letter_papers

    text = _in().replace("Attachment(s):    No", "Attachment(s):    1. Curve 4711-22\n2. Data sheet, pump")
    fault = letter_papers.papers(text, held).fault
    assert ("cannot tell" in fault) == bool(wrong) and ("Curve 4711-22" in fault and "Data sheet, pump" in fault) == bool(wrong)


def test_the_warning_on_unread_letters_outlives_an_edit_and_is_not_told_for_another_letter(ai):
    _paper("d12", f"{MINE}00012.pdf", _in("00012", dated="October 1st, 2031", subject="AN EARLIER REQUEST"))
    _paper("d20", f"{MINE}00020.pdf", _in("00020", body=f"We remind of our letter {MINE}00012."))
    _paper("d21", f"{MINE}00021.pdf", _in("00021", body=f"We remind of our letter {MINE}00020."))
    letters.read_files()
    _status("d12", "processing")
    _write(f"{MINE}20")
    row = next(r for r in api._list(ALL())["rows"] if r["letter"] == f"{MINE}20")
    letter_reply.edit(row, 1, "S", [], "A person's words. [S1]", None, [])
    assert any("could not read them" in f and "00012" in f for f in letter_reply.shown(row)["text"]["faults"])
    _write(f"{MINE}21")
    assert "could not read them" not in ai[0][-1][1]


def test_a_second_new_file_makes_an_older_tick_worthless(ai):
    _write()
    keys = []
    for n in (1, 2):
        _paper(f"n{n}", f"{MINE}00015 CV {n}.pdf", f"Invented CV {n}.")
        letters.read_files()
        text = letter_reply.shown(_row_now())["text"]
        keys.append(text["points_key"])
    old, key = keys
    assert old != key and api.LetterTextOut.model_validate(text).points_key == key
    with pytest.raises(letter_reply.NotNow, match="Something new"):
        letter_reply.approve(_row_now(), text["version"], True, None, seen=old)


def test_a_later_letter_with_the_same_subject_is_given_to_the_ai(ai, monkeypatch):
    monkeypatch.setattr("app.technical_query_inbox.today", lambda: date(2031, 12, 20))
    _paper("d16", f"{MINE}00016.pdf", _in("00016", dated="December 12th, 2031"))
    letters.read_files()
    text = _write()["text"]
    assert "LATER LETTERS OF THE SAME SENDER ON THE SAME MATTER" in ai[0][-1][1] and not any("wrote again" in f for f in text["faults"])


def test_a_check_of_our_own_letter_says_that_one_session_made_it(ai):
    _paper("o1", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    ai[1][:] = [_said(result="wrong", why="x", findings=["One."])]
    assert letter_reply.ONE_READING in _write(OURS)["text"]["notes"]


def test_another_number_of_days_in_the_second_writing_is_said(ai, second):
    ai[1][:] = [_said("CONTRACTOR sends it within 14 days. [S1]"), json.dumps([_point()]), _said("CONTRACTOR sends it within 28 days. [S1]")]
    assert any("First: CONTRACTOR sends it within 14 days." in f and "Now: CONTRACTOR sends it within 28 days." in f for f in _write()["text"]["faults"])


def test_not_found_is_no_fact_while_a_held_paper_of_the_contract_is_not_read(ai):
    missing = _said("Clause 9.9 of Schedule Z was not found in the contract documents held. [S1]")
    searched = []

    def looks(reader, _stop):
        searched.append(reader.call("find_words", {"words": "clause 9.9"})[0][0]["text"])
        return missing

    ai[1][:] = [looks]
    assert not any("could not be read by the AI" in f for f in _write()["text"]["faults"])
    _paper("late", "Invented Schedule Z.pdf", "not read yet", status="queued")
    with db.connect() as conn:
        conn.execute("INSERT INTO document_classification(document_id, document_role, suggested_by) VALUES ('late', 'CONTRACT_DOCUMENT', 'rule')")
        conn.commit()
    ai[0].clear()
    faults = _write()["text"]["faults"]
    assert "never write as a fact" in searched[-1] and "never write as a fact" not in searched[0] and "not read in: Invented Schedule Z.pdf" in searched[-1]
    assert any(f.startswith("The letter says that something was not found, but 1 held paper(s)") and "Invented Schedule Z.pdf" in f for f in faults)
    ai[0].clear()
    ai[1][:] = [looks]
    faults = _write(remark="Shorter.")["text"]["faults"]  # a paper that was only named takes the standing text from nobody
    assert "THE TEXT THAT STANDS NOW" in ai[0][0][1] and letter_reply.OLD_NOT_GIVEN not in faults
    with db.connect() as conn:
        assert conn.execute("SELECT 1 FROM letter_reply_papers WHERE document_id='late'").fetchone() is None
        assert "late" not in json.loads(conn.execute("SELECT made FROM letter_replies ORDER BY version DESC").fetchone()[0])["rests"]
    ai[1][:] = [lambda reader, _stop: reader.call("find_words", {"words": "clause 9.9"}) and _said()]
    text = _write()["text"]  # the letter says nothing of it: the count stands as information and holds nothing
    assert text["faults"] == [] and any(x.startswith("1 held paper(s) could not be read") for x in text["notes"]) and "Schedule Z" not in str(text)


def test_words_of_a_table_are_said_to_come_from_a_table(ai):
    with db.connect() as conn:
        conn.execute("UPDATE pages SET tables_json=? WHERE document_id='contract'", (json.dumps([[["Pump", "Flow", "Head", "Speed"], ["P-1", "120 m3/h", "45 m", "1450 rpm"]]]),))
        conn.commit()
    ai[1][:] = [_said("The pump gives 45 m. [S1]", sources=[_source(quote="P-1 120 m3/h 45 m 1450 rpm", clause="")])]
    text = _write()["text"]
    assert text["sources"][0]["found"] == "table" and any("stand in a table" in f for f in text["faults"]) and not any("picture of a page" in f for f in text["faults"])
