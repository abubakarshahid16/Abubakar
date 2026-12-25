/**
 * THE ASSISTANT ON EVERY PAGE (owner, 24 Dec 2026: "not in just chat, it's like a side icon, you can ask anything"). An icon at the corner
 * opens a panel beside the page; the page stays in view and in use. It opens with what matters now, or with the open query explained;
 * counts come from code, other questions go to Chat's own engine through Chat's own gates. It opens pages and lists. It approves, sends and
 * deletes nothing: there is no such button here. On the Chat page itself it is not drawn: that page is the assistant.
 */
import { Fragment, type KeyboardEvent, type MouseEvent, useCallback, useEffect, useRef, useState } from "react";

import { api } from "../../api/client";
import { asksLetters, titleForView } from "../../routing";
import { AssistantAnswer, StreamingAnswer } from "../chat/AssistantAnswer";
import { QueryRecordsAnswer } from "../chat/QueryRecordsAnswer";
import { UserMessage } from "../chat/UserMessage";
import { ErrorState } from "../states";
import type { ViewId } from "../Shell";
import type { AssistantQuery } from "../../types/api";
import { AssistantFindingsList, useAssistantFindings } from "./AssistantFindingsList";
import { LearnedList } from "./Learned";
import { Listen, Microphone } from "./Voice";
import { AssistantPapers, type FoundPapers, findPapers } from "./AssistantPapers";
import { AssistantQueryCard, useOpenQuery } from "./AssistantQueryCard";
import { AssistantHere, AssistantMark, AssistantToday, offered, useAssistantBrief } from "./AssistantToday";
import { LONGEST, asksToOpen, cardAnswers, pageHelp, paperMeant, shortRef } from "./pages";
import { placesMeant, queryMeant, type Place } from "./places";
import { useAssistantThread } from "./useAssistantThread";
import "./assistant.css";
import "./dock.css";

export interface AssistantDockProps {
  view: ViewId;
  recordId?: string;
  /** who is signed in: their last visit is remembered apart */
  person?: string;
  /** the server keeps technical queries */
  technicalQueries: boolean;
  /** the person is an administrator: Administration opens for nobody else */
  isAdmin?: boolean;
  /** opens an address of the app, through the page's own "leave?" question */
  onOpen: (address: string) => void;
  /** opens this conversation on the Chat page */
  onOpenChat: (conversationId: string | null) => void;
}

export function AssistantDock(props: AssistantDockProps) {
  const [open, setOpen] = useState(false);
  const icon = useRef<HTMLButtonElement>(null);
  const onChat = props.view === "chat";
  const shown = open && !onChat;
  useEffect(() => {
    const root = document.documentElement;
    if (shown) root.setAttribute("data-assistant", "open"); else root.removeAttribute("data-assistant");
    return () => root.removeAttribute("data-assistant");
  }, [shown]);
  const close = useCallback(() => { setOpen(false); window.setTimeout(() => icon.current?.focus(), 0); }, []);
  return (
    <>
      {!open && !onChat && (
        <button ref={icon} type="button" className="assistant-icon" aria-label="Ask the assistant" onClick={() => setOpen(true)}>
          <AssistantMark /><span className="assistant-icon__words">Ask</span>
        </button>
      )}
      <Panel {...props} open={shown} onClose={close} />
    </>
  );
}

/** An answer given beside the conversation, without its engine: the open query's own card, or the papers found. `after`: the messages before it. */
type Aside = { key: number; after: number; question: string } & ({ query: AssistantQuery } | { found: FoundPapers } | { places: Place[] });

/** A question that waits for the one before it, with what the person had in front of them when they asked it: the paper they were reading, the
 *  contractor question that was open, and whether to look inside the papers. */
type Next = { asked: string; paper: { id: string; name: string } | null; about: string | null; inside: boolean };

/** Mounted once it was opened and kept while closed or on the Chat page, so an answer being written is not lost. */
function Panel({ open, ...rest }: AssistantDockProps & { open: boolean; onClose: () => void }) {
  const [used, setUsed] = useState(false);
  useEffect(() => { if (open) setUsed(true); }, [open]);
  return used || open ? <PanelBody open={open} {...rest} /> : null;
}

