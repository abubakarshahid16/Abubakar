import { answerParts } from "./technicalQueryAnswerWords";
import { useState } from "react";
import { technicalQueriesApi, type CheckMail, type CheckMailPreview, type CheckSend } from "../api/technicalQueries";
import { Button, Card, Fold, Notice, Row, Small, Stack } from "../components/kit/Kit";
import { formatWhen } from "../format/when";
import { PLACES, SendToEngineer, mailOf } from "./TechnicalQueryAtAGlance";

function One({ mail, now }: { mail: CheckMail; now: boolean }) {
  const which = now ? "this version" : `version ${mail.version ?? "before"}`;
  return (
    <div data-testid="check-mail">
      <p>{mail.passed_on ? (mail.state === "sent" ? `The approved reply went to the engineer's address on ${formatWhen(mail.at)}, ${which}.` : mail.state === "sending" ? `The approved reply is being sent now, ${which}.` : mail.state === "failed" ? `The approved reply could not be sent to the engineer's address (${which}). It can be sent again.` : `It is not known whether the approved reply of ${formatWhen(mail.at)} went out (${which}). Look in the mailbox.`)
        : mail.state === "sent" ? `Sent for a check on ${formatWhen(mail.at)}, ${which}.` : mail.state === "sending" ? `Being sent now, ${which}.`
        : mail.state === "failed" ? `The e-mail for a check could not be sent (${which}). The app stops after five tries.`
        : `It is not known whether the e-mail of ${formatWhen(mail.at)} went out (${which}). Look in the mailbox.`}{mail.kind === "decide" && !mail.passed_on ? " It says: needs your decision." : ""}</p>
      {mail.answers.map((a, i) => (
        <blockquote key={i} className="mt-2 border-l-4 border-solid pl-3" data-testid="check-mail-answer">
          <Small>The engineer answered on {formatWhen(a.at)}</Small>
          <p className="whitespace-pre-line">{answerParts(a.words).own}</p>
          {answerParts(a.words).signature ? <details className="mt-1 text-sm text-slateish-400"><summary className="cursor-pointer">Signature</summary><p className="whitespace-pre-line">{answerParts(a.words).signature}</p></details> : null}
        </blockquote>
      ))}
      {mail.state === "sent" && mail.answers.length === 0 && <Small>No answer yet.</Small>}
    </div>
  );
}

/** The e-mail as the engineer gets it, before it goes. Its drawing stands in a frame of its own that can run nothing. */
function Preview({ queryId }: { queryId: string }) {
  const [seen, setSeen] = useState<CheckMailPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const open = async () => {
    setBusy(true); setProblem(null);
    const r = await technicalQueriesApi.checkMailPreview(queryId);
    setBusy(false);
    if (r.ok) setSeen(r.data); else setProblem(r.error.message);
  };
  return (<>
    {!seen ? <Button data-testid="check-preview" disabled={busy} onClick={() => void open()}>{busy ? "Opening\u2026" : "See the e-mail"}</Button> : <Button onClick={() => setSeen(null)}>Close the e-mail</Button>}
    {problem ? <p role="alert" className="basis-full text-danger-500">{problem}</p> : null}
    {seen ? <div className="basis-full" data-testid="check-preview-mail">
      <p><strong>{seen.subject}</strong></p>
      <Small>Attached: {seen.attachment}</Small>
      <iframe title="The e-mail to your engineer" sandbox="" srcDoc={seen.html} className="mt-2 h-[32rem] w-full rounded border border-ink-700" />
    </div> : null}
  </>);
}

/** What goes and went by e-mail to COMPANY's own engineer, and what came back (owner, 25 Dec 2026). An answer changes nothing by itself. */
export function TechnicalQueryCheckMail({ queryId, mails, version, send, waiting, approved = false, busy, onSend, onAllow }: {
  queryId: string; mails: CheckMail[]; version: number | null;
  /** null: this person may not send it. */
  send: CheckSend | null;
  /** The reply waits for approval: only such a reply is sent. */
  waiting: boolean;
  /** An approved reply goes by a press to the same address, to be passed on. */
  approved?: boolean; busy: boolean; onSend: () => void; onAllow: (mailboxId: string) => void;
}) {
  const [first, ...before] = mails;
  const offer = waiting || approved ? send : null;
  const now = mailOf(mails, approved);
  const tried = Boolean(now && (now.version === version || now.same_letter) && now.state !== "failed");
  if (!first && !offer) return null;
  return (
    <div id={PLACES.check} className="mt-4 scroll-mt-4" data-testid="check-mail-card">
      <Card title={approved ? "E-mail to your engineer" : "Check by your engineer, by e-mail"}>
        <Stack gap={3}>
          {first ? <One mail={first} now={first.version === version || Boolean(first.same_letter)} /> : null}
          {offer && !tried ? <>
            <p>{approved ? "The approved reply and the filled form can go to the one address set in the app. The engineer there passes them on; the app sends the contractor nothing."
              : "The engineer gets the question, the reply, the points to decide and the filled form, at the one address set in the app. The contractor gets nothing."}</p>
            {!offer.can && offer.why ? <p data-testid="check-why">{offer.why}</p> : null}
            <Row><SendToEngineer words={approved ? "Send this approved reply" : undefined} send={offer} busy={busy} onSend={onSend} onAllow={onAllow} /><Preview key={`${queryId}-${version ?? ""}`} queryId={queryId} /></Row>
            {offer.go === "google" && !offer.mailbox_id ? <Notice tone="quiet">The administrator who connected the mailbox gives this permission.</Notice> : null}
          </> : null}
          {first && first.answers.length > 0 && <Small>The answer changes nothing by itself. The text of the earlier e-mail is left out here; the whole answer is in the mailbox.</Small>}
          {before.length > 0 && <Fold title={`Earlier versions (${before.length})`}><Stack gap={3}>{before.map((m, i) => <One key={i} mail={m} now={false} />)}</Stack></Fold>}
        </Stack>
      </Card>
    </div>
  );
}
