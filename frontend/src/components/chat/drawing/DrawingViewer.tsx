/**
 * The drawing viewer: the ACTUAL page picture, which can be zoomed (buttons, wheel, pinch, keys), panned (drag, arrow keys) and
 * fitted to the width, with evidence boxes drawn over it.
 *
 * Where a box comes from, in this order: a box a source gave (`highlights`, any source: the citation, the drawing reader); the
 * server's own box, drawn into the picture when it matched the cited words on the page's text layer (`serverBoxed`); else no
 * box, and it says "location not marked". It never draws a box it was not given and never claims one it does not have.
 *
 * The picture itself is the caller's (fetched through the access-checked page route with the bearer header, one fetch per page:
 * `pageImageCache`). A page the person may not open arrives as `failed` and is never drawn.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { Spinner } from "../../states";
import { type PageImage } from "../pageImageCache";
import { highlightsOnPage, toBox, type PageHighlight } from "./highlights";
import { FIT, STEP, clampPan, clampScale, percent, zoomAt, type View } from "./panZoom";

const BTN = "min-h-0 rounded-[var(--radius-xs)] border border-ink-600 px-2 py-1 text-xs text-slateish-200 hover:border-ink-500 disabled:opacity-40";

export function DrawingViewer({ image, alt, page, highlights, serverBoxed, wholePage = false }: {
  image: PageImage;
  alt: string;
  page: number;
  /** boxes from any source; only those of `page` are drawn */
  highlights?: readonly PageHighlight[];
  /** the picture already carries a box the server drew (true), could not place one (false) or was not asked to (null) */
  serverBoxed?: boolean | null;
  /** show the whole page at once, so an outline low on the page is in sight without moving it (zoom still works) */
  wholePage?: boolean;
}) {
  const [view, setView] = useState<View>(FIT);
  const [natural, setNatural] = useState<{ w: number; h: number } | null>(null);
  const frame = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const pinch = useRef<number | null>(null);
  const drag = useRef<{ x: number; y: number } | null>(null);

  const sizes = useCallback(() => ({
    frame: { w: frame.current?.clientWidth ?? 0, h: frame.current?.clientHeight ?? 0 },
    page: { w: content.current?.offsetWidth ?? 0, h: content.current?.offsetHeight ?? 0 },
  }), []);
  const apply = useCallback((next: View) => {
    const s = sizes();
    setView(clampPan({ ...next, scale: clampScale(next.scale) }, s.frame, s.page));
  }, [sizes]);
  const zoomBy = useCallback((factor: number, at?: { x: number; y: number }) => {
    const s = sizes();
    setView((v) => clampPan(zoomAt(v, factor, at?.x ?? s.frame.w / 2, at?.y ?? s.frame.h / 2), s.frame, s.page));
  }, [sizes]);

  // a new page starts fitted
  useEffect(() => { setView(FIT); setNatural(null); }, [image.src, page]);

  // the wheel needs a listener that may cancel the page scroll, which React's onWheel cannot
  useEffect(() => {
    const el = frame.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      zoomBy(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0025)), { x: e.clientX - r.left, y: e.clientY - r.top });
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [zoomBy, image.src]);

  const distance = () => {
    const [a, b] = [...pointers.current.values()];
    return Math.hypot(a.x - b.x, a.y - b.y);
  };
  const onPointerDown = (e: React.PointerEvent) => {
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
    if (pointers.current.size === 2) pinch.current = distance();
    else drag.current = { x: e.clientX, y: e.clientY };
  };
  const onPointerMove = (e: React.PointerEvent) => {
    if (!pointers.current.has(e.pointerId)) return;
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.current.size === 2 && pinch.current) {
      const d = distance();
      const [a, b] = [...pointers.current.values()];
      const r = frame.current?.getBoundingClientRect();
      zoomBy(d / pinch.current, { x: (a.x + b.x) / 2 - (r?.left ?? 0), y: (a.y + b.y) / 2 - (r?.top ?? 0) });
      pinch.current = d;
    } else if (drag.current && pointers.current.size === 1) {
      const dx = e.clientX - drag.current.x;
      const dy = e.clientY - drag.current.y;
      drag.current = { x: e.clientX, y: e.clientY };
      setView((v) => { const s = sizes(); return clampPan({ ...v, x: v.x + dx, y: v.y + dy }, s.frame, s.page); });
    }
  };
  const onPointerUp = (e: React.PointerEvent) => {
    pointers.current.delete(e.pointerId);
    pinch.current = null;
    drag.current = pointers.current.size === 1 ? [...pointers.current.values()][0] : null;
  };
  const onKeyDown = (e: React.KeyboardEvent) => {
    const move = (dx: number, dy: number) => { e.preventDefault(); apply({ ...view, x: view.x + dx, y: view.y + dy }); };
    if (e.key === "+" || e.key === "=") { e.preventDefault(); zoomBy(STEP); }
    else if (e.key === "-" || e.key === "_") { e.preventDefault(); zoomBy(1 / STEP); }
    else if (e.key === "0") { e.preventDefault(); setView(FIT); }
    else if (e.key === "ArrowLeft") move(60, 0);
    else if (e.key === "ArrowRight") move(-60, 0);
    else if (e.key === "ArrowUp") move(0, 60);
    else if (e.key === "ArrowDown") move(0, -60);
  };

  const marked = highlightsOnPage(highlights, page).map((h) => ({ h, box: toBox(h, natural) })).filter((x) => x.box !== null);
  const located = marked.length > 0 || serverBoxed === true;

  if (image.loading) return <Spinner label={`Rendering page ${page}`} />;
  if (image.failed || !image.src) {
    return (
      <p role="status" className="text-xs text-warn-500" data-testid="drawing-unavailable">
        The page picture could not be shown. It may be a page you cannot open, or it could not be drawn. The source text is what was quoted.
      </p>
    );
  }
  return (
    <div data-testid="drawing-viewer">
      <div role="toolbar" aria-label="Page zoom" className="mb-2 flex flex-wrap items-center gap-1.5">
        <button type="button" className={BTN} aria-pressed={view.scale === 1 && view.x === 0 && view.y === 0} onClick={() => setView(FIT)}>Fit width</button>
        <button type="button" className={BTN} aria-label="Zoom out" disabled={view.scale <= 1} onClick={() => zoomBy(1 / STEP)}>−</button>
        <span data-testid="drawing-zoom" className="min-w-10 text-center text-xs text-slateish-400">{percent(view)}</span>
        <button type="button" className={BTN} aria-label="Zoom in" disabled={view.scale >= 8} onClick={() => zoomBy(STEP)}>+</button>
      </div>
      <div
        ref={frame}
        role="group"
        tabIndex={0}
        aria-label={`${alt}. Plus and minus zoom, arrow keys move, 0 fits the width.`}
        onKeyDown={onKeyDown}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        data-testid="drawing-frame"
        className={`relative ${wholePage ? "h-[calc(100vh-15rem)]" : "h-[min(62vh,40rem)]"} min-h-64 touch-none select-none overflow-hidden rounded-[var(--radius-md)] border border-ink-700 ${view.scale > 1 ? "cursor-grab active:cursor-grabbing" : ""}`}
      >
        <div
          ref={content}
          data-testid="drawing-content"
          data-scale={view.scale}
          style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.scale})`, transformOrigin: "0 0" }}
          className={wholePage ? "relative mx-auto h-full w-fit" : "relative w-full"}
        >
          <img
            src={image.src}
            alt={alt}
            draggable={false}
            onLoad={(e) => setNatural({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
            className={wholePage ? "block h-full w-auto max-w-full object-contain bg-white" : "block h-auto w-full bg-white"}
          />
          {marked.map(({ h, box }, i) => (
            <div
              key={i}
              data-testid="evidence-box"
              title={h.label}
              style={{ backgroundColor: "color-mix(in srgb, var(--color-signal-500) 15%, transparent)", left: `${box!.left * 100}%`, top: `${box!.top * 100}%`, width: `${box!.width * 100}%`, height: `${box!.height * 100}%` }}
              className="pointer-events-none absolute border-2 border-signal-500"
            />
          ))}
        </div>
      </div>
      <p className="mt-1.5 text-xs text-slateish-400" data-testid="drawing-location">
        {marked.length > 0
          ? `Marked on the page: ${marked.map((x) => x.h.label).filter(Boolean).join("; ") || `${marked.length} place${marked.length === 1 ? "" : "s"}`}.`
          : serverBoxed === true
            ? "The words the answer stood on are outlined on the page."
            : located ? "" : "Location not marked: the page is shown, but the place on it could not be found. Read the page itself."}
      </p>
    </div>
  );
}
