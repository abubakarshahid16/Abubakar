/**
 * Chat.
 *
 * Owner order 2026-09-26 (chat redesign): one centred conversation, recent
 * chats in the left navigation, answers written as they stream in, and a Stop
 * that stops. Everything the screen promised before still holds, moved rather
 * than removed:
 *
 *  - A quotation and generated prose are visibly different. Only one of them
 *    is the specification, and the reader must never have to guess which.
 *    General knowledge says it is general knowledge, and cites nothing.
 *  - Every document answer opens onto its evidence: document, page, clause,
 *    the quoted words, and the rendered page image ("Open page").
 *  - When a follow-up is resolved, the terms carried in from earlier questions
 *    are shown on the turn. The reader's question is never silently rewritten.
 *  - A response belongs to the request that asked for it: a late answer is
 *    never painted under a conversation the reader has moved to.
 */
import { withStep } from "../components/assistant/useAssistantThread";
import { useFollowScroll } from "../layout/useFollowScroll";
import { Button } from "../components/kit/Kit";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { api, askStream, reports as reportsApi, reviews as reviewsApi, structuredSearch, type StreamOutcome } from "../api/client";
import { sourcesOf, viewFromMessage, type UpgradeFailure } from "../components/chat/AnswerCard";
import { AssistantAnswer, StreamingAnswer } from "../components/chat/AssistantAnswer";
import { AssistantQuestions, AssistantToday, useAssistantBrief } from "../components/assistant/AssistantToday";
import { ChatEmptyHeading, ChatStarters } from "../components/chat/ChatEmptyState";
import { InfoTip } from "../components/look/LookParts";
import { type Suggestion, buildSuggestions, withQueries } from "../components/chat/suggestions";
import { Composer, type ModelChoice } from "../components/chat/Composer";
import type { PickedDocument } from "../components/chat/DocumentPicker";
import { lastPicked } from "../components/chat/pickedScope";
import { EvidencePanel } from "../components/chat/EvidencePanel";
import { LocalWork } from "../components/chat/LocalWork";
import { ClaudeConnection } from "../components/review/ClaudeConnection";
import { UserMessage } from "../components/chat/UserMessage";
import type { Connection } from "../components/Shell";
import { ErrorState, ZeroResultsState } from "../components/states";
import type {
  AnswerTier,
  ApiError,
  AskRequest,
  ChatModels,
  ChatStep,
  ChatVerification,
  ConversationSummary,
  Message,
  Progress,
  StructuredSearchResult,
} from "../types/api";

// On the local engine a quotation is the fast, exact default and a written
// answer is ~50 s away behind "Explain". A review or critique is a synthesis
// request, so it goes to the written path instead of returning a misleading
// "not found" - and the reader is told that it did.
function isReviewRequest(text: string): boolean {
  return /\b(review|critique|criteque|assess|assessment|evaluate|evaluation|audit|commentary|comment on|comments? on)\b/i.test(text);
}

/** Append only the turns the transcript does not already have.
 *
 * `chat.ask` commits the USER turn to the database BEFORE generating the
 * answer, so any reload during those seconds already contains it. A blind
 * append then renders the question twice with a single answer beneath it.
 * Keyed by id rather than by position, because the transcript may have been
 * replaced wholesale rather than merely grown.
 */
function appendUnseen(existing: Message[], incoming: Message[]): Message[] {
  const seen = new Set(existing.map((m) => m.id));
  const fresh = incoming.filter((m) => !seen.has(m.id));
  return fresh.length > 0 ? [...existing, ...fresh] : existing;
}

/** An answer being written, for the conversation it belongs to. */
interface Pending {
  conversationId: string;
  /** what the reader typed; null for an Explain, which asks nothing new */
  question: string | null;
  turnId: string | null;
  steps: ChatStep[];
  first?: string;
  text: string;
  verification: ChatVerification | null;
  stopping: boolean;
  /** the server did not stream: the old progress panel is shown instead */
  legacy: boolean;
}

/** The longest a question waits for the engine list before it is asked anyway. */
const ENGINE_WAIT_MS = 3000;

interface SendOptions {
  tier?: AnswerTier;
  explainOf?: string;
}

const NO_STARTERS: readonly Suggestion[] = [];

