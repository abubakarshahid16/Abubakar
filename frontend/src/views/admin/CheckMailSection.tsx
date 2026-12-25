/**
 * Administration: "Send finished replies to your engineer" (owner, 25 Dec 2026). One address, one switch, how many of the older replies a
 * day, and Google's permission for the mailbox. Nothing here ever writes to a contractor. Hidden when technical queries are switched off.
 */
import { useEffect, useState } from "react";

import { technicalQueriesApi, type CheckMailSetting } from "../../api/technicalQueries";
import { Button, Card, Notice, Row, Small, Stack, TextField } from "../../components/kit/Kit";
import { formatWhen } from "../../format/when";

export function CheckMailSection() {
  const [now, setNow] = useState<CheckMailSetting | null>(null);
  const [address, setAddress] = useState("");
  const [own, setOwn] = useState(false);
  const [perDay, setPerDay] = useState("5");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);

  const take = (s: CheckMailSetting) => { setNow(s); setAddress(s.address ?? ""); setOwn(s.own_engineer); setPerDay(String(s.per_day)); };
  // opened from a reply that waits for this setting: the page stands at it
  useEffect(() => { if (now && window.location.hash === "#check-mail") document.getElementById("check-mail")?.scrollIntoView?.({ block: "start" }); }, [now !== null]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { void technicalQueriesApi.checkMail().then((r) => { if (r.ok && r.data) take(r.data); }); }, []);
  if (!now) return null;

  const save = async (on: boolean) => {
    setBusy(true); setFailure(null);
    const r = await technicalQueriesApi.setCheckMail({ address: address.trim() || null, own_engineer: own, on, per_day: Math.min(40, Math.max(0, Math.round(Number(perDay) || 0))) });
    setBusy(false);
    if (r.ok) take(r.data); else setFailure(r.error.message);
  };
  const allow = async () => {
    if (!now.mailbox_id) return;
    setFailure(null);
    const r = await technicalQueriesApi.startGmailSend(now.mailbox_id);
    if (r.ok) window.location.assign(r.data.authorization_url); else setFailure(r.error.message);
  };
  return (
    <div id="check-mail" className="scroll-mt-4"><Card title="Send finished replies to your engineer">
      <Stack gap={3}>
        <p>Every finished reply to a TQ, a CFC or a contractor's letter goes by e-mail to one address, with the filled form or the letter as a Word file. Your engineer answers that e-mail, and the answer is shown beside the reply. The app never writes to a contractor.</p>
        <p data-testid="check-mail-now">Now: <strong>{now.on ? "switched on" : "switched off"}</strong>. Sent today: {now.sent_today}.{now.last_at ? ` Last: ${formatWhen(now.last_at)}.` : ""}</p>
        {now.on && now.problem && <Notice tone="warn" title="Nothing goes out now">{now.problem}</Notice>}
        {now.gave_up > 0 && <Notice tone="warn">{now.gave_up} {now.gave_up === 1 ? "reply" : "replies"} could not be sent after five tries.</Notice>}
        {now.left_out > 0 && <Small>{now.left_out} {now.left_out === 1 ? "reply is" : "replies are"} not mailed: the paper reads like a claim or another letter, or its source must stay on this computer. Read {now.left_out === 1 ? "it" : "them"} in the app.</Small>}
        <div className="max-w-md">
          <Stack gap={3}>
            <TextField id="check-mail-address" type="email" label="Your engineer's address" autoComplete="off" value={address} onChange={(e) => { setAddress(e.target.value); setOwn(false); }} />
            <label className="flex items-center gap-2"><input type="checkbox" data-testid="check-mail-own" checked={own} onChange={(e) => setOwn(e.target.checked)} /> This is my own engineer's address, not a contractor's</label>
            <TextField id="check-mail-per-day" type="number" min={0} max={40} label="Older replies a day" hint="New ones go at once. Older ones go in small groups: this many queries and this many letters a day." value={perDay} onChange={(e) => setPerDay(e.target.value)} />
          </Stack>
        </div>
        <Row>
          <Button variant="primary" disabled={busy || !address.trim() || !own} onClick={() => void save(true)}>{now.on ? "Save" : "Switch on"}</Button>
          {now.on && <Button disabled={busy} onClick={() => void save(false)}>Switch off</Button>}
          {now.can_grant && <Button onClick={() => void allow()}>Allow this mailbox to send</Button>}
        </Row>
        {now.needs_permission && <Small>{now.can_grant ? "Google asks you once whether the app may send from the connected mailbox." : "The person who connected the mailbox must allow it to send."}</Small>}
        {failure && <Notice tone="problem">{failure}</Notice>}
      </Stack>
    </Card></div>
  );
}
