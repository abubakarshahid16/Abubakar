/**
 * THE ASSISTANT ON EVERY PAGE (owner, 24 Dec 2026: "not in just chat, it's like a side icon, you can ask anything"). An icon at the corner
 * opens a panel beside the page; the page stays in view and in use. It opens with what matters now, or with the open query explained;
 * counts come from code, other questions go to Chat's own engine through Chat's own gates. It opens pages and lists. It approves, sends and
 * deletes nothing: there is no such button here. On the Chat page itself it is not drawn: that page is the assistant.
 */
import { type MouseEvent, useCallback, useEffect, useRef, useState } from "react";

import { api } from "../../api/client";
import { titleForView } from "../../routing";
import { AssistantAnswer, StreamingAnswer } from "../chat/AssistantAnswer";
import { QueryRecordsAnswer } from "../chat/QueryRecordsAnswer";
import { UserMessage } from "../chat/UserMessage";
import { ErrorState } from "../states";
import type { ViewId } from "../Shell";
import { AssistantFindingsList, useAssistantFindings } from "./AssistantFindingsList";
import { AssistantQueryCard, useOpenQuery } from "./AssistantQueryCard";
import { AssistantMark, AssistantToday, useAssistantBrief } from "./AssistantToday";
import { LONGEST, asksToOpen, cardAnswers, pageHelp, pageMeant, shortRef, withQuery } from "./pages";
import { useAssistantThread } from "./useAssistantThread";
import "./assistant.css";
import "./dock.css";

export interface AssistantDockProps {
  view: ViewId;
  recordId?: string;
  /** the server keeps technical queries */
  technicalQueries: boolean;
  /** opens an address of the app, through the page's own "leave?" question */
  onOpen: (address: string) => void;
  /** opens this conversation on the Chat page */
  onOpenChat: (conversationId: string | null) => void;
}

export function AssistantDock(props: AssistantDockProps) {
  const [open, setOpen] = useState(false);
  const icon = useRef<HTMLButtonElement>(null);
  const shown = open && props.view !== "chat";
  useEffect(() => {
    const root = document.documentElement;
    if (shown) root.setAttribute("data-assistant", "open"); else root.removeAttribute("data-assistant");
    return () => root.removeAttribute("data-assistant");
  }, [shown]);
  const close = useCallback(() => { setOpen(false); window.setTimeout(() => icon.current?.focus(), 0); }, []);
  if (props.view === "chat") return null;
  return (
    <>
      {!open && (
        <button ref={icon} type="button" className="assistant-icon" aria-label="Ask the assistant" onClick={() => setOpen(true)}>
          <AssistantMark /><span className="assistant-icon__words">Ask</span>
        </button>
      )}
      <Panel {...props} open={open} onClose={close} />
    </>
  );
}

/** Mounted once it was opened and kept while closed, so an answer being written is not lost. */
function Panel({ open, ...rest }: AssistantDockProps & { open: boolean; onClose: () => void }) {
  const [used, setUsed] = useState(false);
  useEffect(() => { if (open) setUsed(true); }, [open]);
  return used || open ? <PanelBody open={open} {...rest} /> : null;
}

