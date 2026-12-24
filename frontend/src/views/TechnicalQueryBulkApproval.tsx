/**
 * Technical Queries list: approve several waiting replies at once (owner, 22 Dec 2026; Bulk mode only). Self-contained, ONE mount point
 * on the list column (see the PR): it reads the replies waiting for approval that this person may open from the server, offers a
 * "Select" toggle with a box per row, a bar at the bottom "N replies selected — Approve N", and a confirmation that lists the query
 * numbers and names every row with a warning (left out unless "Also approve rows with warnings" is ticked).
 *
 * THE SERVER DECIDES (`POST /api/technical-query-approval/bulk`): the mode, the cap, who may approve (a person without the Query reviewer
 * role is recorded as "checked", never approved), each row's own checks, and the rows a person may not open (counted, never named).
 * This screen shows the server's answer row by row. Nothing is sent anywhere.
 */
import { useCallback, useEffect, useMemo, useState } from "react";

import { replyApproval, type ApprovalMode, type BulkResult, type Waiting, type WaitingRow } from "../api/replyApproval";
import { Button, Notice, Row, Stack, StatusChip, Tag } from "../components/kit/Kit";

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** `onMode`: the mode the server answered (null while switched off), so the list's status words follow it without a second read.
 *  `refreshKey`: change it when the list is read again, so the waiting replies are read again too.
 *  `onSelecting`: true while the person is selecting, so the page shows this list INSTEAD of the query list (never two lists stacked). */
export function TechnicalQueryBulkApproval({ onDone, onMode, refreshKey, onSelecting }: {
  onDone?: () => void; onMode?: (mode: ApprovalMode | null) => void; refreshKey?: unknown; onSelecting?: (on: boolean) => void;
}) {
  const [data, setData] = useState<Waiting | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [selecting, setSelecting] = useState(false);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [confirming, setConfirming] = useState(false);
  const [withWarnings, setWithWarnings] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<BulkResult | null>(null);
  const [atCap, setAtCap] = useState(false);

  const load = useCallback(async () => {
    const r = await replyApproval.waiting();
    if (r.ok) { setData(r.data); onMode?.(r.data.enabled ? r.data.mode : null); return; }
    // the list stands without it: a failed read shows no bulk action (and no mode) rather than a second error over the list's own
    setData(null);
    onMode?.(null);
  }, [onMode]);
  useEffect(() => { void load(); }, [load, refreshKey]);
  const bulkOn = Boolean(data && data.enabled && data.mode === "bulk");
  // the query list comes back whenever selecting ends for any reason (the mode changed, this part went away)
  useEffect(() => { if (!bulkOn && selecting) { setSelecting(false); onSelecting?.(false); } }, [bulkOn, selecting, onSelecting]);
  useEffect(() => () => onSelecting?.(false), [onSelecting]);

  const rows = useMemo(() => data?.rows ?? [], [data]);
  const selectable = useMemo(() => rows.filter((r) => !r.problem), [rows]);
  const picked = rows.filter((r) => chosen.has(r.query_id));
  const warned = picked.filter((r) => r.warnings.length > 0);
  const going = withWarnings ? picked : picked.filter((r) => r.warnings.length === 0);

  if (!data || !bulkOn) return null;

  const verb = data.can_approve ? "Approve" : "Mark as checked";
  const toggle = (id: string) => {
    if (!chosen.has(id) && chosen.size >= data.cap) { setAtCap(true); return; } // said in one line, never a silent no
    setAtCap(false);
    setChosen((now) => {
      const next = new Set(now);
      if (next.has(id)) next.delete(id);
      else if (next.size < data.cap) next.add(id);
      return next;
    });
  };
  const select = (on: boolean) => { setSelecting(on); setChosen(new Set()); setResult(null); setAtCap(false); onSelecting?.(on); };
  const allPicked = selectable.length > 0 && selectable.slice(0, data.cap).every((r) => chosen.has(r.query_id));

  async function run() {
    setBusy(true);
    setFailure(null);
    const r = await replyApproval.bulk(picked.map((x) => ({ query_id: x.query_id, draft_id: x.draft_id })), withWarnings);
    setBusy(false);
    setConfirming(false);
    // the server's refusal in its words; the list is read again so it shows what the server now holds, whatever happened
    if (!r.ok) { setFailure(r.error.message); await load(); onDone?.(); return; }
    setResult(r.data);
    setChosen(new Set());
    setWithWarnings(false);
    await load();
    onDone?.();
  }

  return (
    <section aria-label="Approve several replies" data-testid="tq-bulk-approval">
      <Stack gap={3}>
        <Row gap={3}>
          <Button onClick={() => select(!selecting)} aria-pressed={selecting}>
            {selecting ? "Stop selecting" : "Select"}
          </Button>
          <span>{plural(rows.length, "reply", "replies")} for an engineer to check{data.not_shown ? `; ${data.not_shown} more you may not open` : ""}.</span>
        </Row>
        {failure ? <Notice tone="problem">{failure}</Notice> : null}
        {result ? <BulkOutcome result={result} /> : null}
        {selecting ? (
          <Stack gap={2} label="Replies for an engineer to check">
            <label className="text-base">
              <input type="checkbox" checked={allPicked} disabled={selectable.length === 0}
                onChange={() => setChosen(allPicked ? new Set() : new Set(selectable.slice(0, data.cap).map((r) => r.query_id)))} />{" "}
              Select all waiting in this view{selectable.length > data.cap ? ` (the first ${data.cap})` : ""}
            </label>
            {atCap ? <p className="text-base" data-testid="tq-bulk-cap">At most {plural(data.cap, "reply", "replies")} at once: that one was not ticked.</p> : null}
            {rows.map((r) => <WaitingLine key={r.query_id} row={r} checked={chosen.has(r.query_id)} onToggle={() => toggle(r.query_id)} />)}
          </Stack>
        ) : null}
        {selecting && picked.length > 0 ? (
          <div className="sticky bottom-0 z-10 border-t border-ink-600 bg-ink-850 py-3" data-testid="tq-bulk-bar">
            {confirming ? (
              <Stack gap={2}>
                <p className="text-base" data-testid="tq-bulk-confirm">
                  {verb} {plural(going.length, "reply", "replies")}: {going.map((r) => r.ref).join(", ") || "none"}.
                </p>
                {warned.length > 0 ? (
                  <Notice tone="warn" title={`${plural(warned.length, "reply has", "replies have")} warnings`}>
                    <ul>{warned.map((r) => <li key={r.query_id}>{r.ref}: {r.warnings.join(" ")}</li>)}</ul>
                    <label className="text-base">
                      <input type="checkbox" checked={withWarnings} onChange={(e) => setWithWarnings(e.target.checked)} />{" "}
                      Also approve rows with warnings
                    </label>
                  </Notice>
                ) : null}
                {!data.can_approve ? <Notice tone="quiet">You do not hold the Query reviewer role: each reply is recorded as checked by you, not approved by COMPANY.</Notice> : null}
                <Row gap={2}>
                  <Button variant="primary" disabled={busy || going.length === 0} onClick={() => void run()}>
                    {busy ? "Working…" : `${verb} ${going.length}`}
                  </Button>
                  <Button onClick={() => setConfirming(false)} disabled={busy}>Cancel</Button>
                </Row>
              </Stack>
            ) : (
              <Row gap={3}>
                <span className="text-base">{plural(picked.length, "reply", "replies")} selected</span>
                <Button variant="primary" onClick={() => setConfirming(true)}>{verb} {picked.length}</Button>
              </Row>
            )}
          </div>
        ) : null}
      </Stack>
    </section>
  );
}

