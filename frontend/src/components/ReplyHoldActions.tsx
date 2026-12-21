import { useState } from "react";

import { request, type Result } from "../api/core";
import { Button } from "./kit/Kit";

/** The points of a reply that hold its approval, each with its one-click choices (backend `reply_holds` on a query and
 *  `POST /technical-queries/{id}/drafts/{draft}/holds/{n}`): "Confirmed with this source", "Remove sentence" and, for a COMPANY
 *  position, "This is a request, not a COMPANY position". A reason is asked for every choice but Remove; the server records who, when
 *  and why, keeps the earlier reply as an earlier version and answers with the query as this person may see it.
 *
 *  MOUNT POINT: the reply panel of `views/TechnicalQueriesView.tsx`, under the reply text, for a person who may write:
 *      <ReplyHoldActions queryId={item.id} holds={item.reply_holds} onChanged={setItem} />
 *  Kept in its own file so the page's owner mounts it there. */

export interface HoldAction { action: string; words: string }
export interface HoldPoint { n: number; kind: string; sentence: string; actions: HoldAction[] }
export interface ReplyHolds { draft_id: string; points: HoldPoint[] }

const REMOVE = "remove_sentence";
const isQuery = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && typeof (v as { id?: unknown }).id === "string";

export const holdApi = {
  resolve: (queryId: string, draftId: string, n: number, action: string, reason: string): Promise<Result<Record<string, unknown>>> =>
    request(`/technical-queries/${encodeURIComponent(queryId)}/drafts/${encodeURIComponent(draftId)}/holds/${n}`,
      { method: "POST", body: JSON.stringify({ action, reason: reason.trim() || null }), headers: { "Content-Type": "application/json" } }, isQuery),
};

export function ReplyHoldActions({ queryId, holds, onChanged }: {
  queryId: string; holds: ReplyHolds | null | undefined; onChanged: (item: Record<string, unknown>) => void;
}) {
  const [reason, setReason] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!holds || holds.points.length === 0) return null;

  function choose(point: HoldPoint, action: string) {
    setBusy(true);
    setError(null);
    void holdApi.resolve(queryId, holds!.draft_id, point.n, action, reason[point.n] ?? "").then((r) => {
      setBusy(false);
      if (r.ok) { setReason({}); onChanged(r.data); }
      else setError(r.disconnected ? "The server is not reachable." : r.error.message);
    });
  }

  return (
    <div className="mt-2 text-base text-slateish-100" data-testid="reply-holds">
      <p className="font-semibold">
        {holds.points.length === 1 ? "1 point holds this reply's approval" : `${holds.points.length} points hold this reply's approval`}
      </p>
      <ol className="mt-1 list-decimal pl-5">
        {holds.points.map((point) => {
          const why = (reason[point.n] ?? "").trim();
          return (
            <li key={point.n} className="mt-2" data-testid={`reply-hold-${point.n}`}>
              <p>“{point.sentence}”</p>
              <label className="mt-1 block">
                Why (who confirmed it, which source):
                <input className="ml-2 rounded border px-2 py-1 text-base" value={reason[point.n] ?? ""}
                  onChange={(e) => setReason({ ...reason, [point.n]: e.target.value })} />
              </label>
              <div className="mt-1 flex flex-wrap gap-2">
                {point.actions.map((a) => (
                  <Button key={a.action} variant="secondary" size="sm" disabled={busy || (a.action !== REMOVE && !why)}
                    onClick={() => choose(point, a.action)}>{a.words}</Button>
                ))}
              </div>
            </li>
          );
        })}
      </ol>
      {error && <p role="alert" className="mt-1 text-danger-500">{error}</p>}
    </div>
  );
}
