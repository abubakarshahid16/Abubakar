"""W19 P4: the section reader of the whole-contract sweep (trace-A A1, A2, A9). Invented documents and values only; the connected
Claude app is played by a scripted provider (no model, no network, no queue).

  R1 the parts of a document cover every page WITH TEXT exactly once (ZQ-A 40 pages, ZQ-B 900 pages with two empty pages and one page
     longer than a part); each part fits one request;
  R2 one request per part (small whole documents share one), every quote checked on its page: verified / page corrected / kept and
     labelled when not found (never cut); the time of every part is stored;
  R3 the gate: every request declares exactly the documents it carries and consents to exactly those on the app lane; the app's gate
     lets them through and the same request on the Claude API is refused; a document withdrawn meanwhile is never sent;
  R4 notes are reused while the pages are unchanged (no request), a changed document's notes are marked stale (kept) and re-read, and
     notes are hidden from a person who may no longer read the document;
  R5 Stop between parts keeps what was read; the next run reads only what is missing; a failed part is kept as failed and read again;
     two failures in a row stop the run (no retry loop); one reading at a time;
  R6 lanes: Local sends nothing to the app (no app consent), the Claude API is never a lane of the reader;
  R7 the sweep: three coverage levels (a document given one passage is "opened", never "read through"), totals with their boundary,
     every request counted (reading parts, batches with their corrections, consolidation); the challenge round runs when the app
     answers a batch with text; the answer format asks for `finish` when it is offered; progress says "part k of n".
"""

from __future__ import annotations

import json
import re
import threading

import pytest

from app import (
    agentic_rag,
    chat_agentic,
    chat_contracts,
    claude_app_lane,
    claude_approved,
    claude_host,
    contract_reader,
    db,
)
from app.config import settings

A, B = "zqa", "zqb"
SMALL = ["zqs1", "zqs2", "zqs3"]
PAGES = {A: 40, B: 900, **dict.fromkeys(SMALL, 2)}
EMPTY_B = {100, 500}
LONG_B = 700
ALLOWED = frozenset([A, B, *SMALL])
QUESTION = "Investigate all the contract documents and list every obligation on delivery."


def page_text(doc: str, page: int) -> str:
    if doc == B and page in EMPTY_B:
        return ""
    unit = f"Clause {page}.1 The contractor shall submit item {doc.upper()}-{page:04d} within {page % 90 + 1} days of the order. "
    size = 130_000 if (doc == B and page == LONG_B) else 1_500
    return (unit * (size // len(unit) + 1))[:size]


@pytest.fixture(autouse=True)
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "reader.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "chat_agentic_enabled", True)
    monkeypatch.setattr(settings, "chat_contract_sweep_enabled", True)
    monkeypatch.setattr(settings, "contract_section_reader_enabled", True)
    db.reset_connection()
    db.init_db()
    with db.connect() as conn:
        for doc, n in PAGES.items():
            conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                         "VALUES (?,?,?,1,?,'ready','2026-12-07T00:00:00Z',?)",
                         (doc, f"ZQ-{doc.upper()}.pdf", doc.encode().hex().ljust(64, "0")[:64], doc, n))  # fmt: skip
            for page in range(1, n + 1):
                text = page_text(doc, page)
                conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)",
                             (doc, page, text, len(text)))  # fmt: skip
            conn.execute("INSERT INTO document_classification(document_id,document_role,document_number,suggested_by) "
                         "VALUES (?,'CONTRACT_DOCUMENT',?,'rules')", (doc, f"ZQ-{doc.upper()}"))  # fmt: skip
    claude_approved.block_file_path().write_text(json.dumps({"blocked_sha256": []}), encoding="utf-8")

    def search(query, *, limit=8, allowed_document_ids=frozenset(), **_kw):
        hits = []
        with db.connect() as conn:
            for r in conn.execute("SELECT document_id, text FROM pages WHERE page_no = 1 ORDER BY document_id"):
                if r["document_id"] in allowed_document_ids:
                    hits.append({"document_id": r["document_id"], "page_start": 1, "page_end": 1, "text": r["text"], "rerank_score": 1.0})
        return {"hits": hits[:limit], "seconds": 0.0}

    monkeypatch.setattr("app.search.search", search)
    yield
    db.reset_connection()


def resp(text="", blocks=(), finish="stop"):
    return type("R", (), {"text": text, "content_blocks": tuple(blocks), "finish_reason": finish})()


