"""The written answers of the Analysis Hub come from the connected Claude app (25 Dec 2026).

The page said "Claude writes an answer" while the route asked the local model, which Claude-only reasoning refuses: in the live app every
written answer ended in "Something went wrong". Here the real routes and the real send gate run; only the app is played by a thread."""

from __future__ import annotations

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import analysis, chat_analyst, claude_approved, claude_host, claude_only, claude_session, db, fts_index, model_transport
from app.aim_review import host_queue
from app.config import settings
from app.main import app
from tests.test_analysis_routes import ingest_for_generation

QUESTION = {"question": "what is the dry film thickness"}
ANSWER = "The dry film thickness of coating system no. 1 shall be 280 um [S1]. No reading may fall below 280 um [S2]."


@pytest.fixture(autouse=True)
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    db.reset_connection()
    db.init_db()
    fts_index.ensure_schema()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    ingest_for_generation(QUESTION["question"])
    monkeypatch.setattr(claude_only, "_LOCAL_FOR_TESTS", False)
    monkeypatch.setattr(claude_only, "POLL_SECONDS", 0.05)

    def no_local(*_a, **_k):
        raise AssertionError("the local model was asked")

    monkeypatch.setattr(model_transport, "post_json", no_local)
    yield
    db.reset_connection()


@pytest.fixture
def asked():
    """The connected app: writes `ANSWER` to every request. Returns the requests it was given."""
    root, stop, seen = claude_host.queue_dir(), threading.Event(), []

    def loop():
        while not stop.is_set():
            host_queue.touch_alive(root)
            request = host_queue.next_request(root)
            if request is None:
                time.sleep(0.02)
                continue
            seen.append(json.dumps(request, default=str))
            host_queue.submit_answer(root, request["id"], {"text": ANSWER}, "invented-host-model")

    host_queue.touch_alive(root)
    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    yield seen
    stop.set()
    thread.join(5)


def _post(route: str, limit: int = 8):
    return TestClient(app, raise_server_exceptions=False).post(f"/api/analysis/{route}", json={**QUESTION, "limit": limit})


@pytest.mark.parametrize("limit", [8, 24])
def test_claude_writes_the_short_and_the_wide_answer_in_one_request(asked, limit):
    answer = _post("summary", limit)
    assert answer.status_code == 200, answer.text
    got = answer.json()
    assert got["summary"], got
    assert "280 um" in got["summary"] and len(got["summary_cited_evidence_ids"]) == 2
    assert got["papers_not_given"] == [] and len(asked) == 1


def test_claude_writes_the_advice(asked):
    answer = _post("recommendations")
    assert answer.status_code == 200, answer.text
    assert len(asked) == 2


def _block(*names: str) -> None:
    """The owner's own block file, as in the live app."""
    path = claude_approved.block_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with db.connect() as conn:
        rows = conn.execute("SELECT filename, sha256 FROM documents").fetchall()
    path.write_text(json.dumps({"blocked_sha256": [h for n, h in rows if n in names]}))


@pytest.mark.parametrize("route", ["summary", "recommendations"])
def test_a_blocked_paper_is_left_out_by_name_and_the_rest_is_answered(asked, monkeypatch, route):
    _block("inspection.pdf")
    monkeypatch.setattr(analysis.synthesis, "MIN_BATCH", 1)  # one passage of the other paper is left: enough to write from here
    answer = _post(route)
    assert answer.status_code == 200, answer.text
    assert answer.json()["papers_not_given"] == ["inspection.pdf"]
    assert asked and not any("calibrated gauge" in request for request in asked)


def test_when_no_paper_may_go_nothing_is_asked_and_the_page_says_why(asked):
    _block("inspection.pdf", "spec.pdf")
    got = _post("summary").json()
    assert got["summary"] is None and got["refusal"] == analysis.NONE_MAY_GO and not asked


@pytest.mark.parametrize("route", ["summary", "recommendations"])
def test_without_the_app_the_page_says_so_at_once(route):
    started = time.monotonic()
    answer = _post(route)
    assert time.monotonic() - started < 20  # it waited 30 minutes for the app before
    assert answer.status_code == 503, answer.text
    detail = answer.json()["detail"]
    assert detail["code"] == "model_unavailable" and detail["message"] == analysis.CLAUDE_AWAY


@pytest.mark.parametrize(
    "state, words",
    [("ready", analysis.CLAUDE_TOOK_TOO_LONG), ("busy", analysis.CLAUDE_BUSY), ("not_connected", analysis.CLAUDE_TOOK_TOO_LONG)],
)
def test_no_answer_in_time_is_said_with_its_reason(monkeypatch, state, words):
    def slow(*_a, **_k):
        raise claude_host.HostTimeout("no answer")

    monkeypatch.setattr(claude_host.HostProvider, "reason", slow)
    monkeypatch.setattr(claude_host, "state", lambda *_a: state)
    answer = _post("summary")
    assert answer.status_code == 503 and answer.json()["detail"]["message"] == words


