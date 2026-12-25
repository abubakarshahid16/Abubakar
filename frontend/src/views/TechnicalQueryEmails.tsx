/**
 * THE E-MAILS A PERSON SENDS FROM THEIR OWN MAIL PROGRAM, read before anything leaves (owner, 23 Dec 2026: "Display the recipient, email body, attachment and
 * engineering response before approval"; "Distinguish between sending a draft for internal engineering review and issuing a final approved
 * response to the contractor"). The app
 * sends neither of these files. (The check by COMPANY's engineer that the app does send stands in `TechnicalQueryCheckMail`.)
 */
import { useState } from "react";
import { returnedFileHref, technicalQueriesApi, type ReturnedDocument } from "../api/technicalQueries";
import { Button, ButtonLink, StatusChip } from "../components/kit/Kit";
import { formatWhen } from "../format/when";

function Letter({ to, subject, attachment, body, inThread, testId, toNote }: { toNote?: string; to: string; subject: string; attachment: string; body: string; inThread: boolean; testId: string }) {
  return (
    <div data-testid={testId} className="mt-2 border border-ink-600 p-4 text-base">
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 [overflow-wrap:anywhere]">
        <dt className="text-slateish-300">To</dt><dd>{to}{toNote ? <span className="block text-sm text-slateish-300">{toNote}</span> : null}</dd>
        <dt className="text-slateish-300">Subject</dt><dd>{subject}</dd>
        <dt className="text-slateish-300">Attached</dt><dd>{attachment}</dd>
        <dt className="text-slateish-300">Thread</dt><dd>{inThread ? "Joins the original e-mail" : "The original e-mail's thread was not found: this starts a new one"}</dd>
      </dl>
      <p className="mt-3 max-h-80 overflow-y-auto whitespace-pre-wrap border-t border-ink-700 pt-3" tabIndex={0} aria-label="E-mail text">{body.trim()}</p>
    </div>
  );
}

/** The draft to COMPANY's own engineer. Its own status and permission; never an approval. */
export function InternalReviewEmail({ queryId, doc, onChanged }: { queryId: string; doc: ReturnedDocument; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const mail = doc.review;
  if (!mail) return null;
  const record = async () => {
    setBusy(true);
    setProblem(null);
    const r = await technicalQueriesApi.reviewSent(queryId, mail.draft_id);
    setBusy(false);
    setAsking(false);
    if (r.ok) onChanged();
    else setProblem(r.error.message);
  };
  return (
    <details data-testid="internal-review" className="mt-4 text-base text-slateish-100">
      <summary className="cursor-pointer text-sm font-semibold">Send the draft for a check from your own mail program instead</summary>
      <div className="mt-3 flex flex-wrap items-center gap-2"><h4 id="internal-review-title" className="text-base font-semibold">E-mail for internal engineering review</h4>
        <StatusChip word={mail.status} testId="internal-review-status" />{mail.sent_at && <span className="text-sm">{formatWhen(mail.sent_at)}</span>}</div>
      <p className="mt-1">The draft for COMPANY&rsquo;s own engineer. It is not an approval, and it does not go to the contractor.</p>
      <Letter testId="internal-review-mail" to={mail.to_words} subject={mail.subject} attachment={mail.attachment} body={mail.body} inThread={mail.in_thread} />
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {mail.permitted && <ButtonLink href={returnedFileHref(queryId, doc.attachment_id, "review")} download data-testid="internal-review-file">Download the e-mail</ButtonLink>}
        {mail.permitted && !mail.sent_at && !asking && <Button data-testid="internal-review-sent" disabled={busy} onClick={() => setAsking(true)}>I have sent it</Button>}
      </div>
      {asking && <div role="group" aria-label="Record the sending" className="mt-2 flex flex-wrap items-center gap-2" data-testid="internal-review-confirm">
        <span>Did you send this e-mail from your own mail program?</span>
        <Button disabled={busy} onClick={() => void record()}>Yes, record it</Button><Button disabled={busy} onClick={() => setAsking(false)}>No</Button></div>}
      <p id="internal-review-locked" className="mt-2">{mail.locked}</p>
      {mail.sent_at && <p className="mt-1">This version was sent for review already. Do not send it twice.</p>}
      {problem && <p role="alert" className="mt-1 text-danger-500">{problem}</p>}
    </details>
  );
}

/** What the contractor's e-mail will be, in sight before the approval. The file itself is made only after it (`Prepare email`). */
export function ContractorEmailPreview({ doc }: { doc: ReturnedDocument }) {
  if (!doc.email_subject || !doc.email_body) return null;
  return <Letter testId="contractor-mail" toNote={doc.email_to ? "The address the question came from. If someone forwarded it to you, put the contractor's address in before you send." : undefined} to={doc.email_to ?? "No address the app can use: write it in your mail program"} subject={doc.email_subject}
    attachment={doc.filename.replace(/-DRAFT(?=\.\w+$)/, "")} body={doc.email_body} inThread={Boolean(doc.email_in_thread)} />;
}
