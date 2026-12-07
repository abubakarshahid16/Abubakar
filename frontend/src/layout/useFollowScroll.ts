/**
 * Scroll behaviour of the Chat thread while an answer streams in.
 *
 * The reader's position is kept: new content pulls the thread down only while the reader is within FOLLOW_THRESHOLD_PX of the
 * bottom. Scrolled up, the thread stays still and a "Jump to latest" button appears. Growth that is not a new message (a chart that
 * finishes drawing, an image) is followed the same way through a ResizeObserver, so the layout does not jump.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { isNearBottom } from "./layoutPrefs";

export function useFollowScroll(changeKey: unknown, forceFollow: boolean) {
  const scroller = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const [away, setAway] = useState(false);

  const toBottom = useCallback(() => {
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [scroller]);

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

  return { scroller, content, onScroll, away, jump };
}
