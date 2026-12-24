/**
 * Every link of the app to one of its own files (`<a href="/api/...">`), opened WITH the person's sign-in.
 *
 * Found on the live app (owner, 23 Dec 2026: "when I click the source page it does not open"): a browser follows a plain link without
 * the header a signed-in request must carry, so the server answered "no document with that id" to every source page, original e-mail,
 * attachment and Word file. Mounted once (`App.tsx`), this takes the click of any such link: a document's page opens inside the app
 * (its own picture, with zoom and the pages beside it), an attached PDF or picture is fetched with the sign-in and shown, any other file is
 * fetched the same way and saved. The link keeps its
 * address, so it still reads as a link. A link that knows the quoted words carries them as `data-quote` (never in its address): they are
 * sent in the body of the evidence-page request, and the server outlines them on the page; what the server refuses is said in words, never a blank tab.
 */
import { useEffect, useRef, useState } from "react";

import { api } from "../api/client";
import { BASE, downloadReport } from "../api/core";
import { FullscreenDialog } from "./chat/FullscreenDialog";
import { DrawingViewer } from "./chat/drawing/DrawingViewer";
import { clearPageImages, usePageImage } from "./chat/pageImageCache";
import { Button, Notice } from "./kit/Kit";

/** `page` null: the source states none; the quoted words decide it, else page 1. */
interface OpenPage { documentId: string; page: number | null; name: string; quote?: string }
/** A PDF or picture that is not a library page (an e-mail's attachment), fetched with the sign-in and shown here. */
interface OpenFile { url: string; name: string; picture: boolean }

