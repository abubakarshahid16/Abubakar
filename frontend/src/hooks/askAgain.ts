/**
 * Ask again every `ms`, counted from the END of the last answer: a slow answer is waited for, never stacked. Asking on a fixed beat
 * queued a new request every 2 s behind answers that took longer, and the browser sends only six at a time to one server, so opening
 * another query waited 40 s behind them (live, 22 Dec 2026). A hidden tab does not ask (`usePoll`). Returns the stop.
 */
import { tabHidden } from "./usePoll";

/** An answer that never comes (the computer slept, the server stalled) is given up on after this long, so the asking goes on. */
export const GIVE_UP_MS = 60000;

export function askAgain(ask: () => Promise<unknown>, ms: number, now = false): () => void {
  let stopped = false;
  let timer = 0;
  const next = () => { if (!stopped) timer = window.setTimeout(run, ms); };
  const run = () => {
    if (stopped) return;
    if (tabHidden()) { next(); return; }
    let settled = false;
    const done = () => { if (settled) return; settled = true; window.clearTimeout(giveUp); next(); };
    const giveUp = window.setTimeout(done, GIVE_UP_MS);
    void ask().then(done, done);
  };
  if (now) run(); else next();
  return () => { stopped = true; window.clearTimeout(timer); };
}
