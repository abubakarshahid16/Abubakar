/**
 * Every link of the app to one of its own files (`<a href="/api/...">`), opened WITH the person's sign-in.
 *
 * Found on the live app (owner, 23 Dec 2026: "when I click the source page it does not open"): a browser follows a plain link without
 * the header a signed-in request must carry, so the server answered "no document with that id" to every source page, original e-mail,
 * attachment and Word file. Mounted once (`App.tsx`), this takes the click of any such link: a document's page opens inside the app
 * (its own picture, with zoom and the pages beside it), any other file is fetched with the sign-in and saved. The link keeps its
 * address, so it still reads as a link. A link that knows the quoted words carries them as `data-quote` (never in its address): they are
 * sent in the body of the evidence-page request, and the server outlines them on the page; what the server refuses is said in words, never a blank tab.
 */
import { useEffect, useState } from "react";

import { api } from "../api/client";
import { BASE, downloadReport } from "../api/core";
import { FullscreenDialog } from "./chat/FullscreenDialog";
import { DrawingViewer } from "./chat/drawing/DrawingViewer";
import { clearPageImages, usePageImage } from "./chat/pageImageCache";
import { Button, Notice } from "./kit/Kit";

interface OpenPage { documentId: string; page: number; name: string; quote?: string }

const PAGE_LINK = /^\/api\/documents\/([^/?#]+)\/original(?:\?[^#]*)?(?:#page=(\d+))?$/;

/** The document and page a link names, or null when it is any other file. A document link with no page opens on page 1. */
function pageOfLink(href: string): { documentId: string; page: number } | null {
  const m = PAGE_LINK.exec(href);
  return m ? { documentId: decodeURIComponent(m[1]), page: Math.max(1, Number(m[2] ?? 1)) } : null;
}

async function save(path: string, fallback: string): Promise<string | null> {
  const result = await downloadReport(path, fallback);
  if (!result.ok) {
    return result.failure.kind === "network" ? "The file could not be fetched: the app did not answer. Try again."
      : result.failure.kind === "unauthenticated" ? "You are signed out. Sign in, then open the file again."
      : result.failure.kind === "server" ? "The file could not be made. Try again."
      : "This file cannot be opened: it is not there any more, or you may not read it.";
  }
  const url = URL.createObjectURL(result.blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = result.filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return null;
}

interface Marked { loading: boolean; url: string | null; located: boolean | null; page: number; note: string | null }

/** The cited page with its quote outlined by the server. No quote, or no answer: `url` stays null and the plain page is shown. */
function useMarkedPage(documentId: string, page: number, quote: string | undefined): Marked {
  const [marked, setMarked] = useState<Marked>({ loading: Boolean(quote), url: null, located: null, page, note: null });
  useEffect(() => {
    if (!quote) return;
    let live = true;
    let made: string | null = null;
    void import("../api/evidencePage").then((m) => m.fetchEvidencePage({ documentId, page, quote })).then((a) => {
      if (live) { made = a.url; setMarked({ loading: false, url: a.url, located: a.located, page: a.page ?? page, note: a.note ?? null }); }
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
  const onMarked = page === marked.page && (marked.loading || marked.url !== null);
  const plain = usePageImage(onMarked ? null : api.pageImageUrl(open.documentId, page));
  const image = onMarked ? { src: marked.url, loading: marked.loading, failed: false, answerLocated: marked.located } : plain;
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
      {image.failed && <p role="alert" className="mb-3 text-sm text-warn-500">Page {page} cannot be shown here. Use Download the file.</p>}
      {onMarked && marked.note && <p className="mb-3 text-sm text-slateish-300">{marked.note}</p>}
      <DrawingViewer image={image} page={page} serverBoxed={onMarked ? marked.located : null} alt={`Page ${page} of ${open.name}`} />
    </FullscreenDialog>
  );
}

export function AppFileLinks() {
  const [open, setOpen] = useState<OpenPage | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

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
      else void save(href.slice(BASE.length), link.getAttribute("download") || name || "file").then(setProblem);
    };
    document.addEventListener("click", onClick);
    document.addEventListener("auxclick", onClick);
    return () => { document.removeEventListener("click", onClick); document.removeEventListener("auxclick", onClick); };
  }, []);

  return (
    <>
      {open && <PageDialog key={`${open.documentId}-${open.page}`} open={open} problem={problem} onClose={() => { setOpen(null); setProblem(null); }}
        onSave={() => void save(`/documents/${encodeURIComponent(open.documentId)}/original?download=true`, open.name).then(setProblem)} />}
      {problem && !open && <div role="alert" className="fixed bottom-4 left-1/2 z-50 max-w-xl -translate-x-1/2">
        <Notice tone="warn">{problem} <Button size="sm" onClick={() => setProblem(null)}>Close</Button></Notice>
      </div>}
    </>
  );
}
