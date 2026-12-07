/**
 * W19 P9-1: the width a drawing really has on the page, so it is drawn at that size (one unit = one pixel) and its words stay
 * readable on a phone instead of shrinking with the picture. Without ResizeObserver (tests, old browsers) the fallback is used.
 */
import { useEffect, useRef, useState } from "react";

export function useWidth<T extends HTMLElement>(fallback: number, min = 300, max = 680) {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width;
      if (w && w > 0) setWidth(Math.round(Math.min(max, Math.max(min, w))));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [min, max]);
  return [ref, width] as const;
}
