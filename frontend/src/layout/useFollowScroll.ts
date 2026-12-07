/**
 * Scroll behaviour of the Chat thread while an answer streams in.
 *
 * The reader's position is kept: new content pulls the thread down only while the reader is within FOLLOW_THRESHOLD_PX of the
 * bottom. Scrolled up, the thread stays still and a "Jump to latest" button appears. Growth that is not a new message (a chart that
 * finishes drawing, an image) is followed the same way through a ResizeObserver, so the layout does not jump.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { isNearBottom } from "./layoutPrefs";

export function useFollowScroll(changeKey: unknown, forceFollow: boolean, conversationKey: unknown = null) {
  const scroller = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const [away, setAway] = useState(false);

  const toBottom = useCallback(() => {
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [scroller]);

  // The reader's own upward gesture ends following at once, before the scroll event, so a streamed chunk cannot snap them back down.
  const touchY = useRef<number | null>(null);
  const leave = useCallback(() => { following.current = false; }, []);
  const onWheel = useCallback((e: { deltaY: number }) => { if (e.deltaY < 0) leave(); }, [leave]);
  const onTouchStart = useCallback((e: { touches: ArrayLike<{ clientY: number }> }) => { touchY.current = e.touches[0]?.clientY ?? null; }, []);
  const onTouchMove = useCallback((e: { touches: ArrayLike<{ clientY: number }> }) => {
    const y = e.touches[0]?.clientY;
    if (touchY.current !== null && y !== undefined && y > touchY.current + 4) leave();   // finger moving down = content moving up
    touchY.current = y ?? null;
  }, [leave]);

  const onScroll = useCallback(() => {
    const el = scroller.current;
    if (!el) return;
    const near = isNearBottom(el);
    following.current = near;
    setAway(!near);
  }, [scroller]);

  // A new question (or a switch of conversation) starts at the bottom again.
  useEffect(() => {
    if (forceFollow) { following.current = true; setAway(false); toBottom(); }
  }, [forceFollow, toBottom]);

  // Opening or switching a conversation starts at the bottom.
  useEffect(() => { following.current = true; setAway(false); toBottom(); }, [conversationKey, toBottom]);

  useEffect(() => {
    if (following.current) toBottom();
    else setAway(true);
  }, [changeKey, toBottom]);

  useEffect(() => {
    const inner = content.current;
    if (!inner || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => { if (following.current) toBottom(); });
    ro.observe(inner);
    return () => ro.disconnect();
  }, [content, toBottom]);

  const jump = useCallback(() => {
    following.current = true;
    setAway(false);
    toBottom();
  }, [toBottom]);

  return { scroller, content, onScroll, onWheel, onTouchStart, onTouchMove, away, jump };
}
