"""The test session's settings come from the code, never from the machine.

WHAT WAS WRONG. `conftest.py` had a session fixture called
`_the_suite_does_not_read_the_developers_env` whose docstring promised the
suite did not depend on `backend/.env`. It pinned ONE field, `auth_mode`.
Everything else in that file still reached the suite. On the owner's laptop
`backend/.env` holds `REASONING_PROVIDER=claude`, both `STANDARDS_READER_*`
egress flags and a real Anthropic key, so running the suite:

  - sent REAL, PAID requests to the Anthropic API (test_reports.py; one came
    back a real 400), with test fixture text in them;
  - read, and wrote, the REAL spend ledger and response cache under
    `backend/data/` (`claude_spend_log`, `claude_cache_dir` were never
    redirected), so test calls counted against the owner's USD 20 cap;
  - failed 83 tests that pass everywhere else.

The same name/claim mismatch the honesty audit keeps recording: a guard named
for the whole promise, implementing one line of it.

THE FIX IS NOT A LONGER LIST OF PINS. A list of pins is correct on the day it
is written and wrong the day somebody adds a setting. Instead, `isolate()`:

  1. stops the `Settings` class reading ANY env file (`env_file=None`), so a
     test that builds a fresh `Settings()` is also blind to `backend/.env`;
  2. removes from `os.environ` every variable that names a `Settings` field,
     plus the few the application reads from `os.environ` directly
     (`ANTHROPIC_API_KEY`, `STANDARDS_READER_*`, `RAG_LIVE_WRITER`);
  3. builds a fresh `Settings()` from that empty environment - which is the
     code's defaults - and copies EVERY field onto the live singleton.

`conftest.py` calls it at import time, before any test module imports the
application, so nothing is ever computed from the developer's values.

`EGRESS_SAFE` then states, field by field, what "safe" means for everything
that can open a socket, spend money, hold a secret, or read/write outside the
test's temp dirs, and `unsafe_fields()` checks the live settings against it.
`test_env_isolation.py` proves the list is COMPLETE (every field whose name
looks like a switch, key, host, URL, provider or path must be classified), so
a new egress flag added to config.py fails the suite until someone decides
what it is.

The network guard is defence in depth, not the control: the control is the
settings above. If a code path finds a way to a non-loopback address anyway,
the guard refuses the connection and the test that tried is failed by name.
"""

from __future__ import annotations

import ipaddress
import os
import socket
from pathlib import Path

from app.config import BACKEND_DIR, Settings

#: Variables the application reads straight from `os.environ`, bypassing
#: `Settings` (reader_api._sources, reasoning_provider.claude_unavailable,
#: claude_budget.max_calls_per_run, live_guard). Prefixes end in "_".
DIRECT_ENV_NAMES = ("ANTHROPIC_API_KEY", "RAG_LIVE_WRITER")
DIRECT_ENV_PREFIXES = ("STANDARDS_READER_",)

#: The model server address a test session uses (V3). A closed loopback port: nothing listens there, so a test that reaches
#: the model transport without a fake gets a refused connection, exactly as in CI. The REAL Ollama port (11434) was the
#: default and a Mac that runs Ollama loaded a 22 GB model during full runs, from child processes too. `conftest` exports
#: it as OLLAMA_URL so every subprocess a test starts inherits it. TEST_DEAD_MODEL_URL moves it (the audit run does);
#: ALLOW_REAL_LOCAL_MODEL_IN_TESTS=1 keeps the code's own default on purpose.
DEAD_MODEL_URL = os.environ.get("TEST_DEAD_MODEL_URL", "http://127.0.0.1:9")


def real_model_allowed(env=None) -> bool:
    return (os.environ if env is None else env).get("ALLOW_REAL_LOCAL_MODEL_IN_TESTS") == "1"


class OneOf(tuple):
    """An EGRESS_SAFE entry with more than one safe value."""


#: The TestClient sends `Host: testserver`. Trusted in TEST configuration only
#: (here), never by a production default - see `config.trusted_host_names`.
TEST_ALLOWED_HOSTS = "testserver"