def test_several_markers_in_one_bracket_are_read(asked, monkeypatch):
    monkeypatch.setitem(globals(), "ANSWER", "The dry film thickness of coating system no. 1 shall be 280 um [S1, S2].")
    got = _post("summary").json()
    assert got["summary"] and "[S1][S2]" in got["summary"]


@pytest.mark.parametrize(
    "route, limit, words", [("summary", 8, "2 to 4 sentences"), ("summary", 24, "6 to 12 sentences"), ("recommendations", 8, "")]
)
def test_claude_is_told_the_form_and_the_length(asked, route, limit, words):
    _post(route, limit)
    assert asked and all("before the full stop" in request for request in asked)
    assert words in asked[0]


# ---------------------------------------------------------------- the short answer by the reader that opens the papers itself


@pytest.fixture
def reader(monkeypatch):
    """The reading session, played: it opens the paper and answers with a quote that stands there. Returns the tasks it was given."""
    seen = []

    def run(_system, task, papers, **_kw):
        seen.append((task, papers.ids))
        with db.connect() as conn:
            doc, text = conn.execute(
                "SELECT d.id, p.text FROM documents d JOIN pages p ON p.document_id = d.id WHERE d.filename = 'spec.pdf' ORDER BY p.page_no"
            ).fetchone()
        papers.call("read_pages", {"document_id": doc, "first_page": 1})
        said = {
            "headline": "It is 280 um.",
            "cards": [{"title": "Thickness", "text": "The film is 280 um.", "sources": [1]}],
            "against": "None seen.",
            "evidence": [{"n": 1, "document_id": doc, "page": 1, "quote": " ".join(text.split()[:9])}],
        }
        return claude_session.Answer(text=json.dumps(said), ended=claude_session.FINISHED, model="invented", requests=1, calls=1, seconds=1.0)

    monkeypatch.setattr(settings, "assistant_analyst_enabled", True)
    monkeypatch.setattr(claude_session, "program", lambda: "claude")
    whole = chat_analyst.answer
    monkeypatch.setattr(chat_analyst, "answer", lambda question, **kw: whole(question, run=run, **kw))
    return seen


def test_the_short_answer_is_read_from_the_papers_themselves(asked, reader):
    got = _post("summary").json()
    assert got["analysis"]["headline"] == "It is 280 um." and got["analysis"]["evidence"][0]["found"]
    assert got["summary"] is None and got["documented_findings"] == [] and got["applied_scope"] is not None
    assert not asked  # one way answers, never both
    assert chat_analyst.PAPERS_ONLY in reader[0][0]


def test_a_paper_outside_the_ticked_kinds_is_not_opened(asked, reader):
    TestClient(app).post("/api/analysis/summary", json={**QUESTION, "limit": 8, "scope": {"kinds": ["contract"]}})
    assert not reader  # nothing to open: nobody is asked


@pytest.mark.parametrize("way", ["disconnected", "nobody signed in"])
def test_nobody_is_asked_when_the_app_is_away_or_no_paper_may_be_read(asked, reader, monkeypatch, way):
    if way == "disconnected":
        (claude_host.queue_dir() / "disconnect").touch()
    else:
        monkeypatch.setattr(settings, "auth_mode", "demo_required")
    _post("summary")
    assert not reader


def test_a_disconnect_stops_the_program_before_it_starts(monkeypatch):
    monkeypatch.setattr(claude_session, "program", lambda: "claude")
    monkeypatch.setattr(claude_session.subprocess, "Popen", lambda *_a, **_k: 1 / 0)
    claude_host.queue_dir().mkdir(parents=True, exist_ok=True)
    (claude_host.queue_dir() / "disconnect").touch()
    got = claude_session.run("s", "t", None, step="x", feature=claude_host.CHAT, seconds=5)
    assert got.ended == claude_session.DISCONNECTED and not got.text


def test_a_named_paper_that_was_held_back_or_not_opened_is_said(asked, reader):
    question = {"question": "what do inspection.pdf and spec.pdf say of the dry film thickness", "limit": 8}
    got = TestClient(app).post("/api/analysis/summary", json=question).json()
    assert got["analysis"] and got["named_documents_not_read"] == ["inspection.pdf"] and got["papers_not_given"] == []
    _block("inspection.pdf")
    got = TestClient(app).post("/api/analysis/summary", json=question).json()
    assert got["analysis"] and got["papers_not_given"] == ["inspection.pdf"] and got["named_documents_not_read"] == []


