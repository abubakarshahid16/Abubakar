/**
 * THE REPLY INSIDE THE CONTRACTOR'S OWN DOCUMENT (owner, 22 Dec 2026): after an engineer approves, the app gives back the same Word or
 * PDF form the contractor sent with the answer written in, to open here and to download; before approval the same file is a labelled
 * team draft. One plain line says where the answer was written. After approval, a ready reply email file for the engineer's own mail
 * program. With its own switch on, the app can also send a TEST copy to the connected mailbox itself or the one stored test address
 * (`SendTestCopy`), never to the contractor. The viewer is the one #2314 added for reports (`FullscreenDialog`, `reportPage`).
 */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { returnedFileHref, technicalQueriesApi, type ReturnedDocument, type ReturnedDocumentView } from "../api/client";
import type { TestSend, TestSendResult } from "../api/technicalQueries";
import { FullscreenDialog } from "../components/chat/FullscreenDialog";
import { reportPage } from "../components/viewer/ReportViewer";
import { Button, ButtonLink, Notice, Row, SelectField, TextField } from "../components/kit/Kit";
import { formatWhen } from "../format/when";
import { ContractorEmailPreview, InternalReviewEmail } from "./TechnicalQueryEmails";
import { TechnicalQueryEmailHold } from "./TechnicalQueryEmailHold";

type Load = { state: "loading" } | { state: "off" } | { state: "ready"; doc: ReturnedDocument } | { state: "refused"; message: string };

const KIND_WORDS: Record<ReturnedDocument["kind"], string> = { word: "Word file", pdf: "PDF", letter: "reply letter (Word file)" };

/** The download button's own words: what the file is, never a bare "Download" (review B of #2325). */
export function downloadWords(kind: ReturnedDocument["kind"]): string {
  if (kind === "letter") return "Download Word (reply letter)";
  return kind === "pdf" ? "Download PDF" : "Download Word";
}

/** Is the server's "switched off" answer (the way-back switch): then nothing is shown and the reply letter stays as before. */
function switchedOff(message: string): boolean {
  return /switched off/i.test(message);
}

type View = { state: "loading" } | { state: "ready"; view: ReturnedDocumentView } | { state: "refused"; message: string };

/** The Word form's text in its frame: tables shrink to the frame's width and long words break; a table of many columns keeps readable
 *  columns and the frame scrolls sideways, so nothing is ever cut off. */
const FORM_CSS = "body{font:16px/1.5 sans-serif;color:#111;overflow-wrap:anywhere}table{border-collapse:collapse;max-width:100%;font-size:14px}td{border:1px solid #999;padding:4px 8px;vertical-align:top;min-width:4.5rem}img{max-width:100%;height:auto}";

/** The filled document's pages, asked for only once this is on the screen (they can take a while to draw). It opens at the page the reply
 *  was written on, never page 1 of a long form (22 Dec 2026 walk). `inline`: inside the query page, in its own scrolling box. */
