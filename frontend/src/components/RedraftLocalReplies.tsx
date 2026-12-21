import { useCallback, useEffect, useState } from "react";

import { hasNumberField, request, type Result } from "../api/core";
import { Button } from "./kit/Kit";

/** The administrator's "Redraft replies written by the local model on the Claude app" (on screen in everyday words) (backend `technical_query_redraft`).
 *
 *  MOUNT POINT: the Technical queries page, beside "Find the sources for every query not prepared yet" (the `prepare-all` block of
 *  `views/TechnicalQueriesView.tsx`), shown only when `canManageGmail` (an administrator):
 *      {canManageGmail && <RedraftLocalReplies />}
 *  It is kept in its own file so the page's owner mounts it there; the routes refuse anyone who is not an administrator.
 *
 *  One query at a time; the Claude app writes each reply (never the AI on this computer); the earlier reply is kept. When the app is
 *  not ready, the run waits and says so; Resume goes on. Counts and words come from the server, never made up here. */

export interface RedraftItem { query_id: string; state: string; words: string; previous_draft_id: string | null; new_draft_id: string | null }
export interface RedraftRun { id: string; state: string; cap: number; total: number; counts: Record<string, number>; words: string;
  note: string | null; created_at: string; updated_at: string; items: RedraftItem[] }
export interface RedraftStatus { run: RedraftRun | null; candidates: number; max_per_run: number; app: string | null }

const PATH = "/technical-queries/redraft-local";
const isStatus = hasNumberField("candidates");

export const redraftApi = {
  status: (): Promise<Result<RedraftStatus>> => request(PATH, undefined, isStatus),
  start: (): Promise<Result<RedraftStatus>> => request(PATH, { method: "POST" }, isStatus),
  resume: (): Promise<Result<RedraftStatus>> => request(`${PATH}/resume`, { method: "POST" }, isStatus),
  cancel: (): Promise<Result<RedraftStatus>> => request(`${PATH}/cancel`, { method: "POST" }, isStatus),
};

const GOING = new Set(["running"]);
const RESUMABLE = new Set(["waiting_app", "stopped", "cancelled"]);

export function RedraftLocalReplies() {
  const [status, setStatus] = useState<RedraftStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    void redraftApi.status().then((r) => {
      if (r.ok) setStatus(r.data);
      else setError(r.disconnected ? "The server is not reachable." : r.error.message);
    });
  }, []);

  useEffect(() => { load(); }, [load]);
  const going = status?.run != null && GOING.has(status.run.state);
  useEffect(() => {
    if (!going) return undefined;
    const timer = window.setInterval(load, 5000);
    return () => window.clearInterval(timer);
  }, [going, load]);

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
  const left = run ? run.items.some((i) => ["queued", "waiting_app", "cancelled", "preparing", "writing"].includes(i.state)) : false;
  return (
    <div className="mt-2 text-xs text-slateish-200" data-testid="redraft-local">
      <p className="text-sm text-slateish-100">Write again, with the Claude app, the replies the AI on this computer wrote</p>
      <p className="mt-1 text-slateish-400">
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
      <div className="mt-2 flex flex-wrap gap-2">
        <Button variant="secondary" size="sm" disabled={busy || going || !status || status.candidates === 0 || status.app !== null}
          onClick={() => act(redraftApi.start)}>Redraft on the Claude app</Button>
        {run && RESUMABLE.has(run.state) && left && (
          <Button variant="secondary" size="sm" disabled={busy || status?.app !== null} onClick={() => act(redraftApi.resume)}>Resume</Button>
        )}
        {going && <Button variant="secondary" size="sm" disabled={busy} onClick={() => act(redraftApi.cancel)}>Cancel</Button>}
      </div>
      {run && (
        <div className="mt-2" data-testid="redraft-run">
          <p role="status">{run.words}.</p>
          {run.note && <p className="mt-1 text-warn-500">{run.note}</p>}
        </div>
      )}
      {error && <p role="alert" className="mt-1 text-danger-500">{error}</p>}
    </div>
  );
}
