"""In a benchmark the drafting model never reads the BODY of an inbound e-mail received after the query's first one (fix of 16 Dec
2026): a later e-mail in the thread can quote the reply under test, the same way its attachments can carry it. It is counted as held
out by the benchmark, never as "you may not read them". The first message is ONE message: another received at the very same time
counts as later, its body and its attachments alike. Outside a benchmark nothing changes. Invented values (TQ-90012, ZQ); no network."""

from __future__ import annotations

from app import db, technical_query_material
from app.config import settings
from tests.test_tq_g_feature_off import (  # noqa: F401 - storage: the autouse database fixture
    draft_ready,
    storage,
)
from tests.test_tq_pictures_own_attachments import ALLOWED, _correspondence, _inbound
from tests.test_wp007_tq_material import (  # noqa: F401 - app_lane: the fixture
    _attach,
    app_lane,
)

LATER = "Invented later e-mail."  # the body `_inbound` stores


def _query(monkeypatch, policy: str = "operational"):
    monkeypatch.setattr(settings, "search_holdout_policy", policy)
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    with db.connect() as conn:
        first_id, first_at, first_body = conn.execute(
            "SELECT id, received_at, body FROM query_messages WHERE query_id=?",
            (item["id"],),
        ).fetchone()
    assert LATER not in first_body
    return item, first_id, first_at, first_body


def _material(item):
    with db.connect() as conn:
        return technical_query_material.material(conn, item["id"], ALLOWED)


def test_a_later_e_mail_body_is_held_out_in_a_benchmark_and_counted_as_held_out(
    monkeypatch,
):
    item, _first, _at, first_body = _query(monkeypatch)
    _inbound(item["id"], "m-later", "2999-01-01T00:00:00Z", "att-later", None)
    text, _carried = _material(item)
    assert first_body.strip() in text and "E-mail 1" in text
    assert LATER not in text and "E-mail 2" not in text
    assert (
        "1 later e-mail(s) of this query are not given: the benchmark holds out" in text
    )
    assert "you may not read them" not in text
    with db.connect() as conn:
        assert technical_query_material.held_out_message_ids(
            conn, item["id"]
        ) == frozenset({"m-later"})


def test_outside_a_benchmark_every_e_mail_body_is_given(monkeypatch):
    item, *_ = _query(monkeypatch, "normal")
    _inbound(item["id"], "m-later", "2999-01-01T00:00:00Z", "att-later", None)
    text, _carried = _material(item)
    assert LATER in text and "E-mail 2" in text
    assert "the benchmark holds out" not in text
    with db.connect() as conn:
        assert (
            technical_query_material.held_out_message_ids(conn, item["id"])
            == frozenset()
        )


def test_an_e_mail_received_at_the_very_same_time_as_the_first_counts_as_later(
    monkeypatch,
):
    item, first_id, first_at, first_body = _query(monkeypatch)
    _attach(item["id"], "att-own")
    _correspondence("att-own", None)
    # same time, and an id that sorts BEFORE the first one's: the first message is still the one stored first
    _inbound(item["id"], "0000-same-time", first_at, "att-same", "PRJ-ZQ-TQ-90077")
    text, carried = _material(item)
    assert first_body.strip() in text and LATER not in text
    assert "1 later e-mail(s)" in text
    with db.connect() as conn:
        assert technical_query_material._first_message_id(conn, item["id"]) == first_id
        ids, _record = technical_query_material.own_attachment_scope(
            conn, item["id"], ALLOWED
        )
    # its attachment is a later one too: a correspondence item not dated before the query stays held out
    assert ids == frozenset({"att-own"}) and carried == frozenset({"att-own"})


def test_a_query_with_one_e_mail_loses_nothing_in_a_benchmark(monkeypatch):
    item, _first, _at, first_body = _query(monkeypatch)
    text, _carried = _material(item)
    assert first_body.strip() in text and "the benchmark holds out" not in text
