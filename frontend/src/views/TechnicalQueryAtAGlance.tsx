/** WHAT TO DO NOW, at the top of an opened question (owner, 25 Dec 2026: the page is "difficult and confusing to understand"): the one next step
 *  with its one button, what comes after it in one line, and every open point in a closed list that leads to its place. It counts only what the
 *  page itself lists below and decides nothing: the points, their reasons and the approval stay where they are. */
import { answerParts, onlyATest } from "./technicalQueryAnswerWords";
import type { ReactNode } from "react";
import { Button, ButtonLink, Fold, LinkButton, Notice, Row } from "../components/kit/Kit";
import type { CheckMail, CheckSend } from "../api/technicalQueries";
import { formatWhen } from "../format/when";

/** The parts of the page a line leads to. */
export const PLACES = { reply: "query-reply", choose: "query-choose", decide: "query-decide-first", held: "query-held", revisions: "query-revisions", points: "query-points", clauses: "query-clauses", check: "query-check-mail", remark: "query-remark", email: "query-email", decision: "query-decision" } as const;
/** Where an administrator sets the engineer's address (`CheckMailSection`). */
export const CHECK_MAIL_SETTING = "/admin#check-mail";

const go = (id: string) => document.getElementById(id)?.scrollIntoView?.({ block: "start", behavior: "smooth" });
const n = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;

/** `hold`: why the approval is shut although nothing else is listed; `ask`: sources to keep or not to use. */
export interface OpenPoints { hold: string | null; ask: number; choose?: number; decide: number; held: number; revisions: number; points: number }

export function openLines(open: OpenPoints) {
  const lines = [
    { id: PLACES.choose, count: open.choose ?? 0, words: n(open.choose ?? 0, "decision of COMPANY: choose text A or text B", "decisions of COMPANY: choose text A or text B for each") },
    { id: PLACES.decide, count: open.decide, words: n(open.decide, "point that COMPANY must decide first", "points that COMPANY must decide first") },
    { id: PLACES.held, count: open.held, words: n(open.held, "sentence to check beside its source", "sentences to check beside their sources") },
    { id: PLACES.clauses, count: open.ask, words: n(open.ask, "clause to look at: press Keep or Do not use", "clauses to look at: press Keep or Do not use") },
    { id: PLACES.revisions, count: open.revisions, words: n(open.revisions, "document whose revision is not confirmed", "documents whose revision is not confirmed") },
    { id: PLACES.points, count: open.points, words: n(open.points, "point from the app's own checks", "points from the app's own checks") },
  ].filter((l) => l.count > 0);
  if (!open.hold) return lines;
  // the whole reason stands beside the Approve button; it repeats what is counted above, so here it is one short line and no point of its own
  return lines.length ? [...lines, { id: PLACES.decision, count: 0, words: "All that still shuts the approval, beside the Approve button" }] : [{ id: PLACES.decision, count: 1, words: open.hold }];
}

/** The newest e-mail of the kind that counts now: the check of a reply that waits, or the approved reply that was sent to be passed on. */
export const mailOf = (mails: readonly CheckMail[] | null | undefined, approved: boolean): CheckMail | null => mails?.find((m) => Boolean(m.passed_on) === approved) ?? null;

/** The button that sends the reply to COMPANY's own engineer, or the one thing that is missing with a button straight to it. */
export function SendToEngineer({ send, busy, onSend, onAllow, words = "Send it to the engineer now" }: { send: CheckSend; busy: boolean; words?: string; onSend: () => void; onAllow: (mailboxId: string) => void }) {
  if (send.can) return <Button variant="primary" disabled={busy} data-testid="check-send" onClick={onSend}>{words}</Button>;
  if (send.go === "google" && send.mailbox_id) return <Button variant="primary" disabled={busy} data-testid="check-allow" onClick={() => onAllow(send.mailbox_id!)}>Allow the app to send, at Google</Button>;
  if (send.go === "setting" || (send.go === "google" && !send.mailbox_id)) return <ButtonLink href={CHECK_MAIL_SETTING} data-testid="check-setting">Open the setting</ButtonLink>;
  return null;
}

const NOTHING = "";

/** What the AI is told before the engineer's words (tried on two real papers: ten points left open became one, seven became three). */
export const ENGINEER_ANSWERED = 'The engineer answered the points of the last version, in the words below. Write the letter so that it follows each decision; everything else stays as it is. A point the engineer settled or put off is a plain note without "Decide first:", also where two papers contradict each other.';

/** The engineer's answers join what a person already typed into the remark: nothing typed is ever wiped, and an answer that stands there
 * already, as a paragraph of its own, is not put in again. */
export function withAnswer(typed: string, answers: readonly string[]): string {
  const alone = (text: string) => `\n\n${text.trim()}\n\n`;
  return answers.reduce((text, words) => !text.trim() ? words : alone(text).includes(alone(words)) ? text : `${text.trimEnd()}\n\n${words}`, typed);
}

