/** WHAT TO DO NOW, at the top of an opened question (owner, 25 Dec 2026: the page is "difficult and confusing to understand"): the one next step
 *  with its one button, what comes after it in one line, and every open point in a closed list that leads to its place. It counts only what the
 *  page itself lists below and decides nothing: the points, their reasons and the approval stay where they are. */
import type { ReactNode } from "react";
import { Button, ButtonLink, Fold, LinkButton, Notice, Row } from "../components/kit/Kit";
import type { CheckMail, CheckSend } from "../api/technicalQueries";
import { formatWhen } from "../format/when";

/** The parts of the page a line leads to. */
export const PLACES = { reply: "query-reply", decide: "query-decide-first", held: "query-held", revisions: "query-revisions", points: "query-points", clauses: "query-clauses", check: "query-check-mail", email: "query-email", decision: "query-decision" } as const;
/** Where an administrator sets the engineer's address (`CheckMailSection`). */
export const CHECK_MAIL_SETTING = "/admin#check-mail";

const go = (id: string) => document.getElementById(id)?.scrollIntoView?.({ block: "start", behavior: "smooth" });
const n = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;

/** `hold`: why the approval is shut although nothing else is listed; `ask`: sources to keep or not to use. */
export interface OpenPoints { hold: string | null; ask: number; decide: number; held: number; revisions: number; points: number }

export function openLines(open: OpenPoints) {
  return [
    { id: PLACES.decide, count: open.decide, words: n(open.decide, "point that COMPANY must decide first", "points that COMPANY must decide first") },
    { id: PLACES.held, count: open.held, words: n(open.held, "sentence to check beside its source", "sentences to check beside their sources") },
    { id: PLACES.clauses, count: open.ask, words: n(open.ask, "clause to look at: press Keep or Do not use", "clauses to look at: press Keep or Do not use") },
    { id: PLACES.revisions, count: open.revisions, words: n(open.revisions, "document whose revision is not confirmed", "documents whose revision is not confirmed") },
    { id: PLACES.points, count: open.points, words: n(open.points, "point from the app's own checks", "points from the app's own checks") },
    { id: PLACES.decision, count: open.hold ? 1 : 0, words: open.hold ?? "" },
  ].filter((l) => l.count > 0);
}

/** The button that sends the reply to COMPANY's own engineer, or the one thing that is missing with a button straight to it. */
export function SendToEngineer({ send, busy, onSend, onAllow }: { send: CheckSend; busy: boolean; onSend: () => void; onAllow: (mailboxId: string) => void }) {
  if (send.can) return <Button variant="primary" disabled={busy} data-testid="check-send" onClick={onSend}>Send it to the engineer now</Button>;
  if (send.go === "google" && send.mailbox_id) return <Button variant="primary" disabled={busy} data-testid="check-allow" onClick={() => onAllow(send.mailbox_id!)}>Allow the app to send, at Google</Button>;
  if (send.go) return <ButtonLink href={CHECK_MAIL_SETTING} data-testid="check-setting">Open the setting</ButtonLink>;
  return null;
}

export function WhatNow({ open, approved, canClose, mail, send, record, busy, onSend, onAllow, onApprove, onAnswered }: {
  open: OpenPoints; approved: boolean; canClose: boolean;
  /** The newest e-mail to the engineer with THIS version of the reply. */
  mail: CheckMail | null; send: CheckSend | null; record?: ReactNode;
  busy: boolean; onSend: () => void; onAllow: (mailboxId: string) => void; onApprove: () => void; onAnswered: () => void;
}) {
  const lines = openLines(open);
  const first = lines[0];
  const here = first
    ? <Button data-testid="now-check-here" onClick={() => go(first.id)}>Check it here: go to the first open point</Button>
    : <Button data-testid="now-check-here" variant="primary" disabled={busy} onClick={onApprove}>Approve the reply</Button>;
  const sent = mail && mail.state !== "failed" ? mail : null;
  let step: string, button: ReactNode, then: string;
  if (approved) {
    step = "The reply is approved. Send it to the contractor from your own mail program.";
    button = <Row><Button variant="primary" onClick={() => go(PLACES.email)}>Go to the e-mail</Button>{canClose ? <Button disabled={busy} onClick={onAnswered}>I have sent it: mark as answered</Button> : null}</Row>;
    then = "The app never writes to the contractor.";
  } else if (sent?.answers.length) {
    step = `The engineer answered on ${formatWhen(sent.answers.at(-1)!.at)}. Read the answer, then decide.`;
    button = <Row><Button variant={first ? "primary" : "secondary"} onClick={() => go(PLACES.check)}>Read the answer</Button>{here}</Row>;
    then = "After that: the e-mail to the contractor is prepared for you to send.";
  } else if (sent) {
    step = sent.state === "uncertain" ? "It is not known whether the e-mail to the engineer went out. Look in the mailbox." : `The engineer has this reply since ${formatWhen(sent.at)}. Wait for the answer; it appears here.`;
    button = here;
    then = "You can also check it here yourself, without waiting.";
  } else if (send && (send.can || send.go)) {
    step = send.can ? "Send the reply to your engineer for a check. It goes to the one address set in the app, never to the contractor." : `The reply is ready for your engineer, but it cannot go yet. ${send.why}`;
    button = <Row><SendToEngineer send={send} busy={busy} onSend={onSend} onAllow={onAllow} />{here}</Row>;
    then = "After that: the engineer answers by e-mail, the reply is approved, and you send it to the contractor.";
  } else {
    step = first ? `Settle ${lines.length === 1 ? "this point" : "the open points"}, then approve the reply.` : "Read the reply, then approve it.";
    button = here;
    then = "After that: the e-mail to the contractor is prepared for you to send.";
  }
  return (
    <div data-testid="what-now" className="mt-4">
      <Notice tone={approved ? "info" : "warn"} title="What to do now">
        <p data-testid="now-step">{step}</p>
        <div className="mt-3">{button}</div>
        <p className="mt-2 text-sm">{then}</p>
        {!approved && lines.length > 0 ? <Fold title={`Before it can be approved: ${lines.length === 1 && lines[0].count === 1 ? "1 open point" : `${lines.reduce((sum, l) => sum + l.count, 0)} open points`}`} testId="now-open">
          <ul className="list-disc space-y-1 pl-5">{lines.map((l) => <li key={l.id}><LinkButton tone="action" onClick={() => go(l.id)}>{l.words}</LinkButton></li>)}</ul>
        </Fold> : null}
        {record}
      </Notice>
    </div>
  );
}
