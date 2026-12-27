/**
 * WAITING (owner, 27 Dec 2026: loading shapes, and nothing on the page jumps). Until a page or a list is here, grey shapes in about its
 * size stand in its place, with the words that say what is coming. After `LONG_MS` it says that the app is busy and that nothing needs to
 * be pressed: a page that only waits looks broken, and a reload asks a busy app for the same thing again.
 */
import { useEffect, useState } from "react";

import "./kitWaiting.css";

/** When a wait is long enough to say something about it. */
export const LONG_MS = 8000;
export const LONG_WORDS = "This takes longer than usual because the app is busy. It opens by itself, you need not press anything.";

export function Waiting({ label, shape = "rows", rows = 6 }: { /** What is coming: "Loading your papers". */ label: string; shape?: "page" | "rows"; rows?: number }) {
  const [long, setLong] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setLong(true), LONG_MS);
    return () => window.clearTimeout(timer);
  }, []);
  return (
    <div className="kit-waiting">
      <p className="kit-waiting__words" role="status">{label}…{long ? <> {LONG_WORDS}</> : null}</p>
      <div className="kit-waiting__shapes" aria-hidden="true">
        {shape === "page" ? <><div className="kit-waiting__shape kit-waiting__shape--title" /><div className="kit-waiting__shape kit-waiting__shape--band" /></> : null}
        {Array.from({ length: rows }, (_, i) => <div key={i} className="kit-waiting__shape" />)}
      </div>
    </div>
  );
}