function ReturnedPages({ queryId, attachmentId, title, downloadHref, inline = false }: {
  queryId: string; attachmentId: string | null; title: string; downloadHref?: string; inline?: boolean;
}) {
  const [view, setView] = useState<View>({ state: "loading" });
  useEffect(() => {
    let live = true;
    setView({ state: "loading" });
    void technicalQueriesApi.returnedDocumentView(queryId, attachmentId).then((r) => {
      if (live) setView(r.ok ? { state: "ready", view: r.data } : { state: "refused", message: r.error.message });
    });
    return () => { live = false; };
  }, [queryId, attachmentId]);
  const boxRef = useRef<HTMLDivElement | null>(null);
  const replyPageRef = useRef<HTMLImageElement | null>(null);
  const readyView = view.state === "ready" ? view.view : null;
  // inside the page only the box itself moves, never the page around it
  const toReply = () => {
    if (!readyView?.reply_page || !replyPageRef.current) return;
    if (!inline) replyPageRef.current.scrollIntoView?.({ block: "start" });
    else if (boxRef.current) boxRef.current.scrollTop = replyPageRef.current.offsetTop;
  };
  useEffect(toReply, [readyView]); // eslint-disable-line react-hooks/exhaustive-deps
  if (view.state === "loading") return <p role="status">Opening the document…</p>;
  if (view.state === "refused") return <p role="alert" className="text-danger-500">{view.message}</p>;
  const { pages, reply_page: replyPage, note, html } = view.view;
  return <>
    <Row gap={2}>
      {downloadHref && <ButtonLink href={downloadHref} download data-testid="returned-viewer-download">Download this file</ButtonLink>}
      {replyPage && pages.length >= replyPage && <p data-testid="returned-viewer-at">Opened at page {replyPage}, where the reply is written.</p>}
      {note && <p data-testid="returned-viewer-note">{note}</p>}
    </Row>
    {/* on a phone a page keeps a readable width and scrolls sideways, never shrinks to 390 pixels */}
    {pages.length > 0 && <div ref={boxRef} tabIndex={0} role="group" aria-label={`Pages of ${title}`} data-testid="returned-pages"
      className={inline ? "relative mt-2 h-[75vh] overflow-auto bg-ink-700 p-3" : "overflow-x-auto"}>
      {pages.map((src, i) => <img key={i} ref={replyPage === i + 1 ? replyPageRef : undefined} src={src} alt={`Page ${i + 1}`} data-testid="returned-page"
        onLoad={inline && replyPage && i < replyPage ? toReply : undefined} className={`mb-3 w-full max-w-none bg-white shadow${inline ? "" : " min-w-[40rem]"}`} />)}
    </div>}
    {html !== null && <iframe title={title} sandbox="" data-testid="returned-frame"
      srcDoc={reportPage({ html, css: FORM_CSS, report_id: "", recreated: false })}
      className={`w-full bg-white ${inline ? "mt-2 h-[75vh]" : "min-h-[70vh] flex-1"}`} />}
  </>;
}

export function ReturnedDocumentViewer({ queryId, attachmentId, title, downloadHref, onClose }: {
  queryId: string; attachmentId: string | null; title: string; downloadHref: string; onClose: () => void;
}) {
  return (
    <FullscreenDialog title={title} onClose={onClose}>
      <div data-testid="returned-viewer" className="mx-auto flex h-full max-w-4xl flex-col gap-3 text-base text-slateish-100">
        <ReturnedPages queryId={queryId} attachmentId={attachmentId} title={title} downloadHref={downloadHref} />
      </div>
    </FullscreenDialog>
  );
}

/** THE COMPLETED FORM INSIDE THE PAGE (owner, 23 Dec 2026), closed until it is asked for. On a phone "Open form" shows it at full width,
 *  so this part is left out there. */
function FormPreview({ queryId, attachmentId, title, letter }: { queryId: string; attachmentId: string | null; title: string; letter: boolean }) {
  const [shown, setShown] = useState(false);
  return (
    <details data-testid="form-preview" className="mt-4 hidden border-t border-ink-700 pt-3 sm:block" onToggle={(e) => setShown(e.currentTarget.open)}>
      <summary className="cursor-pointer font-semibold text-signal-300">{letter ? "Preview the reply letter" : "Preview the contractor\u2019s completed form"}</summary>
      {shown && <div className="mt-3"><ReturnedPages inline queryId={queryId} attachmentId={attachmentId} title={title} /></div>}
    </details>
  );
}

/** One key for one press: the server never sends the same key twice. */
function pressKey(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
}

