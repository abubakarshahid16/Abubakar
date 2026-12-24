import type { CheckMail } from "../api/technicalQueries";
import { Card, Fold, Small, Stack } from "../components/kit/Kit";
import { formatWhen } from "../format/when";

function One({ mail, now }: { mail: CheckMail; now: boolean }) {
  const which = now ? "this version" : `version ${mail.version ?? "before"}`;
  return (
    <div data-testid="check-mail">
      <p>{mail.state === "sent" ? `Sent for a check on ${formatWhen(mail.at)}, ${which}.` : mail.state === "sending" ? `Being sent now, ${which}.`
        : mail.state === "failed" ? `The e-mail for a check could not be sent (${which}). The app stops after five tries.`
        : `It is not known whether the e-mail of ${formatWhen(mail.at)} went out (${which}). Look in the mailbox.`}{mail.kind === "decide" ? " It says: needs your decision." : ""}</p>
      {mail.answers.map((a, i) => (
        <blockquote key={i} className="mt-2 border-l-4 border-solid pl-3" data-testid="check-mail-answer">
          <Small>The engineer answered on {formatWhen(a.at)}</Small>
          <p className="whitespace-pre-line">{a.words}</p>
        </blockquote>
      ))}
      {mail.state === "sent" && mail.answers.length === 0 && <Small>No answer yet.</Small>}
    </div>
  );
}

/** What went by e-mail to COMPANY's own engineer, and what came back (owner, 25 Dec 2026). An answer changes nothing by itself. */
export function TechnicalQueryCheckMail({ mails, version }: { mails: CheckMail[]; version: number | null }) {
  const [first, ...before] = mails;
  if (!first) return null;
  return (
    <div className="mt-4">
      <Card title="Check by your engineer, by e-mail">
        <Stack gap={3}>
          <One mail={first} now={first.version === version} />
          {first.answers.length > 0 && <Small>The answer changes nothing by itself. The text of the earlier e-mail is left out here; the whole answer is in the mailbox.</Small>}
          {before.length > 0 && <Fold title={`Earlier versions (${before.length})`}><Stack gap={3}>{before.map((m, i) => <One key={i} mail={m} now={false} />)}</Stack></Fold>}
        </Stack>
      </Card>
    </div>
  );
}
