/**
 * One query's reply: its approval in plain words (owner, 22 Dec 2026). ONE mount point on the query page, beside the Approve button
 * (see the PR). It says "Approved by COMPANY: <name>, version N" only when the server found a Query reviewer's approval of the version
 * shown; otherwise "Draft (not approved by COMPANY)" (the page's own "AI, to be checked" mark beside the reply is not repeated here). It
 * lists who marked it checked (by role), offers "Mark as checked" while it waits, and in Optional mode "Download the draft reply (not
 * approved)", which the server marks DRAFT in the file and records. `refreshKey`: change it after the page approves or edits the reply,
 * so this reads again. Switched off on the server (`enabled` false): nothing is shown, the page is as before.
 */
import { useCallback, useEffect, useState } from "react";

import { downloadDraftReply, replyApproval, type ReplyApproval } from "../api/replyApproval";
import { Button, Notice, Row, Stack, StatusChip } from "../components/kit/Kit";

export function TechnicalQueryApprovalStatus({ queryId, refreshKey }: { queryId: string; refreshKey?: unknown }) {
  const [data, setData] = useState<ReplyApproval | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const r = await replyApproval.reply(queryId);
    // a failed read changes nothing shown (a first read that fails shows nothing): the page's own status and decision stand
    if (r.ok && r.data.query_id === queryId) { setData(r.data); setFailure(null); }
  }, [queryId]);
  useEffect(() => { setData(null); setFailure(null); }, [queryId]); // another query: never this one's words under it
  useEffect(() => { void load(); }, [load, refreshKey]);

  if (!data) return null;
  if (!data.enabled) return null;
  const approved = data.state === "approved";

  async function check() {
    if (!data?.draft_id) return;
    setBusy(true);
    const r = await replyApproval.check(queryId, data.draft_id);
    setBusy(false);
    if (r.ok) setData(r.data); else setFailure(r.error.message);
  }

  async function download() {
    setBusy(true);
    const said = await downloadDraftReply(queryId);
    setBusy(false);
    await load(); // the download count is read again first: reading clears an old message, never the server's refusal just given
    setFailure(said);
  }

  return (
    <section aria-label="Approval of this reply" data-testid="tq-approval-status">
      <Stack gap={2}>
        {/* ONE sentence per state, the server's words; the green chip only beside a Query reviewer's approval of this very version */}
        <Row gap={2}>
          {approved ? <StatusChip word="Approved" why={data.words} /> : null}
          <span className="text-base" data-testid="tq-approval-words">{data.words}</span>
        </Row>
        {data.checks.length ? (
          <p className="text-base">
            Checked by {data.checks.map((c) => `${c.by ?? "unknown"} (${c.role ?? "no role"})`).join(", ")}: not an approval by COMPANY.
          </p>
        ) : null}
        {data.released_without_approval ? (
          <p className="text-base">Downloaded {data.released_without_approval} time{data.released_without_approval === 1 ? "" : "s"} before approval, marked as a draft.</p>
        ) : null}
        {failure ? <Notice tone="problem">{failure}</Notice> : null}
        <Row gap={2}>
          {data.can_release ? (
            <Button disabled={busy} onClick={() => void download()}>Download the draft reply (not approved)</Button>
          ) : null}
          {data.can_check && !data.can_approve ? (
            <Button disabled={busy} onClick={() => void check()}>Mark as checked</Button>
          ) : null}
        </Row>
      </Stack>
    </section>
  );
}