class App:
    """The connected Claude app. A reading request: for each document of it, one point quoted from its first page (verified), one quoted
    from its second page but given the first page's number (page corrected), and one whose quote is on no page (kept, labelled). A
    batch request: answers with TEXT (no finish), then answers the challenge. The consolidation: text."""

    def __init__(self, cancel=None, stop_after=None, fail_calls=(), garbage_calls=()):
        self.reads, self.batch_requests, self.other = [], [], []
        self.cancel, self.stop_after, self.fail_calls, self.garbage_calls = cancel, stop_after, set(fail_calls), set(garbage_calls)

    def gates(self) -> dict:
        with claude_app_lane.app_request():
            gate_app, consent = claude_approved.refusal(), claude_app_lane.chat_consented()
        return {"carried": claude_approved.carried(), "gate_app": gate_app, "gate_api": claude_approved.refusal(), "consent": consent}

    def reason(self, packet, cancel=None):
        if packet.step == contract_reader.STEP:
            return self.read(packet)
        dump = json.dumps(packet.messages)
        if "FINDINGS:" in dump:
            self.other.append(self.gates())
            return resp('The contract obliges delivery [S1 "The contractor shall submit item"].')
        self.batch_requests.append({**self.gates(), "dump": dump})
        if "challenge your own answer" in dump:
            return resp("Checked again: " + self.cite(dump))
        return resp(self.cite(dump))

    @staticmethod
    def cite(dump: str) -> str:
        m = re.search(r'\[(S\d+) \\"([^\\]+?)\\"\]', dump)  # a verified note quote in the notes block, with its source number
        if m:
            return f'Delivery is required [{m.group(1)} "{m.group(2)}"].'
        return 'Delivery is required [S1 "The contractor shall submit item"].'

    def read(self, packet):
        call = len(self.reads) + 1
        docs = re.findall(r"=== DOCUMENT (D\d+): .*?\(document (\w+)\); reading part (\d+) of (\d+), (?:page|pages) ([\d-]+) ===", packet.prompt)
        pages = [int(p) for p in re.findall(r"--- page (\d+) ---", packet.prompt)]
        self.reads.append({**self.gates(), "docs": [d[1] for d in docs], "parts": [(d[1], int(d[2])) for d in docs], "pages": pages,
                           "chars": len(packet.prompt)})  # fmt: skip
        if self.stop_after is not None and call >= self.stop_after and self.cancel is not None:
            self.cancel.set()
        if call in self.fail_calls:
            raise RuntimeError("invented failure")
        if call in self.garbage_calls:
            return resp("I could not write it as asked.")
        points = []
        for label, doc, _part, _of, span in docs:
            first = int(span.split("-")[0])
            last = int(span.split("-")[-1])
            mine = [p for p in pages if first <= p <= last]
            points.append({"kind": "obligation", "document": label, "page": mine[0], "clause": f"{mine[0]}.1",
                           "quote": f"submit item {doc.upper()}-{mine[0]:04d} within", "note": "invented note: submit an item"})
            if len(mine) > 1:
                points.append({"kind": "deadline", "document": label, "page": mine[0], "quote": f"submit item {doc.upper()}-{mine[1]:04d} within",
                               "note": "invented note: wrong page given"})  # fmt: skip
            points.append({"kind": "commercial", "document": label, "page": mine[0], "quote": "the employer shall pay nothing at all ever",
                           "note": "invented note: not on the page"})  # fmt: skip
        return resp(json.dumps({"points": points}))


def text_pages(doc):
    return [(p, page_text(doc, p)) for p in range(1, PAGES[doc] + 1)]


# ------------------------------------------------------------------ R1


@pytest.mark.parametrize("doc", [A, B])
def test_r1_parts_cover_every_page_with_text_exactly_once(doc):
    parts = contract_reader.windows(text_pages(doc))
    covered = [p for w in parts for p in w["pages"]]
    with_text = [p for p, t in text_pages(doc) if t.strip()]
    assert covered == with_text  # every page with text, in order, exactly once; an empty page is in none
    assert all(w["chars"] <= contract_reader.WINDOW_CHARS for w in parts)
    assert contract_reader.WINDOW_CHARS + 10_000 <= agentic_rag.ROUND_CHARS  # a part and its instructions fit one request
    if doc == A:
        assert len(parts) == 1 and not parts[0]["cut"]
    else:
        assert [w["cut"] for w in parts if w["cut"]] == [[LONG_B]] and all(len(w["pages"]) == 1 for w in parts if w["cut"])
        assert len(parts) >= 14


