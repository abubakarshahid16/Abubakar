"""Every morning by itself (`morning`), and the project summary made of the readings it keeps (`chat_quick._summary`). Invented queries; the Claude
session is a stand-in."""

from __future__ import annotations

import json
import re
import threading
from datetime import UTC, datetime, timedelta

import pytest

from app import (
    assistant_today,
    chat_analyst,
    chat_model,
    chat_quick,
    claude_session,
    db,
    learned,
    money_terms,
    morning,
    project_news,
)
from app.technical_query_inbox import SAUDI
from tests.test_assistant_today import (  # noqa: F401 - its fixtures and stand-in
    SAID_TODAY,
    client,
    fresh,
    press,
    ready,
    says,
    storage,
)

SEVEN = datetime(2030, 1, 10, 2, 5, tzinfo=UTC)  # 07:05 PKT


@pytest.fixture(autouse=True)
def not_stopped(monkeypatch):
    """The app's own stop, left set by an earlier test that closed an app, ended every run here."""
    monkeypatch.setattr(morning, "_stop", threading.Event())


@pytest.fixture
def parts(monkeypatch):
    ended = {"news": morning.DONE, "a": morning.DONE}
    did: list = []
    monkeypatch.setattr(morning, "PARTS", {k: (lambda now, k=k: did.append(k) or ended[k]) for k in ended})
    return ended, did


def test_once_a_day_after_seven_and_after_a_night_asleep(parts):
    _ended, did = parts
    assert morning.run_once(SEVEN - timedelta(minutes=30)) == [] and did == []
    assert morning.run_once(SEVEN) == ["news: done", "a: done"]
    assert morning.run_once(SEVEN + timedelta(hours=5)) == []
    assert morning.run_once(SEVEN + timedelta(days=1, hours=9)) == ["news: done", "a: done"]


def test_a_failure_is_tried_three_times_an_hour_apart(parts):
    ended, did = parts
    ended["a"] = morning.TROUBLE
    times = [SEVEN + timedelta(minutes=m) for m in (0, 30, 61, 125, 200, 300)]
    for at in times:
        morning.run_once(at)
    assert did.count("a") == 3 and did.count("news") == 1


def test_nobody_to_read_for_is_asked_again_and_noted_nowhere(parts):
    ended, did = parts
    ended["news"] = None
    morning.run_once(SEVEN)
    morning.run_once(SEVEN + timedelta(minutes=1))
    assert did.count("news") == 2 and morning.last("news") is None


@pytest.fixture
def day(monkeypatch, ready):  # noqa: F811
    with db.connect() as conn:
        conn.execute("UPDATE documents SET uploaded_at='2001-01-01T00:00:00+00:00'")
    monkeypatch.setattr(project_news, "words", lambda: [])
    monkeypatch.setattr(money_terms.READING, "running", None)
    monkeypatch.setattr(money_terms.READING, "failed", None)


def test_a_reading_is_made_again_only_when_something_changed(monkeypatch, client, day):  # noqa: F811
    says(monkeypatch)
    now = datetime.now(UTC)
    assert morning._reading(assistant_today.TODAY, now) == morning.DONE
    shown = client.get("/api/assistant/today").json()
    assert shown["state"] == "ready" and shown["looked_at"] is None and shown["trouble"] is None
    monkeypatch.setattr(assistant_today, "start", lambda *a: 1 / 0)
    assert morning._reading(assistant_today.TODAY, now) == morning.SAME
    morning._note(now.date(), assistant_today.TABLE, morning.SAME, now + timedelta(minutes=5))
    assert client.get("/api/assistant/today").json()["looked_at"]
    morning._note(now.date(), assistant_today.TABLE, morning.TROUBLE, now + timedelta(minutes=9))
    got = client.get("/api/assistant/today").json()
    assert got["trouble"] == assistant_today.MORNING_FAILED and got["state"] == "ready" and got["cards"]
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET due_at='2031-01-01' WHERE id=(SELECT id FROM technical_queries LIMIT 1)")
    with pytest.raises(ZeroDivisionError):
        morning._reading(assistant_today.TODAY, now)


