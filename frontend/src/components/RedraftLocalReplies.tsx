import { useCallback, useEffect, useState } from "react";

import { hasNumberField, request, type Result } from "../api/core";
import { Button, SelectField } from "./kit/Kit";

/** The administrator's "Redraft replies written by the local model on the Claude app" (on screen in everyday words) (backend `technical_query_redraft`).
 *
 *  MOUNT POINT: the Technical queries page, beside "Find the sources for every query not prepared yet" (the `prepare-all` block of
 *  `views/TechnicalQueriesView.tsx`), shown only when `canManageGmail` (an administrator):
 *      {canManageGmail && <RedraftLocalReplies />}
 *  It is kept in its own file so the page's owner mounts it there; the routes refuse anyone who is not an administrator.
 *
 *  One query at a time; the Claude app writes each reply (never the AI on this computer); the earlier reply is kept. When the app is
 *  not ready, the run waits and says so ONCE; the page looks again on its own (and when the window comes back to the front), so Start
 *  and Resume come back when the app does. Counts and words come from the server, never made up here; they add up to the run's total. */

export interface RedraftItem { query_id: string; state: string; words: string; previous_draft_id: string | null; new_draft_id: string | null }
export interface RedraftRun { id: string; state: string; cap: number; total: number; counts: Record<string, number>; words: string;
  note: string | null; created_at: string; updated_at: string; items: RedraftItem[] }
export interface RedraftStatus { run: RedraftRun | null; candidates: number; max_per_run: number; app: string | null }

/** "How many at a time" choices; the first run starts small. */
export const CAP_CHOICES = [3, 10, 25];
const DEFAULT_CAP = 3;
const PATH = "/technical-queries/redraft-local";
const isStatus = hasNumberField("candidates");

export const redraftApi = {
  status: (): Promise<Result<RedraftStatus>> => request(PATH, undefined, isStatus),
  start: (cap: number = DEFAULT_CAP): Promise<Result<RedraftStatus>> =>
    request(PATH, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ cap }) }, isStatus),
  resume: (): Promise<Result<RedraftStatus>> => request(`${PATH}/resume`, { method: "POST" }, isStatus),
  cancel: (): Promise<Result<RedraftStatus>> => request(`${PATH}/cancel`, { method: "POST" }, isStatus),
};

const GOING = new Set(["running"]);
const RESUMABLE = new Set(["waiting_app", "stopped", "cancelled"]);
/** How often the page looks again: while a run goes, and while it waits for the Claude app (milliseconds). */
export const LOOK_AGAIN_MS = { going: 5000, waiting: 15000 };
/** The finished states whose reasons are listed (how many, and why). */
const EXPLAINED = new Set(["skipped", "not_written"]);

/** "2 not written: the Claude app wrote no reply ..." once per distinct reason, in the run's order. */
function reasons(items: RedraftItem[]): { words: string; count: number }[] {
  const out = new Map<string, number>();
  for (const item of items) if (EXPLAINED.has(item.state)) out.set(item.words, (out.get(item.words) ?? 0) + 1);
  return [...out.entries()].map(([words, count]) => ({ words, count }));
}

export function RedraftLocalReplies() {
  const [status, setStatus] = useState<RedraftStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [cap, setCap] = useState(DEFAULT_CAP);

  const load = useCallback(() => {
    void redraftApi.status().then((r) => {
      if (r.ok) { setStatus(r.data); setError(null); }
      else setError(r.disconnected ? "The server is not reachable." : r.error.message);
    });
  }, []);

  useEffect(() => { load(); }, [load]);
  // the window back in front: look again (the Claude app may have been opened meanwhile)
  useEffect(() => {
    window.addEventListener("focus", load);
    return () => window.removeEventListener("focus", load);
  }, [load]);
  const going = status?.run != null && GOING.has(status.run.state);
  const waiting = status != null && (status.app !== null || status.run?.state === "waiting_app");
  useEffect(() => {
    if (!going && !waiting) return undefined;
    const timer = window.setInterval(load, going ? LOOK_AGAIN_MS.going : LOOK_AGAIN_MS.waiting);
    return () => window.clearInterval(timer);
  }, [going, waiting, load]);

  function act(call: () => Promise<Result<RedraftStatus>>) {
    setBusy(true);
    setError(null);
    void call().then((r) => {
      setBusy(false);
      if (r.ok) setStatus(r.data);
      else setError(r.disconnected ? "The server is not reachable." : r.error.message);
    });
  }

  const run = status?.run ?? null;
  // still to do; a query not written only because the app went away is taken again by Resume (the server's rule)
  const left = run ? run.items.some((i) => ["queued", "waiting_app", "cancelled", "preparing", "writing"].includes(i.state)
    || (i.state === "not_written" && (i.words.includes("Waiting for the Claude app") || i.words.includes("its switch is off")))) : false;
  // the app's sentence is said once: the run's own note only when it says something else
  const note = run?.note && run.note !== status?.app ? run.note : null;
  return (
    <div className="mt-2 text-base text-slateish-100" data-testid="redraft-local">
      <p className="font-semibold">Write again, with the Claude app, the replies the AI on this computer wrote</p>
      <p className="mt-1">
        One query at a time: its sources are found again and the Claude app writes the reply. The earlier reply is kept as an earlier
        version. Replies an engineer approved or wrote are never touched.
      </p>
      {status && (
        <p className="mt-1" data-testid="redraft-waiting">
          {status.candidates === 1 ? "1 reply written by the AI on this computer is waiting." : `${status.candidates} replies written by the AI on this computer are waiting.`}
          {status.candidates > status.max_per_run ? ` One run takes ${status.max_per_run}.` : ""}
        </p>
      )}
      {status?.app && <p role="status" className="mt-1 text-warn-500" data-testid="redraft-app">{status.app}</p>}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <SelectField id="redraft-cap" label="How many at a time" value={cap} onChange={(e) => setCap(Number(e.target.value))}>
          {CAP_CHOICES.map((n) => <option key={n} value={n}>{n}</option>)}
        </SelectField>
        <Button variant="secondary" size="sm" disabled={busy || going || !status || status.candidates === 0 || status.app !== null}
          onClick={() => act(() => redraftApi.start(cap))}>Redraft on the Claude app</Button>
        {run && RESUMABLE.has(run.state) && left && (
          <Button variant="secondary" size="sm" disabled={busy || status?.app !== null} onClick={() => act(redraftApi.resume)}>Resume</Button>
        )}
        {going && <Button variant="secondary" size="sm" disabled={busy} onClick={() => act(redraftApi.cancel)}>Cancel</Button>}
      </div>
      {run && (
        <div className="mt-2" data-testid="redraft-run">
          <p role="status">{run.words}.</p>
          {note && <p className="mt-1 text-warn-500">{note}</p>}
          {reasons(run.items).length > 0 && (
            <ul className="mt-1 list-disc pl-5" data-testid="redraft-reasons">
              {reasons(run.items).map((r) => <li key={r.words}>{r.count === 1 ? "1 query" : `${r.count} queries`}: {r.words}</li>)}
            </ul>
          )}
        </div>
      )}
      {error && <p role="alert" className="mt-1 text-danger-500">{error}</p>}
    </div>
  );
}
