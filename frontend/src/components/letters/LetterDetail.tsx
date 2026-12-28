/** One letter beside the list: what the app read, who has it, and the replies a person confirms or refuses. Built from the shared kit. */
import { useEffect, useRef, useState } from "react";
import type { Result } from "../../api/client";
import { lettersApi, type Letter, type LetterKind, type LetterReply, type Letters } from "../../api/letters";
import { formatDay, formatSaudi } from "../../format/when";
import { Button, ButtonLink, Fold, Notice, Row, SelectField, Small, Stack, StatusChip, TextField } from "../kit/Kit";
import { Facts, RecordHead, RecordPart } from "../kit/KitInsight";
import { PaperSign } from "../kit/PaperSign";
import { LetterAsksPart } from "./LetterAsks";
import { LetterReplyPart } from "./LetterReply";
import { LetterStagePart } from "./LetterStage";
import { calmTitle, daysLate, dueDay, initials, KIND_ORDER, KINDS, overtaken, textAway } from "./letterWords";

const itself = (id: string) => `/api/documents/${encodeURIComponent(id)}/original#page=1`; // opens in the app's own viewer (AppFileLinks)
const record = (id: string) => `/documents?open=${encodeURIComponent(id)}`;

/** Words of money or contract that code found, said so that they do not contradict what the AI read: the word may stand there without a cost. */
function signs(x: Letter): string {
  if (x.signs.length === 0) return "";
  return x.asks?.stake_none ? `The letter mentions: ${x.signs.join(", ")}. The AI found no cost, delay or claim in it, but a person looks before it goes. ` : `The letter speaks of: ${x.signs.join(", ")}. `;
}

