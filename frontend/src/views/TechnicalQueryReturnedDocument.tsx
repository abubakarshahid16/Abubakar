/**
 * THE REPLY INSIDE THE CONTRACTOR'S OWN DOCUMENT (owner, 22 Dec 2026): after an engineer approves, the app gives back the same Word or
 * PDF form the contractor sent with the answer written in, to open here and to download; before approval the same file is a labelled
 * team draft. One plain line says where the answer was written. After approval, a ready reply email file for the engineer's own mail
 * program (the app sends nothing). The viewer is the one #2314 added for reports (`FullscreenDialog`, `reportPage`).
 */
import { useEffect, useRef, useState } from "react";
import { returnedFileHref, technicalQueriesApi, type ReturnedDocument, type ReturnedDocumentView } from "../api/client";
import { FullscreenDialog } from "../components/chat/FullscreenDialog";
import { reportPage } from "../components/viewer/ReportViewer";
import { Button, ButtonLink, Notice, Row, SelectField } from "../components/kit/Kit";

type Load = { state: "loading" } | { state: "off" } | { state: "ready"; doc: ReturnedDocument } | { state: "refused"; message: string };

const KIND_WORDS: Record<ReturnedDocument["kind"], string> = { word: "Word file", pdf: "PDF", letter: "reply letter (Word file)" };

/** The download button's own words: what the file is, never a bare "Download" (review B of #2325). */
export function downloadWords(kind: ReturnedDocument["kind"]): string {
  if (kind === "letter") return "Download the reply letter (Word)";
  return `Download the form with the reply (${kind === "pdf" ? "PDF" : "Word"})`;
}

/** Is the server's "switched off" answer (the way-back switch): then nothing is shown and the reply letter stays as before. */
function switchedOff(message: string): boolean {
  return /switched off/i.test(message);
}

export function ReturnedDocumentViewer({ queryId, attachmentId, title, downloadHref, onClose }: {
  queryId: string; attachmentId: string | null; title: string; downloadHref: string; onClose: () => void;
}) {
  const [view, setView] = useState<{ state: "loading" } | { state: "ready"; view: ReturnedDocumentView } | { state: "refused"; message: string }>({ state: "loading" });
  useEffect(() => {
    let live = true;
    void technicalQueriesApi.returnedDocumentView(queryId, attachmentId).then((r) => {
      if (live) setView(r.ok ? { state: "ready", view: r.data } : { state: "refused", message: r.error.message });
    });
    return () => { live = false; };
  }, [queryId, attachmentId]);
  // opens at the page the reply was written on, never page 1 of a long form (22 Dec 2026 walk)
  const replyPageRef = useRef<HTMLImageElement | null>(null);
  const readyView = view.state === "ready" ? view.view : null;
  useEffect(() => { if (readyView?.reply_page) replyPageRef.current?.scrollIntoView?.({ block: "start" }); }, [readyView]);
  return (
    <FullscreenDialog title={title} onClose={onClose}>
      <div data-testid="returned-viewer" className="mx-auto flex h-full max-w-4xl flex-col gap-3 text-base text-slateish-100">
        {view.state === "loading" && <p>Opening the document…</p>}
        {view.state === "refused" && <p role="alert" className="text-danger-500">{view.message}</p>}
        {view.state === "ready" && <>
          <Row gap={2}>
            <ButtonLink href={downloadHref} download data-testid="returned-viewer-download">Download this file</ButtonLink>
            {view.view.reply_page && view.view.pages.length >= view.view.reply_page && <p data-testid="returned-viewer-at">Opened at page {view.view.reply_page}, where the reply is written.</p>}
            {view.view.note && <p data-testid="returned-viewer-note">{view.view.note}</p>}
          </Row>
          {/* on a phone a page keeps a readable width and scrolls sideways, never shrinks to 390 pixels */}
          {view.view.pages.length > 0 && <div className="overflow-x-auto" data-testid="returned-pages">
            {view.view.pages.map((src, i) => <img key={i} ref={view.view.reply_page === i + 1 ? replyPageRef : undefined} src={src} alt={`Page ${i + 1}`} data-testid="returned-page"
              className="mb-3 w-full min-w-[40rem] max-w-none bg-white shadow" />)}
          </div>}
          {view.view.html !== null && <iframe title={title} sandbox="" data-testid="returned-frame"
            srcDoc={reportPage({ html: view.view.html, css: "body{font:16px/1.5 sans-serif;color:#111}table{border-collapse:collapse}td{border:1px solid #999;padding:4px 8px;vertical-align:top}", report_id: "", recreated: false })}
            className="min-h-[70vh] w-full flex-1 bg-white" />}
        </>}
      </div>
    </FullscreenDialog>
  );
}

