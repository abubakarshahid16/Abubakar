/**
 * W17: the page viewer of the live review centre. A list of page thumbnails (only the visible rows are drawn, and only they load a
 * picture) beside the original page: fit, zoom, pan by dragging, full screen, and a panel that resizes. Under the page, what the
 * library STORED for it: the text as read (text extraction) and, apart from it, the readings of pictures, equations and notes on the
 * page (an AI reading is labelled "to be checked"). Nothing is read or worked out here: the page's state is the server's.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { api, documentReading, type DocumentReading, type LiveFinding, type LivePage } from "../../../api/client";
import { Button, StatusChip } from "../../kit/Kit";
import { useAuthedImage } from "../../useAuthedImage";
import { PAGE_STATE_WHY, PAGE_STATE_WORDS } from "./liveWords";

/** How long the thumbnail list must stand still before its pictures are asked for. */
export const THUMB_SETTLE_MS = 250;
const ROW = 64;
const WINDOW = 420;
const RAIL_MIN = 128;
const RAIL_MAX = 360;
const ZOOMS = [0.5, 0.75, 1, 1.5, 2, 3] as const;

/** The pages to draw for a scroll position: the rows in view and a few around them. */
export function visibleRange(top: number, total: number, rowHeight = ROW, windowHeight = WINDOW): [number, number] {
  const first = Math.max(0, Math.floor(top / rowHeight) - 2);
  return [first, Math.min(total, first + Math.ceil(windowHeight / rowHeight) + 5)];
}

/** `load` is false while the list is scrolling fast: a picture is asked for only once the list has settled (page renders queue behind
 *  the server's PDF lock, so a fast scroll would otherwise queue a render per row it passed). */
function Thumb({ docId, page, load }: { docId: string; page: number; load: boolean }) {
  const img = useAuthedImage(load ? `${api.pageImageUrl(docId, page)}?dpi=50` : null);
  return img.src
    ? <img src={img.src} alt="" className="h-12 w-9 shrink-0 rounded-sm border border-ink-600 object-cover object-top" />
    : <span aria-hidden="true" className="h-12 w-9 shrink-0 rounded-sm border border-ink-600" />;
}

