/**
 * Page image viewer.
 *
 * Extraction loses equation operators and flattens table column pairing.
 * Neither is fixable in text mode, so the durable answer is to show the real
 * page. This is how a citation is verified against the source.
 */
import { useCallback, useEffect, useState } from "react";

import { api } from "../api/client";
import type { ApiError, DocumentRecord, PageRecord } from "../types/api";
import { Drawer } from "./Drawer";
import { DisconnectedState, ErrorState, Spinner } from "./states";
import { useAuthedImage } from "./useAuthedImage";
import { NEW_LOOK } from "../look";

const PAGE_SIZE = 100;
const ZOOMS = [0.5, 0.75, 1, 1.5, 2] as const;

export function PageImageViewer({
  doc,
  onClose,
  initialPage,
}: {
  doc: DocumentRecord;
  onClose: () => void;
  /** Open AT this page - how a citation resolves to the page it cites.
   *
   *  Without it the viewer always opened at page 1, so following a citation to
   *  page 214 of a specification landed the reader on the cover sheet and left
   *  them to find it. A citation that does not open its own page is not a
   *  citation; it is a filename.
   *
   *  Clamped to 1 rather than trusted: a stale or malformed citation must not
   *  render a blank viewer at page 0. */
  initialPage?: number;
}) {
  const [pages, setPages] = useState<PageRecord[]>([]);
  const [selected, setSelected] = useState(Math.max(1, initialPage ?? 1));
  const [zoom, setZoom] = useState<number>(1);
  const image = useAuthedImage(api.pageImageUrl(doc.id, selected));
  const [state, setState] = useState<
    { s: "loading" } | { s: "error"; error: ApiError; disconnected: boolean } | { s: "ready" }
  >({ s: "loading" });

  // Follow a LATER citation to a different page while the viewer is already
  // open. Without this, opening a second citation into a viewer that is
  // already mounted leaves the reader on the first citation's page - the same
  // defect as opening at page 1, just harder to notice.
  useEffect(() => {
    if (initialPage != null) setSelected(Math.max(1, initialPage));
  }, [initialPage]);

  const load = useCallback(async () => {
    setState({ s: "loading" });
    const r = await api.pages(doc.id, { limit: PAGE_SIZE, offset: 0 });
    if (r.ok) {
      setPages(r.data.pages);
      setState({ s: "ready" });
    } else {
      setState({ s: "error", error: r.error, disconnected: r.disconnected });
    }
  }, [doc.id]);

  useEffect(() => {
    void load();
  }, [load]);

  const current = pages.find((p) => p.page_no === selected);
  const total = doc.page_count ?? pages.length;

  return (
    <Drawer
      title={`Pages — ${doc.filename}`}
      subtitle="The page as a picture, to check a quote against it"
      onClose={onClose}
    >
      {state.s === "loading" && <Spinner label="Loading pages" />}
      {state.s === "error" &&
        (state.disconnected ? (
          <DisconnectedState onRetry={load} />
        ) : (
          <ErrorState error={state.error} onRetry={load} />
        ))}

      {state.s === "ready" && (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-3">
            <label className="text-xs text-slateish-400">
              Page{" "}
              <input
                type="number"
                min={1}
                max={total}
                value={selected}
                onChange={(e) => {
                  const n = Number(e.target.value);
                  if (Number.isFinite(n)) setSelected(Math.min(Math.max(1, n), total || 1));
                }}
                className="ms-1 w-20 rounded border border-ink-600 bg-ink-850 px-2 py-1 font-mono text-slateish-200"
              />
              <span className="ms-1">of {total}</span>
            </label>

            <div className="flex gap-1">
              <button
                type="button"
                disabled={selected <= 1}
                onClick={() => setSelected((n) => Math.max(1, n - 1))}
                className="rounded border border-ink-600 px-3 py-1 text-xs text-slateish-300 disabled:opacity-40 hover:bg-ink-700"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={selected >= total}
                onClick={() => setSelected((n) => Math.min(total, n + 1))}
                className="rounded border border-ink-600 px-3 py-1 text-xs text-slateish-300 disabled:opacity-40 hover:bg-ink-700"
              >
                Next
              </button>
            </div>

            <div role="group" aria-label="Zoom" className="ms-auto flex gap-1">
              {ZOOMS.map((z) => (
                <button
                  key={z}
                  type="button"
                  aria-pressed={zoom === z}
                  onClick={() => setZoom(z)}
                  className={[
                    "rounded border px-2 py-1 text-xs",
                    zoom === z
                      ? "border-signal-500/60 bg-signal-500/15 text-signal-400"
                      : "border-ink-600 text-slateish-300 hover:bg-ink-700",
                  ].join(" ")}
                >
                  {z * 100}%
                </button>
              ))}
            </div>
          </div>

          {doc.part_of && (
            // WP008: where this page sits in the combined file this document was split from
            <p className="mb-2 text-xs text-slateish-400" data-testid="merged-page">
              This is page {(doc.part_of.first_page + selected - 1).toLocaleString("en-GB")} of the combined file{" "}
              {doc.part_of.parent_filename}.
            </p>
          )}
          {current && (
            <p className="mb-2 flex flex-wrap gap-2 text-xs">
              <span className="text-slateish-400">{current.char_count} characters of text read</span>
              {current.needs_ocr && (
                <span className="rounded bg-warn-500/15 px-2 py-0.5 text-warn-500">
                  scanned — no extractable text
                </span>
              )}
              {current.equation_heavy && (
                <span className="rounded bg-info-500/15 px-2 py-0.5 text-info-500">
                  {NEW_LOOK ? "mostly equations: read them on the page picture" : "mostly equations: the maths could not be read as text"}
                </span>
              )}
            </p>
          )}

          <div className="overflow-auto rounded border border-ink-700 bg-ink-950 p-3">
            {image.loading && <Spinner label={`Rendering page ${selected}`} />}
            {image.failed && (
              <p className="text-xs text-warn-500">
                The page image could not be rendered. The extracted text above is
                what the system searched and cited.
              </p>
            )}
            {image.src && (
              <img
                key={`${doc.id}-${selected}`}
                src={image.src}
                alt={`Page ${selected} of ${doc.filename}`}
                style={{ width: `${zoom * 100}%` }}
                className="mx-auto block max-w-none rounded bg-white"
              />
            )}
          </div>
        </>
      )}
    </Drawer>
  );
}