/** An administrator sets or clears the one test address. The server checks it; the page is loaded again after a change. */
function TestAddressField({ onChanged }: { onChanged: () => void }) {
  const [stored, setStored] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [notContractor, setNotContractor] = useState(false);
  useEffect(() => {
    let live = true;
    void technicalQueriesApi.testAddress().then((r) => {
      if (!live) return;
      if (r.ok) { setStored(r.data.address); setText(r.data.address ?? ""); setProblem(r.data.problem); }
      else setProblem(r.error.message);
    });
    return () => { live = false; };
  }, []);
  const save = async (address: string | null) => {
    setBusy(true);
    setProblem(null);
    const r = await technicalQueriesApi.setTestAddress(address, address !== null && notContractor);
    setBusy(false);
    if (r.ok) onChanged();
    else setProblem(r.error.message);
  };
  return (
    <div className="mt-3 max-w-md" data-testid="test-address">
      <TextField id="test-address-field" type="email" label="Test address" hint="Test copies may also go here. Never a contractor's address." autoComplete="off"
        maxLength={320} value={text} onChange={(e) => { setText(e.target.value); setNotContractor(false); }} />
      <label className="mt-2 flex items-center gap-2"><input type="checkbox" data-testid="test-address-not-contractor" checked={notContractor} onChange={(e) => setNotContractor(e.target.checked)} /> This is my own team's address, not a contractor's</label>
      {stored && <p role="status" className="mt-2" data-testid="test-address-stored">Saved: {stored}</p>}
      <div className="mt-2 flex flex-wrap gap-2">
        <Button data-testid="test-address-save" disabled={busy || !text.trim() || !notContractor} onClick={() => void save(text.trim())}>Save the test address</Button>
        {stored && <Button data-testid="test-address-clear" disabled={busy} onClick={() => void save(null)}>Clear it</Button>}
      </div>
      {problem && <p role="alert" className="mt-1 text-danger-500" data-testid="test-address-problem">{problem}</p>}
    </div>
  );
}

/** The approved reply sent as a test to the engineer's OWN mailbox or to the stored test address: the person chooses, the address is shown,
 *  then To, subject and file are confirmed, then the result with its time. The server refuses any other address. */
export function SendTestCopy({ queryId, attachmentId, send, onAddressChanged }: {
  queryId: string; attachmentId: string | null; send: TestSend; onAddressChanged: () => void;
}) {
  const [choice, setChoice] = useState<"test" | "own">(send.test_to ? "test" : "own");
  const to = choice === "test" ? send.test_to : send.to;
  const [confirmKey, setConfirmKey] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [results, setResults] = useState<Record<"test" | "own", TestSendResult | null>>({ test: send.test_last ?? null, own: send.last });
  const result = results[choice];
  const [sentElsewhere, setSentElsewhere] = useState(false);
  const again = sentElsewhere || result?.state === "sent" || result?.state === "uncertain";
  const press = async () => {
    if (!confirmKey || !to || !send.mailbox_id || busy) return;
    setBusy(true);
    setError(null);
    const r = await technicalQueriesApi.sendTest(queryId, {
      draft_id: send.draft_id, mailbox_id: send.mailbox_id, to, idempotency_key: confirmKey, attachment_id: attachmentId, send_again: again,
    });
    setBusy(false);
    // the confirm box stays open with the SAME key when no answer came back, so pressing again cannot send twice
    if (!r.ok) { setError(r.error.message); if (/Confirm to send it again/i.test(r.error.message)) setSentElsewhere(true); return; } // sent from another page: the next press asks to send it again
    setResults((old) => ({ ...old, [choice]: { state: r.data.state, words: r.data.words, at: r.data.at } }));
    setConfirmKey(null);
  };
  const allow = async () => {
    if (!send.mailbox_id) return;
    setError(null);
    const r = await technicalQueriesApi.startGmailSend(send.mailbox_id);
    if (r.ok) window.location.assign(r.data.authorization_url);
    else setError(r.error.message);
  };
  return (
    <div className="mt-4" data-testid="test-send">
      {send.ready && send.to && send.test_to && confirmKey === null && <div className="mb-2 max-w-md">
        <SelectField id="test-send-choice" label="Send the test to" data-testid="test-send-choice" value={choice}
          onChange={(e) => { setChoice(e.target.value === "own" ? "own" : "test"); setSentElsewhere(false); setError(null); }}>
          <option value="test">The test address ({send.test_to})</option>
          <option value="own">My mailbox ({send.to})</option>
        </SelectField>
      </div>}
      {send.ready && to && confirmKey === null && <div className="flex flex-wrap items-center gap-2">
        <Button data-testid="test-send-open" onClick={() => { setError(null); setConfirmKey(pressKey()); }}>
          {choice === "test" ? (again ? "Send it to the test address again" : "Send this reply to the test address")
            : (again ? "Send it to my mailbox again (test)" : "Send this reply to my mailbox (test)")}</Button>
        <span data-testid="test-send-to">To <strong>{to}</strong> only. The contractor is not emailed.</span>
      </div>}
      {send.ready && to && confirmKey !== null && <div role="group" aria-label="Check before sending" data-testid="test-send-confirm">
        <Notice title={again ? "Check, then send it again" : "Check, then send"}>
          <p>To: <strong>{to}</strong></p>
          <p>Subject: {send.subject}</p>
          <p>Attached file: {send.attachment}</p>
          {again && <p>{result?.state === "sent" || (sentElsewhere && result?.state !== "uncertain") ? "This reply was already sent to this address." : "It is not known whether the last one was sent. Look in your mailbox first."}</p>}
          <div className="mt-2 flex flex-wrap gap-2">
            <Button data-testid="test-send-yes" disabled={busy} onClick={() => void press()}>{busy ? "Sending…" : "Send now"}</Button>
            <Button data-testid="test-send-no" disabled={busy} onClick={() => { setConfirmKey(null); setError(null); }}>Cancel</Button>
          </div>
        </Notice>
      </div>}
      {!send.ready && <div className="flex flex-wrap items-center gap-2">
        <p data-testid="test-send-why">{send.why_not}{send.needs_permission && !send.can_grant ? " The administrator who connected the mailbox can give it." : ""}</p>
        {send.needs_permission && send.can_grant && <Button data-testid="test-send-allow" onClick={() => void allow()}>Allow sending to {send.to}</Button>}
      </div>}
      {error && <p role="alert" className="mt-1 text-danger-500" data-testid="test-send-error">{error}</p>}
      {result && <p role="status" className={`mt-1 ${result.state === "failed" ? "text-danger-500" : ""}`} data-testid="test-send-result">
        {result.words}{result.at ? ` ${formatWhen(result.at)}.` : ""}</p>}
      {send.can_set_test_address && <TestAddressField onChanged={onAddressChanged} />}
    </div>
  );
}