const PAGE_LINK = /^\/api\/documents\/([^/?#]+)\/original(?:\?[^#]*)?(?:#(?:page=(\d+))?.*)?$/;

/** The document and page a link names, or null when it is any other file. "12-13" opens 12; no page, or page 0, is no page. */
function pageOfLink(href: string): { documentId: string; page: number | null } | null {
  const m = PAGE_LINK.exec(href);
  if (!m) return null;
  let documentId = m[1];
  try { documentId = decodeURIComponent(m[1]); } catch { /* an id with a stray "%" is used as it is */ }
  return { documentId, page: Number(m[2] ?? 0) || null };
}

/** Fetches a file and saves it, or (with `show`) hands over one the browser can show. Returns what went wrong, in words. */
async function save(path: string, fallback: string, show?: (file: OpenFile) => void): Promise<string | null> {
  const result = await downloadReport(path, fallback);
  if (!result.ok) {
    return result.failure.kind === "network" ? "The file could not be fetched: the app did not answer. Try again."
      : result.failure.kind === "unauthenticated" ? "You are signed out. Sign in, then open the file again."
      : result.failure.kind === "server" ? "The file could not be made. Try again."
      : "This file cannot be opened: it is not there any more, or you may not read it.";
  }
  const url = URL.createObjectURL(result.blob);
  const type = result.blob.type;
  if (show && (type.startsWith("application/pdf") || /^image\/(png|jpeg|gif|webp)/.test(type))) {
    show({ url, name: result.filename, picture: type.startsWith("image/") }); // its viewer frees the address
    return null;
  }
  const a = document.createElement("a");
  a.href = url;
  a.download = result.filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return null;
}

interface Marked { loading: boolean; url: string | null; located: boolean | null; page: number; note: string | null; refused: string | null }

/** The cited page with its quote outlined by the server. No quote, or no answer: `url` stays null and the plain page is shown. */
function useMarkedPage(documentId: string, page: number | null, quote: string | undefined): Marked {
  const [marked, setMarked] = useState<Marked>({ loading: Boolean(quote), url: null, located: null, page: page ?? 1, note: null, refused: null });
  useEffect(() => {
    if (!quote) return;
    let live = true;
    let made: string | null = null;
    void import("../api/evidencePage").then((m) => m.fetchEvidencePage({ documentId, page, quote, findQuote: true })).then((a) => {
      if (live) { made = a.url; setMarked({ loading: false, url: a.url, located: a.located, page: a.page ?? page ?? 1, note: a.note ?? null,
        // no answer at all: the plain page is tried; a refusal with its reason is said, never asked again
        refused: a.url || a.refused === "failed" ? null : a.reason ?? "This document is not there any more, or you may not read it." }); }
      else if (a.url) URL.revokeObjectURL(a.url);
    }, () => { if (live) setMarked((now) => ({ ...now, loading: false })); });
    return () => { live = false; if (made) URL.revokeObjectURL(made); };
  }, [documentId, page, quote]);
  return marked;
}

function PageDialog({ open, onClose, onSave, problem }: { open: OpenPage; onClose: () => void; onSave: () => void; problem: string | null }) {
  const marked = useMarkedPage(open.documentId, open.page, open.quote);
  const [chosen, setPage] = useState<number | null>(null); // null: the cited page (a Word file's quote can stand on another printed page)
  const page = chosen ?? marked.page;
  const onMarked = page === marked.page && (marked.loading || marked.url !== null || marked.refused !== null);
  const plain = usePageImage(onMarked ? null : api.pageImageUrl(open.documentId, page));
  const image = onMarked ? { src: marked.url, loading: marked.loading, failed: marked.refused !== null, answerLocated: marked.located, why: marked.refused ?? undefined } : plain;
  useEffect(() => clearPageImages, []);
  return (
    <FullscreenDialog title={`${open.name}, page ${page}`} onClose={onClose}>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous page</Button>
        <Button size="sm" disabled={image.failed && page > marked.page} onClick={() => setPage(page + 1)}>Next page</Button>
        {page !== marked.page && <Button size="sm" onClick={() => setPage(null)}>Back to page {marked.page}</Button>}
        <Button size="sm" onClick={onSave}>Download the file</Button>
      </div>
      {problem && <p role="alert" className="mb-3 text-sm text-warn-500">{problem}</p>}
      {image.failed && <p role="alert" className="mb-3 text-sm text-warn-500">Page {page} cannot be shown here. {image.why ? `${image.why} ` : ""}Use Download the file.</p>}
      {onMarked && marked.note && <p className="mb-3 text-sm text-slateish-300">{marked.note}</p>}
      {open.quote && page === marked.page && !image.loading && (image.failed || image.answerLocated !== true) && (
        <blockquote data-testid="quoted-words" className="mb-3 max-w-prose border-l-2 border-ink-500 pl-3 text-base text-slateish-100">
          <p className="text-sm font-semibold">The words the reply quotes from it</p><p className="whitespace-pre-wrap">{open.quote}</p>
        </blockquote>)}
      {!image.failed && <DrawingViewer image={image} page={page} serverBoxed={onMarked ? marked.located : null} alt={`Page ${page} of ${open.name}`} wholePage />}
    </FullscreenDialog>
  );
}

function FileDialog({ file, onClose }: { file: OpenFile; onClose: () => void }) {
  useEffect(() => () => URL.revokeObjectURL(file.url), [file]);
  return (
    <FullscreenDialog title={file.name} onClose={onClose}>
      <div className="flex h-full flex-col gap-3">
        <p><a href={file.url} download={file.name} className="font-semibold text-signal-300 underline">Download the file</a></p>
        {file.picture ? <img src={file.url} alt={file.name} className="mx-auto h-auto max-w-full bg-white" />
          : <iframe title={file.name} src={file.url} data-testid="file-frame" className="min-h-[70vh] w-full flex-1 bg-white" />}
      </div>
    </FullscreenDialog>
  );
}

export function AppFileLinks() {
  const [open, setOpen] = useState<OpenPage | null>(null);
  const [file, setFile] = useState<OpenFile | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const [preparing, setPreparing] = useState(0);
  const underWay = useRef(new Set<string>());
  useEffect(() => {
    const onClick = (event: MouseEvent) => {
      if (event.defaultPrevented || event.button > 1) return;
      const link = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>(`a[href^="${BASE}/"]`) : null;
      if (!link) return;
      event.preventDefault();
      setProblem(null);
      const href = link.getAttribute("href")!;
      const page = pageOfLink(href);
      const name = (link.title || link.textContent || "").trim();
      if (page) setOpen({ ...page, quote: link.dataset.quote, name: name.replace(/^Open /, "").replace(/,? pages? [\d\s,to\u2013-]+$/, "") || "The document" });
      else {
        if (underWay.current.has(href)) return; // pressed again while it is being made: one file is enough
        underWay.current.add(href);
        // most files come at once; a report can take a while just after a restart, and a silent button reads as a broken one
        let said = false;
        const slow = window.setTimeout(() => { said = true; setPreparing((n) => n + 1); }, 600);
        void save(href.slice(BASE.length), link.getAttribute("download") || name || "file", link.hasAttribute("download") ? undefined : setFile).then(setProblem)
          .finally(() => { underWay.current.delete(href); window.clearTimeout(slow); if (said) setPreparing((n) => n - 1); });
      }
    };
    document.addEventListener("click", onClick);
    document.addEventListener("auxclick", onClick);
    return () => { document.removeEventListener("click", onClick); document.removeEventListener("auxclick", onClick); };
  }, []);

  return (
    <>
      {open && <PageDialog key={`${open.documentId}-${open.page}`} open={open} problem={problem} onClose={() => { setOpen(null); setProblem(null); }}
        onSave={() => void save(`/documents/${encodeURIComponent(open.documentId)}/original?download=true`, open.name).then(setProblem)} />}
      {file && <FileDialog key={file.url} file={file} onClose={() => setFile(null)} />}
      {preparing > 0 && !problem ? <div role="status" className="fixed bottom-4 left-1/2 z-50 max-w-xl -translate-x-1/2">
        <Notice tone="quiet">Preparing your file. It opens or saves by itself when it is ready.</Notice>
      </div> : null}
      {problem && !open && <div role="alert" className="fixed bottom-4 left-1/2 z-50 max-w-xl -translate-x-1/2">
        <Notice tone="warn">{problem} <Button size="sm" onClick={() => setProblem(null)}>Close</Button></Notice>
      </div>}
    </>
  );
}