def test_the_reader_is_told_what_to_look_for_and_what_is_new(monkeypatch, client):  # noqa: F811
    asked: list = []
    says(monkeypatch)
    real = assistant_today.chat.ask
    monkeypatch.setattr(assistant_today.chat, "ask", lambda made, question, **kw: asked.append((question, kw["facts"])) or real(made, question, **kw))
    press(client)
    assert asked[0][0] == assistant_today.QUESTION and "extra cost" in asked[0][1] and "The last reading" not in asked[0][1]
    with db.connect() as conn:
        conn.execute("UPDATE assistant_today SET made_at='2001-01-01T00:00:00+00:00'")
        conn.execute("UPDATE documents SET uploaded_at='2030-01-01T00:00:00+00:00' WHERE id='spec'")
    press(client)
    assert "INV-SPEC-100.pdf (id spec)" in asked[1][1] and "The last reading was made on 2001-01-01 00:00 UTC." in asked[1][1]


@pytest.mark.parametrize("question", ["how is the project", "project summary", "what are the biggest risks", "give me the project status please", "any business insight", "what r the main risks", "give me business insigts"])
def test_a_summary_is_known_by_its_words(question):
    assert chat_quick.asks_summary(question), question


@pytest.mark.parametrize("question", ["what is the risk", "what is a risk", "risk of late delivery", "summary of this report", "summarise the pump datasheet", "what are the piping risks", "status of TQ-7", "how is the weather", "what is the status",
                                      "how do we do this", "what are the risks for the contractor", "are there no risks", "what is our business", "money", "project"])
def test_another_question_goes_to_the_reader(question):
    assert not chat_quick.asks_summary(question), question


@pytest.mark.parametrize("question", ["summarise this", "can you summarise this", "summary please", "what are my problems", "health issues", "what are risks in this", "give me a short summary", "status", "what are project risks", "what is a project risk"])
def test_what_may_mean_another_thing_is_no_project_summary(question):
    assert not chat_quick.asks_summary(question), question


def test_beside_a_question_or_an_earlier_answer_the_project_must_be_named():
    assert chat_quick.asks_summary("what are the main risks") and not chat_quick.asks_summary("what are the main risks", alone=False)
    assert chat_quick.asks_summary("what are the main risks of the project", alone=False) and chat_quick.asks_summary("how is the project", alone=False)


def test_a_figure_nobody_proved_keeps_its_warning_in_the_summary(monkeypatch, client, day):  # noqa: F811
    says(monkeypatch, SAID_TODAY | {"headline": "Damages reach 47 million dollars.", "limits": "The payment list is not here."})
    press(client)
    got = ask_summary()
    assert "Damages reach 47 million" in got["answer"] and "Read this first: Not proven, check before using: 47" in got["answer"]
    assert "What the AI could not check: The payment list is not here." in got["answer"]


def test_a_new_papers_title_never_changes_how_the_question_is_answered(monkeypatch, client, day):  # noqa: F811
    given: list = []
    says(monkeypatch)
    real = chat_analyst.answer
    monkeypatch.setattr(chat_analyst, "answer", lambda typed, **kw: given.append((typed, kw.get("each"), kw["facts"])) or real(typed, **kw))
    monkeypatch.setattr(assistant_today.TODAY, "facts", lambda scope: ("New papers: Summary of all Vendor Documents; Overview of Piping Classes for these 5 papers", frozenset()))
    press(client)
    assert given == [(assistant_today.QUESTION, None, "New papers: Summary of all Vendor Documents; Overview of Piping Classes for these 5 papers")]


def test_a_run_cut_off_by_a_restart_has_used_a_try(monkeypatch):
    def cut(now):
        raise SystemExit

    monkeypatch.setattr(morning, "PARTS", {"a": cut})
    for minutes in (0, 5, 61, 122, 183, 244):
        try:
            morning.run_once(SEVEN + timedelta(minutes=minutes))
        except SystemExit:
            continue
    assert len(morning._runs(SEVEN.date(), "a")) == 3
    monkeypatch.setattr(morning, "CUT_OFF", timedelta(days=-99999))  # as seen an hour later
    assert morning.last("a")["ended"] == morning.TROUBLE


def ask_summary(**who):
    return chat_quick.answer("how is the project", **{"allowed": frozenset({"spec"}), "user_id": None, "is_admin": True} | who)


