/**
 * Small, tested pieces of the Chat layout: remembered preferences (sidebar open/closed and width) and the scroll-follow rule.
 * Preferences live in localStorage; a browser that refuses storage still works for the session (memory only).
 */
import { useCallback, useEffect, useState } from "react";

export const SIDEBAR_OPEN_KEY = "rag-chat-sidebar-open";
export const SIDEBAR_WIDTH_KEY = "rag-chat-sidebar-width";
export const SIDEBAR_MIN = 200;
export const SIDEBAR_MAX = 480;
export const SIDEBAR_DEFAULT = 288;
/** Auto-follow new content only while the reader is within this many px of the bottom. */
export const FOLLOW_THRESHOLD_PX = 80;

export function clampWidth(n: number): number {
  if (!Number.isFinite(n)) return SIDEBAR_DEFAULT;
  return Math.min(SIDEBAR_MAX, Math.max(SIDEBAR_MIN, Math.round(n)));
}

function read(key: string): string | null {
  try { return localStorage.getItem(key); } catch { return null; }
}
function write(key: string, value: string) {
  try { localStorage.setItem(key, value); } catch { /* memory-only fallback */ }
}

/** True when the scroller is within `threshold` px of its bottom (the reader is "following"). */
export function isNearBottom(el: { scrollHeight: number; scrollTop: number; clientHeight: number }, threshold = FOLLOW_THRESHOLD_PX): boolean {
  return el.scrollHeight - el.scrollTop - el.clientHeight <= threshold;
}

export function useSidebarLayout() {
  const [open, setOpenState] = useState<boolean>(() => read(SIDEBAR_OPEN_KEY) !== "false");
  const [width, setWidthState] = useState<number>(() => {
    const raw = read(SIDEBAR_WIDTH_KEY);
    return raw === null ? SIDEBAR_DEFAULT : clampWidth(Number(raw));
  });
  useEffect(() => { write(SIDEBAR_OPEN_KEY, open ? "true" : "false"); }, [open]);
  useEffect(() => { write(SIDEBAR_WIDTH_KEY, String(width)); }, [width]);
  const setOpen = useCallback((o: boolean) => setOpenState(o), []);
  const setWidth = useCallback((w: number) => setWidthState(clampWidth(w)), []);
  return { open, setOpen, width, setWidth };
}