# ------------------------------------------------------------------ R2, R3


def read(app, ids=(A, B), **kw):
    return contract_reader.read(list(ids), provider=app, lane=kw.pop("lane", "app"), **kw)


def test_r2_one_request_per_part_quotes_checked_and_unverified_kept_labelled():
    app = App()
    out = read(app)
    n_b = len(contract_reader.windows(text_pages(B)))
    assert out["requests"] == 1 + n_b == len(app.reads) and out["read"] == 1 + n_b and out["stopped"] is None
    with db.connect() as conn:
        items = contract_reader.notes_for(conn, A, allowed=ALLOWED)
        st = contract_reader.status(conn, B)
        rows = conn.execute("SELECT seconds, state FROM contract_reading_notes WHERE document_id = ?", (B,)).fetchall()
    labels = sorted(i["label"] for i in items)
    assert labels == sorted(["verified", contract_reader.PAGE_CORRECTED, contract_reader.UNVERIFIED])
    corrected = next(i for i in items if i["label"] == contract_reader.PAGE_CORRECTED)
    assert corrected["page"] == 2 and corrected["verified"]
    unverified = next(i for i in items if not i["verified"])
    assert unverified["quote"] and unverified["note"]  # kept whole, labelled, never cut
    assert st["windows_done"] == st["windows"] == n_b and st["pages_no_text"] == 2 and st["pages_cut"] == 1
    assert st["pages_read_through"] == 900 - 2 - 1  # the cut page is read in part, never "read through"
    assert all(r["state"] == "done" and r["seconds"] is not None for r in rows)


def test_r2_small_whole_documents_share_one_request_and_keep_their_own_notes():
    app = App()
    read(app, ids=SMALL)
    assert len(app.reads) == 1 and app.reads[0]["docs"] == SMALL
    with db.connect() as conn:
        for s in SMALL:
            items = contract_reader.notes_for(conn, s, allowed=ALLOWED)
            assert any(i["verified"] and s.upper() in i["quote"] for i in items)
            assert all(s.upper() in i["quote"] for i in items if i["verified"])  # no other document's point filed under it


def test_r3_every_part_is_declared_consented_and_gated_like_a_batch_request():
    app = App()
    read(app, ids=(A, *SMALL))
    for r in app.reads:
        assert set(r["carried"]) == set(r["docs"]) == set(r["consent"])  # exactly the documents it carries
        assert r["gate_app"] is None and r["gate_api"] is not None  # the app may; the same request on the Claude API is refused


def test_r3_a_document_withdrawn_meanwhile_is_never_sent():
    app = App()
    out = read(app, allowed_now=lambda: {A})
    assert all(r["docs"] == [A] for r in app.reads) and out["withdrawn"] == 1


# ------------------------------------------------------------------ R4


def test_r4_notes_reused_while_unchanged_invalidated_when_changed_hidden_when_withdrawn():
    read(App())
    again = App()
    out = read(again)
    assert again.reads == [] and out["requests"] == 0 and out["reused"] > 0
    with db.connect() as conn:
        conn.execute("UPDATE pages SET text = text || ' Amended.' WHERE document_id = ? AND page_no = 3", (A,))
        assert contract_reader.status(conn, A)["windows_done"] == 0  # a changed document: its notes are not used
        assert contract_reader.notes_for(conn, A, allowed=ALLOWED) == []
        kept = conn.execute("SELECT COUNT(*) FROM contract_reading_notes WHERE document_id = ? AND stale = 1", (A,)).fetchone()[0]
        assert kept == 1  # marked stale, never deleted
        assert contract_reader.notes_for(conn, B, allowed=ALLOWED - {B}) is None  # access withdrawn: nothing given back
    third = App()
    read(third)
    assert [r["docs"] for r in third.reads] == [[A]]  # only the changed document is read again


# ------------------------------------------------------------------ R5


def test_r5_stop_keeps_what_was_read_and_the_next_run_reads_only_what_is_missing():
    cancel = threading.Event()
    app = App(cancel=cancel, stop_after=3)
    out = read(app, cancel=cancel)
    assert out["stopped"] == "you pressed Stop" and len(app.reads) == 3 and out["read"] == 3
    done = {p for r in app.reads for p in r["parts"]}
    nxt = App()
    out2 = read(nxt)
    again = {p for r in nxt.reads for p in r["parts"]}
    assert not done & again and out2["stopped"] is None
    assert len(app.reads) + len(nxt.reads) == 1 + len(contract_reader.windows(text_pages(B)))