#: Fields whose PRODUCTION default is on but which a test session must not
#: run: `isolate()` sets these after copying the code's defaults. Only for a
#: switch the owner turned on by default; EGRESS_SAFE still checks the value.
TEST_PINS: dict[str, object] = {
    "technical_query_decide_first_enabled": False,  # see EGRESS_SAFE below
    "gmail_inbox_look_enabled": False,  # the inbox mails without the label (25 Dec 2026): its tests turn it on with a fake Gmail
    "technical_query_check_mail_enabled": False,
    "letter_check_mail_enabled": False,
    "assistant_analyst_enabled": False,
    "assistant_morning_enabled": False,
    "project_news_enabled": False,
    # On by default since #736 (owner decision 2026-10-10); in tests it would
    # be a model call per standard per review.
    "applicability_reasoning_enabled": False,
    # On by default since the owner order of 2026-10-11 ("AI reads every
    # datasheet box"); in tests it would be two model calls per page.
    "datasheet_ai_reader": "off",
    # On by default since the owner order of 2026-10-11 (item 4); in tests it
    # would be two model calls per unmatched requirement.
    "match_enabled": False,
    # #806 S3 is ON in production. The suite's Claude-lane tests run fake
    # transports over invented documents that are on no approved list; the
    # guard has its own tests (`test_806_claude_approved.py`), which turn it on.
    "claude_approved_list_enforced": False,
    # On by default since #763 R26 step 7 (owner rule "AI-first", 11 Oct);
    # in tests it would be a model call per review.
    "review_ai_check_enabled": False,
    # On by default since #763 R26 step 8 (owner rule "AI-first", 11 Oct);
    # in tests it would be a model call per CRS row per review.
    "crs_ai_wording_enabled": False,
    # On by default since #645 (owner rule "AI-first", 11 Oct); in tests it
    # would be a model call per undecided clause sentence per review.
    "ai_clause_checks_enabled": False,
    # On by default since #141 (owner rule "AI-first"); in tests it would be a
    # model call per division of a standard per review.
    "ai_division_scope_enabled": False,
    # #882 technique 2, on by default under `match_enabled`; in tests it would
    # be two model calls per requirement left without a value.
    "match_ask_max_per_run": 0,
    # Order 14 (owner, 18 Nov 2026): the production default runs the general review; the old engine ships as THE way back, so
    # the suite keeps testing it: on for every test that does not ask otherwise. New tests of the general review set it False
    # themselves; `test_aim_gate_default.py` proves the production default is the general review.
    "review_old_engine_enabled": True,
    # 2 Dec 2026: the investigation of a technical query (ON in production, behind the query lane) would be rounds of app requests
    # before every app draft a test plays; its own tests (`test_wp009_tq_agent.py`) turn it on.
    "technical_query_agent_enabled": False,
    # 24 Dec 2026: a reply written by one Claude session (ON in production) would start the Claude program; `test_tq_direct.py` turns it on.
    "technical_query_direct_enabled": False,
    "technical_query_second_reader_enabled": False,
    "technical_query_two_second_readers_enabled": False,
    "technical_query_changes_only_enabled": False,
    "technical_query_four_second_readers_enabled": False,
    "technical_query_whole_clauses_enabled": False,
    "technical_query_sheet_enabled": False,
    "technical_query_chooser_enabled": False,
    # 16 Dec 2026: the AI reading of who asks whom (ON in production, behind the query lane) would be one app request before every
    # app draft a test plays; its own tests (`test_tq_query_direction.py`) turn it on.
    "technical_query_direction_ai_enabled": False,
    # 2 Dec 2026: agentic chat (ON in production, behind chat's app lane) would be rounds of app requests before a chat answer a
    # test plays; its own tests (`test_agentic_rag_chat.py`) turn it on.
    "chat_agentic_enabled": False,
    # 15 Dec 2026: a weak fit in chat is read by the model and labelled (ON in production); the suite keeps the older refusal
    # its tests were written for; its own tests (`test_chat_weak_match_investigate.py`) turn it on.
    "chat_weak_match_answer_enabled": False,
    # 8 Dec 2026 (W19 P4): the section reader (ON in production, behind chat's app lane) would be reading requests before every
    # whole-contract sweep a test plays; its own tests (`test_w19_section_reader.py`) turn it on.
    "contract_section_reader_enabled": False,
    # 7 Dec 2026 (W19): chat's continuation (ON in production) would add an intent-step model call to every follow-up of a document
    # answer a test plays; its own tests (`test_w19_conversation_continuation.py`) turn it on.
    "chat_continuation_enabled": False,
    # 8 Dec 2026 (W19 P9-2): the shape switch (ON in production) changes chat prompts and skips the self-challenge round when code
    # finds no reason for it; the tests written before it play the old prompts and rounds; its own tests turn it on.
    "chat_answer_shape_enabled": False,
    # 8 Dec 2026 (W19 P9-3): the evidence labels (ON in production) change what chat's claim check keeps and the chat prompts; the
    # tests written before it play the old check; its own tests (`test_w19_p9_3_evidence_labels.py`) turn it on.
    "chat_evidence_labels_enabled": False,
}

#: Lock 3 (#1626): on by default. The suite stays on the off path these tests were written for
#: (126 of them assumed it); a switch's own tests turn it on. The nightly job
#: `.github/workflows/nightly-default-switches.yml` sets LIFT_ENV to run the code's real defaults.
LOCK3_PINNED: tuple[str, ...] = (
    "clause_review_enabled",
    "data_page_not_frontmatter_enabled",
    "datasheet_label_join_enabled",
    "datasheet_one_value_enabled",
    "deferred_value_is_query_enabled",
    "document_kind_enabled",
    # 2 Dec 2026: a way-back switch, on in production; the suite stays on the path its older tests were written for
    "equipment_guess_by_kind_enabled",
    "word_page_pictures_enabled",
    "kind_chooses_rules_enabled",
    "nothing_read_fails_enabled",
    "page_read_by_reading_enabled",
    "playbook_presence_without_standard_enabled",
    "playbook_section_presence_enabled",
    "procedure_crs_fields_enabled",
    "procedure_path_enabled",
    "procedure_playbook_rows_enabled",
    "review_audit_report_enabled",
    "review_progress_bar_enabled",
    "transmittal_kit_enabled",
)
TEST_PINS.update(dict.fromkeys(LOCK3_PINNED, False))
# 7 Dec: AI-first numbers, ON in the app; OFF in a test session unless a test asks (conftest `ai_first`): the suite proves the way back
TEST_PINS["aim_ai_first_numbers_enabled"] = False
# 7 Dec: the focused review, ON in the app; OFF in a test session unless a test asks (conftest `focused`): the suite proves the way back
TEST_PINS["aim_focused_review_enabled"] = False
# 7 Dec: a question set is answered, ON in the app; OFF in a test session unless a test asks: the suite proves the way back
TEST_PINS["aim_question_set_answers_enabled"] = False
# 7 Dec: the listed papers given to the AI, ON in the app; OFF in a test session unless a test asks: the suite proves the way back
TEST_PINS["aim_listed_papers_enabled"] = False
# 7 Dec: the comment bar, ON in the app; OFF in a test session unless a test asks (`test_aim_comment_bar.py`): the suite proves the way back
TEST_PINS["aim_comment_bar_enabled"] = False
TEST_PINS["plain_names_enabled"] = False  # 25 Dec: people read "the AI"; the suite reads the records' own words, test_ai_words.py turns it on
# 7 Dec: the checker challenges the bar, ON in the app; OFF in a test session unless a test asks (`test_aim_bar_check.py`): the suite proves the way back
TEST_PINS["aim_ai_bar_check_enabled"] = False
# 7 Dec: the figures a paper derives (one added AI step), ON in the app; OFF in a test session unless a test asks: the suite proves the way back
TEST_PINS["aim_derived_figures_enabled"] = False
# 7 Dec: the review's own process, ON in the app; OFF in a test session unless a test asks (`test_aim_review_child.py`)
TEST_PINS["aim_review_child_process_enabled"] = False
# 16 Dec: LOCAL_REASONING_ENABLED is RETIRED (no effect; Claude-only reasoning). Pinned off, its production value; the suite's old
# local paths go through the test seam `claude_only._LOCAL_FOR_TESTS` (tests/conftest.py), never through this switch
TEST_PINS["local_reasoning_enabled"] = False
if not real_model_allowed():
    # V3: the model server address is a closed port (see DEAD_MODEL_URL).
    TEST_PINS["ollama_url"] = DEAD_MODEL_URL