export function ChatView({
  connection,
  onRetryConnection: _onRetryConnection,
  onNavigate,
  conversationId = null,
  onConversationChange,
  onListChanged,
  isAdmin,
  technicalQueries = false,
  person = "",
}: {
  connection: Connection;
  onRetryConnection: () => void;
  onNavigate?: (view: "documents" | "review" | "reports", recordId?: string) => void;
  /** the conversation chosen in the navigation (App owns the choice) */
  conversationId?: string | null;
  onConversationChange?: (id: string | null) => void;
  /** the recent-chats list may have changed */
  onListChanged?: () => void;
  /** an administrator: only they get the Connect / Disconnect buttons of the Claude app (everyone sees its status) */
  isAdmin?: boolean;
  /** the app keeps technical queries: questions about them are offered */
  technicalQueries?: boolean;
  /** who is signed in: the assistant remembers their last visit */
  person?: string;
}) {
  const [current, setCurrent] = useState<string | null>(null);
  const [title, setTitle] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState("");
  const [styleNotice, setStyleNotice] = useState<string | null>(null);
  const [failure, setFailure] = useState<ApiError | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [explainingId, setExplainingId] = useState<string | null>(null);
  const [progressId, setProgressId] = useState<string | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [savingReport, setSavingReport] = useState<string | null>(null);
  const [reportNotice, setReportNotice] = useState<Record<string, string>>({});
  // the saved report's id per message ("" when the answer did not carry it), so the reader can open it here
  const [reportSaved, setReportSaved] = useState<Record<string, string>>({});
  const [evidence, setEvidence] = useState<{ messageId: string; index: number } | null>(null);
  const [models, setModels] = useState<ChatModels | null>(null);
  const [model, setModel] = useState<ModelChoice | null>(null);
  // The engine as `send` must read it: state is a snapshot of the render that
  // created the callback, and a question sent before the engine list arrived
  // saw `null` there (it went out as a local quotation, with no engine named).
  const modelRef = useRef<ModelChoice | null>(null);
  const enginesReady = useRef<Promise<void>>(Promise.resolve());
  const chooseModel = useCallback((next: ModelChoice) => {
    modelRef.current = next;
    setModel(next);
  }, []);
  const [recent, setRecent] = useState<ConversationSummary[]>([]);
  // "@ a document": what the next answers come from, for this chat only.
  const [picked, setPicked] = useState<PickedDocument[]>([]);
  const [pickerOpen, setPickerOpen] = useState(false);
  // The Web switch: off by default, and only offerable when the system
  // allows it (`models.web_available`). On, it only OFFERS a search.
  const [webOn, setWebOn] = useState(false);

  const [recordsOpen, setRecordsOpen] = useState(false);
  const [recordsKind, setRecordsKind] = useState<"deliverable" | "finding" | "risk" | "stakeholder">("deliverable");
  const [recordsResults, setRecordsResults] = useState<StructuredSearchResult[]>([]);
  const [recordsFailure, setRecordsFailure] = useState<ApiError | null>(null);
  const [recordsSearched, setRecordsSearched] = useState(false);

  const abort = useRef<AbortController | null>(null);
  const pendingRef = useRef<Pending | null>(null);
  pendingRef.current = pending;

  // ------------------------------------------------------ request ownership
  //
  // `owned` is the conversation the screen currently belongs to, held in a ref
  // so it can be read synchronously after an await. A response whose ticket
  // no longer matches is DROPPED, not deferred and not reordered: the reader
  // has moved on, and a late answer under the wrong question is worse than no
  // answer at all. The server has persisted it either way.
  const owned = useRef<string | null>(null);
  // A ref, not state: in a fresh chat there is an await (creating the
  // conversation) before anything else is set, and a double-click there
  // created two conversations and spent two answers.
  const sending = useRef(false);
  // The id this view chose itself (a new conversation), so the navigation
  // echoing it back does not reload a transcript that is being written.
  const chosenHere = useRef<string | null>(null);

  const asking = pending !== null;
  const waitingHere = pending !== null && pending.conversationId === current;

  // -------------------------------------------------------------- engines
  useEffect(() => {
    let cancelled = false;
    enginesReady.current = api.chatModels().then((r) => {
      if (cancelled || !r.ok) return;
      setModels(r.data);
      chooseModel(r.data.default);
    });
    return () => {
      cancelled = true;
    };
  }, [chooseModel]);
  const claude = model === "claude";
  // Claude through the Claude app connected to this computer (the subscription, no paid API), not the Claude API
  const claudeViaApp = models?.models.find((m) => m.id === "claude")?.via === "app";

  const refreshRecent = useCallback(async () => {
    const r = await api.conversations(12); // more than shown: the list drops repeats and test chats before it takes three
    if (r.ok) setRecent(r.data.conversations);
  }, []);

  const listChanged = useCallback(() => {
    onListChanged?.();
    void refreshRecent();
  }, [onListChanged, refreshRecent]);

  useEffect(() => {
    void refreshRecent();
  }, [refreshRecent]);

  // Suggested questions from the reader's own recent documents and reviews (what they may already open); general ones only if none
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  useEffect(() => {
    let live = true;
    void (async () => {
      const [docs, runs] = await Promise.all([api.documents({ limit: 8 }), reviewsApi.reviewRunsPage(0, 6)]);
      if (!live) return;
      setSuggestions(buildSuggestions({
        documents: docs.ok ? docs.data : [],
        reviews: runs.ok ? runs.data.runs : [],
      }));
    })();
    return () => { live = false; };
  }, []);

  // ------------------------------------------------------------- opening
  const open = useCallback(async (id: string) => {
    owned.current = id;
    setCurrent(id);
    setEvidence(null);
    setFailure(null);
    setPicked([]);
    const r = await api.conversation(id);
    // Two quick clicks between conversations: without this, the SLOWER
    // response wins and paints its transcript under the other name.
    if (owned.current !== id) return;
    if (r.ok) {
      setMessages(r.data.messages);
      setPicked(lastPicked(r.data.messages));
      setTitle(r.data.conversation.title);
    } else setFailure(r.error);
  }, []);

  const reset = useCallback(() => {
    owned.current = null;
    setCurrent(null);
    setTitle(null);
    setMessages([]);
    setEvidence(null);
    setFailure(null);
    setPicked([]);
  }, []);

  // The navigation chose a conversation (or "New chat", which is null).
  useEffect(() => {
    if (conversationId === chosenHere.current && conversationId === current) return;
    if (conversationId === null) {
      if (current !== null) reset();
      return;
    }
    if (conversationId !== current) void open(conversationId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationId]);

  const select = useCallback(
    (id: string | null) => {
      chosenHere.current = id;
      onConversationChange?.(id);
    },
    [onConversationChange],
  );

  // ------------------------------------------------------------- timing
  useEffect(() => {
    if (!asking) return;
    setElapsed(0);
    const started = Date.now();
    const t = window.setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => window.clearInterval(t);
  }, [asking]);

  // The old route reports progress by polling; the stream reports it itself.
  useEffect(() => {
    if (!progressId) {
      setProgress(null);
      return;
    }
    let cancelled = false;
    const tick = async () => {
      const r = await api.progress(progressId);
      if (!cancelled && r.ok) setProgress(r.data);
    };
    void tick();
    const t = window.setInterval(() => void tick(), 1000);
    return () => {
      cancelled = true;
      window.clearInterval(t);
    };
  }, [progressId]);

  // Scroll only the transcript pane (never the page), and only while the reader is near the bottom: see useFollowScroll.
  // The last answer was counted by code from the queries' records: it is read from its first line, and no AI is named under it.
  const lastMessage = messages.at(-1);
  const countedByCode = Boolean(lastMessage && (lastMessage.query_records ?? lastMessage.payload?.query_records));
  // So is an answer whose words came all at once: its first sentence is the answer. One that was read while it was written stays where the reader is.
  const streamed = useRef(false);
  if (pending) streamed.current = Boolean(pending.text);
  const follow = useFollowScroll(`${messages.length}|${pending?.text ?? ""}|${pending?.steps?.length ?? 0}|${waitingHere}`, waitingHere, current, countedByCode || (lastMessage?.role === "assistant" && !streamed.current));

  // --------------------------------------------------------------- asking
  const send = useCallback(
    async (raw: string, opts: SendOptions = {}) => {
      const text = raw.trim();
      if ((!text && !opts.explainOf) || pendingRef.current || sending.current) return;
      sending.current = true;
      setFailure(null);
      try {
        // A question asked before the engine list has arrived waits for it (a
        // moment at most), so the tier and the engine come from the real default
        // and not from "nothing chosen yet". If the list never comes, ask anyway.
        await Promise.race([
          enginesReady.current,
          new Promise<void>((resolve) => window.setTimeout(resolve, ENGINE_WAIT_MS)),
        ]);
        const engine = modelRef.current;
        const engineIsClaude = engine === "claude";

        let id = current;
        if (!id) {
          const created = await api.newConversation();
          if (!created.ok) {
            sending.current = false;
            setFailure(created.error);
            return;
          }
          id = created.data.id;
          owned.current = id;
          setCurrent(id);
          setTitle(created.data.title || null);
          setMessages([]);
          select(id);
        }

        // The tier: a written answer when Claude answers; on the local engine a
        // quotation, unless the reader asked for a review, which needs writing.
        let tier: AnswerTier = opts.tier ?? (engineIsClaude ? "generated" : "extract");
        if (!opts.tier && !engineIsClaude && isReviewRequest(text)) {
          tier = "generated";
          setStyleNotice(
            "This review was answered as a grounded written explanation; a quotation only returns verbatim text.",
          );
        }

        const conversation = id;
        const tailAtRequest = messages.length > 0 ? messages[messages.length - 1].id : null;
        const first: Pending = {
          conversationId: conversation,
          question: opts.explainOf ? null : text,
          turnId: null,
          steps: [],
          text: "",
          verification: null,
          stopping: false,
          legacy: false,
        };
        setPending(first);
        if (opts.explainOf) setExplainingId(opts.explainOf);
        else setQuestion("");

        const update = (fn: (p: Pending) => Pending) =>
          setPending((p) => (p && p.conversationId === conversation ? fn(p) : p));

        const body: Partial<AskRequest> = {
          question: text,
          tier,
          ...(opts.explainOf ? { explain_of: opts.explainOf } : {}),
          ...(engine ? { model: engine } : {}),
          ...(picked.length > 0 ? { document_ids: picked.map((d) => d.id) } : {}),
          ...(webOn ? { web: true } : {}),
        };
        const controller = new AbortController();
        abort.current = controller;
        let outcome: StreamOutcome = await askStream(conversation, body, {
          signal: controller.signal,
          onEvent: (e) => {
            if (e.event === "turn") update((p) => ({ ...p, turnId: e.data.turn_id }));
            else if (e.event === "step")
              update((p) => ({
                ...p,
                steps: withStep(p.steps, e.data),
              }));
            else if (e.event === "delta") update((p) => ({ ...p, text: p.text + e.data.text }));
            else if (e.event === "first") update((p) => ({ ...p, first: e.data.text }));
            else if (e.event === "verification") update((p) => ({ ...p, verification: e.data }));
          },
        });

        if (outcome.kind === "unsupported") {
          // An older backend: ask the plain route and poll its progress.
          update((p) => ({ ...p, legacy: true }));
          const ticket = crypto.randomUUID();
          setProgressId(ticket);
          const r = await api.ask(conversation, { ...body, progress_id: ticket });
          setProgressId(null);
          outcome = r.ok
            ? { kind: "done", result: r.data }
            : { kind: "failed", disconnected: r.disconnected, error: r.error };
        }

        abort.current = null;
        sending.current = false;
        setPending((p) => (p && p.conversationId === conversation ? null : p));
        if (opts.explainOf) setExplainingId((e) => (e === opts.explainOf ? null : e));

        // Dropped: the reader is reading a different conversation now. Both
        // turns are persisted server-side and appear when this one is reopened.
        if (owned.current !== conversation) return;

        if (outcome.kind === "failed") {
          setFailure(outcome.error);
          if (!opts.explainOf) setQuestion(text); // give the question back
          return;
        }
        if (outcome.kind === "aborted") {
          // Stopped before the server answered: whatever it stored is the record.
          void open(conversation);
          listChanged();
          return;
        }
        if (outcome.kind !== "done") return;
        const result = outcome.result;
        if (result.conversation?.title) setTitle(result.conversation.title);
        if (opts.explainOf) {
          // The explanation belongs under the answer it explains only if
          // nothing else arrived in the meantime.
          setMessages((m) => {
            const tail = m.length > 0 ? m[m.length - 1].id : null;
            if (tail !== tailAtRequest) return m;
            return appendUnseen(m, [result.assistant_message]);
          });
        } else {
          setMessages((m) => appendUnseen(m, [result.user_message, result.assistant_message]));
        }
        listChanged();
      } catch {
        // ANYTHING that rejects (a non-JSON body, a dropped connection mid-read)
        // must not strand the composer: without this the flag below stayed set
        // and the reader could not ask again until a reload.
        abort.current = null;
        setPending(null);
        setProgressId(null);
        if (opts.explainOf) setExplainingId((e) => (e === opts.explainOf ? null : e));
        else setQuestion(text);
        setFailure({
          code: "internal",
          message: "The answer could not be read. If the question was recorded, it will appear when you reopen this conversation.",
        });
      } finally {
        sending.current = false;
      }
    },
    [current, messages, open, select, listChanged, picked, webOn],
  );

  const stop = useCallback(async () => {
    const p = pendingRef.current;
    if (!p || p.stopping) return;
    setPending((x) => (x ? { ...x, stopping: true } : x));
    if (p.turnId) {
      const r = await api.cancelTurn(p.conversationId, p.turnId);
      // The server finishes the turn as "stopped" and the stream ends with it.
      // If the route cannot be reached, closing the connection stops it too.
      if (r.ok) {
        window.setTimeout(() => {
          if (pendingRef.current?.turnId === p.turnId) abort.current?.abort();
        }, 5000);
        return;
      }
    }
    abort.current?.abort();
  }, []);

  const saveReport = useCallback(async (messageId: string) => {
    setSavingReport(messageId);
    setReportNotice((n) => ({ ...n, [messageId]: "" }));
    const r = await reportsApi.generate(messageId);
    setSavingReport(null);
    if (r.ok) {
      // "Saved to CRS & Reports · Open" - the screen the reader knows it by.
      setReportSaved((s) => ({ ...s, [messageId]: typeof r.data?.id === "string" ? r.data.id : "" }));
      return;
    }
    // The route refuses a message that cites nothing. Saying so is the point.
    setReportNotice((n) => ({ ...n, [messageId]: r.error.message }));
  }, []);

  const searchRecords = useCallback(async () => {
    const query = question.trim();
    if (!query) return;
    setRecordsSearched(true);
    setRecordsFailure(null);
    const result = await structuredSearch(query, recordsKind);
    if (result.ok) setRecordsResults(result.data.results);
    else {
      setRecordsResults([]);
      setRecordsFailure(result.error);
    }
  }, [question, recordsKind]);

  const startNew = useCallback(() => {
    reset();
    select(null);
  }, [reset, select]);

  // -------------------------------------------------------- derived views
  const offline = connection.state === "offline";

  const evidenceMessage = evidence ? messages.find((m) => m.id === evidence.messageId) : undefined;
  const evidenceSources = evidenceMessage ? sourcesOf(viewFromMessage(evidenceMessage)) : [];

  /** The question an answer came from: the last user turn before it. */
  const userTurnBefore = (messageId: string): Message | undefined => {
    const index = messages.findIndex((m) => m.id === messageId);
    for (let i = index - 1; i >= 0; i -= 1) if (messages[i].role === "user") return messages[i];
    return undefined;
  };
  // The evidence panel wants what retrieval RAN (the resolved question); the
  // comparison notice wants what the reader TYPED.
  const evidenceQuestion = evidenceMessage
    ? (() => {
        const u = userTurnBefore(evidenceMessage.id);
        return u ? u.resolved_question ?? u.text ?? undefined : undefined;
      })()
    : undefined;
  const questionFor = (messageId: string): string | null => {
    const u = userTurnBefore(messageId);
    return u ? u.text ?? u.resolved_question ?? null : null;
  };

  /** A refused Tier 2 upgrade is reported on the answer it was an upgrade
   *  of, never drawn as a peer refusal of the same question. */
  const isFailedUpgrade = (m: Message) =>
    Boolean(m.explains_id) &&
    (m.answer_type === "insufficient_evidence" || m.answer_type === "model_unavailable");
  const present = new Set(messages.map((m) => m.id));
  const failedUpgrades = new Map<string, Message>();
  const attachedElsewhere = new Set<string>();
  for (const m of messages) {
    if (!isFailedUpgrade(m) || !present.has(m.explains_id!)) continue;
    failedUpgrades.set(m.explains_id!, m);
    attachedElsewhere.add(m.id);
  }
  const explainedIds = new Set(
    messages
      .filter((m) => m.answer_type === "generated")
      .map((m) => m.explains_id)
      .filter((x): x is string => Boolean(x)),
  );
  const upgradeFailureFor = (messageId: string): UpgradeFailure | null => {
    const f = failedUpgrades.get(messageId);
    if (!f) return null;
    return {
      answer_type: f.answer_type ?? "insufficient_evidence",
      reason: f.reason,
      provider: f.provider ?? null,
      considered: sourcesOf(viewFromMessage(f)),
      activeSource: evidence?.messageId === f.id ? evidence.index : null,
      onSelectSource: (i: number) => setEvidence({ messageId: f.id, index: i }),
    };
  };

  /** What the conversation is about, from the sources the latest answer used. */
  const talkingAbout = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      const names = Array.from(
        new Set((messages[i].sources ?? []).filter((s) => s.cited).map((s) => s.display_name)),
      );
      if (names.length > 0) return names;
    }
    return [] as string[];
  }, [messages]);

  const explainNote = claude
    ? "The AI writes it from these parts of pages, usually within half a minute — the quotation above is already the answer."
    : undefined;
  const explainingNote = "The explanation is written below as it arrives.";

  // ONE LINE (owner, 7 Dec 2026): the check-the-source line; who answered and what leaves the computer sit behind the info icon
  const footerDetail = model === "claude" && claudeViaApp
    ? "Answered by the AI. It can read the documents you may open."
    : model === "claude"
      ? "The AI receives this question and only the documents you selected for this request. With no selected documents, it reads no document."
      : model === "local"
        ? "Answered by the AI on this computer (earlier version). Your question stays on this computer."
        : null;
  const footer = (
    <p className="tight-targets-xs mt-0.5 text-center text-xs leading-4 text-slateish-500" data-testid="chat-footer">
      {countedByCode ? "Counted by the app from its own records. No AI was used." : "AI answer, check the source pages"}
      {!countedByCode && footerDetail && <InfoTip label="Who answers and what is sent">{footerDetail}</InfoTip>}
    </p>
  );

  const recordsPanel = recordsOpen && (
    <div className="mt-3 rounded-[var(--radius-md)] border border-ink-700 bg-ink-850 px-3 py-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-slateish-300">Workflow records</span>
        <select
          aria-label="Structured search type"
          value={recordsKind}
          onChange={(e) => {
            setRecordsKind(e.target.value as typeof recordsKind);
            setRecordsSearched(false);
            setRecordsFailure(null);
            setRecordsResults([]);
          }}
          className="rounded-[var(--radius-xs)] border border-ink-600 bg-ink-900 px-2 py-1 text-xs text-slateish-300"
        >
          <option value="deliverable">Deliverables / WBS</option>
          <option value="finding">Review findings</option>
          <option value="risk">Risks</option>
          <option value="stakeholder">Stakeholders</option>
        </select>
        <button
          type="button"
          onClick={() => void searchRecords()}
          disabled={!question.trim()}
          className="rounded-[var(--radius-xs)] border border-signal-500/50 px-2 py-1 text-xs text-signal-300 disabled:opacity-50"
        >
          Search records
        </button>
        <button
          type="button"
          onClick={() => setRecordsOpen(false)}
          className="ms-auto text-xs text-slateish-500 underline"
        >
          Close
        </button>
      </div>
      <p className="mt-1 text-xs text-slateish-500">
        Searches for the words in the box. You can also type <span className="font-mono">/records</span> and a phrase.
      </p>
      {recordsFailure && (
        <div className="mt-2">
          <ErrorState error={recordsFailure} />
        </div>
      )}
      {recordsSearched && !recordsFailure && recordsResults.length === 0 && (
        <ZeroResultsState message={`No matching ${recordsKind} found for '${question.trim()}'.`} />
      )}
      {recordsResults.length > 0 && (
        <div aria-label="Structured search results" className="mt-2 space-y-2">
          <p className="text-xs font-semibold uppercase tracking-wide text-signal-400">
            Records of the app's work, not quotes from a page
          </p>
          {recordsResults.map((item) => (
            <div
              key={`${item.kind}-${item.id}`}
              className="rounded-[var(--radius-xs)] border border-ink-700 px-2 py-1.5 text-xs text-slateish-300"
            >
              <span className="me-2 rounded-full bg-ink-700 px-1.5 py-0.5 text-signal-300">{item.kind}</span>
              {item.label}
              {item.wbs_code ? ` · WBS ${item.wbs_code}` : ""}
            </div>
          ))}
        </div>
      )}
    </div>
  );

  const empty = messages.length === 0 && !waitingHere && current === null;
  const brief = useAssistantBrief(technicalQueries && empty && !offline, "", person);
  // no engine can answer: say what still works instead of what is broken
  const offNote = technicalQueries && models && models.models.length > 0 && !models.models.some((m) => m.available)
    ? "Counts and lists work now. Questions about what a document says need the AI, which is not connected now." : undefined;

  const composer = (hero: boolean) => (
    <>
      <Composer
        value={question}
        onChange={(v) => {
          setQuestion(v);
          setRecordsSearched(false);
          setRecordsFailure(null);
          setRecordsResults([]);
        }}
        onSubmit={() => void send(question)}
        disabled={offline}
        busy={asking}
        hero={hero}
        placeholder={
          hero
            ? "Ask anything, about your documents, a standard, or engineering in general"
            : "Ask a follow-up"
        }
        models={models}
        model={model}
        onModelChange={chooseModel}
        onRecords={() => setRecordsOpen(true)}
        picked={picked}
        onPick={setPicked}
        pickerOpen={pickerOpen}
        onPickerOpen={setPickerOpen}
        web={webOn}
        onWeb={setWebOn}
        offNote={offNote}
        onUpload={onNavigate ? () => onNavigate("documents") : undefined}
      />
      {!claude && isReviewRequest(question) && (
        <p role="note" className="mt-2 text-xs text-slateish-400">
          A review needs a written answer, so this one will be written rather than quoted.
        </p>
      )}
      {styleNotice && (
        <p role="status" className="mt-2 text-xs text-signal-300">
          {styleNotice}
        </p>
      )}
      {recordsPanel}
      {/* owner, 15 Dec 2026: with Claude chosen, the way to connect the AI while it is not connected; that it is connected stands in the menu, and
          Disconnect on Administration (owner's screen, 25 Dec 2026: "Connected" stood three times) */}
      {claude && (
        <div className="mt-2 empty:hidden">
          <ClaudeConnection isAdmin={isAdmin} whenAway />
        </div>
      )}
      {footer}
    </>
  );


  const thread = (
    <>
      {messages.map((m) =>
        m.role === "user" ? (
          <UserMessage key={m.id} message={m} onEdit={(t) => setQuestion(t)} />
        ) : attachedElsewhere.has(m.id) ? null : (
          <AssistantAnswer
            key={m.id}
            message={m}
            question={questionFor(m.id)}
            activeSource={evidence?.messageId === m.id ? evidence.index : null}
            onSelectSource={(i) => setEvidence({ messageId: m.id, index: i })}
            explainsEarlier={Boolean(m.explains_id)}
            onExplain={
              m.answer_type === "extract" && !explainedIds.has(m.id)
                ? () => void send("", { explainOf: m.id, tier: "generated" })
                : undefined
            }
            explaining={explainingId === m.id}
            explainSeconds={explainingId === m.id ? elapsed : undefined}
            explainNote={explainNote}
            explainingNote={explainingNote}
            onSaveReport={
              // Only an ANSWER can be frozen; a refusal has no evidence.
              m.answer_type === "extract" || m.answer_type === "generated"
                ? () => void saveReport(m.id)
                : undefined
            }
            savingReport={savingReport === m.id}
            reportNotice={reportNotice[m.id] || null}
            reportSaved={reportSaved[m.id] !== undefined}
            savedReportId={reportSaved[m.id] || undefined}
            onOpenReports={onNavigate ? () => onNavigate("reports") : undefined}
            upgradeFailure={upgradeFailureFor(m.id)}
            onAsk={(t) => void send(t)}
            onRetry={(() => {
              const u = userTurnBefore(m.id);
              if (!u?.text || m.explains_id) return undefined;
              const tier: AnswerTier | undefined = m.answer_type === "extract" ? "extract" : undefined;
              return () => void send(u.text!, { tier });
            })()}
            onExactWording={(() => {
              const u = userTurnBefore(m.id);
              const q = u?.resolved_question ?? u?.text;
              return q ? () => void send(`/quote ${q}`) : undefined;
            })()}
            busy={asking}
            onFeedback={current ? async (helpful) => {
              const r = await api.chatFeedback(current, m.id, helpful);
              if (r.ok) setMessages((ms) => ms.map((x) => (x.id === m.id ? { ...x, feedback: helpful } : x)));
              return r.ok;
            } : undefined}
            onFileComment={current ? async (text) => {
              const r = await api.fileComment(current, m.id, text);
              return r.ok ? { ok: true, data: r.data } : { ok: false, error: r.error };
            } : undefined}
            onUndoComment={current ? async (findingId) => {
              const r = await api.withdrawComment(current, m.id, findingId);
              return r.ok ? { ok: true } : { ok: false, error: r.error };
            } : undefined}
            onOpenReview={onNavigate ? (runId) => onNavigate("review", runId) : undefined}
            onJobFinished={current ? async () => {
              const conversation = current;
              const fresh = await api.conversation(conversation);
              if (owned.current === conversation && fresh.ok) setMessages(fresh.data.messages);
              listChanged();
            } : undefined}
            onWebSearch={current ? async () => {
              const r = await api.webSearch(current, m.id);
              if (!r.ok) return { ok: false, message: r.error.message };
              // The server's word on whether the offer is used up: a search
              // every provider refused stays offerable, so reload, not guess.
              const conversation = current;
              const fresh = await api.conversation(conversation);
              if (owned.current !== conversation) return { ok: true };
              setMessages(fresh.ok ? fresh.data.messages : (ms) => appendUnseen(ms, [r.data]));
              listChanged();
              return { ok: true };
            } : undefined}
          />
        ),
      )}

      {waitingHere && pending && (
        <>
          {pending.question &&
            !messages.some((m) => m.role === "user" && m.text === pending.question && m === messages[messages.length - 1]) && (
              <UserMessage message={{ text: pending.question, carried_terms: [] }} />
            )}
          {pending.legacy ? (
            <LocalWork elapsed={elapsed} progress={progress} />
          ) : (
            <StreamingAnswer
              steps={pending.steps}
              text={pending.text}
              first={pending.first}
              onStop={() => void stop()}
              stopping={pending.stopping}
              seconds={elapsed}
            />
          )}
        </>
      )}

    </>
  );


  return (
    // An empty Chat grows with its starters (at least the window's height): with a FIXED height they spilled out of this box on a
    // short window, the page grew past the app's frame, and the menu, which only sticks inside that frame, slid up and left a strip
    // under it (H's gate, 27 Nov 2026). A conversation keeps a fixed height its thread scrolls inside, but never under 40rem: on a short
    // window the title, the "Talking about" line and the composer left the thread a 25px slit (800x600); the page scrolls instead.
    // W19: on a wide window the app shell is exactly one window tall (Shell, fill) and this fills what is left, so the page never scrolls and the
    // thread below is the ONE conversation scroller (an empty Chat scrolls its own section instead).
    <div className={`flex flex-col gap-4 lg:flex-row md:min-h-0 md:flex-1 ${empty ? "min-h-[calc(100dvh-9rem)]" : "h-[max(calc(100dvh-7rem),32rem)] min-h-0 md:h-auto"}`} data-testid="chat-root">
      <section className={`relative flex min-h-0 min-w-0 flex-1 flex-col ${empty ? "overflow-y-auto md:-me-6 md:pe-6" : ""}`}>
        {!empty && (
          <header className="tight-targets flex shrink-0 items-center gap-3 border-b border-ink-700 pb-1.5" data-testid="chat-header">
            <h1 className="min-w-0 flex-1 truncate text-sm font-semibold text-slateish-100" title={title ?? "New chat"}>{title ?? "New chat"}</h1>
            {(picked.length > 0 || talkingAbout.length > 0) && (
              <span className="inline-flex min-w-0 max-w-[45%] items-center gap-1 rounded-[var(--radius-full)] border border-ink-600 px-2.5 py-0.5 text-xs text-slateish-400">
                {/* What the reader CHOSE wins; otherwise what the latest
                    answer actually drew on. Never a guess. */}
                <span className="shrink-0">{picked.length > 0 ? "Answering from:" : "Talking about:"}</span>
                <span className="min-w-0 truncate text-slateish-200" title={picked.length > 0 ? picked[0].name : talkingAbout[0]}>
                  {picked.length > 0 ? picked[0].name : talkingAbout[0]}
                </span>
                {(picked.length > 0 ? picked.length : talkingAbout.length) > 1 && (
                  <span className="shrink-0">{` + ${(picked.length > 0 ? picked.length : talkingAbout.length) - 1} more`}</span>
                )}
                <button
                  type="button"
                  onClick={() => setPickerOpen(true)}
                  className="ms-1 min-h-0 shrink-0 text-signal-400 underline decoration-signal-500/40 underline-offset-2"
                >
                  Change
                </button>
              </span>
            )}
            <button
              type="button"
              onClick={startNew}
              className="shrink-0 rounded-[var(--radius-sm)] border border-ink-600 px-2.5 py-1 text-xs text-slateish-300 hover:border-signal-500/50 hover:bg-ink-700"
            >
              New chat
            </button>
          </header>
        )}

        {/* THE COMPOSER KEEPS ITS PLACE IN THE TREE. The first question moves
            it from the middle of the empty screen to the foot of the thread;
            rendered at the same position both times, it is the same element,
            so the reader's focus and a failed question's text survive the
            move instead of landing in a box that was just replaced. */}
        <div className={empty ? "contents" : "relative flex min-h-0 flex-1 flex-col"}>
        <div
          ref={follow.scroller}
          data-testid="chat-thread-scroller"
          onScroll={empty ? undefined : follow.onScroll}
          onWheel={empty ? undefined : follow.onWheel}
          onTouchStart={empty ? undefined : follow.onTouchStart}
          onTouchMove={empty ? undefined : follow.onTouchMove}
          className={
            empty
              ? "mx-auto flex w-full max-w-[900px] flex-col justify-end px-2 pt-10 sm:flex-1"
              : "min-h-0 flex-1 overflow-y-auto overscroll-contain"
          }
        >
          {empty ? (
            brief ? <><h1 className="sr-only">Chat</h1><AssistantToday brief={brief} onAsk={(t) => void send(t)} disabled={offline || asking} /></> : <ChatEmptyHeading />
          ) : (
            <div ref={follow.content} className="mx-auto w-full max-w-[1100px] space-y-6 px-1 py-4">
              {messages.length === 0 && !waitingHere && (
                <p className="text-center text-sm text-slateish-500">Ask your first question below.</p>
              )}
              {thread}
              {failure && <ErrorState error={failure} />}
            </div>
          )}
        </div>
        {!empty && (
          <div aria-live="polite" data-testid="jump-live" className="absolute bottom-3 left-1/2 z-10 -translate-x-1/2">
            {follow.away && <Button size="sm" onClick={follow.jump} data-testid="jump-to-latest">Jump to latest ↓</Button>}
          </div>
        )}
        </div>
        <div
          className={
            empty
              ? "mx-auto w-full max-w-[900px] shrink-0 px-2"
              : "mx-auto w-full max-w-[1100px] shrink-0 pt-1"
          }
        >
          {composer(empty)}
        </div>
        {empty && (
          <div className="mx-auto w-full max-w-[900px] px-2 pb-10 sm:flex-1">
            {brief && <AssistantQuestions brief={brief} onAsk={(t) => void send(t)} disabled={offline || asking} />}
            <ChatStarters
              suggestions={brief ? NO_STARTERS : withQueries(suggestions, technicalQueries)}
              onAsk={(t) => void send(t)}
              recent={recent}
              onOpen={(id) => {
                select(id);
                void open(id);
              }}
              disabled={offline || asking}
            />
            {failure && (
              <div className="mt-4">
                <ErrorState error={failure} />
              </div>
            )}
          </div>
        )}
      </section>

      {evidence && evidenceSources.length > 0 && (
        <EvidencePanel
          passages={evidenceSources}
          selected={Math.min(evidence.index, evidenceSources.length - 1)}
          onSelect={(i) => setEvidence({ messageId: evidence.messageId, index: i })}
          onClose={() => setEvidence(null)}
          question={evidenceQuestion}
        />
      )}
    </div>
  );
}