def test_r5_a_failed_part_is_kept_failed_and_read_again_and_two_in_a_row_stop():
    app = App(fail_calls={2})
    out = read(app)
    assert out["failed"] == 1 and out["stopped"] is None
    with db.connect() as conn:
        assert contract_reader.status(conn, B)["windows_failed"] == 1
    nxt = App()
    read(nxt)
    assert len(nxt.reads) == 1
    with db.connect() as conn:
        st = contract_reader.status(conn, B)
        assert st["windows_failed"] == 0 and st["windows_done"] == st["windows"]
    loop = App(garbage_calls={1, 2, 3, 4})
    with db.connect() as conn:
        conn.execute("DELETE FROM contract_reading_notes")  # a test database: start over
    out = read(loop)
    assert len(loop.reads) == contract_reader.FAILURES_IN_A_ROW and out["stopped"].startswith("a part could not be read")


def test_r5_one_reading_at_a_time():
    assert contract_reader._READING.acquire(blocking=False)
    try:
        app = App()
        out = read(app)
        assert app.reads == [] and "one at a time" in out["stopped"]
    finally:
        contract_reader._READING.release()


# ------------------------------------------------------------------ R6


def test_r6_local_sends_nothing_to_the_app_and_the_claude_api_is_no_lane():
    from app import reasoning_provider as rp

    class Local(App):
        name = rp.OLLAMA

    local = Local()
    read(local, ids=(A,), lane="local")
    assert local.reads and all(not r["consent"] for r in local.reads)  # no app consent: nothing may go to the app
    api = App()
    out = read(api, lane="api")
    assert api.reads == [] and "Claude API" in out["stopped"]
    real_api = rp.ClaudeProvider.__new__(rp.ClaudeProvider)  # a Claude API provider offered as the app lane: refused, never called
    assert "Claude API" in contract_reader.read([A], provider=real_api, lane="app")["stopped"]
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM contract_reading_notes WHERE lane = 'app'").fetchone()[0] == 0


# ------------------------------------------------------------------ R7: the sweep


def sweep(app, **kw):
    return chat_contracts.answer(QUESTION, allowed_document_ids=kw.pop("allowed", ALLOWED), provider=app, key="k", **kw)


def test_r7_coverage_levels_counts_and_every_request():
    # reading order: A (one part), B part 1, 2, 3 ... ; parts 3 and 4 of B fail: two in a row stop the reading (the small ones unread)
    app = App(fail_calls={4, 5})
    result = sweep(app)
    cov = result["contract_coverage"]
    assert cov["balanced"] and cov["identified"] == 5 and cov["accessible"] == 5
    assert cov["opened"] == cov["investigated"] == 5  # every document was given some text in its batch (a seed counts as opened)
    assert cov["read_through"] == 1 and cov["read_in_part"] == 1  # A read through; B in part; the small ones only opened
    assert cov["parts_failed"] == 2 and cov["parts_read"] == 3 and cov["pages_unreadable"] == 2
    assert cov["pages_read_through"] < cov["pages_given"] <= cov["pages_available"]
    text = result["answer"]
    assert "5 opened" in text and "opening is not reading" in text and "1 read through and 1 read in part" in text
    assert "Investigated:" not in text
    line = chat_contracts.used_line(cov)
    assert line.startswith("Opened 5 of 5 contract documents you may read · read through 1") and "not all read through" in line
    total = len(app.reads) + len(app.batch_requests) + len(app.other)  # the two failed reading requests are counted too
    assert len(app.reads) == 5 and f"{total} question(s) to the app" in result["notices"][0]
    assert any("stopped early" in n and "3 of" in n for n in result["notices"])


def test_r7_a_document_given_one_passage_is_opened_never_read_through(monkeypatch):
    monkeypatch.setattr(settings, "contract_section_reader_enabled", False)
    app = App()
    result = sweep(app)
    cov = result["contract_coverage"]
    assert app.reads == [] and cov["opened"] == 5 and cov["read_through"] == 0 and cov["read_in_part"] == 0
    assert "Section reader: off, so no document was read through" in result["answer"]
    assert chat_contracts.used_line(cov).startswith("Opened 5 of 5 contract documents you may read · read through 0")