LIFT_ENV = "RAG_TEST_LIFT_LOCK3_PINS"

#: The only values these fields may hold when a test session starts. A test
#: that needs one of them on sets it itself, with a fake transport - that is
#: the established pattern (monkeypatch.setattr / setenv, undone per test).
EGRESS_SAFE: dict[str, object] = {
    # --- the Claude lane (reader_transport): money and document text leave
    "reasoning_provider": "ollama",
    "standards_reader_enabled": False,
    "standards_reader_allow_public_egress": False,
    # 17 Nov (#1584): online search for rule books not held (public names to Claude's web search), off; its own tests turn it on
    "standards_web_search_enabled": False,
    "standards_web_search_usd_per_run": 0.50,
    # 30 Nov (#1584): Claude through MCP: a review answered by a connected Claude app (document text leaves), off; its own
    # tests turn it on with a thread playing the app
    "aim_mcp_host_enabled": False,
    "aim_mcp_host_timeout_seconds": 1200,
    # 7 Dec 2026: a general review in its own process under a hard time limit per step (ON in code; sends nothing by itself). Off
    # here (TEST_PINS): the suite's review tests patch functions of this process, which a child process would not see; its own
    # tests (`test_aim_review_child.py`) turn it on
    "aim_review_child_process_enabled": False,
    # 2 Dec (#1584 1 Dec 21:43/21:45): Automatic on the connected app carries the consent; ON in code, inert while the host
    # switch above is off here; its own tests turn the host on
    "automatic_mcp_consent_enabled": True,
    # 2 Dec (#2113): the general review's quote support reader runs on the connected app lane only, so it needs
    # aim_mcp_host_enabled (off here); ON in code. The same switch lets a "state it" comment be answered on its own place
    # (held for the engineer); its own tests play the app
    "aim_quote_support_enabled": True,
    # 7 Dec (#2174): the CRS editor pass sends the paper's draft client rows (the contractor's words, no page) to the connected
    # app lane only, so it needs aim_mcp_host_enabled (off here); ON in code, the way back. Its own tests play the app
    "crs_editor_pass_enabled": True,
    # 16 Dec (duplicate step 4): the AI says which flagged lines are one point, on the connected app lane only (needs
    # aim_mcp_host_enabled, off here); ON in code, the way back. Its own tests and the duplicate benchmark play the app
    "aim_ai_same_issue_enabled": True,
    # 2 Dec (owner): a technical query's evidence searches every readable contract in ONE search; ON in code, local only
    "tq_contracts_one_search_enabled": True,
    # 1 Dec (package 007, owner's authorization): the shared MCP adapter for technical-query drafts and chat. ON by default in
    # code; each sends nothing unless aim_mcp_host_enabled (above, off here) is on too, so the pair stays shut in tests; their
    # own tests turn the host switch on with a thread playing the app
    "technical_query_mcp_enabled": True,
    "chat_mcp_enabled": True,
    "technical_query_pictures_enabled": True,
    "tq_approval_modes_enabled": False,  # how replies are approved (22 Dec 2026): off = Individual only; its own tests turn it on
    "technical_query_return_form_enabled": True,  # the reply in the contractor's own form (22 Dec 2026): local only, nothing sent
    "technical_query_bundle_split_enabled": True,  # one query per form of a file holding many (22 Dec 2026): local only, nothing sent
    "technical_query_second_look_enabled": True,  # the second look at a new reply (23 Dec 2026): the same Claude app and send gate
    "technical_query_decide_first_enabled": False,  # decided first, then written (23 Dec 2026); `test_tq_decide_first` turns it on, the others test the old way
    "paper_covers_enabled": True,  # what a paper covers and refers to (24 Dec 2026): read by code from stored text, nothing sent
    "technical_query_not_held_look_enabled": False,  # is a missing paper truly not held (23 Dec 2026): local look-up only, off
    "technical_query_rule_fit_enabled": True,  # does each rule fit this case (23 Dec 2026): the same Claude app and send gate
    "technical_query_find_sources_enabled": True,  # the source of a labelled sentence looked for once (23 Dec 2026): the same Claude app and send gate
    "tq_eml_export_enabled": True,  # the reply email file (22 Dec 2026; on in the app): builds a file, sends nothing
    "technical_query_test_send_enabled": False,  # the test copy to the own mailbox: off by default; its tests turn it on with a fake Gmail
    "gmail_inbox_look_enabled": False,  # the inbox mails without the label (25 Dec 2026)
    "technical_query_check_mail_enabled": False,  # replies to COMPANY's own engineer for a check (25 Dec 2026): its tests turn it on with a fake Gmail
    "letter_check_mail_enabled": False,  # the same for the replies to letters
    "library_pictures_enabled": True,
    "library_pictures_auto_enabled": False,  # the automatic lines: off by default (owner, 2 Dec 2026)  # needs the MCP host switch (off here); its own tests turn it on with a thread playing the app  # needs the query lane, so the host switch above, off here
    # the investigation (ON in code) needs the query lane, so the host switch above; off here too, so a test that plays the app
    # for one draft request is not asked investigation rounds first; its own tests turn it on
    "technical_query_agent_enabled": False,
    "technical_query_direct_enabled": False,
    "technical_query_second_reader_enabled": False,
    "technical_query_two_second_readers_enabled": False,
    "technical_query_changes_only_enabled": False,
    "technical_query_four_second_readers_enabled": False,
    "technical_query_whole_clauses_enabled": False,
    "technical_query_sheet_enabled": False,
    "technical_query_chooser_enabled": False,
    "assistant_voice_enabled": True,  # a tool of this Mac in a process without network; its tests play the tool
    "company_lessons_enabled": True,  # nothing teaches without the list of test questions and an administrator's press
    "assistant_learning_enabled": True,  # it calls nothing itself: a correction goes only with a question of the analyst, which is off here
    "assistant_morning_enabled": False,  # it starts such sessions by itself; its own tests turn it on
    "project_news_enabled": False,  # it searches the public web through one; its own tests turn it on
    "assistant_analyst_enabled": False,  # the same: a Claude session; its own tests turn it on
    "technical_query_direction_ai_enabled": False,  # the same: one app request before a draft; its own tests turn it on
    "technical_query_agent_minutes": 15,
    # agentic chat (ON in code) needs chat's app lane, so the host switch above; off here too, its own tests turn it on
    "chat_agentic_enabled": False,
    "chat_weak_match_answer_enabled": False,  # a weak fit labelled (ON in code); its own tests turn it on
    "chat_standards_by_subject_enabled": True,  # the investigation also searches held standards: local search, nothing sent by it
    "chat_contract_sweep_tidy_enabled": True,  # local code only: repeats shortened, batch documents opened first
    "chat_contract_sweep_enabled": True,  # W18 PR 3: through the connected app only; off, the old single investigation
    # W19 P4 (ON in code): the section reader reads through chat's app lane before the sweep's batches; off here so the sweep's own
    # tests play only the batch requests; its own tests turn it on
    "contract_section_reader_enabled": False,
    "chat_followup_references_enabled": True,  # W18 (f): local code only, no AI step
    "chat_continuation_enabled": False,  # W19: an intent step on the turn's own engine + app-lane history; its own tests turn it on
    "chat_project_facts_enabled": True,  # W19 F2: no AI step of its own; project facts join chat's prompt on the app and local lanes only
    "chat_original_pages_enabled": True,  # W18 (e): local only, no AI step; the original page of a drawing instead of a sketch
    "aim_contract_drafting_enabled": False,  # #2315: changes two AI prompts (contract checklist, bar's conflict sentence) and two routes; off by default
    "chat_calc_check_enabled": True,  # goal 6: local code only, no AI step of its own; chat arithmetic in a ```calc block worked out again by code
    "chat_gantt_enabled": True,  # W19: local code only, no AI step; Gantt charts and timelines in a chat answer, dates worked out by code
    "chat_visual_grammar_enabled": True,  # W19 P9-1: local code only, no AI step; the chat visual grammar, drawn as SVG, values by code
    "chat_answer_shape_enabled": False,  # W19 P9-2: chat prompts and the investigation's rounds; its own tests turn it on
    "chat_evidence_labels_enabled": False,  # W19 P9-3: chat's claim check labels instead of removing; its own tests turn it on
    "correspondence_recognition_enabled": True,  # local only: recognises a document's kind and number; sends nothing out
    "drawing_tags_enabled": True,  # local only: tags on drawings read by code from the text layer; sends nothing out
    "pid_graph_enabled": True,  # local only: a drawing's symbols and connections read by code from its lines; sends nothing out
    "pid_ocr_words_enabled": True,  # local only: the recogniser reads a drawing sheet with no text layer; sends nothing out
    "company_standard_clear_by_itself": True,  # local only: a clear new standard comes into use for reviews; sends nothing out
    "ocr_sheets_in_parts": True,  # local only: a drawing sheet is recognised in parts; sends nothing out
    # a drawing page's structured reading: code's part local; its picture part needs the library picture lane and the host switch
    # (off here), so nothing is sent; its own tests turn the lane on with a thread playing the app
    "pid_vision_reading_enabled": True,
    "pid_tag_cross_enabled": True,  # code's drawing facts; they reach the AI only inside the review's own gated requests (none here)
    "picture_readings_in_search_enabled": True,  # local only: stored picture readings beside the search's passages; sends nothing
    "search_holdout_policy": "normal",  # local only: which documents a benchmark keeps out of retrieval; sends nothing out
    "claude_host_task_timeout_seconds": 300,
    "anthropic_api_key": "",
    # Order 270.3: where the review reads the converter's draft files; empty = reads none.
    "standards_converter_dir": "",
    # #806 S3: the approved-document guard is off for the suite only (its
    # fakes carry invented documents); with no key and the egress flags off
    # above, nothing can leave either way.
    "claude_approved_list_enforced": False,
    "review_ai_check_enabled": False,
    "geometry_reader_enabled": False,  # also gates the Claude vision reader
    "vision_reader_engine": "ollama",  # #830: "claude" sends page images out under per_task
    "answer_judge_enabled": False,  # a model call per answer
    "ai_senior_review_enabled": False,  # a model call per review item
    "applicability_reasoning_enabled": False,  # a model call per standard per review
    "crs_ai_wording_enabled": False,  # a model call per CRS row per review
    # --- the Gmail lane (gmail_auth, gmail_client; owner, #1584): the technical-query feature and its OAuth secret, off and empty
    "technical_queries_enabled": False,
    "gmail_client_secret": "",
    # --- the market lane (market_transport)
    "market_live_enabled": False,
    "market_allow_public_egress": False,
    "market_search_api_key": "",
    "market_search_provider": "",
    "market_search_endpoint": "",
    "market_openalex_contact_email": "",
    "market_allowed_hosts": ("api.openalex.org", "en.wikipedia.org"),
    "chat_web_enabled": False,
    "review_web_standards_enabled": False,
    # --- the model lane (model_transport): loopback Ollama only
    "ollama_url": "http://127.0.0.1:11434" if real_model_allowed() else DEAD_MODEL_URL,
    "answer_model_allow_remote_host": False,
    "answer_model_allowed_hosts": (),
    "match_enabled": False,
    "match_ask_max_per_run": 0,  # #882: two local-model calls per question
    "pairing_subject_gate_enabled": False,  # owner order 3 Nov: off unless its own tests turn it on
    # the datasheet AI reader (`datasheet_ai`): local Ollama by default, or
    # Claude through reader_transport - two model calls per page
    "datasheet_ai_reader": "off",
    "match_engine": "ollama",  # "claude" sends clause text out
    "review_ai_check_engine": "ollama",  # #501: "claude" sends datasheet pages out
    "ai_clause_review_engine": "ollama",  # "claude" sends requirement text and small passages out
    "crs_ai_wording_engine": "ollama",  # #819: "claude" sends CRS rows (standard references) out
    "ai_engineering_review_pass_engine": "ollama",  # lane 6: "claude" sends the draft CRS and the pages out
    "ai_engineering_review_pass_enabled": False,  # lane 6: off unless a test turns it on
    "agent_review_enabled": False,  # #1690: agent loop, off unless a test turns it on
    "agent_review_reread_silent_enabled": False,  # C4: page re-read, off
    "agent_review_reuse_answers_enabled": False,  # point E: stored first-reader answers reused, off
    "agent_review_rule_choice_v2_enabled": False,  # 15 Nov: rule choice v2 (ask mode, gate, budget), off
    "agent_review_two_reader_verdict_enabled": False,  # order 13: the two-readers class, off
    "agent_review_local_engine_enabled": False,  # 12 Nov: the AI reviewer on the local model, off
    "review_unscored_kinds_for_claude_enabled": False,  # 12 Nov: a kind not scored against a key is not offered for Claude
    "review_page_v2_enabled": False,  # 12 Nov: the redesigned review page, off
    "old_crs_download_enabled": False,  # 16 Nov: the older per-review CRS files (no count line), off
    # order 14: the general review. The way-back switch is pinned ON in tests (TEST_PINS); its production default is False.
    "review_old_engine_enabled": True,
    # 26 Nov (A3): Local only runs the general review on the local model; nothing leaves; the model URL is the dead port here
    "general_review_local_enabled": True,
    # 16 Dec 2026 (owner: Claude-only reasoning): RETIRED switch, no effect; pinned to its production value. The suite's old local
    # paths go through the test seam `claude_only._LOCAL_FOR_TESTS` (tests/conftest.py)
    "local_reasoning_enabled": False,
    "learner_rejected_before_enabled": False,  # 26 Nov: the learner v1, off; its own tests turn it on
    "general_review_max_usd_per_run": 5.0,  # the general review run's own meter (refused above 15)
    "general_review_lead_model": "claude-sonnet-5-5",  # only on the Claude lane, which stays closed in tests
    "general_review_strong_model": "claude-opus-5-5",
    "aim_answered_check_enabled": False,  # the whole-paper check (S4b), a way-back switch, off; its own tests turn it on
    # the way back per live update (`aim_review.updates`): off for the suite, as live; the tests of each part turn it on
    "aim_u6b_enabled": False,
    "aim_u7b_enabled": False,
    "aim_u8_enabled": False,
    "aim_u13_enabled": False,  # update 13's method part (G2/G3 read the app's form and pair data), off until a quick score
    "aim_numeric_checks_enabled": True,  # 7 Dec (A10/A4/A5): code-only notes, calculations and quote labels; no model call, no egress; ON as live, the way back
    "crs_ai_first_enabled": True,  # 7 Dec owner AI-first: the AI's rows stand, code only flags; ON as live, the way back
    "aim_contract_precedence_enabled": True,  # 2 Dec: the contract's order of precedence decides a conflict; ON as live, the way back
    # 6 Dec: the contract parts on the run's list are a requirement source of a contractor paper's general review; ON, the way
    # back; it sends nothing of its own: a part goes only through the review's gate and lane (closed in tests)
    "contract_requirements_enabled": True,
    "aim_challenge_enabled": False,  # 1 Dec: the second reader's stronger challenge of the checklist, off until scored
    "merged_pdf_split_enabled": True,  # WP008, 2 Dec: a merged PDF is split into its documents; ON as live, the way back
    "contract_package_context_enabled": True,  # 2 Dec: a contract paper's books by subject + its package as context; ON, the way back
    "aim_part_reading_enabled": True,  # 1 Dec: the paper's pictures, equations and notes are read (pictures: MCP runs only); ON, the way back
    "aim_picture_reading_first_enabled": True,  # 8 Dec: a scanned page's picture reading first, its text marked machine-read; ON, the way back
    "table_formula_reading_enabled": True,  # 2 Dec: table rows and formulas read at ingestion; ON, the way back
    "aim_page_pictures_enabled": False,  # J3: page pictures in a review, off by default (owner 26 Nov, #1584 7188761254)
    "aim_other_owner_books_enabled": True,  # another owner's company books said as reference practice, ON by default (7 Dec 2026)
    "aim_book_scope_mark_enabled": True,  # a held book of the other scope (onshore / offshore) marked see also, ON (16 Dec 2026)
    "aim_ai_governing_judgement_enabled": True,  # the AI judges whether a held company standard governs the paper, ON (8 Dec 2026)
    "aim_always_by_field_enabled": True,  # one comment per field for the always-on items, ON by default (F, 27 Nov 2026)
    "aim_formula_checks_enabled": True,  # the formula checks, ON by default (update 9); "all off = main" pins it off itself
    "aim_code_reads_numbers_enabled": True,  # 2 Dec: code reads datasheet numbers on every engine, ON as live, the way back
    "crs_round2_enabled": True,  # 2 Dec: CRS Round 2 (earlier comments' statuses on a new revision), ON, the way back
    "document_register_enabled": True,  # 2 Dec: the document register (read from file name and first page; buttons = lists), ON, the way back
    "crs_classes_v2_enabled": True,  # 2 Dec: the six comment classes with their basis, ON as live, the way back
    "aim_held_quality_enabled": True,  # 7 Dec: garbled-reading holds and clause-subject check on held-rule points, ON as live, the way back
    "aim_ai_first_numbers_enabled": False,  # 7 Dec: AI-first numbers, ON in the app; OFF in tests unless a test asks (conftest `ai_first`), so the suite proves the way back; no model call, no egress
    "aim_question_set_answers_enabled": False,  # 7 Dec: a question set answered one row per question, ON in the app; OFF in tests unless a test asks; every request through the run's model and its gates
    "aim_derived_figures_enabled": False,  # 7 Dec: the figures a paper derives (one added step through the run's own model and gates, the paper only), ON in the app; OFF in tests unless a test asks
    "aim_listed_papers_enabled": False,  # 7 Dec: the other papers on the list shown given to the focused review's writer and checking engineer, ON in the app; OFF in tests unless a test asks; every request through the run's model and its gates
    "aim_focused_review_enabled": False,  # 7 Dec: the focused review (writer, checking engineer, resolution), ON in the app; OFF in tests unless a test asks, so the suite proves the way back; every request through the run's model and its gates
    "plain_names_enabled": False,  # 25 Dec: the engine's name said as "the AI" where words leave the server, ON in the app; OFF in tests unless a test asks (test_ai_words.py); changes words only, no egress
    "aim_comment_bar_enabled": False,  # 7 Dec: the comment bar (observations labelled, kept on All points), ON in the app; OFF in tests unless a test asks, so the suite proves the way back; prompt words and labels only, no new request
    "aim_ai_bar_check_enabled": False,  # 7 Dec: the checking engineer challenges the comment bar (labels only, in its existing request), ON in the app; OFF in tests unless a test asks, so the suite proves the way back; no new request
    "aim_discipline_reviewers_enabled": False,  # discipline reviewers on Claude, off; the local route gives their examples
    "ai_review_calculator_enabled": False,  # 12 Nov: the calculator step of the AI review, off
    "agent_review_two_reader_absence_enabled": False,  # its absence word, off
    "agent_review_two_reader_other_paper_enabled": False,  # its other-paper class, off
    "agent_review_general_rules_enabled": False,  # K1b: the general review asks the rules of its kind, off
    # #645: one local model call per undecided clause sentence - off, like
    # the applicability tier; its own tests switch it on with a fake model.
    "ai_clause_checks_enabled": False,
    "ai_requirement_extraction_enabled": False,
    "ai_requirement_quote_page_enabled": False,
    "ai_requirement_extraction_resume_enabled": False,
    # #141: a local model call per division of a standard a review holds.
    "ai_division_scope_enabled": False,
    # Owner, 25 Nov 2026 (#1584): Chat's database tools send titles and review results to Claude: off in the suite.
    "chat_database_tools_enabled": False,
    "request_times_enabled": True,  # 27 Dec: one line per request (route pattern, status, time) in the server's own log folder; no egress
    # Order 210 FIX 2: a code-only rule (skips a model call), draft, off.
    "scope_type_words_rule_enabled": False,
    # Order 205: a cache that only SKIPS a local model call; on is the code
    # default and the safe value (the suite stubs the model identity, so
    # nothing is reused until a test asks for it).
    "ai_answer_reuse_enabled": True,
    # --- notifications (SMTP)
    "smtp_enabled": False,
    "smtp_host": "",
    "smtp_username": "",
    "smtp_password": "",
    "smtp_from": "",
    "smtp_recipient": "",
    "smtp_port": 587,  # inert while smtp_enabled is off
    "smtp_starttls": True,
    "smtp_ssl": False,
    "smtp_timeout_seconds": 10.0,
    "summary_schedule": "disabled",
    # --- secrets and identity
    "auth_mode": "disabled",
    "auth_secret": "",
    "crs_company_name": "",
    # --- the process binds loopback only
    "host": "127.0.0.1",
    "allow_unauthenticated_network_bind": False,
    # Inbound, not egress, but it names hosts so it is classified here. The
    # code default is "" and `isolate()` sets the TestClient's name; both are
    # safe, and nothing else is.
    "allowed_hosts": OneOf(("", TEST_ALLOWED_HOSTS)),
    "api_docs_enabled": False,
    # --- reads outside the test's own dirs
    "watch_folder": "",
    "watch_owner_email": "",
    "applicability_taxonomy_path": None,
    # --- local only; listed so the completeness check has seen it
    "geometry_table_reader_enabled": True,
    # --- local only, no model or socket: records a text cell of a standards table with no value (off by default)
    "table_text_cells_enabled": False,
    # --- local only: reads an uploaded Word file with the standard library
    "docx_input_enabled": True,
    # --- local only, no model or socket: one intake layer for every file type (off by default)
    "one_intake_enabled": False,
    # --- local only, no model or socket: images and workbooks accepted through intake (off by default)
    "intake_images_xlsx_enabled": False,
    # --- local only, no model or socket: numbered blocks and hashes for every file (off by default)
    "intake_blocks_enabled": False,
    # --- local only, no model or socket: rule_trust's opt-in hook (off by default)
    "rule_auto_use_enabled": False,
    # --- local only, no model or socket: a recommendation is raised as a query (order 288.2, off by default)
    # --- local only, no model or socket: a value marked By Contractor / TBA is a query, never a verdict (#1475, D2, off by default)
    "deferred_value_is_query_enabled": False,
    # --- local only, no model or socket: document kind from the title block (#1474, off by default)
    "document_kind_enabled": False,
    # --- local only, no model or socket: a procedure or contract takes an equipment type only when its own title names it (2 Dec 2026, on by default)
    "equipment_guess_by_kind_enabled": False,
    # --- local only (a LibreOffice child process on this computer, no socket, no model): a Word file drawn as pages (6 Dec 2026)
    "word_page_pictures_enabled": False,
    # --- local only, no model or socket: a page is read when a reading came back (#1473, off by default)
    "page_read_by_reading_enabled": False,
    # --- local only, no model or socket: a procedure is checked against its own text (#1476, off by default)
    "procedure_path_enabled": False,
    # --- Claude through reader_transport only, on a database copy, a script's switch (#1584, off by default)
    "standards_compiler_enabled": False,
    # --- local model only, no socket but model_transport (#1477, off by default)
    "clause_review_enabled": False,
    # --- local model only, no socket but model_transport: whole-document clause review (off by default)
    "clause_review_whole_document_enabled": False,
    # --- read-only display of the jobs row, no model or socket (#1494, off by default)
    "review_progress_bar_enabled": False,
    # --- local files only, no model or socket: a per-review audit report (#1525, off by default)
    "review_audit_report_enabled": False,
    "review_audit_dir": "",  # empty = the default audit folder outside the repo (#1525)
    # --- local only, no model or socket: a review that read nothing fails (#1495, off by default)
    "nothing_read_fails_enabled": False,
    # --- local only, no model or socket: a specification is checked against a must-contain list (#1479, off by default)
    "spec_kit_enabled": False,
    "upload_role_suggestion_enabled": False,  # order 14 lane E: suggested kind and role on upload, off
    # --- local only, no model or socket: a range printed twice is one value; a combined label names its attributes (#1472, off by default)
    "datasheet_one_value_enabled": False,
    # --- local only, no socket: the bench also prints the planted-defect table (#1607, off by default)
    "planted_defects_bench_enabled": False,
    # --- local only, no model or socket: a split abbreviation is joined; a unit left off one copy is one value (off by default)
    "datasheet_label_join_enabled": False,
    # --- local only, no model or socket: a drawing is checked against a DRAFT must-contain list (#1484, off by default)
    "parked_kits_draft_enabled": False,
    # --- local only, no model or socket: a transmittal is checked against the held documents and a named list (#1482, off by default)
    "transmittal_kit_enabled": False,
    "transmittal_required_list_document_ids": "",
    # --- local only, no model or socket: where the reading of a paper runs (on: beside the server, never in a test process)
    "reading_process_enabled": True,
    # --- local only, no model or socket: the document kind chooses the rule set (#1474, off by default)
    "kind_chooses_rules_enabled": False,
    # --- local only, no model or socket: standards by role and document kind (off by default)
    "standard_roles_by_kind_enabled": False,
    # --- local only, no model or socket: books kept by agreed equipment rule tags (#1877; hotfix 19c, off by default)
    "equipment_rule_books_enabled": False,
    # --- local only, no model or socket: a book listed with clauses for a kind is asked only in them (order 14 lane C, off by default)
    "kind_book_clause_limit_enabled": False,
    # --- local only, no model or socket: rules for another equipment type or kind are left out and counted (off by default)
    "rules_by_equipment_scope_enabled": False,
    # --- local only, no model or socket: extraction stores each rule's equipment scope (off by default)
    "rule_equipment_scope_extract_enabled": False,
    # --- local model only (model_transport), re-extraction script only: scope for clauses the code left unknown (off by default)
    "rule_equipment_scope_model_enabled": False,
    # --- local only, no model or socket: draft pump kit cards join the pump checklist (#1478, off by default)
    "pump_kit_draft_enabled": False,
    # --- local only, no model or socket: a value at a percent limit is at it in every unit (#1475, off by default)
    "at_limit_precision_enabled": False,
    "percent_kind_check_enabled": False,
    # --- local only, no model or socket: CRS export quality, export only (#1503, off by default)
    "crs_export_quality_enabled": False,
    "crs_export_quality_strict_enabled": False,
    "crs_one_row_per_problem_enabled": False,
    "crs_rules_note_enabled": False,
    "crs_one_row_ignore_clause_enabled": False,
    # --- local only, no model or socket: a row with no page says its section or field (#1591, off by default)
    "crs_page_cell_field_enabled": False,
    # --- local only, no model or socket: draft vessel kit cards join the vessel checklist (#1480, off by default)
    "vessel_kit_draft_enabled": False,
    # --- local only, no model or socket: a leading-dot decimal is read as the decimal (#1515, off by default)
    "leading_dot_decimal_enabled": False,
    "data_page_not_frontmatter_enabled": False,
    # --- local only, no model or socket: a repeated rights footer is not front-matter evidence (#1478, off by default)
    "running_footer_not_frontmatter_enabled": False,
    # --- local only, no model or socket: a drawing page with a header only is routed to recognition (off by default)
    "figure_page_ocr_enabled": False,
    # --- local only, no model or socket: duty-point style column rows and stacked labels (#1478, off by default)
    "page_column_rows_enabled": False,
    # --- local only, no model or socket: only the title block sets the equipment type (1 Nov, off by default)
    "equipment_from_title_block_enabled": False,
    # --- local only, no model or socket: PDF headings from font size and weight (#1522, off by default)
    "pdf_heading_detection_enabled": False,
    "word_page_markers_enabled": False,
    "soffice_path": "",  # a local program for EMF/WMF pictures: no socket, no model; empty = find it
    # --- read by the page only, one local /api/auth/me a minute, no model or socket (order 4b, off by default)
    "session_expired_notice_enabled": False,
    # --- local only, no model or socket: the CRS notice names its parts and says why rows await a tick (#1592, off by default)
    "crs_plain_notes_enabled": False,
    "section_index_enabled": False,
    "form_part_name_roles_enabled": False,
    "crs_contractor_no_engineer_words_enabled": False,
    "standard_scope_not_no_enabled": False,
    "crs_compliance_list_enabled": False,
    "crs_routing_by_hold_reason_enabled": False,  # owner order 10 Nov step 4: which sheet shows a row, no model or socket
    "paper_kind_first_enabled": False,  # owner order 11 Nov step 2: paper kind first, no model or socket
    "crs_by_contractor_one_row_enabled": False,  # owner order 11 Nov: one By Contractor row on the contractor copy, no model or socket
    "crs_drop_placeholder_rows_enabled": False,
    "run_record_enabled": False,
    # --- local only, no model or socket: one meaning of "checked" on screen and CRS (plan change 6 B, off by default)
    "one_checked_definition_enabled": False,
    # --- local only, no model or socket: a recognition file error holds the document (#1568, off by default)
    "ocr_file_error_hold_enabled": False,
    # --- local only, no model or socket: the rulebook tables on a database copy (plan change 6 A, off by default)
    "rulebook_v2_enabled": False,
    # --- local only, no model or socket: the edition register on a database copy (STEP 5, off by default)
    "standard_editions_enabled": False,
    # --- local only, no model or socket: L3 routing by document family (off by default, update 12 review B1)
    "kind_family_route_enabled": False,
    # --- order 14 builder H: lane 1 of the cross-document check is code only (no model, no socket); lane 2 asks the LOCAL
    # model through model_transport only. All off by default.
    "cross_doc_facts_enabled": False,
    "cross_doc_meaning_enabled": False,
    "owner_approved_rules_decide_enabled": False,
    "engineer_approved_rules_decide_enabled": False,
    "presence_not_pass_enabled": False,
    "draft_process_items_enabled": False,
    "rulebook_v2_review_enabled": False,
    "owner_note_lifts_context_flag_enabled": False,
    "material_reference_enabled": False,
    # --- local only, no model or socket: a procedure's CRS fields, equipment, page, Item No (order 4c, off by default)
    "procedure_crs_fields_enabled": False,
    # --- WIDENS what the Claude lane may carry (#1584, off by default); no socket of its own
    "claude_auto_approve_reviews_enabled": False,
    # --- local only, no socket of its own: a draft checklist leaves its standards in scope (Lock 2, off by default)
    "draft_checklist_keeps_standards_enabled": False,
    "claude_cost_controls_enabled": False,
    # --- local only, no model or socket: a playbook element is present only in its own section (#1522, off by default)
    "playbook_section_presence_enabled": False,
    # --- local only, no model or socket: presence check of a playbook whose standard is not held (#1522, off by default)
    "playbook_presence_without_standard_enabled": False,
    # --- local only, no model or socket: a procedure's CRS gets its playbook rows as engineer rows (#1522 b, off by default)
    "procedure_playbook_rows_enabled": False,
    # --- local only, no model or socket: draft exchanger kit cards join the heat exchanger checklist (#1481, off by default)
    "exchanger_kit_draft_enabled": False,
    # 3D view on the Dashboard: a way-back switch, on by default; it shows one prepared file from the data folder, nothing leaves
    "project_3d_view_enabled": True,
}