function PanelBody({ view, recordId, person = "", technicalQueries, isAdmin = false, onOpen, onOpenChat, open, onClose }: AssistantDockProps & { open: boolean; onClose: () => void }) {
  const thread = useAssistantThread(open);
  const { messages, writing, failure } = thread;
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const turn = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  /** to the very top or the very foot, where the question being answered stands with its steps and Stop */
  const roll = (to: "top" | "foot") => { const el = body.current; if (el) el.scrollTop = to === "top" ? 0 : el.scrollHeight; };
  const queryId = technicalQueries && view === "technicalQueries" && recordId && recordId !== "gmail-return" ? recordId : null;
  const [query, readQuery] = useOpenQuery(open ? queryId : null);
  const [asides, setAsides] = useState<Aside[]>([]);
  const [looking, setLooking] = useState(false);
  /** questions typed while one is being answered: asked by themselves, one after the other */
  const [waiting, setWaiting] = useState<Next[]>([]);
  /** the last question got no answer, or was stopped: the waiting ones are asked only when the person says so */
  const [held, setHeld] = useState(false);
  const [voiceNote, setVoiceNote] = useState<string | null>(null);
  const typed = useRef("");
  /** a question given back after a failure, with what it was about: asked again unchanged, it is still about that */
  const givenBack = useRef<Next | null>(null);
  /** what each answer was about, for "Try again" on another page */
  const [askedAbout, setAskedAbout] = useState<Record<string, Next>>({});
  typed.current = text;
  const insideFor = useRef<string | null>(null);
  const busy = Boolean(writing) || looking;
  const fresh = messages.length === 0 && !writing && asides.length === 0;
  const letters = !queryId && view === "technicalQueries" && asksLetters(window.location.search);
  const brief = useAssistantBrief(open && technicalQueries && fresh && !queryId, letters ? "letters" : view, person, view === "documents" && recordId ? recordId : null);
  /** this page's own state: the contractor's questions then take one line */
  const besidePage = brief?.here ?? null;
  const found = useAssistantFindings(open && technicalQueries && fresh && !queryId);
  const help = pageHelp(view, titleForView(view).split(" · ")[0], letters);
  const documentId = view === "documents" && recordId ? recordId : null;
  const documentName = useDocumentName(open ? documentId : null);
  /** the paper the person asked to be read, until they let it go or leave it; no paper is ever chosen for them */
  const [reading, setReading] = useState<{ id: string; name: string } | null>(null);
  useEffect(() => setReading(null), [documentId]);
  /** where the person is when an answer comes: a page is opened for them only if they are still there */
  const here = useRef("");
  here.current = open ? `${view}/${recordId ?? ""}` : "";

  useEffect(() => { if (open) box.current?.focus(); }, [open]);
  /** this question was asked by itself after another answer: the person is still reading that one, so nothing moves */
  const byItself = useRef(false);
  const [below, setBelow] = useState(false);
  /** the first answer that came unseen: with several waiting questions the person goes on there, not to the newest */
  const unseen = useRef<HTMLElement | null>(null);
  const outOfSight = () => { const el = body.current; return Boolean(el && el.scrollHeight - el.scrollTop - el.clientHeight > 160); };
  // an answer is read from its question down, whoever gave it; one being written, from the foot
  useEffect(() => { if (byItself.current) { if (outOfSight()) { unseen.current ??= turn.current; setBelow(true); } return; } if (messages.length + asides.length > 0) turn.current?.scrollIntoView?.({ block: "start" }); }, [messages.length, asides]);
  useEffect(() => { if (failure) roll(fresh ? "top" : "foot"); }, [failure, fresh]);
  useEffect(() => { if (writing && !byItself.current) roll("foot"); }, [Boolean(writing)]); // eslint-disable-line react-hooks/exhaustive-deps
  // a new step keeps Stop in sight, but never pulls down a person who went up to read
  const step = writing?.steps[writing.steps.length - 1];
  useEffect(() => { const el = body.current; if (writing && el && el.scrollHeight - el.scrollTop - el.clientHeight < 160) roll("foot"); }, [writing?.steps.length, step]); // eslint-disable-line react-hooks/exhaustive-deps

  const send = async (raw: string, { paper = reading, inside = false, about = queryId }: Partial<Next> = {}, itself = false) => {
    const asked = raw.trim();
    if (!asked) return;
    const one = queryMeant(asked);
    const places = one ? [] : placesMeant(asked, technicalQueries);
    const [place] = places;
    if (places.length === 1 && (isAdmin || !place.admin)) { // opens at once, whatever is being answered
      if (place.address === "/chat" && thread.id && !busy) onOpenChat(thread.id); else onOpen(place.address);
      if (overThePage()) onClose();
      return;
    }
    if (places.length > 0) { setAsides((all) => [...all, { key: all.length, after: messages.length, question: asked, places }]); return; }
    if (busy) { setWaiting((all) => [...all, { asked, paper, inside, about }]); return; }
    byItself.current = itself;
    if (!itself) { setBelow(false); unseen.current = null; }
    if (inside) insideFor.current = asked; // given back after a failure and asked again, it still goes inside
    const beside = (answer: { query: AssistantQuery } | { found: FoundPapers }) => {
      thread.forgetFailure(); // an earlier question's, not this one's
      setAsides((all) => [...all, { key: all.length, after: messages.length, question: asked, ...answer }]);
    };
    const words = !paper && insideFor.current !== asked && paperMeant(asked);
    if (words || (queryId && about === queryId && cardAnswers(asked))) {
      setLooking(true);
      let found: FoundPapers | null = null, now: AssistantQuery | null = null;
      try {
        if (words) found = await findPapers(words); else now = await readQuery();
      } catch { /* not answered here: the engine is asked */ }
      setLooking(false);
      if (found) { beside({ found }); return; }
      if (now) { beside({ query: now }); return; }
    }
    const from = here.current;
    const answered = await thread.ask(one ? `open ${one}` : asked, { documentIds: paper ? [paper.id] : [], queryId: about });
    setHeld(!answered || answered.answer_type === "cancelled" || answered.answer_type === "model_unavailable");
    const rows = answered && (answered.query_records ?? answered.payload?.query_records)?.rows;
    if (answered) { insideFor.current = null; setAskedAbout((all) => ({ ...all, [answered.id]: { asked, paper, inside, about } })); }
    // the question is given back when no answer came; never over what the person is typing now
    if (!answered) { if (typed.current.trim()) setWaiting((all) => [{ asked, paper, inside, about }, ...all]); else { setText(asked); givenBack.current = { asked, paper, inside, about }; } }
    else if ((one || asksToOpen(asked)) && rows?.length === 1 && here.current === from) { onOpen(`/technicalQueries/${encodeURIComponent(rows[0].id)}`); if (overThePage()) onClose(); }
  };
  const sendTyped = () => { const asked = text; setText(""); setVoiceNote(null); typed.current = ""; const back = givenBack.current; givenBack.current = null; void send(asked, back?.asked === asked.trim() ? back : undefined); };
  const ask = useRef(send);
  ask.current = send;
  const askNext = (itself: boolean) => { const [next, ...rest] = waiting; setWaiting(rest); setHeld(false); void ask.current(next.asked, next, itself); };
  const goOn = useRef(askNext);
  goOn.current = askNext;
  // only in the person's sight: a closed panel asks nothing by itself
  useEffect(() => { if (open && !busy && !held && waiting.length > 0) goOn.current(true); }, [open, busy, held, waiting]);
  // a link to a page of the app opens it beside the panel instead of loading the app again
  const follow = (e: MouseEvent) => {
    const link = (e.target as HTMLElement).closest("a");
    const to = link?.getAttribute("href");
    if (!to?.startsWith("/") || to.startsWith("//") || to.startsWith("/api") || link?.target === "_blank" || e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
    e.preventDefault();
    onOpen(to);
  };
  const seconds = useSeconds(Boolean(writing));
  // with no engine connected, a question the counts do not place ends in a bare fault: said with what does work
  const failed = failure && (thread.engineOff && /could not be completed/i.test(failure.message)
    ? <p className="assistant-unread" role="alert">I could not read this as a count or a list, and the AI, which reads the rest, is not connected now. Try a full sentence, such as &ldquo;How many CFCs are for an engineer to check?&rdquo;</p>
    : <ErrorState error={failure} />);
  const inChat = () => onOpenChat(thread.id);
  const startNew = () => { setBelow(false); unseen.current = null; setWaiting([]); setHeld(false); insideFor.current = null; givenBack.current = null; setAskedAbout({}); setAsides([]); thread.startNew(); };
  const last = asides[asides.length - 1];
  const asidesAfter = (n: number) => asides.filter((a) => a.after === n).map((a) => (
    <div key={`beside-${a.key}`} className="assistant-aside" ref={a === last && a.after === messages.length ? turn : undefined}>
      <UserMessage message={{ text: a.question, carried_terms: [] }} />
      {"places" in a ? <Places places={a.places} isAdmin={isAdmin} /> : "query" in a ? <AssistantQueryCard query={a.query} /> : <AssistantPapers found={a.found} busy={busy} onAsk={() => void send(a.question, { paper: null, inside: true })} />}
    </div>
  ));

  // in the page that scrolls, never over it: on a low window they took half the panel (owner, 25 Dec 2026)
  const ready = (
    <div className="assistant-ready__list" role="group" aria-label="Ready questions">
      {documentId && documentName && !reading && (
        <button type="button" onClick={() => { const paper = { id: documentId, name: documentName }; setReading(paper); void send("Summarise this document", { paper }); }}>Summarise {documentName}</button>
      )}
      {documentId && documentName && !reading
        ? ["What does this paper ask us to do?", "Which dates and limits does this paper set?"].map((q) => <button key={q} type="button" onClick={() => { const paper = { id: documentId, name: documentName }; setReading(paper); void send(q, { paper }); }}>{q}</button>)
        : (query ? ["What does the contract say about this?", "Which standard applies to this?"] : offered(brief, help.ask)).map((q) => <button key={q} type="button" onClick={() => void send(q)}>{q}</button>)}
    </div>
  );

  return (
    <>
    {open && <div className="assistant-behind" data-testid="assistant-behind" onClick={onClose} />}
    <aside
      className="assistant-dock" aria-label="Assistant" hidden={!open} onClickCapture={follow}
      onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } else if (e.key === "Tab") stayInside(e); }}
    >
      <header className="assistant-dock__head">
        <AssistantMark />
        <div><p className="assistant-dock__name">Assistant</p><p className="assistant-dock__page">{query ? `Beside ${shortRef(query.ref)}` : `Beside ${help.name}`}</p></div>
        {!fresh && <button type="button" onClick={startNew} disabled={busy}>New</button>}
        {thread.id && <button type="button" aria-label="Open in Chat" title="Open in Chat" onClick={inChat} disabled={Boolean(writing)}>In Chat</button>}
        <button type="button" aria-label="Close the assistant" onClick={onClose}>✕</button>
      </header>

      <div ref={body} className="assistant-dock__body" onScroll={() => { if (below && !outOfSight()) { setBelow(false); unseen.current = null; } }}>
        {fresh && failed}
        {fresh && query && <AssistantQueryCard query={query} />}
        {fresh && !queryId && brief && (besidePage ? <AssistantHere brief={brief} here={besidePage} onAsk={(q) => void send(q)} /> : <AssistantToday brief={brief} limits onAsk={(q) => void send(q)} />)}
        {fresh && ready}
        {fresh && !queryId && brief && !besidePage && found && <AssistantFindingsList found={found} onAsk={(q) => void send(q)} />}
        {fresh && !queryId && <LearnedList />}
        {fresh && <p className="assistant-note">It opens pages and prepares answers. Approving and sending stay with you.</p>}
        {asidesAfter(0)}
        {messages.map((m, i) => {
          if (m.role === "user") return <div key={m.id} ref={i === messages.length - 2 && last?.after !== messages.length ? turn : undefined}><UserMessage message={m} /></div>;
          const records = m.query_records ?? m.payload?.query_records;
          if (records) return <Fragment key={m.id}><QueryRecordsAnswer records={records} /><Listen message={m} open={open} />{asidesAfter(i + 1)}</Fragment>;
          return (
            <Fragment key={m.id}><AssistantAnswer beside message={m} question={messages[i - 1]?.text ?? null} activeSource={null} onSelectSource={inChat}
              onAsk={(q) => void send(q)} onRetry={messages[i - 1]?.text ? () => void send(messages[i - 1].text!, askedAbout[m.id]) : undefined} busy={Boolean(writing)}
              onFeedback={thread.id ? async (helpful) => {
                const r = await api.chatFeedback(thread.id!, m.id, helpful);
                if (r.ok) thread.setMessages((all) => all.map((x) => (x.id === m.id ? { ...x, feedback: helpful } : x)));
                return r.ok;
              } : undefined} /><Listen message={m} open={open} />{asidesAfter(i + 1)}</Fragment>
          );
        })}
        {writing && <>
          <UserMessage message={{ text: writing.question, carried_terms: [] }} />
          <StreamingAnswer steps={writing.steps} text={writing.text} first={writing.first} onStop={thread.stop} stopping={writing.stopping} seconds={seconds} />
        </>}
        {waiting.map((q, n) => (
          <div key={`${n}-${q.asked}`} className="assistant-waiting">
            <p><strong>{held && !busy ? "Waiting:" : "Next:"}</strong> {q.asked}</p>
            {n === 0 && held && !busy && <button type="button" aria-label={`Ask now: ${q.asked}`} onClick={() => askNext(false)}>Ask now</button>}
            <button type="button" aria-label={`Do not ask: ${q.asked}`} onClick={() => setWaiting((all) => all.filter((_, i) => i !== n))}>Remove</button>
          </div>
        ))}
        {!fresh && failed}
      </div>
      <p className="assistant-dock__said" role="status">{busy ? "The assistant is answering." : messages.length + asides.length > 0 ? "The answer is ready." : ""}</p>

      <footer className="assistant-dock__foot">
        {below && <button type="button" className="assistant-below" onClick={() => { setBelow(false); (unseen.current ?? turn.current)?.scrollIntoView?.({ block: "start" }); unseen.current = null; }}>Your next answer is ready below ↓</button>}
        {reading && (
          <p className="assistant-reading">Answering only from <strong>{reading.name}</strong> <button type="button" onClick={() => setReading(null)}>Use everything again</button></p>
        )}
        {query && <p className="assistant-note">&ldquo;This&rdquo; and &ldquo;it&rdquo; mean {shortRef(query.ref)}. Its number and title go with such a question.</p>}
        {thread.engineOff && <p className="assistant-note">Counts and lists work now. Questions about what a document says need the AI, which is not connected now.</p>}
        <form onSubmit={(e) => { e.preventDefault(); sendTyped(); }}>
          <textarea
            ref={box} value={text} rows={fresh ? 2 : 1} maxLength={LONGEST} aria-label="Your question" placeholder={query ? "Ask about this question" : "Ask anything"}
            onChange={(e) => { setText(e.target.value); if (!e.target.value.trim()) givenBack.current = null; }}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); sendTyped(); } }}
          />
          <Microphone open={open} onSay={setVoiceNote} onWords={(words) => { setText((now) => `${now.trim()} ${words}`.trim().slice(0, LONGEST)); box.current?.focus(); }} />
          <button type="submit" disabled={!text.trim()}>{busy ? "Ask next" : "Ask"}</button>
        </form>
        {voiceNote && <p className="assistant-note" role="status">{voiceNote}</p>}
      </footer>
    </aside>
    </>
  );
}

