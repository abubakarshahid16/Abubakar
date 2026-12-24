/** One letter: what the app read, who has it, and the replies a person confirms or refuses. Built from the shared kit. */
import { useState } from "react";
import type { Result } from "../../api/client";
import { lettersApi, type Letter, type LetterKind, type LetterReply, type Letters } from "../../api/letters";
import { formatDay } from "../../format/when";
import { Button, ButtonLink, LinkButton, Notice, Row, SectionTitle, SelectField, Small, Stack, StatusChip, TextField } from "../kit/Kit";
import { daysLate, dueDay, dueDoubt, KIND_WORDS } from "./letterWords";

const paper = (id: string) => `/documents?open=${encodeURIComponent(id)}`;

export function LetterDetail({ letter: x, mayChange, error, onChange, onBack }: {
  letter: Letter; mayChange: boolean; error: string | null; onChange: (r: Result<Letters>) => void; onBack: () => void;
}) {
  const [person, setPerson] = useState(x.person ?? "");
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async (call: Promise<Result<Letters>>) => { setBusy(true); const r = await call; setBusy(false); onChange(r); return r.ok; };
  return (
    <Stack gap={4} label={`Letter ${x.reference}`}>
      <Row><LinkButton tone="action" onClick={onBack}>← All letters</LinkButton></Row>
      {error ? <Notice tone="problem">{error}</Notice> : null}
      <Stack gap={2}>
        <SectionTitle>{x.subject ?? "The subject could not be read"}</SectionTitle>
        <Small>{x.reference}{x.dated ? `, dated ${formatDay(x.dated)}` : ", no date read"}{x.date_doubt ? " (check the date on the letter)" : ""}</Small>
        <Row>{x.state ? <StatusChip word={x.state} /> : null}{x.document_id ? <ButtonLink size="sm" href={paper(x.document_id)}>Open the letter</ButtonLink> : <Small>The letter itself is not in the app.</Small>}</Row>
      </Stack>
      {x.side !== "out" ? <p>Reply asked for: {dueDay(x)}{x.days_late > 0 ? `, ${daysLate(x)}` : ""}{x.due_from ? ` (${x.due_from})` : ""}.</p> : null}
      {dueDoubt(x) ? <Notice tone="warn" title="Check the dates">The reply is asked for before the letter&rsquo;s own date. One of the two dates is wrong.</Notice> : null}
      {x.kind !== "technical" && x.side !== "out" ? <Notice tone="quiet" title="A person decides this letter">{x.signs.length > 0 ? `The app saw: ${x.signs.join(", ")}.` : "It is not clearly a technical letter."} The app writes no reply to it.</Notice> : null}
      {x.replies.length > 0 ? <Stack gap={2}><SectionTitle>Replies</SectionTitle>{x.replies.map((r) => <Reply key={r.letter} r={r} busy={busy} mayChange={mayChange} onSay={(yes) => void save(lettersApi.reply(x.letter, r.letter, yes))} />)}</Stack> : null}
      {mayChange && x.side !== "out" ? <>
        <Row gap={3}>
          <TextField id="letter-reply" label="Answered by another letter" value={reply} onChange={(e) => setReply(e.target.value)} hint="Its number, also if it was sent outside the app" />
          <Button size="sm" disabled={busy || !reply.trim()} onClick={() => void save(lettersApi.reply(x.letter, reply.trim(), true)).then((ok) => { if (ok) setReply(""); })}>Save the reply</Button>
        </Row>
        <Row gap={3}>
          <TextField id="letter-person" label="With" value={person} maxLength={80} onChange={(e) => setPerson(e.target.value)} hint="The person who has this letter" />
          <Button size="sm" disabled={busy || person.trim() === (x.person ?? "")} onClick={() => void save(lettersApi.choose(x.letter, { person }))}>Save the name</Button>
        </Row>
        <SelectField id="letter-kind" label="Kind" value={x.kind} disabled={busy} onChange={(e) => void save(lettersApi.choose(x.letter, { kind: e.target.value as LetterKind }))} hint={x.kind_by_person ? "Set by a person" : "Suggested by the app"}>
          {(Object.keys(KIND_WORDS) as LetterKind[]).map((k) => <option key={k} value={k}>{KIND_WORDS[k]}</option>)}
        </SelectField>
      </> : null}
    </Stack>
  );
}

function Reply({ r, busy, mayChange, onSay }: { r: LetterReply; busy: boolean; mayChange: boolean; onSay: (yes: boolean) => void }) {
  return (
    <Row gap={3}>
      <span>{r.document_id ? <a className="kit-link" href={paper(r.document_id)}>{r.reference}</a> : r.reference}{r.step ? `, ${r.step.toLowerCase()}` : ""}</span>
      {r.link === "proposed" ? <Small>This letter names the number. Does it answer the letter?</Small> : <Small>Confirmed</Small>}
      {mayChange && r.link === "proposed" ? <Button size="sm" variant="primary" disabled={busy} onClick={() => onSay(true)}>Yes, it answers it</Button> : null}
      {mayChange ? <Button size="sm" disabled={busy} onClick={() => onSay(false)}>{r.link === "proposed" ? "No" : "Not the reply"}</Button> : null}
    </Row>
  );
}