function ThumbRail({ docId, pages, selected, onSelect }: { docId: string; pages: LivePage[]; selected: number | null; onSelect: (page: number) => void }) {
  const [top, setTop] = useState(0);
  const [settled, setSettled] = useState(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  const [from, to] = visibleRange(top, pages.length);
  const [sFrom, sTo] = visibleRange(settled, pages.length);
  return (
    <div data-testid="live-thumbs" className="overflow-y-auto" style={{ height: WINDOW }} onScroll={(e) => {
      const at = e.currentTarget.scrollTop;
      setTop(at);
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => setSettled(at), THUMB_SETTLE_MS);
    }}>
      <ul style={{ height: pages.length * ROW, position: "relative" }} aria-label="Pages">
        {pages.slice(from, to).map((p, i) => (
          <li key={p.page} style={{ position: "absolute", top: (from + i) * ROW, height: ROW, left: 0, right: 0 }}>
            <button
              type="button" data-testid="live-thumb" data-page={p.page} data-state={p.state}
              aria-current={selected === p.page ? "page" : undefined} aria-label={`Page ${p.page}: ${PAGE_STATE_WORDS[p.state]}`}
              onClick={() => onSelect(p.page)}
              className={`kit-row-btn${selected === p.page ? " kit-row-btn--selected" : ""} flex h-full w-full items-center gap-2 text-left text-xs`}
            >
              <Thumb docId={docId} page={p.page} load={from + i >= sFrom && from + i < sTo} />
              <span className="min-w-0">
                <span className="block font-medium text-slateish-100">Page {p.page}</span>
                <span className="block truncate text-slateish-300">{PAGE_STATE_WORDS[p.state]}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function StoredReading({ docId, page }: { docId: string; page: number }) {
  const [data, setData] = useState<DocumentReading | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    setData(null); setFailed(false);
    documentReading(docId, page).then((r) => { if (!live) return; if (r.ok) setData(r.data); else setFailed(true); }).catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [docId, page]);
  if (failed) return <p className="text-sm text-slateish-300" data-testid="live-reading-failed">The stored reading of this page could not be loaded.</p>;
  if (!data) return <p className="text-sm text-slateish-300">Loading the stored reading…</p>;
  const one = data.pages.find((p) => p.page === page);
  if (!one) return <p className="text-sm text-slateish-300">No reading is stored for this page.</p>;
  return (
    <div className="space-y-3 text-sm" data-testid="live-reading">
      <section aria-label="Text extraction">
        <h3 className="font-semibold text-slateish-100">Text extraction</h3>
        <p className="text-xs text-slateish-300">
          {one.characters > 0 ? `Read by: ${one.method}. ${one.characters} characters stored.` : "No text is stored for this page."}
        </p>
        {one.text && <pre data-testid="live-text" className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap text-xs text-slateish-200">{one.text}</pre>}
      </section>
      <section aria-label="Picture reading">
        <h3 className="font-semibold text-slateish-100">Pictures, equations and notes on this page</h3>
        {one.parts.length === 0
          ? <p className="text-xs text-slateish-300">No reading of a picture is stored for this page.</p>
          : (
            <ul className="space-y-2">
              {one.parts.map((part) => (
                <li key={`${part.kind}-${part.number}`} data-testid="live-part">
                  <p className="text-xs text-slateish-300">{part.kind} {part.number} · {part.state} · read by {part.method} · AI reading, to be checked</p>
                  {part.text && <p className="max-h-32 overflow-auto whitespace-pre-wrap text-xs text-slateish-200">{part.text}</p>}
                  {part.reason && <p className="text-xs text-slateish-400">{part.reason}</p>}
                </li>
              ))}
            </ul>
          )}
      </section>
    </div>
  );
}

function PagePreview({ docId, page }: { docId: string; page: number }) {
  const [zoom, setZoom] = useState<number>(1);
  const [fit, setFit] = useState(true);
  const box = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number; left: number; top: number } | null>(null);
  const img = useAuthedImage(`${api.pageImageUrl(docId, page)}?dpi=${zoom > 1.5 ? 200 : 150}`);
  useEffect(() => { setFit(true); setZoom(1); }, [page]);
  const step = (dir: 1 | -1) => {
    const at = ZOOMS.findIndex((z) => z >= zoom);
    setFit(false);
    setZoom(ZOOMS[Math.min(ZOOMS.length - 1, Math.max(0, (at < 0 ? ZOOMS.length - 1 : at) + dir))]);
  };
  const full = () => { void box.current?.requestFullscreen?.(); };
  return (
    <div className="space-y-2" data-testid="live-preview">
      <div className="flex flex-wrap items-center gap-2" role="toolbar" aria-label="Page view">
        <Button size="sm" variant="secondary" onClick={() => step(-1)} aria-label="Zoom out">−</Button>
        <Button size="sm" variant="secondary" onClick={() => step(1)} aria-label="Zoom in">+</Button>
        <Button size="sm" variant="secondary" onClick={() => { setFit(true); setZoom(1); }} aria-pressed={fit}>Fit</Button>
        <Button size="sm" variant="secondary" onClick={full}>Full screen</Button>
        <span className="text-xs text-slateish-300" data-testid="live-zoom">{fit ? "Fit to width" : `${Math.round(zoom * 100)}%`}</span>
      </div>
      <div
        ref={box} data-testid="live-page-box" tabIndex={0} aria-label={`Page ${page}, original`}
        className="max-h-[70vh] overflow-auto rounded-[var(--radius-sm)] border border-ink-600"
        onPointerDown={(e) => { const el = box.current; if (el) { drag.current = { x: e.clientX, y: e.clientY, left: el.scrollLeft, top: el.scrollTop }; } }}
        onPointerMove={(e) => { const d = drag.current; const el = box.current; if (d && el && e.buttons === 1) { el.scrollLeft = d.left - (e.clientX - d.x); el.scrollTop = d.top - (e.clientY - d.y); } }}
        onPointerUp={() => { drag.current = null; }}
        onPointerLeave={() => { drag.current = null; }}
      >
        {img.src
          ? <img src={img.src} alt={`Page ${page} as uploaded`} draggable={false} className={fit ? "mx-auto block h-auto max-w-full" : "block max-w-none"} style={fit ? undefined : { width: `${zoom * 100}%` }} />
          : <p className="p-4 text-sm text-slateish-300">{img.failed ? "The page could not be drawn." : "Drawing the page…"}</p>}
      </div>
    </div>
  );
}

export function PageViewer({ docId, title, pages, selected, onSelect, findingsOn }: {
  docId: string; title: string | null; pages: LivePage[]; selected: number | null; onSelect: (page: number) => void;
  findingsOn: LiveFinding[];
}) {
  const [rail, setRail] = useState(176);
  const startX = useRef<number | null>(null);
  const move = useCallback((e: PointerEvent) => {
    if (startX.current === null) return;
    setRail((r) => Math.min(RAIL_MAX, Math.max(RAIL_MIN, r + (e.clientX - (startX.current ?? e.clientX)))));
    startX.current = e.clientX;
  }, []);
  const up = useCallback(() => { startX.current = null; window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); }, [move]);
  useEffect(() => up, [up]);
  const current = pages.find((p) => p.page === selected) ?? null;
  const [narrow, setNarrow] = useState(() => typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia("(max-width: 639px)").matches);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(max-width: 639px)");
    const on = () => setNarrow(mq.matches);
    mq.addEventListener?.("change", on);
    return () => mq.removeEventListener?.("change", on);
  }, []);
  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:gap-0" data-testid="live-viewer">
      <div style={{ width: narrow ? "100%" : rail }} className="shrink-0" data-testid="live-rail">
        <p className="mb-1 truncate text-xs text-slateish-300" title={title ?? undefined}>{title ?? "The paper"}</p>
        <ThumbRail docId={docId} pages={pages} selected={selected} onSelect={onSelect} />
      </div>
      <div
        role="separator" aria-orientation="vertical" aria-label="Resize the page list" tabIndex={0}
        aria-valuenow={rail} aria-valuemin={RAIL_MIN} aria-valuemax={RAIL_MAX} data-testid="live-resize"
        className="mx-2 hidden w-1 shrink-0 cursor-col-resize sm:block rounded bg-ink-600 hover:bg-ink-500"
        onPointerDown={(e) => { startX.current = e.clientX; window.addEventListener("pointermove", move); window.addEventListener("pointerup", up); }}
        onKeyDown={(e) => {
          if (e.key === "ArrowLeft") setRail((r) => Math.max(RAIL_MIN, r - 16));
          if (e.key === "ArrowRight") setRail((r) => Math.min(RAIL_MAX, r + 16));
        }}
      />
      <div className="min-w-0 flex-1 space-y-3">
        {current === null ? (
          <p className="text-sm text-slateish-300" data-testid="live-pick">Choose a page to see the original and what was stored for it.</p>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="font-semibold text-slateish-100">Page {current.page}</h3>
              <StatusChip word={PAGE_STATE_WORDS[current.state]} why={PAGE_STATE_WHY[current.state]} testId="live-page-state" />
              {current.text_by && <span className="text-xs text-slateish-300">text: {current.text_by}</span>}
              {current.picture_read && <span className="text-xs text-slateish-300">picture reading stored</span>}
            </div>
            {current.why && <p className="text-xs text-slateish-300" data-testid="live-page-why">{current.why}</p>}
            <PagePreview docId={docId} page={current.page} />
            {findingsOn.length > 0 && (
              <ul className="space-y-1 text-sm" data-testid="live-page-findings" aria-label={`Findings on page ${current.page}`}>
                {findingsOn.map((f, i) => (
                  <li key={`${f.n}-${i}`} className="text-slateish-200">
                    {f.title || "Finding"}{f.clause ? ` · ${f.standard} ${f.clause}` : ""}
                  </li>
                ))}
              </ul>
            )}
            <StoredReading docId={docId} page={current.page} />
          </>
        )}
      </div>
    </div>
  );
}