def test_the_summary_is_the_newest_reading_with_its_time_and_the_counts(monkeypatch, client, day):  # noqa: F811
    assert ask_summary() is None  # nothing was read yet: the reader answers
    says(monkeypatch)
    press(client)
    got = ask_summary()
    now, head = got["quick"]["parts"]  # where we stand comes first, then what the AI read in it
    assert not now["head"].startswith("To decide")
    assert head["head"] == f"To decide: {SAID_TODAY['headline']}" and head["points"][0] == {"text": "2 points behind this on the Dashboard, 1 without a quote.", "to": "/dashboard"}
    assert any(p["text"].startswith("What speaks against this: ") for p in head["points"])
    whole = chat_quick.answer("give me project summary", allowed=frozenset({"spec"}), user_id=None, is_admin=True)["quick"]["parts"][0]["points"]
    assert whole[0]["text"].startswith("Off-gas pipe: ") and any("(no quote stands behind this point)" in p["text"] for p in whole)
    assert "was read by the AI on" in got["quick"]["how"][0] and "spec" in got["context_document_ids"]
    assert got["quick"]["next"]["ask"] == assistant_today.QUESTION
    assert ask_summary(is_admin=False, user_id="u9") is None


def test_three_questions_about_the_project_are_three_answers(monkeypatch, client, day):  # noqa: F811
    says(monkeypatch, SAID_TODAY | {"cards": [c | {"tone": t, "title": t} for c, t in zip([SAID_TODAY["cards"][0]] * 2, ("info", "risk"), strict=True)]})
    press(client)
    asked = {q: chat_quick.answer(q, allowed=frozenset({"spec"}), user_id=None, is_admin=True)["quick"] for q in ("how is the project", "what are the biggest risks", "give me project summary")}
    assert len({json.dumps(x["parts"]) for x in asked.values()}) == 3
    risks = asked["what are the biggest risks"]
    assert [p["text"].split(":")[0] for p in risks["parts"][0]["points"]][:2] == ["risk", "1 other point behind this on the Dashboard."] and "Nobody ranked them" in risks["how"][0]


def test_corrections_in_use_are_named_beside_a_reading_that_has_none(monkeypatch, client, day):  # noqa: F811
    says(monkeypatch)
    press(client)
    monkeypatch.setattr(learned, "in_use", lambda **k: 2)
    assert ask_summary()["quick"]["parts"][-1]["head"] == "2 corrections by people are in use and not in these readings."


def test_an_old_or_changed_reading_is_no_summary(monkeypatch, client, day):  # noqa: F811
    says(monkeypatch)
    press(client)
    with db.connect() as conn:
        conn.execute("UPDATE assistant_today SET made_at='2001-01-01T00:00:00+00:00'")
    assert ask_summary() is None
    with db.connect() as conn:
        conn.execute("UPDATE assistant_today SET made_at=?", (datetime.now(UTC).isoformat(timespec="seconds"),))
        assert ask_summary()
        conn.execute("UPDATE technical_queries SET due_at='2031-01-01'")
    assert ask_summary() is None


def test_a_failed_run_is_noted(monkeypatch, client, day):  # noqa: F811
    says(monkeypatch, ended=claude_session.USED_UP)
    assert morning._reading(assistant_today.TODAY, datetime.now(UTC)) == morning.TROUBLE


def test_after_a_restart_it_waits_for_the_ai_and_uses_no_try(monkeypatch, client, day):  # noqa: F811
    """Live, 25 Dec 2026: tried in the minute after an install, both readings showed "not connected" until somebody pressed."""
    says(monkeypatch)
    away = [chat_model.APP_AWAY_WORDS]
    monkeypatch.setattr(chat_model, "unavailable_words", lambda: away[0])
    monkeypatch.setattr(morning, "_away_since", None)
    monkeypatch.setattr(morning, "PARTS", {assistant_today.TABLE: lambda now: morning._reading(assistant_today.TODAY, now)})
    state = lambda: client.get("/api/assistant/today").json()  # noqa: E731
    for minutes in range(5):
        assert morning.run_once(SEVEN + timedelta(minutes=minutes)) == []
    assert state()["state"] != "failed" and morning.last(assistant_today.TABLE) is None
    morning.run_once(SEVEN + timedelta(minutes=40))
    assert state()["note"] == assistant_today.AWAY  # away for long: said, and still looked at every minute
    away[0] = None
    assert morning.run_once(SEVEN + timedelta(hours=6)) == [f"{assistant_today.TABLE}: done"]
    assert state()["state"] == "ready"