function WaitingLine({ row, checked, onToggle }: { row: WaitingRow; checked: boolean; onToggle: () => void }) {
  return (
    <div data-testid="tq-bulk-row">
      <Row gap={2}>
        <label className="text-base">
          <input type="checkbox" checked={checked} disabled={!!row.problem} onChange={onToggle} />{" "}
          <strong>{row.ref}</strong>{row.title ? ` ${row.title}` : ""}
        </label>
        {row.ai_written ? <Tag>AI, to be checked</Tag> : null}
        {row.warnings.length ? <StatusChip word="To check" why={row.warnings.join(" ")} /> : null}
      </Row>
      {row.problem ? <p className="text-base">Open it to approve: {row.problem}</p> : null}
    </div>
  );
}

const OUTCOME_WORDS: Record<string, string> = {
  approved: "Approved by COMPANY", checked: "Checked, not approved", left_out: "Left out", refused: "Not approved", failed: "Not approved",
};

function BulkOutcome({ result }: { result: BulkResult }) {
  return (
    <Notice tone={result.refused + result.failed > 0 ? "warn" : "info"} title="Result">
      <p data-testid="tq-bulk-result">
        {result.approved} approved, {result.checked} checked, {result.left_out} left out, {result.refused + result.failed} not approved
        {result.may_not_open ? `, ${result.may_not_open} you may not open` : ""}.
      </p>
      <ul>
        {result.rows.map((r) => (
          <li key={r.query_id}>{r.ref}: {OUTCOME_WORDS[r.outcome] ?? r.outcome}{r.reason ? `. ${r.reason}` : ""}</li>
        ))}
      </ul>
    </Notice>
  );
}
