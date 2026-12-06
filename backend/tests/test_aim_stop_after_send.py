"""A "stop" raised AFTER the material may have left is a failed call, never a refusal (privacy review of #2117): the connected app's
"stop host_timeout" (its request file was written and may have been handed over) and the Claude API account stops (the request
reached the API). Their books count as carried, and the role record says "failed". A stop raised before anything was sent is still a
refusal. Read on the whole code (`roles.not_sent`), never on the first word alone. Invented ids; no model, no socket."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.aim_review import engine as E
from app.aim_review import roles as R
from app.aim_review.engine import StepFailed

AFTER_SEND = [
    "stop host_timeout",
    "stop account_no_credit",
    "stop account_usage_limit",
    "no_json",
    "transport ReadTimeout",
]
BEFORE_SEND = ["stop host_not_connected", "stop mcp_switched_off", "stop usd_cap_reached", "stop not_approved (x)", "gate_closed",
               "run_cap", "bad_shape (x)", "build_saw_paper", "undeclared_paper"]  # fmt: skip


class _Failing:
    dry, meter = False, None

    def __init__(self, code: str) -> None:
        self.code = code

    def ask(self, **kw):
        raise StepFailed(f"{kw['step']}: {self.code}")


@pytest.mark.parametrize("code", AFTER_SEND)
def test_a_call_that_failed_after_the_send_counts_its_books_as_carried(code):
    books: set[str] = set()
    with pytest.raises(StepFailed):
        E._Carried(_Failing(code), books, "doc_paper").ask(
            step="aim_judge", carries={"doc_paper", "doc_book_x"}, prompt="p"
        )
    assert books == {"doc_book_x"} and not R.not_sent(f"aim_judge: {code}")


@pytest.mark.parametrize("code", BEFORE_SEND)
def test_a_call_refused_before_the_send_never_counts_its_books(code):
    books: set[str] = set()
    with pytest.raises(StepFailed):
        E._Carried(_Failing(code), books, "doc_paper").ask(
            step="aim_judge", carries={"doc_paper", "doc_book_x"}, prompt="p"
        )
    assert books == set() and R.not_sent(f"aim_judge: {code}")


def test_the_lists_stay_equal_and_name_every_stop_after_the_send():
    from app import agent_claude
    from app.aim_review import host_model

    assert set(E._NOT_SENT) == set(R.NOT_SENT)
    assert {code for _, code in agent_claude.ACCOUNT_STOPS} <= set(R.SENT_STOPS)
    assert '"stop host_timeout"' in Path(host_model.__file__).read_text(
        encoding="utf-8"
    )  # the code the app lane raises after the write
    assert "host_timeout" in R.SENT_STOPS


def test_a_stop_after_the_send_still_stops_the_run():
    for code in ("stop host_timeout", "stop account_no_credit"):
        assert StepFailed(f"aim_judge: {code}").stops_run


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    from tests.test_aim_method_helpers import open_aim_db

    yield from open_aim_db(tmp_path, monkeypatch)


@pytest.mark.parametrize(
    ("code", "state"),
    [("stop host_timeout", "failed"), ("stop host_not_connected", "refused")],
)
def test_the_role_record_says_failed_after_the_send_and_refused_before(
    aim_db, monkeypatch, code, state
):
    from app.aim_review import updates
    from app.config import settings
    from tests.test_aim_method_helpers import BOOK_A

    monkeypatch.setattr(settings, "aim_u13_enabled", True)
    rec = updates.nine_wrap(
        E.FakeModel(fail={"aim_select": code}), "run_stop_t1", "doc_aimpaper01"
    )
    with pytest.raises(StepFailed):
        rec.ask(
            step="aim_select",
            model="claude-sonnet-5-5",
            system="",
            cached=None,
            prompt="x",
            carries={BOOK_A},
            max_tokens=10,
        )
    rows = [
        dict(r)
        for r in aim_db.execute(
            f"SELECT state FROM {R.CALLS} WHERE run_id = 'run_stop_t1'"
        )
    ]
    assert [r["state"] for r in rows] == [
        state
    ]  # a bad shape or the gate never reached the model: the code itself decided