def test_not_connected_goes_away_by_itself_when_the_ai_is_back(monkeypatch, client, day):  # noqa: F811
    says(monkeypatch)
    away = [chat_model.APP_AWAY_WORDS]
    monkeypatch.setattr(chat_model, "unavailable_words", lambda: away[0])
    monkeypatch.setattr(morning, "_away_since", None)
    press(client)
    morning.mend(SEVEN)
    assert assistant_today.TODAY.failed == assistant_today.AWAY
    away[0] = None
    morning.mend(SEVEN)  # there is no reading yet: it is made
    assert client.get("/api/assistant/today").json()["state"] == "ready"
    made = db.connect().execute("SELECT COUNT(*) FROM assistant_today").fetchone()[0]
    assistant_today.TODAY.failed = assistant_today.AWAY
    morning.mend(datetime.now(UTC))  # nothing changed since: only the words go
    assert assistant_today.TODAY.failed is None and db.connect().execute("SELECT COUNT(*) FROM assistant_today").fetchone()[0] == made
    assistant_today.TODAY.failed = assistant_today.NOT_GIVEN
    morning.mend(datetime.now(UTC))
    assert assistant_today.TODAY.failed == assistant_today.NOT_GIVEN  # another fault is not hidden


def test_an_absence_is_counted_from_its_own_start_and_hides_no_other_fault(monkeypatch, client, day):  # noqa: F811
    away = [chat_model.APP_AWAY_WORDS]
    monkeypatch.setattr(chat_model, "unavailable_words", lambda: away[0])
    monkeypatch.setattr(morning, "_away_since", None)
    monkeypatch.setattr(assistant_today.TODAY, "failed", None)
    monkeypatch.setattr(morning, "_reading", lambda about, now: morning.SAME)
    morning._away(assistant_today.TODAY, SEVEN)
    away[0] = None
    morning.mend(SEVEN)
    away[0] = chat_model.APP_AWAY_WORDS
    morning._away(assistant_today.TODAY, SEVEN + timedelta(days=1))
    assert assistant_today.TODAY.failed is None  # a new absence, a minute old
    assistant_today.TODAY.failed = assistant_today.NOT_GIVEN
    morning._away(assistant_today.TODAY, SEVEN + timedelta(days=1, hours=1))
    assert assistant_today.TODAY.failed == assistant_today.NOT_GIVEN


@pytest.mark.parametrize(("by", "made_days_ago", "again"), [
    ("today, {-1}", 1, True), ("by {-1}", 2, True), ("today, {0}", 0, False), ("{1}", 1, False), ("between {-1} and {2}", 1, False),
    ("30 days after {-9}", 1, False), ("the next meeting", 1, False), ("", 1, False),
])  # fmt: skip
def test_a_reading_whose_own_day_is_over_is_made_again(monkeypatch, by, made_days_ago, again):
    now = datetime.now(SAUDI)
    told = re.sub(r"\{(-?\d+)\}", lambda m: chat_analyst._told((now + timedelta(days=int(m[1]))).date()), by)
    since = {"at": (now - timedelta(days=made_days_ago)).astimezone(UTC).isoformat(), "questions": [], "papers": [], "by": told}
    monkeypatch.setattr(assistant_today, "since", lambda *_a: since)
    monkeypatch.setattr(morning, "person", lambda *_a: object())
    monkeypatch.setattr(morning, "_away", lambda *_a: False)
    monkeypatch.setattr(assistant_today.TODAY, "running", None)
    monkeypatch.setattr(assistant_today.TODAY, "failed", None)
    started = []
    monkeypatch.setattr(assistant_today, "start", lambda *a: started.append(a))
    assert morning._reading(assistant_today.TODAY, datetime.now(UTC)) == (morning.DONE if again else morning.SAME)
    assert len(started) == again


def test_the_day_a_reading_names_is_kept_with_it(monkeypatch, client, day):  # noqa: F811
    says(monkeypatch)
    morning._reading(assistant_today.TODAY, datetime.now(UTC))
    scope = morning.person()
    made_at, analysis, stood = assistant_today._newest(scope, assistant_today.TODAY)
    monkeypatch.setattr(assistant_today, "_newest", lambda *_a: (made_at, {**analysis, "decide": {"what": "x", "by": "1 May 2031"}}, stood))
    assert assistant_today.since(scope, assistant_today.TODAY)["by"] == "1 May 2031"
    monkeypatch.setattr(assistant_today, "_newest", lambda *_a: (made_at, {**analysis, "decide": None}, stood))
    assert assistant_today.since(scope, assistant_today.TODAY)["by"] == ""