#: Path fields the suite WRITES through. They must point inside a temp dir,
#: never at `backend/data` (the live DB, the real spend ledger, the real
#: Claude response cache). Model directories are read-only and stay put.
WRITE_PATHS = ("data_dir", "upload_dir", "db_path", "claude_spend_log", "claude_cache_dir")
READ_ONLY_PATHS = ("embed_model_dir", "ocr_model_dir", "rule_trust_reference_path")

#: Name shapes that mean "this field might open a socket, hold a secret or
#: touch a path". Every field matching one must appear in EGRESS_SAFE,
#: WRITE_PATHS or READ_ONLY_PATHS - see test_env_isolation.py.
RISKY_NAME_PARTS = (
    "enabled", "egress", "api_key", "secret", "password", "username",
    "provider", "endpoint", "url", "host", "email", "smtp", "schedule",
    "folder", "_dir", "_path", "_log", "auth_mode", "allow_remote",
)

LIVE_DATA_DIR = BACKEND_DIR / "data"


def _field_names() -> set[str]:
    return set(Settings.model_fields)


def scrub_environment(env=None) -> list[str]:
    """Remove every variable that could configure the app. Returns the NAMES
    removed (never values: one of them may be a key)."""
    env = os.environ if env is None else env
    fields = _field_names()
    removed = []
    for name in list(env):
        if (name.lower() in fields or name in DIRECT_ENV_NAMES
                or name.startswith(DIRECT_ENV_PREFIXES)):
            del env[name]
            removed.append(name)
    return sorted(removed)


