/** Pure zoom and pan arithmetic for the drawing viewer. Scale 1 is "fit width"; the page is never smaller than that. */

export const MIN_SCALE = 1;
export const MAX_SCALE = 8;
export const STEP = 1.25;

export interface View { scale: number; x: number; y: number }
export const FIT: View = { scale: 1, x: 0, y: 0 };

export const clampScale = (s: number): number => (Number.isFinite(s) ? Math.min(MAX_SCALE, Math.max(MIN_SCALE, s)) : 1);

/** Keep the page inside the frame: no pan past an edge, and a page smaller than the frame sits at the start. Sizes are the
 *  frame's and the page's at scale 1; a size of 0 (not measured yet) leaves the position as it is. */
export function clampPan(v: View, frame: { w: number; h: number }, page: { w: number; h: number }): View {
  if (!frame.w || !frame.h || !page.w || !page.h) return v;
  const lim = (frameSize: number, pageSize: number, pos: number) => {
    const total = pageSize * v.scale;
    return total <= frameSize ? 0 : Math.min(0, Math.max(frameSize - total, pos));
  };
  return { scale: v.scale, x: lim(frame.w, page.w, v.x), y: lim(frame.h, page.h, v.y) };
}

/** Zoom by `factor` keeping the point under (cx, cy), in the frame's own pixels, where it is. */
export function zoomAt(v: View, factor: number, cx: number, cy: number): View {
  const scale = clampScale(v.scale * factor);
  const k = scale / v.scale;
  return { scale, x: cx - (cx - v.x) * k, y: cy - (cy - v.y) * k };
}

export const percent = (v: View): string => `${Math.round(v.scale * 100)}%`;
