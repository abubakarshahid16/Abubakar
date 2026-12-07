/**
 * A full-viewport workspace for one visual block (chart, diagram, table, Gantt). The block is rendered by the caller (the existing
 * block component); this only frames it: Esc closes, Tab stays inside, focus returns to the button that opened it.
 */
import { Button } from "../kit/Kit";
import { VisualFitContext, type VisualFit } from "./visual/fit";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

const FOCUSABLE = 'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])';

export function FullscreenDialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const [fit, setFit] = useState<VisualFit>(null);
  const opener = useRef<Element | null>(typeof document === "undefined" ? null : document.activeElement);

  useEffect(() => {
    const back = opener.current as HTMLElement | null;
    box.current?.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    // the page behind is inert and hidden from screen readers while the workspace is open
    const others = Array.from(document.body.children).filter((n) => n !== box.current && !n.hasAttribute("inert")) as HTMLElement[];
    const before = others.map((n) => n.getAttribute("aria-hidden"));
    others.forEach((n) => { n.setAttribute("inert", ""); n.setAttribute("aria-hidden", "true"); });
    return () => {
      others.forEach((n, i) => { n.removeAttribute("inert"); if (before[i] === null) n.removeAttribute("aria-hidden"); else n.setAttribute("aria-hidden", before[i]!); });
      back?.focus?.();
    };
  }, []);

  // The room the block may fill: the dialog's body less its padding and the block's own frame. A block that lays itself out at a fixed
  // width (Gantt, timeline) reads it through VisualFitContext.
  useEffect(() => {
    const el = body.current;
    if (!el) return;
    const measure = () => setFit(el.clientWidth > 0 && el.clientHeight > 0 ? { width: el.clientWidth - 72, height: el.clientHeight - 32 } : null);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") { e.stopPropagation(); onClose(); return; }
    if (e.key !== "Tab") return;
    const items = Array.from(box.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? []).filter((n) => !n.hasAttribute("disabled"));
    if (items.length === 0) return;
    const first = items[0];
    const last = items[items.length - 1];
    const active = document.activeElement;
    if (e.shiftKey && (active === first || !box.current?.contains(active))) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && (active === last || !box.current?.contains(active))) { e.preventDefault(); first.focus(); }
  };

  return createPortal(
    <div
      ref={box}
      role="dialog"
      aria-modal="true"
      aria-label={title}
      data-testid="fullscreen-dialog"
      onKeyDown={onKeyDown}
      className="fixed inset-0 z-50 flex h-dvh w-screen flex-col bg-ink-900"
    >
      <div className="flex shrink-0 items-center justify-between gap-3 border-b border-ink-700 px-4 py-2">
        <h2 className="min-w-0 truncate text-sm font-semibold text-slateish-100">{title}</h2>
        <Button size="sm" data-autofocus onClick={onClose}>Close (Esc)</Button>
      </div>
      {/* the block is drawn at the dialog's size: its pictures scale to the full width (and the window's height); see .fullscreen-block */}
      <div ref={body} className="fullscreen-block min-h-0 flex-1 overflow-auto p-4"><VisualFitContext.Provider value={fit}>{children}</VisualFitContext.Provider></div>
    </div>,
    document.body,
  );
}