/** Two pages fit the words: both are shown, none is guessed. A page that would not open for this person is said, not linked. */
function Places({ places, isAdmin }: { places: Place[]; isAdmin: boolean }) {
  const may = places.filter((p) => isAdmin || !p.admin);
  return (
    <section className="assistant-query" aria-label="Pages">
      {may.length > 0 && <><p className="assistant-query__title">{may.length > 1 ? "Which page do you mean?" : "This page opens:"}</p><ul>{may.map((p) => <li key={p.address}><a href={p.address}>{p.name}</a></li>)}</ul></>}
      {may.length < places.length && <p>Administration opens only for an administrator.</p>}
    </section>
  );
}

const overThePage = () => Boolean(window.matchMedia?.("(max-width: 1199px)").matches);

/** On a window too small for both, the panel lies over the page: Tab goes round inside it, never to what lies hidden behind. */
function stayInside(e: KeyboardEvent<HTMLElement>) {
  if (!overThePage()) return;
  const stops = [...e.currentTarget.querySelectorAll<HTMLElement>("button:not(:disabled), a[href], textarea, summary")].filter((x) => x.getClientRects().length > 0);
  const [from, to] = e.shiftKey ? [stops[0], stops[stops.length - 1]] : [stops[stops.length - 1], stops[0]];
  if (from && document.activeElement === from) { e.preventDefault(); to.focus(); }
}

/** The open paper's name, for the button that reads it: the person sees which paper that is before pressing. */
function useDocumentName(id: string | null): string | null {
  const [name, setName] = useState<string | null>(null);
  useEffect(() => {
    setName(null);
    if (!id) return;
    let gone = false;
    void api.document(id).then((r) => { if (!gone && r.ok) setName(r.data.filename.replace(/\.[a-z]{3,4}$/i, "")); });
    return () => { gone = true; };
  }, [id]);
  return name;
}

/** Seconds since the answer began. */
function useSeconds(on: boolean): number {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    setSeconds(0);
    if (!on) return;
    const timer = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => window.clearInterval(timer);
  }, [on]);
  return seconds;
}
