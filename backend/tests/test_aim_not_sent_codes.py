"""A call refused BEFORE anything was sent is recorded as refused, never as failed, and its documents are never counted as carried
(review of #2113: the connected app's `undeclared_paper` refusal). The engine's list and the role record's list are one list.
Invented ids; no model, no socket."""

from __future__ import annotations

import pytest

from app.aim_review import engine as E
from app.aim_review import roles as R
from app.aim_review.engine import StepFailed


def test_the_engine_and_the_role_record_name_the_same_refusals():
    assert set(E._NOT_SENT) == set(R.NOT_SENT)
    assert "undeclared_paper" in E._NOT_SENT


class _Refusing:
    dry, meter = False, None

    def __init__(self, code: str) -> None:
        self.code = code

    def ask(self, **kw):
        raise StepFailed(f"{kw['step']}: {self.code}")


@pytest.mark.parametrize(
    "code", ["undeclared_paper", "gate_closed", "stop host_not_connected"]
)
def test_a_refused_call_never_counts_its_books_as_carried(code):
    books: set[str] = set()
    model = E._Carried(_Refusing(code), books, "doc_paper")
    with pytest.raises(StepFailed):
        model.ask(
            step="aim_quote_support_retry",
            carries={"doc_paper", "doc_book_x"},
            prompt="p",
        )
    assert books == set()


def test_a_failed_call_after_sending_counts_its_books():
    books: set[str] = set()
    model = E._Carried(_Refusing("no_json"), books, "doc_paper")
    with pytest.raises(StepFailed):
        model.ask(step="aim_judge", carries={"doc_paper", "doc_book_x"}, prompt="p")
    assert books == {"doc_book_x"}
