"""Mutations of the chat redesign, PR 3: streaming, the sentence gate, Stop."""

from __future__ import annotations

from ._base import APP, Mutation

_T = "tests/test_chat_pr3_stream.py"

MUTATIONS: tuple[Mutation, ...] = (
    Mutation(id="M941", phase=82, description="stream: document sentences stream before their quote verifies",
             path=APP / "chat_stream.py", anchor="        elif self.verify:\n",
             replacement="        elif False:\n",
             target=_T, keyword="unverified_claim_is_never_streamed", tags=("citation", "critical")),
    Mutation(id="M942", phase=82, description="stop: a request waiting for its first byte is not interrupted",
             path=APP / "model_transport.py",
             anchor="                if sock is not None:\n                    try:\n                        sock.shutdown(_socket.SHUT_RDWR)\n                    except OSError as exc:  # #655: already closed by the peer\n                        log.debug(\"cancel: socket shutdown skipped (%s)\", type(exc).__name__)\n                self.client.close()\n",
             replacement="                self.client.close()\n",
             target=_T, keyword="within_two_seconds_even_before", tags=("stop", "critical")),
    Mutation(id="M943", phase=82, description="stop: a turn stopped before the model still calls it",
             path=APP / "chat_model.py",
             anchor="    if turn.cancel.is_set():\n        return {\"response\": \"\", \"done_reason\": \"cancelled\"",
             replacement="    if False:\n        return {\"response\": \"\", \"done_reason\": \"cancelled\"",
             target="tests/test_u3b_chat_model_direct.py", keyword="stopped_before_the_model_makes_no_call", tags=("stop", "budget")),
    Mutation(id="M944", phase=82, description="stop: an unfinished, unchecked sentence is kept",
             path=APP / "chat_model.py", anchor="        turn.discard()    # an unfinished sentence was never checked - never shown\n",
             replacement="        turn.flush()\n",
             target="tests/test_u3b_chat_model_direct.py", keyword="unfinished_sentence_is_never_shown", tags=("citation",)),
    Mutation(id="M945", phase=82, description="stop: a stopped Claude call is not written to the ledger",
             path=APP / "reasoning_provider.py",
             anchor="    entry = claude_spend.settle(held, model=model, usage=usage,\n                                wall_time_s=time.time() - started, finish_reason=finish)\n",
             replacement="    entry = {\"cost_usd\": 0.0}\n",
             target=_T, keyword="stored_cancelled_with_only_what_was_shown", tags=("budget", "critical")),
    Mutation(id="M946", phase=82, description="stop: a turn can be stopped through another conversation",
             path=APP / "main.py", anchor="    if turn is None or turn.conversation_id != conversation_id:\n",
             replacement="    if turn is None:\n",
             target=_T, keyword="cancel_route_stops_only", tags=("privacy",)),
    Mutation(id="M947", phase=82, description="stop: anyone can find anyone's turn",
             path=APP / "chat_stream.py",
             anchor="    if turn is None or (not unrestricted and turn.owner != owner):\n",
             replacement="    if turn is None:\n",
             target=_T, keyword="found_only_by_its_owner", tags=("privacy", "critical")),
    Mutation(id="M948", phase=82, description="budget: a streamed Claude call skips the cap check",
             path=APP / "reasoning_provider.py",
             anchor="    held = claude_spend.reserve(\n        step, claude_spend.worst_case_usd(provider.requested_model, prompt_chars, max_tokens, image_tokens),\n        model=provider.requested_model, prompt_sha256=packet.sha256)\n",
             replacement="    held = claude_spend.Reservation(\"m\", step, provider.requested_model, 0.0, packet.sha256, time.time())\n",
             target=_T, keyword="over_the_budget_is_refused", tags=("budget", "critical")),
    Mutation(id="M949", phase=82, description="stream: the first real step is never announced",
             path=APP / "chat.py", anchor="    progress.stage(progress_id, \"retrieving\")\n",
             replacement="",
             target=_T, keyword="arrives_in_order", tags=("chat",)),
    Mutation(id="M950", phase=82, description="stream: a removed citation leaves 'wall .'",
             path=APP / "answer.py",
             anchor="    return re.sub(r\"[ \\t]+([.,;:!?])\", r\"\\1\", _CITATION.sub(\"\", text)).strip()\n",
             replacement="    return _CITATION.sub(\"\", text).strip()\n",
             target=_T, keyword="general_text_streams", tags=("chat",)),
    Mutation(id="M951", phase=82, description="stream: a failure hangs or leaks its detail",
             path=APP / "main.py",
             anchor="            turn.emit(\"error\", errors.safe_error(errors.INTERNAL, \"the answer could not be completed\"))\n",
             replacement="            turn.emit(\"error\", {\"detail\": str(exc)})\n",
             target=_T, keyword="failure_ends_the_stream", tags=("privacy",)),
    Mutation(id="M952", phase=82, description="stream: the Claude stream ignores the egress flags",
             path=APP / "reader_transport.py",
             anchor="    refuse_paid()  # Claude-only reasoning: the paid API is never called\n    if not available():\n        raise TransportRefused(\n            \"standards reader egress is disabled; both \"\n            \"STANDARDS_READER_ENABLED and STANDARDS_READER_ALLOW_PUBLIC_EGRESS \"\n            \"must be true\")\n    allowed",
             replacement="    refuse_paid()  # Claude-only reasoning: the paid API is never called\n    if False:\n        raise TransportRefused(\n            \"standards reader egress is disabled; both \"\n            \"STANDARDS_READER_ENABLED and STANDARDS_READER_ALLOW_PUBLIC_EGRESS \"\n            \"must be true\")\n    allowed",
             target=_T, keyword="keeps_the_transports_gates", tags=("privacy", "critical")),
    Mutation(id="M953", phase=82, description="stream: the Claude stream sends to any https host",
             path=APP / "reader_transport.py",
             anchor="    if not url.startswith(\"https://\") or host not in allowed:\n        raise ReaderRefused(f\"reader transport refuses host {host!r}; allowed {allowed!r}\")\n\n    sent_headers = {\"User-Agent\": USER_AGENT, \"Accept\": \"text/event-stream\"}",
             replacement="    sent_headers = {\"User-Agent\": USER_AGENT, \"Accept\": \"text/event-stream\"}",
             target=_T, keyword="keeps_the_transports_gates", tags=("privacy", "critical")),
    Mutation(id="M954", phase=82, description="stream: the streamed ask skips the ownership check",
             path=APP / "main.py",
             anchor="    from . import chat_stream\n\n    _require_owned_conversation(conversation_id, scope)\n    if body.document_id:\n",
             replacement="    from . import chat_stream\n\n    if body.document_id:\n",
             target="tests/test_conversations_ownership.py",
             keyword="streamed_ask_inside_another_users", tags=("access", "critical")),
    # The cancel route is NOT mutated here. It refuses a caller three times
    # over - the conversation must be theirs, the turn must be theirs
    # (`chat_stream.find`, mutated above at unit level) and the turn must
    # belong to that conversation - so removing any ONE of them changes
    # nothing a caller can observe: an equivalent mutation, not a test gap.
    # test_stopping_an_answer_in_another_users_... pins the route as a whole.
)