export function TechnicalQueryReturnedDocument({ queryId, status, draftId, onKind, onEmailHeld, letter, approval, after }: {
  queryId: string; status: string; draftId: string | null;
  /** Tells the page which file this block offers (null: none), so the page shows ONE main download, not two. */
  onKind?: (kind: ReturnedDocument["kind"] | null) => void;
  /** Why the e-mail of an approved reply cannot be made yet (null: it can; undefined: it is not known yet). */
  onEmailHeld?: (why: string | null | undefined) => void;
  /** The page's own parts, put in the owner's order of actions (23 Dec 2026): Open form, Download Word (the reply letter), Engineering
   *  approval, Prepare email, and what follows once it is sent. They show whatever this block could load. */
  letter?: ReactNode; approval?: ReactNode; after?: ReactNode;
}) {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [attachmentId, setAttachmentId] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const [addressChanges, setAddressChanges] = useState(0);
  const [lookedError, setLookedError] = useState<string | null>(null);
  const [looking, setLooking] = useState(false);
  useEffect(() => setLookedError(null), [queryId]);
  useEffect(() => {
    let live = true;
    setLoad({ state: "loading" });
    // a page test that mocks the query client without this call sees nothing here, as with the switch off
    void Promise.resolve(technicalQueriesApi.returnedDocument?.(queryId, attachmentId)).then((r) => {
      if (!live) return;
      if (!r) setLoad({ state: "off" });
      else if (r.ok) setLoad({ state: "ready", doc: r.data });
      else setLoad(switchedOff(r.error.message) ? { state: "off" } : { state: "refused", message: r.error.message });
    });
    return () => { live = false; };
  }, [queryId, attachmentId, status, draftId, addressChanges]);
  const shownKind = load.state === "ready" ? load.doc.kind : null;
  useEffect(() => { onKind?.(shownKind); }, [onKind, shownKind]);

  const emailHeld = load.state === "loading" ? undefined : load.state === "refused" ? load.message : load.state === "ready" && load.doc.approved && load.doc.email_enabled && !load.doc.email_ready ? (load.doc.email_why_not ?? null) : null;
  useEffect(() => { onEmailHeld?.(emailHeld); }, [onEmailHeld, emailHeld]);

  // no email file can be offered: the button stays in its place, off, with why
  const emailOff = <div className="mt-2">
    <Button disabled aria-describedby="email-off-why">Prepare email</Button>
    <p id="email-off-why" className="mt-1">{load.state === "loading" ? "Making the document\u2026" : load.state === "refused" ? "Not possible until the document above can be made."
      : "The email file is switched off in this app."}</p>
  </div>;
  const ready = load.state === "ready" ? load.doc : null;
  return (<>
    {load.state === "off" ? <div data-testid="returned-off" className="mt-3 text-base">
      <Button disabled aria-describedby="returned-off-why">Open form</Button>
      <p id="returned-off-why" className="mt-1 text-sm">The reply inside the contractor's form is switched off in this app. Use the reply letter.</p>
    </div> : <section data-testid="returned-document" aria-labelledby="returned-document-title" className="mt-4 text-base text-slateish-100">
      <h4 id="returned-document-title" className="text-base font-semibold">The reply inside the contractor's own document</h4>
      {load.state === "loading" && <p className="mt-2">Making the document…</p>}
      {load.state === "refused" && <p role="alert" className="mt-2 text-danger-500">{load.message}</p>}
      {load.state === "ready" && (() => {
        const doc = load.doc;
        const fileHref = returnedFileHref(queryId, doc.attachment_id, "file");
        return <>
          {doc.label && <div className="mt-2"><Notice tone="warn"><span data-testid="returned-label">{doc.label}. Not for sending until an engineer approves it.</span></Notice></div>}
          <p className="mt-2" data-testid="returned-sentence">{doc.sentence}</p>
          {doc.choices.length > 1 && <div className="mt-2">
            <SelectField id="returned-choice" label="The contractor's form" data-testid="returned-choice" value={doc.attachment_id ?? ""}
              onChange={(e) => setAttachmentId(e.target.value || null)}>
              {doc.choices.map((c) => <option key={c.attachment_id} value={c.attachment_id}>{c.filename || "attachment"}</option>)}
            </SelectField>
          </div>}
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button onClick={() => setOpen(true)} data-testid="returned-open" title={`Open the ${KIND_WORDS[doc.kind]}`}>{doc.kind === "letter" ? "Open reply letter" : "Open form"}</Button>
            {doc.kind === "pdf" && <ButtonLink href={returnedFileHref(queryId, doc.attachment_id, "word")} download data-testid="returned-word">Download Word</ButtonLink>}
            <ButtonLink variant={doc.approved ? "primary" : undefined} href={fileHref} download data-testid="returned-download">{downloadWords(doc.kind)}</ButtonLink>
          </div>
          {doc.kind === "pdf" && <p className="mt-2" data-testid="returned-word-note">The Word copy is made from the PDF, so its layout can differ. Pictures and drawings are not copied.
            {doc.choices.some((c) => c.kind === "word") && " The email also brought a Word file: choose it in the list above to get that one with the reply."}</p>}
          <FormPreview key={doc.attachment_id ?? ""} queryId={queryId} attachmentId={doc.attachment_id} title={doc.filename} letter={doc.kind === "letter"} />
          {open && <ReturnedDocumentViewer queryId={queryId} attachmentId={doc.attachment_id} downloadHref={fileHref}
            title={`${doc.filename}${doc.label ? " (draft)" : ""}`} onClose={() => setOpen(false)} />}
        </>;
      })()}
    </section>}
    {/* never while the form is still being made: its "Download Word" gave the plain letter to a person who pressed early (24 Dec 2026) */}
    {load.state !== "loading" && letter}
    {ready && !ready.approved && <InternalReviewEmail queryId={queryId} doc={ready} onChanged={() => setAddressChanges((n) => n + 1)} />}
    {approval}
    {/* ONE E-MAIL AT A TIME (owner, 25 Dec 2026): until the reply is approved, the contractor's e-mail is one closed line */}
    {ready && !ready.approved ? <details data-testid="contractor-later" className="mt-6 text-base text-slateish-100">
      <summary className="cursor-pointer text-sm font-semibold">After the approval: the e-mail to the contractor</summary>
      <p className="mt-2">You send it yourself, from your own mail program. The app never writes to the contractor.</p>
      <ContractorEmailPreview doc={ready} />
    </details> : <div id="query-email" data-testid="prepare-email" className="mt-6 scroll-mt-4 text-base text-slateish-100">
      <h4 className="text-base font-semibold">E-mail to the contractor</h4>
      {ready && <ContractorEmailPreview doc={ready} />}
      {ready ? (() => {
        const doc = ready;
        return <>
          {doc.email_enabled ? <div className="mt-2" data-testid="reply-email">
            {doc.email_ready ? <>
              <div className="flex flex-wrap items-center gap-2">
                <ButtonLink href={returnedFileHref(queryId, doc.attachment_id, "email")} download data-testid="reply-email-open">Prepare email</ButtonLink>
                {doc.reply_text && <Button data-testid="reply-copy" onClick={() => { void navigator.clipboard?.writeText(doc.reply_text ?? "").then(() => setCopied(true)); }}>{copied ? "Copied" : "Copy the reply text"}</Button>}
              </div>
              <p className="mt-2">{doc.email_how} {doc.test_send ? "This file is not sent by the app" : "Not sent: the app sends no email"}; nothing goes out until you press Send in your mail program.</p>
              <p className="mt-1" data-testid="reply-email-to">{doc.email_to
                ? <>The file is addressed to <strong>{doc.email_to}</strong>, {doc.email_to_from}, with no Cc and no Bcc.</>
                : <>No email file can be made: {doc.email_to_from} has no address the app can use. Write the reply in your mail program.</>}</p>
              {doc.email_caution && <p className="mt-1" role="note" data-testid="reply-email-caution">{doc.email_caution}</p>}
              {doc.email_cc.length > 0 && <p className="mt-1" data-testid="reply-email-cc">
                The latest email received was copied to {doc.email_cc.join(", ")}. Add them yourself if needed.</p>}
            </> : <>
              <Button disabled aria-describedby="reply-email-why">Prepare email</Button>
              <p id="reply-email-why" className="mt-1" data-testid="reply-email-why">{doc.email_why_not}</p>
              {doc.email_on_record && <Button data-testid="looked-at-record" disabled={looking} onClick={() => { setLooking(true); setLookedError(null); void technicalQueriesApi.lookedAtRecord(queryId).then((r) => { setLooking(false); if (r.ok) setAddressChanges((n) => n + 1); else setLookedError(r.error.message); }); }}>I looked at it: prepare this e-mail</Button>}
              {lookedError && <p role="alert" className="mt-1">{lookedError}</p>}
            </>}
            {doc.email_may_hold && (doc.email_ready || doc.email_held) && <TechnicalQueryEmailHold key={`${queryId}-${draftId ?? ""}`} queryId={queryId} held={Boolean(doc.email_held)} onChanged={() => setAddressChanges((n) => n + 1)} />}
          </div> : emailOff}
          {doc.approved && doc.test_send && <SendTestCopy onAddressChanged={() => setAddressChanges((n) => n + 1)} key={`${doc.test_send.draft_id}-${doc.attachment_id ?? ""}-${doc.test_send.test_to ?? ""}-${addressChanges}`} queryId={queryId} attachmentId={doc.attachment_id} send={doc.test_send} />}
        </>;
      })() : emailOff}
      {after}
    </div>}
  </>);
}