/** `wide`: the app has written its text, which is read first; what else is known of the letter stands under it. */
export function LetterDetail({ letter: x, mayChange, onChange, onClose, wide = false }: { letter: Letter; wide?: boolean; mayChange: boolean; onChange: (r: Result<Letters>) => void; onClose: () => void }) {
  const [person, setPerson] = useState(x.person ?? "");
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => { title.current?.focus(); }, []); // where the record stands over the list (a phone), the chosen letter comes into view
  const save = async (call: Promise<Result<Letters>>) => { setBusy(true); const r = await call; setBusy(false); setError(r.ok ? null : r.error.message); if (r.ok) onChange(r); return r.ok; };
  const theirs = x.side !== "out", { type, family } = KINDS[x.kind];
  const asks = theirs && x.asks ? <LetterAsksPart asks={x.asks} documentId={x.document_id} /> : null;
  const replies = x.replies.length > 0 ? <RecordPart title="Replies"><Stack gap={3}>{x.replies.map((r) => <Reply key={r.letter} r={r} busy={busy} mayChange={mayChange} onSay={(yes) => void save(lettersApi.reply(x.letter, r.letter, yes))} />)}</Stack></RecordPart> : null;
  return (
    <>
      <RecordHead number={x.reference} title={calmTitle(x.subject)} titleRef={title} sign={<PaperSign type={theirs ? type : "correspondence"} family={theirs ? family : "unclear"} size="large" />}
        actions={<>{x.document_id ? <ButtonLink size="sm" variant={wide ? undefined : "primary"} href={itself(x.document_id)}>{x.unread ? "Open the file" : "Open the letter"}</ButtonLink> : null}{x.document_id ? <ButtonLink size="sm" href={record(x.document_id)}>In Documents</ButtonLink> : null}<Button size="sm" onClick={onClose}>{wide ? "Back to the list" : "Close"}</Button></>} />
      {error ? <Notice tone="problem">{error}</Notice> : null}
      {wide ? null : asks}
      {overtaken([x]) ? <Notice tone="warn" title="The written reply may be out of date">{overtaken([x])}</Notice> : null}
      {mayChange && theirs ? <LetterStagePart letter={x} busy={busy} onSay={(change) => save(lettersApi.stage(x.letter, change))} onSigned={(reply) => save(lettersApi.reply(x.letter, reply, true))} /> : null}
      {replies /* a reply that is there comes before the one the app could write */}
      {mayChange && x.document_id && !x.unread ? <LetterReplyPart letter={x} onMoved={() => void lettersApi.list().then(onChange)} /> : null}
      {wide ? asks : null}
      {x.due_doubt ? <Notice tone="warn" title="Check the dates">The reply is asked for before the letter&rsquo;s own date. One of the two is wrong, so it is not counted as late. If it is the log, correct it there and load the log again.</Notice> : null}
      {x.unread_dates?.length ? <Notice tone="warn" title="A date could not be read">{x.unread_dates.join(". ")}. Read it on the letter: it is not counted here.</Notice> : null}
      <Facts rows={[
        ...(x.state && theirs ? [{ key: "state", name: "Status", value: <StatusChip word={x.state} /> }] : []),
        ...([["stage", "Stage in your log", x.log_stage], ["log", "Status in your log", x.log_status], ["theirs", "Contractor\u2019s status", x.their_status], ["sent", "Sent to departments", x.sent_to], ["back", "Came back", x.came_back]] as const)
          .filter(([, , value]) => value).map(([key, name, value]) => ({ key, name, value: value! })),
        { key: "dated", name: "Dated", value: x.dated ? formatDay(x.dated) : "No date read", missing: !x.dated, from: x.date_doubt ? "check it on the letter" : undefined },
        ...(theirs ? [{ key: "due", name: "Reply asked for", value: `${dueDay(x)}${x.days_late > 0 ? `, ${daysLate(x)}` : ""}`, missing: !x.due, from: x.due_from ?? undefined }] : []),
        ...(x.document_id && !x.unread ? [] : [{ key: "file", name: "The letter itself", value: x.unread ? "Its file is here, but no letter could be read in it yet" : x.with_question ? "It came by an e-mail that stands among the TQs and CFCs: open it there" : "Not in the app", missing: true }]),
      ]} />
      {theirs && (x.kind !== "technical" || x.signs.length > 0) ? <Notice tone="quiet" title="A person decides this letter">{signs(x)}The app writes a proposal only; nothing in it is agreed before that person says so.</Notice> : null}
      {x.mails.length > 0 ? <RecordPart title="Came by e-mail"><Stack gap={3}>{x.mails.map((m, i) => <div key={`${m.at}-${i}`}>
        <span>{formatSaudi(m.at)}: {m.subject || "no subject"}</span>
        {m.body?.trim() ? <Fold title="What the e-mail says"><p className="kit-own-lines">{m.body.trim()}</p></Fold> : null}
        {m.left_out.length > 0 ? <><br /><Small>Not in the app: {m.left_out.join(", ")}. Open the e-mail to read {m.left_out.length === 1 ? "it" : "them"}.</Small></> : null}
      </div>)}</Stack></RecordPart> : null}
      {mayChange && theirs ? <RecordPart title="Change">
        <Stack gap={3}>
          <SelectField id="letter-kind" label="What it is about" value={x.kind} disabled={busy} onChange={(e) => void save(lettersApi.choose(x.letter, { kind: e.target.value as LetterKind }))} hint={x.kind_by_person ? "Set by a person" : "Suggested by the app"}>
            {KIND_ORDER.map((k) => <option key={k} value={k}>{KINDS[k].name}</option>)}
          </SelectField>
          <TextField id="letter-person" label="Who has it" value={person} maxLength={80} onChange={(e) => setPerson(e.target.value)} hint={initials(x) ? "These are initials from your log. Write the name instead and save it." : undefined} />
          <Row><Button size="sm" disabled={busy || person.trim() === (x.person ?? "")} onClick={() => void save(lettersApi.choose(x.letter, { person }))}>Save the name</Button></Row>
          <TextField id="letter-reply" label="Number of the reply" value={reply} onChange={(e) => setReply(e.target.value)} hint="Also a reply sent outside the app, if your log has it" />
          <Row><Button size="sm" disabled={busy || !reply.trim()} onClick={() => void save(lettersApi.reply(x.letter, reply.trim(), true)).then((ok) => { if (ok) setReply(""); })}>Save the reply</Button></Row>
        </Stack>
      </RecordPart> : null}
    </>
  );
}

function Reply({ r, busy, mayChange, onSay }: { r: LetterReply; busy: boolean; mayChange: boolean; onSay: (yes: boolean) => void }) {
  return (
    <Stack gap={2}>
      <span>{r.document_id ? <a className="kit-link" href={itself(r.document_id)}>{r.reference}</a> : r.reference}</span>
      {r.with_question && !r.document_id ? <Small>Its file came with a TQ or CFC e-mail and is kept there.</Small> : null}
      {!textAway(r) ? null : <Small>{r.unread ? "A file with this number is in the app, but no letter could be read in it yet." : "Its text is not in the app: only your log or a number names it."}{mayChange ? " Load its file at the foot of this page to read it here." : ""}</Small>}
      <Small>{r.link === "proposed" ? "It names this letter. Does it answer it?" : r.step ?? "Confirmed"}</Small>
      {mayChange && !r.letter.startsWith("hidden-") ? <Row>
        {r.link === "proposed" ? <Button size="sm" variant="primary" disabled={busy} onClick={() => onSay(true)}>Yes, it answers it</Button> : null}
        <Button size="sm" disabled={busy} onClick={() => onSay(false)}>{r.link === "proposed" ? "No" : "Not the reply"}</Button>
      </Row> : null}
    </Stack>
  );
}