def test_a_held_back_paper_on_the_subject_is_said_though_nobody_named_it(asked, reader):
    _block("inspection.pdf")
    got = _post("summary").json()
    assert got["analysis"] and got["papers_not_given"] == ["inspection.pdf"]


def test_a_quoted_paper_is_never_said_to_be_unread(asked, reader, monkeypatch):
    whole = chat_analyst.answer
    monkeypatch.setattr(chat_analyst, "answer", lambda *a, **k: whole(*a, **k) | {"opened": []})
    got = TestClient(app).post("/api/analysis/summary", json={"question": "what does spec.pdf say of the dry film thickness", "limit": 8}).json()
    assert got["analysis"] and got["named_documents_not_read"] == []


def test_an_answer_without_a_proven_quote_is_not_shown_as_read_from_the_papers(asked, reader, monkeypatch):
    whole = chat_analyst.answer
    monkeypatch.setattr(chat_analyst, "answer", lambda *a, **k: (lambda s: s["analysis"].update(evidence=[]) or s)(whole(*a, **k)))
    got = _post("summary").json()
    assert reader and got["analysis"] is None and got["summary"]


def test_the_wide_answer_keeps_its_own_way(asked, reader):
    assert _post("summary", 24).json()["summary"] and not reader


@pytest.mark.parametrize("given", [None, {"answer": chat_analyst.BUSY, "analysis": None}])
def test_when_the_reader_gives_no_answer_the_passages_do(asked, reader, monkeypatch, given):
    monkeypatch.setattr(chat_analyst, "answer", lambda *_a, **_k: given)
    got = _post("summary").json()
    assert got["summary"] and got["analysis"] is None


# ---------------------------------------------------------------- a number that only names the cited paper


@pytest.mark.parametrize(
    "name, sentence, kept",
    [
        ("Attachment 14 - Spare Parts.pdf", "Attachment 14 lists the spare parts for 2 years [S1].", True),
        ("01-SAMSS-035 Line Pipe.pdf", "01-SAMSS-035 asks for parts for 2 years [S1].", True),
        ("Technical Specification Part 2.pdf", "Part 2 and 3 name parts for 2 years [S1].", True),
        ("Attachment 14 - Spare Parts.pdf", "Attachment 14 and 15 list parts [S1].", False),
        ("Class 300 Ball Valves.pdf", "The valves are Class 300 [S1].", False),
        ("Class 300 Ball Valves.pdf", "The Class 300 ball valves last 2 years [S1].", False),
        ("Schedule 40 Pipe.pdf", "The pipe is schedule 40 [S1].", False),
        ("Letter 14 March 2027.pdf", "Handover is due in March 2027 [S1].", False),
        ("Datasheet for 3 Booster Pumps.pdf", "The contractor supplies 3 booster pumps [S1].", False),
        ("Appendix 7.pdf", "In the appendix, 7 valves last 2 years [S1].", False),
        ("Attachment 14 - Spare Parts.pdf", "The attachment - 14 days after award - is binding [S1].", False),
        ("Volume 50 - Tanks.pdf", "The surge volume 50 litres lasts 2 years [S1].", False),
        ("Class 300 Datasheet.pdf", "The rating is Class 300, datasheet page 2 [S1].", False),
        ("Contract 24 Months.pdf", "Under the contract 24 months apply [S1].", False),
        ("Appendix 3 Table.pdf", "Appendix 3 Table 5 lists parts for 2 years [S1].", True),
        ("14 - Spare Parts List.pdf", "The 14 Spare Parts List covers 2 years [S1].", True),
        ("Attachment 14 - Spare Parts.pdf", "The parts are delivered within 14 days [S1].", False),
        ("Attachment 14 - Spare Parts.pdf", "Fourteen lists hold 14 pumps for 2 years [S1].", False),
        ("Within 14.pdf", "They come within 14 days [S1].", False),
        ("Pressure 14.pdf", "The pressure 14 bar holds for 2 years [S1].", False),
        ("Attachment 14 - Spare Parts.pdf", "Attachment 14.5 lists parts for 2 years [S1].", False),
        ("Attachment 14 - Spare Parts.pdf", "Attachment 14 lists the spare parts for 3 years [S1].", False),
    ],
)
def test_a_number_of_the_papers_name_cuts_no_sentence_and_a_figure_is_still_held(name, sentence, kept):
    source = {"evidence_id": "e1", "filename": name, "text": "Spare parts for 2 years of operation shall be supplied."}
    findings, dropped = analysis.synthesis._cite(sentence, [source])
    assert bool(findings) is kept and bool(dropped) is not kept