function PanelBody({ view, recordId, technicalQueries, onOpen, onOpenChat, open, onClose }: AssistantDockProps & { open: boolean; onClose: () => void }) {
  const thread = useAssistantThread(open);
  const { messages, writing, failure } = thread;
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const turn = useRef<HTMLDivElement>(null);
  const queryId = technicalQueries && view === "technicalQueries" && recordId && recordId !== "gmail-return" ? recordId : null;
  const query = useOpenQuery(open ? queryId : null);
  const fresh = messages.length === 0 && !writing;
  const brief = useAssistantBrief(open && technicalQueries && fresh && !queryId);
  const found = useAssistantFindings(open && technicalQueries && fresh && !queryId);
  const help = pageHelp(view, titleForView(view).split(" · ")[0]);
  const documentId = view === "documents" ? recordId : undefined;
  /** the open query's card, called back under the conversation */
  const [card, setCard] = useState(false);
  useEffect(() => setCard(false), [queryId]);

  useEffect(() => { if (open) box.current?.focus(); }, [open]);
  // an answer is read from its question down; one being written, and the card called back, from the foot
  useEffect(() => { if (messages.length > 0) turn.current?.scrollIntoView?.({ block: "start" }); }, [messages.length]);
  useEffect(() => { if (writing || card) end.current?.scrollIntoView?.({ block: "nearest" }); }, [Boolean(writing), writing?.steps.length, card]); // eslint-disable-line react-hooks/exhaustive-deps

  const send = async (raw: string) => {
    const asked = raw.trim();
    if (!asked || writing) return;
    setText("");
    const page = pageMeant(asked);
    if (page) { if (page === "chat") onOpenChat(thread.id); else onOpen(`/${page}`); return; }
    if (query && cardAnswers(asked)) { setCard(true); return; }
    setCard(false);
    const answered = await thread.ask(withQuery(asked, query), documentId ? [documentId] : []);
    const rows = answered && (answered.query_records ?? answered.payload?.query_records)?.rows;
    if (!answered) setText((now) => now || asked); // the question is given back when no answer came
    else if (asksToOpen(asked) && rows?.length === 1) onOpen(`/technicalQueries/${encodeURIComponent(rows[0].id)}`);
  };
  // a link to a page of the app opens it beside the panel instead of loading the app again
  const follow = (e: MouseEvent) => {
    const link = (e.target as HTMLElement).closest("a");
    const to = link?.getAttribute("href");
    if (!to?.startsWith("/") || to.startsWith("//") || to.startsWith("/api") || link?.target === "_blank" || e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
    e.preventDefault();
    onOpen(to);
  };
  const inChat = () => onOpenChat(thread.id);

  return (
    <aside
      className="assistant-dock" aria-label="Assistant" hidden={!open} onClickCapture={follow}
      onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}
    >
      <header className="assistant-dock__head">
        <AssistantMark />
        <div><p className="assistant-dock__name">Assistant</p><p className="assistant-dock__page">{query ? `Beside ${shortRef(query.ref)}` : `Beside ${help.name}`}</p></div>
        {!fresh && <button type="button" onClick={thread.startNew} disabled={Boolean(writing)}>New</button>}
        {thread.id && <button type="button" onClick={inChat}>Open in Chat</button>}
        <button type="button" aria-label="Close the assistant" onClick={onClose}>✕</button>
      </header>

      <div className="assistant-dock__body">
        {fresh && query && <AssistantQueryCard query={query} />}
        {fresh && !queryId && brief && <AssistantToday brief={brief} onAsk={(q) => void send(q)} />}
        {fresh && !queryId && found && <AssistantFindingsList found={found} onAsk={(q) => void send(q)} />}
        {messages.map((m, i) => {
          if (m.role === "user") return <div key={m.id} ref={i === messages.length - 2 ? turn : undefined}><UserMessage message={m} /></div>;
          const records = m.query_records ?? m.payload?.query_records;
          if (records) return <QueryRecordsAnswer key={m.id} records={records} />;
          return (
            <AssistantAnswer key={m.id} message={m} question={messages[i - 1]?.text ?? null} activeSource={null} onSelectSource={inChat}
              onAsk={(q) => void send(q)} busy={Boolean(writing)}
              onFeedback={thread.id ? async (helpful) => {
                const r = await api.chatFeedback(thread.id!, m.id, helpful);
                if (r.ok) thread.setMessages((all) => all.map((x) => (x.id === m.id ? { ...x, feedback: helpful } : x)));
                return r.ok;
              } : undefined} />
          );
        })}
        {writing && <>
          <UserMessage message={{ text: writing.question, carried_terms: [] }} />
          <StreamingAnswer steps={writing.steps} text={writing.text} verification={writing.verification} onStop={thread.stop} stopping={writing.stopping} seconds={0} />
        </>}
        {!fresh && card && query && <AssistantQueryCard query={query} />}
        {failure && <ErrorState error={failure} />}
        <div ref={end} />
      </div>

      <footer className="assistant-dock__foot">
        {fresh && (
          <div className="assistant-ready__list" role="group" aria-label="Ready questions">
            {(query ? ["What does the contract say about this?", "Which standard applies to this?"] : documentId ? ["Summarise this document"] : help.ask)
              .map((q) => <button key={q} type="button" onClick={() => void send(q)}>{q}</button>)}
          </div>
        )}
        {thread.engineOff && <p className="assistant-note">Counts and lists work now. Questions about what a document says need Claude, which is off.</p>}
        <form onSubmit={(e) => { e.preventDefault(); void send(text); }}>
          <textarea
            ref={box} value={text} rows={2} maxLength={LONGEST} aria-label="Your question" placeholder={query ? "Ask about this question" : "Ask anything"}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(text); } }}
          />
          <button type="submit" disabled={!text.trim() || Boolean(writing)}>Ask</button>
        </form>
        <p className="assistant-note">It opens pages and prepares answers. Approving and sending stay with you.</p>
      </footer>
    </aside>
  );
}