def test_r7_the_batch_gets_its_notes_and_the_challenge_round_runs_on_a_text_answer():
    app = App()
    result = sweep(app)
    first = [r for r in app.batch_requests if "challenge your own answer" not in r["dump"]]
    assert first and all("READING NOTES" in r["dump"] for r in first)
    assert all("NOT found on the page by code" in r["dump"] for r in first)  # an unverified note is shown labelled, with no source
    assert any("challenge your own answer" in r["dump"] for r in app.batch_requests)  # text answer taken as finish: challenged
    assert result["verification"]["verified"] >= 1
    assert all(set(r["carried"]) <= ALLOWED and r["gate_app"] is None for r in app.batch_requests)


def test_r7_progress_says_which_part_and_stop_between_parts_keeps_the_reading():
    labels = []
    cancel = threading.Event()
    app = App(cancel=cancel, stop_after=2)
    result = sweep(app, cancel=cancel, progress=lambda b, n, d, t, label: labels.append(label))
    assert any(re.search(r"document \d+ of \d+, part \d+ of \d+", label) for label in labels)
    assert all("ZQ" not in label and "zq" not in label for label in labels)  # counts only, never a name
    assert len(app.reads) == 2 and app.batch_requests == []
    assert result is not None and "No batch was run" in result["answer"] and "this is NOT the whole collection" in result["answer"]


def test_r7_the_answer_format_asks_for_finish_when_it_is_offered():
    offered = claude_host.tools_format(chat_agentic.TOOLS, {"type": "auto"})
    assert "CALL the tool finish" in offered and "with no tool_calls" not in offered
    plain = claude_host.tools_format([chat_agentic.SEARCH], {"type": "auto"})
    assert "with no tool_calls" in plain


def test_r7_a_batch_counts_its_correction_request():
    class Bad(App):
        def reason(self, packet, cancel=None):
            dump = json.dumps(packet.messages or [])
            if packet.step != contract_reader.STEP and "Code checked every quote" not in dump and "FINDINGS:" not in dump:
                self.batch_requests.append({**self.gates(), "dump": dump})
                return resp('Delivery [S1 "words that are on no page at all here"].')
            return super().reason(packet, cancel)

    app = Bad()
    out = chat_contracts._batch(1, [A], chat_contracts._batch_question(QUESTION), "k", app, None, 5, None)
    # first answer, challenge answer (both "text"), then the correction request: three, all counted
    assert out["requests"] == len(app.batch_requests) == 3 and "Code checked every quote" in app.batch_requests[-1]["dump"]


# ------------------------------------------------------------------ review A of #2225


class Unverified(App):
    """A reading whose every point's quote is on no page (all kept, labelled, none becomes a source)."""

    def read(self, packet):
        out = super().read(packet)
        points = [{**p, "quote": "the employer shall pay nothing at all ever"} for p in json.loads(out.text)["points"]]
        return resp(json.dumps({"points": points}))


class Gated(App):
    """Answers a batch request only when the app's own gate lets it through (as `claude_host.HostProvider` does: a refusal raises
    before anything is written); records what was really handed over."""

    def __init__(self):
        super().__init__()
        self.sent, self.asked = [], []

    def reason(self, packet, cancel=None):
        if packet.step != contract_reader.STEP:
            g = self.gates()
            self.asked.append(g)
            if g["gate_app"] is not None:
                raise claude_host.HostRefused("claude_mcp: refused by the send gate")
            self.sent.append(json.dumps(packet.messages))
        return super().reason(packet, cancel)


def no_search(monkeypatch):
    monkeypatch.setattr(settings, "chat_contract_sweep_tidy_enabled", False)
    monkeypatch.setattr("app.search.search", lambda *a, **k: {"hits": [], "seconds": 0.0})


def test_a1_a_document_whose_notes_go_out_is_declared_even_with_no_source(monkeypatch):
    no_search(monkeypatch)
    read(Unverified(), ids=(A,))
    app = App()
    chat_contracts._batch(1, [A], chat_contracts._batch_question(QUESTION), "k", app, None, 5, None)
    first = app.batch_requests[0]
    assert "READING NOTES" in first["dump"] and "NOT found on the page by code" in first["dump"]
    assert A in set(first["carried"] or ()) and A in set(first["consent"])  # declared and consented, though no point is a source


