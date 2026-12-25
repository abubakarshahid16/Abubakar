/** The room a page really has: `main` without its margins, beside the menu and the assistant's panel. The same measure as `sm:` to `2xl:`
 *  (index.css, `.app-page`), for the few decisions a stylesheet cannot take. */
import { useCallback, useSyncExternalStore } from "react";

const page = () => document.getElementById("main");

/** True where nothing can be measured (a test's window has no widths). */
export function roomAtLeast(px: number): boolean {
  const main = page();
  if (!main?.clientWidth) return true;
  const { paddingLeft, paddingRight } = getComputedStyle(main);
  return main.clientWidth - parseFloat(paddingLeft) - parseFloat(paddingRight) >= px;
}

function onRoom(changed: () => void): () => void {
  const main = page();
  if (!main || typeof ResizeObserver === "undefined") return () => {};
  const watch = new ResizeObserver(changed);
  watch.observe(main);
  return () => watch.disconnect();
}

export function useRoomAtLeast(px: number): boolean {
  return useSyncExternalStore(onRoom, useCallback(() => roomAtLeast(px), [px]));
}
