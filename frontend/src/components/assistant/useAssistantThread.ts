/**
 * The side panel's conversation. It is an ordinary Chat conversation, kept by the server and reopened in Chat with everything Chat offers;
 * the engine is Chat's own default, so nothing leaves the computer that Chat itself would not send.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { api, askStream } from "../../api/client";
import type { ApiError, ChatModels, ChatStep, ChatVerification, Message } from "../../types/api";

const counted = /\s*\(\d[^)]*\)$/;
/** A step told again with a new count ("... (12 look-ups)") takes the place of the one before, so Stop never moves out of sight. */
export function withStep(steps: ChatStep[], next: ChatStep): ChatStep[] {
  const last = steps.at(-1);
  const same = last && last.label.replace(counted, "") === next.label.replace(counted, "");
  return [...(same ? steps.slice(0, -1) : steps).map((s) => ({ ...s, done: true })), next];
}

export interface Writing { question: string; steps: ChatStep[]; text: string; first?: string; verification: ChatVerification | null; turnId: string | null; stopping: boolean }

export function useAssistantThread(on: boolean) {
  const [id, setId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [writing, setWriting] = useState<Writing | null>(null);
  const [failure, setFailure] = useState<ApiError | null>(null);
  const [models, setModels] = useState<ChatModels | null>(null);
  const engines = useRef<Promise<ChatModels | null> | null>(null);
  const abort = useRef<AbortController | null>(null);
  const busy = useRef(false);

  useEffect(() => {
    if (!on || engines.current) return;
    engines.current = api.chatModels().then((r) => { if (!r.ok) return null; setModels(r.data); return r.data; }, () => null);
  }, [on]);
  useEffect(() => () => abort.current?.abort(), []);

  /** The answer's message, or null when it failed or was stopped (what failed is in `failure`). */
  const ask = useCallback(async (question: string, about: { documentIds?: string[]; queryId?: string | null } = {}): Promise<Message | null> => {
    if (busy.current || !question.trim()) return null;
    busy.current = true;
    setFailure(null);
    setWriting({ question, steps: [], text: "", verification: null, turnId: null, stopping: false });
    const change = (fn: (w: Writing) => Writing) => setWriting((w) => (w ? fn(w) : w));
    try {
      const known = await engines.current;
      let conversation = id;
      if (!conversation) {
        const made = await api.newConversation();
        if (!made.ok) { setFailure(made.error); return null; }
        conversation = made.data.id;
        setId(conversation);
      }
      const body = {
        question, analyst: true, tier: known?.default === "claude" ? "generated" as const : "extract" as const,
        ...(known ? { model: known.default } : {}), ...(about.documentIds?.length ? { document_ids: about.documentIds } : {}), ...(about.queryId ? { query_id: about.queryId } : {}),
      };
      const controller = new AbortController();
      abort.current = controller;
      const got = await askStream(conversation, body, {
        signal: controller.signal,
        onEvent: (e) => {
          if (e.event === "turn") change((w) => ({ ...w, turnId: e.data.turn_id }));
          else if (e.event === "step") change((w) => ({ ...w, steps: withStep(w.steps, e.data) }));
          else if (e.event === "delta") change((w) => ({ ...w, text: w.text + e.data.text }));
          else if (e.event === "first") change((w) => ({ ...w, first: e.data.text }));
          else if (e.event === "verification") change((w) => ({ ...w, verification: e.data }));
        },
      });
      let result = got.kind === "done" ? got.result : null;
      if (got.kind === "failed") setFailure(got.error);
      if (got.kind === "unsupported") {
        const plain = await api.ask(conversation, body);
        if (plain.ok) result = plain.data; else setFailure(plain.error);
      }
      if (!result) return null;
      const { user_message: asked, assistant_message: answered } = result;
      setMessages((m) => [...m, asked, answered]);
      return answered;
    } catch {
      setFailure({ code: "internal", message: "The answer could not be read. Open it in Chat, or ask again." });
      return null;
    } finally {
      busy.current = false;
      abort.current = null;
      setWriting(null);
    }
  }, [id]);

  const stop = useCallback(() => {
    const turn = writing?.turnId;
    setWriting((w) => (w ? { ...w, stopping: true } : w));
    if (id && turn) void api.cancelTurn(id, turn).then((r) => { if (!r.ok) abort.current?.abort(); });
    else abort.current?.abort();
  }, [id, writing?.turnId]);

  const startNew = useCallback(() => { if (!busy.current) { setId(null); setMessages([]); setFailure(null); } }, []);
  const forgetFailure = useCallback(() => setFailure(null), []);
  /** No engine can answer: the records' counts and lists still can. */
  const engineOff = Boolean(models && models.models.length > 0 && !models.models.some((m) => m.available));
  return { id, messages, setMessages, writing, failure, ask, stop, startNew, forgetFailure, engineOff };
}
