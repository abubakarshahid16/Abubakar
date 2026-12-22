/**
 * Administration: "How replies are approved" (owner, 22 Dec 2026). One radio group of three plain options, one sentence each (the
 * server's own words), and who chose the current one and when. Only an administrator may change it, and only while the server's switch
 * is on; the server refuses anything else and its words are shown. Hidden when technical queries are switched off (404) and while
 * TQ_APPROVAL_MODES_ENABLED is off (Administration exactly as before).
 */
import { useEffect, useState } from "react";

import { replyApproval, type ApprovalMode, type ModeSetting } from "../../api/replyApproval";
import { Button, Card, Notice, Stack } from "../../components/kit/Kit";

export function ReplyApprovalModeSection() {
  const [setting, setSetting] = useState<ModeSetting | null | "off">(null);
  const [choice, setChoice] = useState<ApprovalMode | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void replyApproval.mode().then((r) => {
      if (r.ok) { setSetting(r.data); setChoice(r.data.mode); }
      else if (!r.disconnected && r.error.code === "not_found") setSetting("off");
      else setFailure(r.error.message);
    });
  }, []);

  if (setting === "off" || (setting !== null && !setting.enabled)) return null; // switched off on the server: Administration as before
  if (setting === null) return failure ? <Notice tone="problem">{failure}</Notice> : null;

  async function save() {
    if (!choice) return;
    setBusy(true); setFailure(null);
    const r = await replyApproval.setMode(choice);
    setBusy(false);
    if (r.ok) { setSetting(r.data); setChoice(r.data.mode); } else setFailure(r.error.message);
  }

  const locked = !setting.can_change;
  return (
    <Card title="How replies are approved" labelledBy="reply-approval-title">
      <Stack gap={3}>
        <fieldset data-testid="reply-approval-modes" disabled={locked || busy}>
          <legend className="sr-only">How replies are approved</legend>
          {setting.modes.map((m) => (
            <label key={m.mode} className="block py-1 text-base">
              <input type="radio" name="reply-approval-mode" value={m.mode} checked={choice === m.mode}
                onChange={() => setChoice(m.mode)} />{" "}
              <strong>{m.title}</strong>. {m.words}
            </label>
          ))}
        </fieldset>
        <p data-testid="reply-approval-current" className="text-base">
          Now: <strong>{setting.modes.find((m) => m.mode === setting.mode)?.title ?? setting.mode}</strong>
          {setting.changed_by ? `, chosen by ${setting.changed_by}` : ""}
          {setting.changed_at ? ` on ${setting.changed_at.slice(0, 10)}` : ""}.
        </p>
        {failure ? <Notice tone="problem">{failure}</Notice> : null}
        {setting.can_change ? (
          <div>
            <Button variant="primary" disabled={busy || choice === setting.mode} onClick={() => void save()}>
              {busy ? "Saving…" : "Save"}
            </Button>
          </div>
        ) : null}
      </Stack>
    </Card>
  );
}