export function WhatNow({ open, approved, canClose, claimWays = [], unread = [], mail, gone = [], version, send, record, replied, onRewrite, emailHeld, refused, onUseAnswer, busy, onSend, onAllow, onApprove, onAnswered }: {
  open: OpenPoints; approved: boolean; canClose: boolean;
  /** The newest e-mail to the engineer of the kind that counts now (`mailOf`). */
  mail: CheckMail | null;
  /** The approved replies that went to the engineer's address, or may have. */
  gone?: readonly CheckMail[];
  /** Sentences of the letter that may show the contractor a way to a claim. */
  claimWays?: readonly string[];
  /** Attached files the app has not read: the reply cannot rest on them. */
  unread?: readonly string[]; version: number | null; send: CheckSend | null; record?: ReactNode;
  /** A reply is on record outside the app: the first thing to look at. */
  replied?: boolean;
  /** An old reply is written again before anybody approves it. */
  onRewrite?: (() => void) | null;
  /** Approved, but its e-mail cannot be made yet: why. undefined: it is not known yet (the document is being made). */
  emailHeld: string | null | undefined;
  /** An approval the server refused just now: why. */
  refused?: string | null;
  /** Puts the engineer's answer into the remark the reply is corrected with; a person reads it and presses. null: this reply cannot be corrected so. */
  onUseAnswer?: ((answers: string[]) => void) | null;
  busy: boolean; onSend: () => void; onAllow: (mailboxId: string) => void; onApprove: () => void; onAnswered: () => void;
}) {
  const lines = openLines(open);
  // what a person decides or checks is counted; the app's own smaller checks (18 of 23 on a common reply) stand below it, never in the figure
  const small = lines.filter((l) => l.id === PLACES.revisions || l.id === PLACES.points || (l.id === PLACES.decision && l.count === 0));
  const main = lines.filter((l) => !small.includes(l));
  const first = lines[0];
  const here = first
    ? <Button data-testid="now-check-here" onClick={() => go(first.id)}>Check it here: go to the first open point</Button>
    : <Button data-testid="now-check-here" variant="primary" disabled={busy} onClick={onApprove}>Approve the reply</Button>;
  const its = Boolean(mail && (mail.version === version || mail.same_letter));
  const sent = its && mail!.state !== "failed" ? mail : null;
  const failed = its && mail!.state === "failed";
  const notSent = failed ? "The e-mail to the engineer could not be sent. " : NOTHING;
  // an approved reply goes, by a press, to the one address of COMPANY's own engineer, who passes it on (owner, 25 Dec 2026)
  const passOn = approved && send?.can ? <><Button disabled={busy} data-testid="now-pass-on" onClick={onSend}>Send this approved reply to the engineer's address</Button><Button onClick={() => { go(PLACES.check); document.querySelector<HTMLButtonElement>("[data-testid=check-preview]")?.click(); }}>See that e-mail first</Button></> : null;
  const passed = approved && !failed ? sent : null;
  const answered = canClose ? <Button disabled={busy} onClick={onAnswered}>{passed ? "The contractor has it: mark as answered" : "I have sent it: mark as answered"}</Button> : null;
  // an approved reply that is with the engineer and does not stand any more: the contractor must not get two answers
  const old = gone.find((m) => !approved || !(m.version === version || m.same_letter));
  const recall = old ? `Version ${old.version ?? "before"} went to the engineer's address as approved on ${formatWhen(old.at)}. Tell the engineer not to send it${approved ? "; the next e-mail says so too" : ""}.` : null;
  const sorry = failed ? `The e-mail to the engineer's address could not be sent. ${send?.can ? "Try it again. " : NOTHING}` : NOTHING;
  let step: string, button: ReactNode, then: string;
  if (passed) {
    const said = passed.answers.at(-1);
    step = said ? `The engineer answered on ${formatWhen(said.at)}. Read it first.` : passed.state === "sending" ? "The approved reply is being sent to the engineer's address now." : passed.state === "uncertain" ? "It is not known whether the approved reply went to the engineer's address. Look in the mailbox."
      : `The approved reply went to the engineer's address on ${formatWhen(passed.at)}. The engineer passes it on: do not send it to the contractor as well.`;
    button = said || answered ? <Row>{said ? <Button variant="primary" onClick={() => go(PLACES.check)}>Read the answer</Button> : null}{answered}</Row> : null;
    then = said ? "If something is wrong, press \"Take back the approval to correct the reply\" further down. Mark it as answered only when the contractor has it." : `${emailHeld ? `${emailHeld} ` : NOTHING}Mark it as answered only when the contractor has it.`;
  } else if (approved && emailHeld === undefined) {
    step = "The reply is approved. Its e-mail to the contractor is being made.";
    button = null;
    then = "The app never writes to the contractor.";
  } else if (approved && emailHeld) {
    step = "The reply is approved, but its e-mail to the contractor waits.";
    button = <Row><Button variant="primary" onClick={() => go(PLACES.email)}>See why</Button>{passOn}</Row>;
    then = sorry + emailHeld;
  } else if (!approved && replied) {
    step = "A reply to this question is already on record. Look at that one first.";
    button = null;
    then = "If it does not answer the question, go on with the reply below.";
  } else if (!approved && onRewrite) {
    step = "This is an old reply. Have it written again before anybody approves it.";
    button = <Button variant="primary" disabled={busy} onClick={onRewrite}>Write the reply again</Button>;
    then = "The new reply takes its place. This one is kept under earlier replies.";
  } else if (approved) {
    step = "The reply is approved. Send it to the contractor from your own mail program.";
    button = <Row><Button variant="primary" onClick={() => go(PLACES.email)}>Go to the e-mail</Button>{answered}{passOn}</Row>;
    then = `${sorry}The app never writes to the contractor.`;
  } else if (sent?.answers.length) {
    step = `The engineer answered on ${formatWhen(sent.answers.at(-1)!.at)}. Read it first.`;
    const own = sent.answers.map((a) => answerParts(a.words).own);
    const empty = own.every(onlyATest);
    button = <Row><Button variant={first ? "primary" : "secondary"} onClick={() => go(PLACES.check)}>Read the answer</Button>{onUseAnswer && !empty ? <Button data-testid="now-use-answer" disabled={busy} onClick={() => onUseAnswer([ENGINEER_ANSWERED, ...own])}>Correct the reply with this answer</Button> : null}{here}</Row>;
    then = empty ? "This answer is only a test. It decides nothing." : "If the answer changes the reply, have it corrected; the new version waits for approval. If the engineer agrees, approve it.";
  } else if (sent) {
    step = sent.state === "sending" ? "The e-mail to the engineer is being sent now." : sent.state === "uncertain" ? "It is not known whether the e-mail to the engineer went out. Look in the mailbox." : `The engineer has this reply since ${formatWhen(sent.at)}. Wait for the answer; it appears here.`;
    button = here;
    then = "You can also check it here yourself, without waiting.";
  } else if (send && (send.can || send.go)) {
    step = failed && send.can ? `${notSent}Try it again.` : send.can && mail?.answers.length ? `The reply was changed after the engineer's answer of ${formatWhen(mail.answers.at(-1)!.at)}. Send the new version for a check.` : send.can ? "Send the reply to your engineer for a check. It goes to the one address set in the app, never to the contractor." : `${notSent}The reply is ready for your engineer, but it cannot go yet. ${send.why}`;
    button = <Row><SendToEngineer send={send} busy={busy} onSend={onSend} onAllow={onAllow} />{here}</Row>;
    then = "After that: the engineer answers by e-mail, the reply is approved, and you send it to the contractor.";
  } else {
    step = notSent + (first ? `Settle ${lines.length === 1 ? "this point" : "the open points"}, then approve the reply.` : "Read the reply, then approve it.");
    button = here;
    then = "After that: the e-mail to the contractor is prepared for you to send.";
  }
  return (
    <div data-testid="what-now" className="mt-4">
      <Notice tone={approved ? "info" : "warn"} title="What to do now">
        <p data-testid="now-step">{step}</p>
        {recall ? <p className="mt-1 font-semibold" data-testid="now-recall">{recall}</p> : null}
        {refused ? <p role="alert" className="mt-1 text-danger-500">{refused}</p> : null}
        {button ? <div className="mt-3">{button}</div> : null}
        <p className="mt-2 text-sm">{then}</p>
        {claimWays.length > 0 ? <div className="mt-2 text-sm" data-testid="now-claim-ways"><p className="font-semibold">Read {claimWays.length === 1 ? "this sentence" : "these sentences"} before the reply goes out: the contractor may take {claimWays.length === 1 ? "it" : "them"} as a way to a claim.</p>
          <ul className="list-disc pl-5">{claimWays.map((words) => <li key={words}>{words}</li>)}</ul></div> : null}
        {unread.length > 0 ? <p className="mt-2 text-sm font-semibold" data-testid="now-unread">The app has not read {unread.length === 1 ? "one attached file" : `${unread.length} attached files`}: {unread.slice(0, 4).join(", ")}{unread.length > 4 ? " and more" : ""}. Open {unread.length === 1 ? "it" : "them"} before the reply goes out.</p> : null}
        {!approved && lines.length > 0 ? <Fold title={main.length ? `Look at these first: ${n(main.reduce((sum, l) => sum + l.count, 0), "point", "points")}` : "The app's own smaller checks"} testId="now-open">
          <ul className="list-disc space-y-1 pl-5">{main.map((l) => <li key={l.id}><LinkButton tone="action" onClick={() => go(l.id)}>{l.words}</LinkButton></li>)}</ul>
          {main.length > 0 && small.length > 0 ? <p className="mt-2">The app's own smaller checks:</p> : null}
          <ul className="list-disc space-y-1 pl-5">{small.map((l) => <li key={l.id}><LinkButton tone="action" onClick={() => go(l.id)}>{l.words}</LinkButton></li>)}</ul>
        </Fold> : null}
        {record}
      </Notice>
    </div>
  );
}
