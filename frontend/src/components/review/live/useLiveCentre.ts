/**
 * W17: reads the live centre's one route and keeps it fresh while the review works. The state is the SERVER's: a refresh, a
 * navigation or a new login reads it again (nothing is kept locally). A failed read keeps the last good answer and says the
 * connection is lost, with a way to reconnect; an unchanged answer does not re-render (the page stays responsive).
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { liveOf, type LiveCentre } from "../../../api/documents";

export type LiveLoad =
  | { kind: "loading" }
  | { kind: "ready"; data: LiveCentre; connection: "ok" | "lost" }
  | { kind: "none" } // the run has no live record (an older kind of review): the screen shows what it has and says so
  | { kind: "error"; message: string };

export const LIVE_POLL_MS = 3000;

export function useLiveCentre(runId: string, active: boolean): { load: LiveLoad; reconnect: () => void } {
  const [load, setLoad] = useState<LiveLoad>({ kind: "loading" });
  const signature = useRef("");
  const latest = useRef(0);
  const read = useCallback(async () => {
    const mine = ++latest.current;
    let result;
    try { result = await liveOf(runId); } catch { result = null; }
    if (mine !== latest.current) return; // only the newest read may paint
    if (result && result.ok) {
      const sig = JSON.stringify(result.data);
      if (sig === signature.current) {
        setLoad((l) => (l.kind === "ready" && l.connection === "ok" ? l : { kind: "ready", data: result.data, connection: "ok" }));
        return;
      }
      signature.current = sig;
      setLoad({ kind: "ready", data: result.data, connection: "ok" });
      return;
    }
    const notFound = result !== null && !result.ok && result.error.code === "not_found";
    setLoad((l) => {
      if (l.kind === "ready") return l.connection === "lost" ? l : { ...l, connection: "lost" };
      if (notFound) return { kind: "none" };
      return { kind: "error", message: result && !result.ok ? result.error.message : "The live view could not be loaded." };
    });
  }, [runId]);

  useEffect(() => { signature.current = ""; setLoad({ kind: "loading" }); void read(); }, [read]);
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => { if (typeof document === "undefined" || !document.hidden) void read(); }, LIVE_POLL_MS);
    return () => clearInterval(timer);
  }, [active, read]);
  useEffect(() => () => { latest.current += 1; }, []);
  return { load, reconnect: () => void read() };
}
