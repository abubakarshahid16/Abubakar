/**
 * THE EVIDENCE OF THE READING (owner, 1 Dec 2026; the review page's evidence viewer). One page at a time, side by side: the
 * original page, the text as it was read with the way it was read, the tables found, and every picture, equation, text box and
 * note on the page with what was read from it, how, and what was not understood. Nothing here is a claim of its own: each line
 * is what the server stored. A picture's reading is an AI's words about the picture, and says so.
 */
import { useEffect, useState } from "react";

import { documentsApi } from "../../../api/client";
import { documentReading, type DocumentReading, type PartRead } from "../../../api/documents";
import { LinkButton } from "../../kit/Kit";
import { useAuthedImage } from "../../useAuthedImage";
import { ZoomablePage } from "../sheet/ZoomablePage";

const NAMES: Record<string, string> = { picture: "Picture", equation: "Equation", footnote: "Footnote", endnote: "Endnote", page_picture: "Page picture" };
const nameOf = (p: PartRead) => `${NAMES[p.kind] ?? "Part"} ${p.number}`;

/** A server answer of another shape (an older server, an error page) is "could not be loaded", never a crash. */
function shaped(x: unknown): x is DocumentReading {
  const r = x as DocumentReading | null;
  return !!r && Array.isArray(r.pages) && Array.isArray(r.parts_with_no_page) && typeof r.total_pages === "number";
}

function PartLine({ part }: { part: PartRead }) {
  const read = part.state === "read" && part.text.trim() !== "";
  return (
    <li data-testid="reading-part" className="space-y-1">
      <p className="font-semibold text-slateish-100">{nameOf(part)}: {read ? part.method : "not read"}</p>
      {read
        ? <pre className="whitespace-pre-wrap break-words text-xs text-slateish-200">{part.text}</pre>
        : <p className="text-xs text-slateish-300">{part.reason || "No reading came back for it."} Nothing in this review says what it shows.</p>}
    </li>
  );
}

function OriginalPage({ documentId, page }: { documentId: string; page: number }) {
  const image = useAuthedImage(documentsApi.pageImageUrl(documentId, page));
  if (image.loading) return <ZoomablePage src={null} alt={`Page ${page} of the paper`} status={`Loading page ${page}…`} />;
  if (image.failed || !image.src) {
    return <p data-testid="reading-no-image" className="text-xs text-slateish-300">This file has no picture of page {page} to show (a Word file has no printed pages). The text beside it is what was read.</p>;
  }
  return <ZoomablePage src={image.src} alt={`Page ${page} of the paper`} />;
}

export function ReadingEvidence({ documentId }: { documentId: string }) {
  const [page, setPage] = useState(1);
  const [data, setData] = useState<DocumentReading | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "failed">("loading");
  useEffect(() => {
    let live = true;
    setState("loading");
    documentReading(documentId, page).then((got) => {
      if (!live) return;
      if (got.ok && shaped(got.data)) { setData(got.data); setState("ready"); } else setState("failed");
    }).catch(() => { if (live) setState("failed"); });
    return () => { live = false; };
  }, [documentId, page]);

  if (state === "failed") return <p role="alert" data-testid="reading-failed">How this paper was read could not be loaded from this screen.</p>;
  if (!data) return <p data-testid="reading-loading">Loading how the paper was read…</p>;
  const total = data.total_pages;
  const one = data.pages[0];
  const counts = Object.entries(data.part_counts).map(([kind, by]) => {
    const all = Object.values(by).reduce((a, b) => a + b, 0);
    return `${(NAMES[kind] ?? "Part").toLowerCase()}s: ${by.read ?? 0} of ${all} read`;
  });
  return (
    <div data-testid="reading-evidence" className="space-y-3">
      <p className="text-xs text-slateish-300">
        {counts.length > 0 ? `In this paper, ${counts.join("; ")}.` : "No picture, equation or note of this paper has a stored reading."}
      </p>
      <div className="flex items-center gap-3 text-sm">
        <LinkButton onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page <= 1}>Previous page</LinkButton>
        <span data-testid="reading-page">Page {page} of {total}</span>
        <LinkButton onClick={() => setPage((p) => Math.min(total, p + 1))} disabled={page >= total}>Next page</LinkButton>
      </div>
      {one ? (
        <div className="grid gap-4 md:grid-cols-2">
          <div><p className="mb-1 font-semibold text-slateish-100">The original page</p><OriginalPage documentId={documentId} page={one.page} /></div>
          <div className="space-y-3">
            <div>
              <p className="font-semibold text-slateish-100">The text as it was read</p>
              <p data-testid="reading-method" className="text-xs text-slateish-300">How: {one.method}. {one.characters.toLocaleString("en-US")} characters; {one.tables === 1 ? "1 table" : `${one.tables} tables`} found{one.mostly_equations ? "; this page is mostly equations" : ""}.</p>
              <pre data-testid="reading-text" className="max-h-80 overflow-auto whitespace-pre-wrap break-words text-xs text-slateish-200">{one.text || "No text was read from this page."}</pre>
            </div>
            <div>
              <p className="font-semibold text-slateish-100">Pictures, equations and notes on this page</p>
              {one.parts.length > 0
                ? <ul className="space-y-2">{one.parts.map((p) => <PartLine key={`${p.kind}-${p.number}`} part={p} />)}</ul>
                : <p className="text-xs text-slateish-300">None is stored for this page.</p>}
            </div>
          </div>
        </div>
      ) : <p>This paper has no page {page}.</p>}
      {data.parts_with_no_page.length > 0 && (
        <div data-testid="reading-no-page">
          <p className="font-semibold text-slateish-100">Read, but its page was not found</p>
          <ul className="space-y-2">{data.parts_with_no_page.map((p) => <PartLine key={`${p.kind}-${p.number}`} part={p} />)}</ul>
        </div>
      )}
    </div>
  );
}