export function TechnicalQueryReturnedDocument({ queryId, status, draftId, onKind }: {
  queryId: string; status: string; draftId: string | null;
  /** Tells the page which file this block offers (null: none), so the page shows ONE main download, not two. */
  onKind?: (kind: ReturnedDocument["kind"] | null) => void;
}) {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [attachmentId, setAttachmentId] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);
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
  }, [queryId, attachmentId, status, draftId]);
  const shownKind = load.state === "ready" ? load.doc.kind : null;
  useEffect(() => { onKind?.(shownKind); }, [onKind, shownKind]);

  if (load.state === "off") return null;
  return (
    <section data-testid="returned-document" aria-labelledby="returned-document-title" className="mt-6 text-base text-slateish-100">
      <h3 id="returned-document-title" className="text-lg font-semibold">The reply inside the contractor's own document</h3>
      {load.state === "loading" && <p className="mt-2">Making the document…</p>}
      {load.state === "refused" && <p role="alert" className="mt-2 text-danger-500">{load.message}</p>}
      {load.state === "ready" && (() => {
        const doc = load.doc;
        const fileHref = returnedFileHref(queryId, doc.attachment_id, "file");
        return <>
          {doc.label && <Notice tone="warn"><span data-testid="returned-label">{doc.label}. Not for sending until an engineer approves it.</span></Notice>}
          <p className="mt-2" data-testid="returned-sentence">{doc.sentence}</p>
          {doc.choices.length > 1 && <div className="mt-2">
            <SelectField id="returned-choice" label="The contractor's form" data-testid="returned-choice" value={doc.attachment_id ?? ""}
              onChange={(e) => setAttachmentId(e.target.value || null)}>
              {doc.choices.map((c) => <option key={c.attachment_id} value={c.attachment_id}>{c.filename || "attachment"}</option>)}
            </SelectField>
          </div>}
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button onClick={() => setOpen(true)} data-testid="returned-open">Open the {KIND_WORDS[doc.kind]}</Button>
            <ButtonLink variant={doc.approved ? "primary" : undefined} href={fileHref} download data-testid="returned-download">{downloadWords(doc.kind)}</ButtonLink>
          </div>
          {doc.email_enabled && <div className="mt-4" data-testid="reply-email">
            {doc.email_ready ? <>
              <div className="flex flex-wrap items-center gap-2">
                <ButtonLink href={returnedFileHref(queryId, doc.attachment_id, "email")} download data-testid="reply-email-open">Download the reply email file (.eml)</ButtonLink>
                {doc.reply_text && <Button data-testid="reply-copy" onClick={() => { void navigator.clipboard?.writeText(doc.reply_text ?? "").then(() => setCopied(true)); }}>{copied ? "Copied" : "Copy the reply text"}</Button>}
              </div>
              <p className="mt-2">{doc.email_how} Not sent: the app sends no email; nothing goes out until you press Send in your mail program.</p>
              <p className="mt-1" data-testid="reply-email-to">{doc.email_to
                ? <>The file is addressed to <strong>{doc.email_to}</strong>, {doc.email_to_from}, with no Cc and no Bcc.</>
                : <>No email file can be made: {doc.email_to_from} has no address the app can use. Write the reply in your mail program.</>}</p>
              {doc.email_caution && <p className="mt-1" role="note" data-testid="reply-email-caution">{doc.email_caution}</p>}
              {doc.email_cc.length > 0 && <p className="mt-1" data-testid="reply-email-cc">
                The latest email received was copied to {doc.email_cc.join(", ")}. Add them yourself if needed.</p>}
            </> : <p data-testid="reply-email-why">{doc.email_why_not}</p>}
          </div>}
          {open && <ReturnedDocumentViewer queryId={queryId} attachmentId={doc.attachment_id} downloadHref={fileHref}
            title={`${doc.filename}${doc.label ? " (draft)" : ""}`} onClose={() => setOpen(false)} />}
        </>;
      })()}
    </section>
  );
}