def isolate(target: Settings, env=None) -> list[str]:
    """Make `target` hold the code's defaults and nothing from this machine.

    Idempotent. Returns the names of environment variables removed.
    """
    Settings.model_config["env_file"] = None
    removed = scrub_environment(env)
    clean = Settings()
    for name in Settings.model_fields:
        setattr(target, name, getattr(clean, name))
    target.allowed_hosts = TEST_ALLOWED_HOSTS
    lifted = _lifted(env)
    for name, value in TEST_PINS.items():
        if name not in lifted:
            setattr(target, name, value)
    return removed


def _lifted(env=None) -> tuple[str, ...]:
    """The Lock 3 pins this session does not hold. Egress gates are never in the list."""
    return LOCK3_PINNED if (os.environ if env is None else env).get(LIFT_ENV) else ()


EGRESS_SAFE.update(dict.fromkeys(_lifted(), True))


def unsafe_fields(target: Settings) -> list[str]:
    """Fields of `target` not at their safe value. Names only, never values."""
    return sorted(n for n, safe in EGRESS_SAFE.items()
                  if (getattr(target, n) not in safe if isinstance(safe, OneOf)
                      else getattr(target, n) != safe))


def paths_outside(target: Settings, root: Path) -> list[str]:
    """WRITE_PATHS of `target` that do not lie under `root`."""
    root = Path(root).resolve()
    bad = []
    for name in WRITE_PATHS:
        p = Path(getattr(target, name)).resolve()
        if p != root and root not in p.parents:
            bad.append(name)
    return bad


