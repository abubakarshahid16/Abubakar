"""A mailbox whose Google grant is gone is said, never shown as connected (builder's live walk of 6 Dec 2026: every check since 3 Dec
failed with HTTP 400 at the token step, "invalid_grant", and the page still said "Mailbox connected · checked on 3 Dec"). Google's
token step is faked; no socket opens. Invented values only."""

from __future__ import annotations

import httpx
import pytest

from app import gmail_auth, gmail_import_jobs, gmail_sync
from app.config import settings
from tests.test_tq_g_feature_off import on, storage  # noqa: F401 - helpers, fixture
from tests.test_tq_live_fix import _box_state, _job, mailbox


def _refused(error: str):
    def exchange(_data):
        request = httpx.Request("POST", "https://oauth2.googleapis.com/token")
        response = httpx.Response(400, json={"error": error}, request=request)
        raise httpx.HTTPStatusError("refused", request=request, response=response)

    return exchange


@pytest.fixture
def token_step(monkeypatch):
    on(monkeypatch)
    monkeypatch.setattr(settings, "gmail_client_id", "invented-client-id")
    monkeypatch.setattr(settings, "gmail_client_secret", "invented-client-secret")
    monkeypatch.setattr(settings, "gmail_redirect_uri", "http://127.0.0.1:8000/api/technical-queries/gmail/callback")
    monkeypatch.setattr(gmail_auth.gmail_credentials, "get_refresh_token", lambda _id: "invented-refresh")
    mailbox(state="active", label="L1")


def test_a_gone_grant_at_the_token_step_is_its_own_error(token_step):
    with pytest.raises(gmail_auth.GrantWithdrawn):
        gmail_auth.access_token("mb", exchange=_refused("invalid_grant"))


def test_any_other_refusal_at_the_token_step_is_unchanged(token_step):
    with pytest.raises(httpx.HTTPStatusError):
        gmail_auth.access_token("mb", exchange=_refused("invalid_client"))


def test_the_poller_marks_the_mailbox_to_connect_again_when_the_grant_is_gone(token_step, monkeypatch):
    def gone(_id):
        raise gmail_auth.GrantWithdrawn("invented")

    monkeypatch.setattr(gmail_sync.gmail_auth, "access_token", gone)
    assert gmail_sync.run_once() == 0
    box = _box_state()
    assert box["connection_state"] == "revoked" and box["status_note"] == gmail_import_jobs.REVOKED_SENTENCE


def test_an_import_job_marks_the_mailbox_to_connect_again_when_the_grant_is_gone(token_step, monkeypatch):
    job = gmail_import_jobs.enqueue("mb", "import", "L1")

    def gone(_id):
        raise gmail_auth.GrantWithdrawn("invented")

    monkeypatch.setattr(gmail_auth, "access_token", gone)
    gmail_import_jobs.run_job(job)  # no client injected: the job builds it, and the token step refuses
    assert _job(job)["state"] == "failed"
    box = _box_state()
    assert box["connection_state"] == "revoked" and box["status_note"] == gmail_import_jobs.REVOKED_SENTENCE