def test_a1_a_document_blocked_after_its_reading_has_no_note_sent(monkeypatch):
    no_search(monkeypatch)
    read(Unverified(), ids=(A,))  # no point of it becomes a source: only the declaration of its notes makes the gate see it
    with db.connect() as conn:
        sha = conn.execute("SELECT sha256 FROM documents WHERE id = ?", (A,)).fetchone()[0]
    claude_approved.block_file_path().write_text(json.dumps({"blocked_sha256": [sha]}), encoding="utf-8")
    app = Gated()
    out = chat_contracts._batch(1, [A], chat_contracts._batch_question(QUESTION), "k", app, None, 5, None)
    assert app.asked and all(A in set(r["carried"]) and r["gate_app"] is not None for r in app.asked)  # declared, refused by the gate
    assert app.sent == [] and out["status"] == "no_answer"  # nothing of its notes was handed over


def test_a2_a_document_with_a_cut_page_is_never_read_through():
    read(App())  # every part of every document read; B holds one page longer than a part
    result = sweep(App())
    cov = result["contract_coverage"]
    assert cov["parts_read"] == cov["parts"] and cov["pages_cut"] == 1
    assert cov["read_through"] == 4 and cov["read_in_part"] == 1  # B: every part read, one page cut: read in part, never read through


def test_a3_parts_hold_no_page_text_until_their_request():
    with db.connect() as conn:
        todo, _labels = contract_reader._missing(conn, [A, B], contract_reader.WINDOW_CHARS)
    assert todo and all("texts" not in g for g in todo)


def test_a4_a_packed_answer_naming_no_point_of_a_document_does_not_mark_it_read():
    class SkipsSecond(App):
        def read(self, packet):
            out = super().read(packet)
            points = [p for p in json.loads(out.text)["points"] if p["document"] != "D2"]
            return resp(json.dumps({"points": points}))

    app = SkipsSecond()
    out = read(app, ids=SMALL)
    assert len(app.reads) == 1 and out["read"] == 2 and out["unlabelled"] == 1
    with db.connect() as conn:
        assert contract_reader.status(conn, SMALL[1])["windows_done"] == 0
        assert contract_reader.status(conn, SMALL[0])["windows_done"] == 1
    nxt = App()
    read(nxt, ids=SMALL)
    assert [r["docs"] for r in nxt.reads] == [[SMALL[1]]]  # read again, alone
    with db.connect() as conn:
        assert contract_reader.status(conn, SMALL[1])["windows_done"] == 1


# ------------------------------------------------------------------ review A of #2225, round 2


def test_a5_a_notes_only_document_blocked_before_the_consolidation_refuses_it(monkeypatch):
    """Batch [A, S1]: A's notes are all unverified (no source of it), S1's are verified (its batch answers). A is blocked after its
    batch, before the consolidation: the consolidation declares A (its notes are restated in the findings), so the gate refuses it,
    nothing of it is handed over, and the answer says the consolidation could not be used (the checked batch report stands)."""
    no_search(monkeypatch)
    read(Unverified(), ids=(A,))
    read(App(), ids=(SMALL[0],))
    with db.connect() as conn:
        sha = conn.execute("SELECT sha256 FROM documents WHERE id = ?", (A,)).fetchone()[0]

    def block_at_consolidation(_b, _n, _d, _t, label):
        if label.startswith("Writing the consolidated answer"):
            claude_approved.block_file_path().write_text(json.dumps({"blocked_sha256": [sha]}), encoding="utf-8")

    app = Gated()
    result = sweep(app, allowed=frozenset([A, SMALL[0]]), progress=block_at_consolidation)
    assert result is not None and app.asked
    last = app.asked[-1]  # the consolidation (every non-reading request is recorded in order)
    assert A in set(last["carried"]) and last["gate_app"] is not None
    assert not any("FINDINGS:" in d for d in app.sent)  # nothing of the consolidation was handed over
    assert any("consolidated answer could not be used" in n for n in result["notices"])


def test_a6_access_withdrawn_between_the_batch_check_and_the_notes_hides_the_notes(monkeypatch):
    no_search(monkeypatch)
    read(App(), ids=(A, SMALL[0]))
    app = App()
    chat_contracts._batch(1, [A, SMALL[0]], chat_contracts._batch_question(QUESTION), "k", app, None, 5, lambda: {SMALL[0]})
    first = app.batch_requests[0]["dump"]
    assert "READING NOTES" in first and "### document zqs1" in first
    assert "ZQA-0" not in first and "### document zqa" not in first  # A's notes are not given: its grant is asked again at notes time