# ------------------------------------------------------------ network guard


class EgressBlocked(ConnectionRefusedError):
    """A test tried to reach something other than this machine.

    An OSError, so the code under test sees exactly what an air-gapped
    machine would show it. It is ALSO recorded, because code that catches
    OSError and falls back quietly would otherwise hide the attempt - the
    autouse fixture in conftest fails the test by name.
    """


#: Attempts recorded since the last `take_attempts()`.
_attempts: list[str] = []
_installed = False


def _loopback_host(host) -> bool:
    if host is None or host == "":
        return True
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    host = str(host).strip("[]").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_loopback
    except ValueError:
        return False


def _ip_literal(host) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    try:
        ipaddress.ip_address(str(host).strip("[]").split("%")[0])
        return True
    except ValueError:
        return False


def _refuse(what: str):
    _attempts.append(what)
    raise EgressBlocked(f"test network guard: refused {what} (tests may reach loopback only)")


#: A proxy on loopback would carry a request anywhere while the socket this
#: guard sees goes only to 127.0.0.1 - measured: the sandbox that built this
#: guard exports HTTPS_PROXY=http://127.0.0.1:<port>, and corporate laptops
#: often run one too. httpx honours these (trust_env), so they are removed.
PROXY_ENV_NAMES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "WS_PROXY", "WSS_PROXY")


def install_network_guard(env=None) -> list[str]:
    """Refuse DNS lookups of real names and connections to non-loopback
    addresses for the rest of the process. AF_UNIX and loopback are allowed,
    so TestClient, socketpair and a local fake Ollama keep working.

    Also removes proxy variables (see PROXY_ENV_NAMES). Returns the names
    removed."""
    global _installed
    env = os.environ if env is None else env
    removed = sorted(n for n in list(env) if n.upper() in PROXY_ENV_NAMES)
    for name in removed:
        del env[name]
    if _installed:
        return removed
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def _check(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            host = address[0] if isinstance(address, tuple) else address
            if not _loopback_host(host):
                _refuse(f"connect to {host!r}")

    def connect(self, address):
        _check(self, address)
        return real_connect(self, address)

    def connect_ex(self, address):
        _check(self, address)
        return real_connect_ex(self, address)

    def getaddrinfo(host, *args, **kwargs):
        if not (_loopback_host(host) or _ip_literal(host)):
            _refuse(f"DNS lookup of {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    socket.getaddrinfo = getaddrinfo
    _installed = True
    return removed


def take_attempts() -> list[str]:
    """Blocked attempts since the last call, and reset."""
    out = list(_attempts)
    _attempts.clear()
    return out
