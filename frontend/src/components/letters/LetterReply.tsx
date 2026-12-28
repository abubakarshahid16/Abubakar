/**
 * The reply the app writes to a letter, and its check of a letter of ours (owner, 25 Dec 2026: "the same for letters"): the text with each
 * source one press away, first what a person decides, then approve. Nothing here sends anything. Kit parts only.
 */
import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import type { Result } from "../../api/client";
import { lettersApi, NO_REPLY, type Letter, type LetterCheckMail, type LetterDraft, type Letters, type LetterSource, type LetterText } from "../../api/letters";
import { formatSaudi } from "../../format/when";
import { Button, ButtonLink, CheckField, Fold, Notice, Row, LinkButton, Small, Stack, StatusChip, TextArea, TextField } from "../kit/Kit";
import { Choices, Paper, ReadBeside, RecordPart, Steps } from "../kit/KitInsight";
import { plural } from "./letterWords";

const AGAIN_MS = 4000;
const DRAFT_WORDS: Record<string, string> = {
  waiting: "Waits for the AI", failed: "The AI did not finish", unclear: "Checked: no clear result", writing: "The AI is writing", written: "Reply drafted by the AI", approved: "Words approved",
  right: "Checked: right", incomplete: "Checked: incomplete", wrong: "Checked: wrong",
};
const STEPS = ["Check it by e-mail", "KJO decides", "Fill in the open places", "Approve the words", "Download the Word file", "Sign and send it yourself, then write its number here"];
/** The app has written a text for this letter: it is read in a wide view. */
export const hasText = (x: Letter) => !!x.draft && !["waiting", "failed", "writing"].includes(x.draft);
export const draftWords = (draft: string) => DRAFT_WORDS[draft] ?? "Checked";
const file = (letter: string, part: "letter" | "notes") => `/api/letters/${encodeURIComponent(letter)}/draft.docx?part=${part}`;
const plain = (text: string) => text.replace(/\*\*/g, "");

/** One text with its source marks as links to the page that proves the sentence. */
function Marked({ text, sources }: { text: string; sources: LetterSource[] }): ReactNode {
  return plain(text).split(/(\[S\d{1,3}\])/).map((piece, i) => {
    const n = /^\[S(\d{1,3})\]$/.exec(piece)?.[1];
    if (!n) return <Fragment key={i}>{piece}</Fragment>;
    const s = sources.find((x) => x.n === Number(n));
    return s?.document_id && s.found !== "no" ? <Page key={i} s={s}>{n}</Page> : <Fragment key={i}> (source {n} not found)</Fragment>;
  });
}
/** The letter as the contractor reads it, its open places strong. A source that was not found is still said: it is no detail. */
function Clean({ text, sources }: { text: string; sources: LetterSource[] }): ReactNode {
  const lost = (n: string) => { const s = sources.find((x) => x.n === Number(n)); return !s?.document_id || s.found === "no"; };
  return plain(text).replace(/\s*\[S(\d{1,3})\]/g, (_all, n: string) => (lost(n) ? ` (source ${n} not found)` : "")).split(/(\[[^\]]*\])/).map((x, i) => (i % 2 ? <strong key={i}>{x}</strong> : <Fragment key={i}>{x}</Fragment>));
}
function Page({ s, children }: { s: LetterSource; children: ReactNode }) {
  return <sup><a className="kit-link" title={`${s.name}${s.clause ? `, ${s.clause}` : ""}, page ${s.page}: \u201c${s.quote}\u201d`} aria-label={`Source ${s.n}: ${s.name}, page ${s.page}`}
    href={`/api/documents/${encodeURIComponent(s.document_id ?? "")}/original#page=${s.page}`} data-quote={s.quote}>{children}</a></sup>;
}
function Points({ lines, sources }: { lines: string[]; sources: LetterSource[] }) {
  return <ul className="kit-list">{lines.map((x, i) => <li key={i}><Marked text={x} sources={sources} /></li>)}</ul>;
}

/** Words a person typed and did not save, for as long as this page is open: another letter may be looked at meanwhile. */
interface Unsaved { base: LetterText; subject: string; refs: string; words: string }
const unsaved = new Map<string, Unsaved>();
/** The same for a wish to the AI; once asked for, it goes when a newer text than the one it speaks of has come. */
const wishes = new Map<string, { words: string; asked: number | null }>();

/** "[COMPANY to confirm: 9 December 2031]": a date the AI proposes, taken with one press. Anything else is written by a person. */
const MONTH = "(?:January|February|March|April|May|June|July|August|September|October|November|December)";
const PROPOSED = new RegExp(`^\\[\\s*COMPANY to confirm:\\s*(\\d{1,2} ${MONTH} \\d{4}|${MONTH} \\d{1,2}, \\d{4})\\s*\\]$`);
/** A blank stands in the list with single spaces, in the letter perhaps over a line's end. */
const taken = (text: string, blank: string, value: string) =>
  text.replace(new RegExp(blank.split(" ").map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("\\s+"), "g"), () => value);

/** `onMoved`: the list says how far each letter is, so it is read again when this one moved on. */
export function LetterReplyPart({ letter: x, onMoved }: { letter: Letter; onMoved?: () => void }) {
  const [draft, setDraft] = useState<LetterDraft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<LetterText | null>(() => unsaved.get(x.letter)?.base ?? null); // the text a person is changing: it stays on the page when a newer one arrives
  const take = (r: Result<LetterDraft>) => { if (r.ok) { setDraft(r.data); setError(null); } else setError(r.error.message); return r.ok; };
  const press = async (call: Promise<Result<LetterDraft>>) => { setBusy(true); const good = take(await call); setBusy(false);
    if (!good) void lettersApi.draft(x.letter).then((r) => { if (r.ok) setDraft(r.data); }); // refused: what stands now is shown under the reason
    return good; };
  const step = draft?.step;
  useEffect(() => { void lettersApi.draft(x.letter).then(take); }, [x.letter, x.draft]); // also when "write all" or another person moved it
  const at = draft ? [draft.step, draft.text?.version, draft.text?.approved_at, draft.failed].join("|") : null;
  useEffect(() => { // the AI ended without a newer text: the wish was not met, so its words stay
    const wish = wishes.get(x.letter);
    if (draft && !draft.step && wish && wish.asked !== null && (draft.text?.version ?? 0) <= wish.asked) wish.asked = null;
  }, [draft, x.letter]);
  const seen = useRef<string | null>(null), moved = useRef(onMoved);
  useEffect(() => { moved.current = onMoved; }, [onMoved]);
  useEffect(() => { if (at && seen.current && at !== seen.current) moved.current?.(); if (at) seen.current = at; }, [at]);
  useEffect(() => {
    if (!step) return;
    const t = setInterval(() => void lettersApi.draft(x.letter).then(take), AGAIN_MS);
    return () => clearInterval(t);
  }, [step, x.letter]);
  const ours = x.side === "out", there = !ours && x.replies.length > 0, title = ours ? "Is this letter right?" : there ? "A reply by the app" : "Our reply";
  if (!draft) return error ? <RecordPart title={title}><Notice tone="problem">{error}</Notice></RecordPart> : null;
  const { failed } = draft, text = editing ?? draft.text;
  const newer = editing && draft.text && draft.text.version !== editing.version;
  const write = (remark?: string) => press(lettersApi.write(x.letter, remark));
  return (
    <RecordPart title={title}>
      <Stack gap={3}>
        {error ? <Notice tone="problem">{error}</Notice> : null}
        {failed && !step ? <Notice tone="warn">{failed}</Notice> : null}
        {step ? <Notice tone="quiet" title={step === "waiting" ? "Waits for the AI" : ours ? "The AI is checking this letter" : "The AI is writing the reply"}>
          <Stack gap={3}>
            <span>{step === "waiting" ? "One letter is written at a time, and replies to TQs and CFCs go first." : `It opens the contract, the standards and the letters of both sides${draft.pages_read ? `: ${plural(draft.pages_read, "page")} read` : ""}. This takes some minutes. You can go on working.`}</span>
            <span><Button size="sm" disabled={busy} onClick={() => void press(lettersApi.stopDraft(x.letter))}>Stop</Button></span>
          </Stack>
        </Notice> : null}
        {!text && !step ? <Stack gap={3}>
          <span>{ours ? "The app can check this letter against the contract, the standards and the letters of both sides, and correct it." : there ? `${x.replies.some((r) => r.link === "confirmed") ? "A reply is on record already" : "A letter that may be the reply was found"}, see above. The app can write its own, so that you can compare the two.` : "The app can write the reply from the contract, the standards and the letters of both sides, each point with its page."}</span>
          <span><Button size="sm" variant={there ? undefined : "primary"} disabled={busy} onClick={() => void write()}>{ours ? "Check this letter" : there ? "Write one to compare" : "Write the reply"}</Button></span>
        </Stack> : null}
        {newer ? <Notice tone="warn" title="A newer text was written meanwhile">Your words are still here, but they can no longer be saved. Copy what you need, then press Cancel to read the newer text.</Notice> : null}
        {text ? <Written key={text.version} draft={draft} letter={x} text={text} busy={busy || !!step} press={press} onWrite={write} editing={!!editing} onEdit={(on) => { unsaved.delete(x.letter); setEditing(on ? text : null); }} /> : null}
        {text ? null : <CheckMails draft={draft} />}
      </Stack>
    </RecordPart>
  );
}

const CheckMails = ({ draft }: { draft: LetterDraft }) => <>{draft.check_mails.map((m) => <CheckMail key={`${m.at}${m.version}`} mail={m} now={m.version === draft.text?.version} />)}</>;
/** The reply mailed to our own reviewer, and the answer. An answer changes nothing by itself. */
function CheckMail({ mail: m, now }: { mail: LetterCheckMail; now: boolean }) {
  const which = now ? "this text" : `text ${m.version}`, when = `${formatSaudi(m.at)} Saudi time`, to = m.to ? ` to ${m.to}` : "";
  return (
    <Stack gap={2}>
      <Small>{m.state === "sent" ? `Sent for a check${to} on ${when}, ${which}.${m.kind === "decide" ? " It asks for a decision." : ""}${m.answers.length === 0 ? " No answer yet." : ""}`
        : m.state === "sending" ? `Being sent for a check${to} now, ${which}.` : m.state === "failed" ? `The e-mail for a check could not be sent (${which}). The app tries again by itself. After five refused tries it stops.`
        : `It is not known whether the e-mail of ${when} went out (${which}). Look in the mailbox.`}</Small>
      {m.answers.map((a, i) => <Notice key={i} tone="quiet" title={`Answer by e-mail, ${formatSaudi(a.at)} Saudi time`}><span className="kit-own-lines">{a.words}</span></Notice>)}
    </Stack>
  );
}

function Written({ draft, letter: x, text: t, busy, press, onWrite, editing, onEdit }: { draft: LetterDraft; letter: Letter; text: LetterText; busy: boolean; press: (c: Promise<Result<LetterDraft>>) => Promise<boolean>; onWrite: (remark?: string) => Promise<boolean>; editing: boolean; onEdit: (on: boolean) => void }) {
  const kept = editing ? unsaved.get(x.letter) : undefined;
  const [subject, setSubject] = useState(kept?.subject ?? t.subject);
  const [words, setWords] = useState(kept?.words ?? t.letter);
  const [refs, setRefs] = useState(kept?.refs ?? t.references.join("\n"));
  useEffect(() => { if (editing) unsaved.set(x.letter, { base: t, subject, refs, words }); }, [editing, x.letter, t, subject, refs, words]);
  const wish = wishes.get(x.letter);
  const [remark, setRemark] = useState(wish && (wish.asked === null || wish.asked >= t.version) ? wish.words : "");
  const wishFor = (said: string, asked: number | null = null) => { setRemark(said); wishes.set(x.letter, { words: said, asked }); };
  const points = t.points_key ?? "", [settledFor, setSettledFor] = useState<string | null>(null), settled = settledFor === points; // a tick for other points is none for these
  const [proof, setProof] = useState(false);
  const ours = x.side === "out", open = t.decide.length + t.faults.length;
  const right = ours && t.result === "right";
  const mail = !ours && x.replies.length > 0 ? null : draft.check_send, went = draft.check_mails.some((m) => m.version === t.version && m.state !== "failed");
  const toDo = t.approved_at ? 4 : t.blanks.length > 0 ? (t.choices.length > 0 ? 1 : 2) : open > 0 && !settled ? 1 : 3;
  const at = toDo < 3 && mail?.can && !went ? 0 : toDo; // the check by e-mail stops nobody: without it the other steps go on
  const fill = () => { onEdit(true); requestAnimationFrame(() => { const box = document.getElementById("draft-text") as HTMLTextAreaElement | null, from = t.letter.indexOf(t.blanks[0] ?? "["); box?.focus(); if (box && from >= 0) box.setSelectionRange(from, from + (t.blanks[0]?.length ?? 1)); }); };
  const places = <LinkButton tone="action" disabled={busy} onClick={fill}>fill in {plural(t.blanks.length, "place")}</LinkButton>;
  const next = editing ? "Next: change the words, then press Save the text."
    : at === 0 ? "Next: send the reply to yourself for checking. It arrives with the points to decide."
    : at === 4 ? <>Next: download the Word file, sign it and send it yourself. Then <LinkButton tone="action" onClick={() => document.getElementById("letter-reply")?.focus()}>write the number of the reply</LinkButton> here, so that the letter counts as answered.</>
    : at === 3 ? "Next: read the letter once more, then approve the words."
    : t.blanks.length > 0 ? <>Next: {t.choices.length > 0 ? `KJO decides ${plural(t.choices.length, "point")}, then ` : ""}{places}.</>
    : `Next: settle ${plural(open, "point")}, then tick that it is done.`;
  // the same press stands on top and under the letter: whoever has read to its end looks for it there
  const send = mail && !editing ? <Button size="sm" variant={at === 0 ? "primary" : undefined} disabled={busy || !mail.can} onClick={() => void press(lettersApi.sendForCheck(x.letter, t.version, went))}>{went ? "Send it to me again" : "Send to me for checking"}</Button> : null;
  const where = mail ? <Small>{mail.can ? `It goes ${mail.to ? `to ${mail.to}, ` : "to "}the one review address set in the app.` : mail.why}</Small> : null;
  const marked = (x: string) => <Marked text={x} sources={t.sources} />;
  const paper = editing ? <Stack gap={3}>
    <TextField id="draft-subject" label="Subject" disabled={busy} value={subject} maxLength={300} onChange={(e) => setSubject(e.target.value)} />
    <TextArea id="draft-references" disabled={busy} label="Reference, one line each" rows={3} value={refs} maxLength={4000} onChange={(e) => setRefs(e.target.value)} />
    <TextArea id="draft-text" disabled={busy} label="The letter" rows={18} value={words} maxLength={20000} onChange={(e) => setWords(e.target.value)} hint="[S1] marks a source. The marks are not in the Word file of the letter." />
    <Row><Button size="sm" variant="primary" disabled={busy || !words.trim() || !subject.trim()} onClick={() => void press(lettersApi.edit(x.letter, t.version, subject, refs.split("\n").map((r) => r.trim()).filter(Boolean), words)).then((saved) => { if (saved) onEdit(false); })}>Save the text</Button><Button size="sm" onClick={() => { onEdit(false); setWords(t.letter); setSubject(t.subject); setRefs(t.references.join("\n")); }}>Cancel</Button></Row>
    <CheckMails draft={draft} />
  </Stack> : <Stack gap={3}>
    <Row><StatusChip word={t.approved_at ? "Approved" : "AI, to be checked"} /><Small>{ours && !right ? "The letter, corrected" : `Text ${t.version}`}{t.by_person ? ", changed by a person" : ""}</Small></Row>
    <Paper label={ours ? "The letter, corrected" : "The reply"}>
      <Stack gap={4}>
        <strong>{t.subject}</strong>
        {t.references.length > 0 ? <Small>Reference: {t.references.join("; ")}</Small> : null}
        {t.letter.split(/\n\s*\n/).map((p, i) => <p key={i} className="kit-own-lines">{proof ? marked(p) : <Clean text={p} sources={t.sources} />}</p>)}
      </Stack>
    </Paper>
    <Row>
      {send}
      <ButtonLink size="sm" variant={t.approved_at ? "primary" : undefined} href={file(x.letter, "letter")}>Word file of the letter</ButtonLink>
      <Button size="sm" variant={at > 0 && t.blanks.length > 0 && !t.approved_at ? "primary" : undefined} disabled={busy} onClick={() => onEdit(true)}>Change the text</Button>
    </Row>
    {send && !went ? where : null}
    <CheckMails draft={draft} />
    <CheckField id="draft-proof" label="Show the source of each sentence" checked={proof} onChange={(e) => setProof(e.target.checked)} />
  </Stack>;
  const beside = <Stack gap={6}>
    {t.verdict ? <Notice tone={right ? "quiet" : "warn"} title={plain(t.verdict)}>{t.findings.length > 0 ? <Points lines={t.findings} sources={t.sources} /> : right ? "Nothing to correct was found." : "It names no single fault. Read its notes and the letter."}</Notice> : null}
    {t.choices.length > 0 ? <RecordPart title={`What KJO decides (${t.choices.length})`}><Choices rows={t.choices.map((c, i) => ({ key: String(i), question: <>{marked(c.question)}{c.agree ? <Small> The letter already says so: nothing to do if you agree.</Small> : null}</>, yes: c.yes ? marked(c.yes) : null, no: c.no ? marked(c.no) : null,
      more: c.more.length > 0 ? <Fold title="Reasons and exact words"><Stack gap={2}>{c.more.map(([label, said], k) => <span key={k}>{label ? <strong>{label}: </strong> : null}{marked(said)}</span>)}</Stack></Fold> : undefined }))} /></RecordPart> : null}
    {t.blanks.length > 0 ? <Notice tone="warn" title={`Fill in (${t.blanks.length})`}><Points lines={t.blanks.map((b) => b.replace(/^[[(]\s*COMPANY\s*:?\s*(?:to fill in|fill in|to|has to|must)?[: ]*|[\])]$/gi, "") || b)} sources={[]} />
      {editing || t.approved_at || !t.blanks.some((b) => PROPOSED.test(b)) ? null : <Row>{t.blanks.flatMap((b) => { const value = PROPOSED.exec(b)?.[1]; return value ? [<Button key={b} size="sm" disabled={busy} onClick={() => void press(lettersApi.edit(x.letter, t.version, taken(t.subject, b, value), t.references.map((r) => taken(r, b, value)), taken(t.letter, b, value)))}>{`Use ${value}`}</Button>] : []; })}</Row>}
    </Notice> : null}
    {t.faults.length > 0 ? <Notice tone="warn" title="Check before you use it"><Points lines={t.faults} sources={[]} /></Notice> : null}
    {t.sent_back?.length ? <Fold title={`A second AI reader sent ${plural(t.sent_back.length, "point")} back, and the letter was written again`}><Stack gap={3}><Small>Nothing to tick here. See whether the letter now settles each one.</Small><Points lines={t.sent_back} sources={[]} /></Stack></Fold> : null}
    {t.first_letter ? <Fold title="The first writing, before the second AI reader"><Stack gap={2}>{t.first_letter.split("\n").filter((line) => line.trim()).map((line, i) => <span key={i}>{marked(line)}</span>)}</Stack></Fold> : null}
    {t.approved_at ? <Small>Words approved by {t.approved_by} on {formatSaudi(t.approved_at)}. Nothing was sent: the COMPANY Representative signs the letter.</Small> : editing ? null : <Stack gap={3}>
      {open > 0 && t.blanks.length === 0 ? <CheckField id="draft-settled" label={`I have settled the ${plural(open, "point")} above`} checked={settled} onChange={(e) => setSettledFor(e.target.checked ? points : null)} /> : null}
      <Row><Button size="sm" variant={at === 3 ? "primary" : undefined} disabled={busy || t.blanks.length > 0 || (open > 0 && !settled)} onClick={() => void press(lettersApi.approve(x.letter, t.version, settled, t.points_key))}>Approve the words</Button><Small>{t.blanks.length > 0 ? `Not yet: ${plural(t.blanks.length, "place")} in the letter ${t.blanks.length === 1 ? "is" : "are"} still open. Fill ${t.blanks.length === 1 ? "it" : "them"} in with Change the text.` : open > 0 && !settled ? "Not yet: tick first that the points above are settled." : "Approving sends nothing. The COMPANY Representative signs the letter."}</Small></Row>
    </Stack>}
    {editing ? null : <Fold title="Ask the AI to change it">
      <Stack gap={3}>
        <TextArea id="draft-remark" label="What should be different?" rows={3} value={remark} maxLength={4000} onChange={(e) => wishFor(e.target.value)} hint="For example your answer to a point that KJO decides" />
        <Row><Button size="sm" disabled={busy || !remark.trim()} onClick={() => { wishFor(remark, t.version); void onWrite(remark.trim()); }}>Write it again</Button></Row>
      </Stack>
    </Fold>}
    {editing || draft.step || t.approved_at || (!ours && x.replies.length > 0) ? null : <Row>
      <Button size="sm" disabled={busy} onClick={() => void onWrite()}>{ours ? "Check it afresh from the papers" : "Write it afresh from the papers"}</Button>
      <Small>The AI starts anew without looking at this text. Text {t.version} stays stored, but this page then shows the new one.</Small>
    </Row>}
    <Fold title={t.notes.length > 0 ? `Notes for us, never sent (${t.notes.length})` : "What it was written from"}>
      <Stack gap={3}>
        {t.notes.length > 0 ? <Points lines={t.notes} sources={t.sources} /> : null}
        <Small>{t.by_person ? "" : `The AI opened ${plural(t.pages, "page")} of ${plural(t.papers, "paper")}. `}Each number behind a sentence opens its page.</Small>
        <Row><ButtonLink size="sm" href={file(x.letter, "notes")}>Notes and sources (Word, for us only)</ButtonLink></Row>
      </Stack>
    </Fold>
  </Stack>;
  if (!ours && x.replies.length > 0) return <Stack gap={4}>
    <Notice tone="warn" title="Only to compare">{x.replies.some((r) => r.link === "confirmed") ? "This letter has a reply on record already" : "A letter that may be the reply was found"}. Do not send this text as well.</Notice>
    <ReadBeside paper={paper} beside={beside} />
  </Stack>;
  return ours ? <ReadBeside paper={paper} beside={beside} /> : <Stack gap={4}>
    <Stack gap={2}>
      <Steps label="From this text to the letter" names={STEPS} at={at} left={went ? [] : [0]} />
      <span>{next}</span>
      {send ? <Row>{send}{where}</Row> : null}
      <Small>The app never sends a letter to the contractor.</Small>
    </Stack>
    <ReadBeside paper={paper} beside={beside} />
  </Stack>;
}

/** One press for every letter that has no text yet; how far it is; and the file with all checks. */
export function WriteTheLetters({ letters, ours, onRead }: { letters: Letters; ours: boolean; onRead: (r: Result<Letters>) => void }) {
  const [asking, setAsking] = useState(false);
  const mine = letters.rows.filter((x) => (ours ? x.side === "out" : x.side !== "out" && x.state === NO_REPLY) && x.document_id && !x.unread);
  const going = letters.rows.filter((x) => x.draft === "waiting" || x.draft === "writing").length, left = mine.filter((x) => !x.draft || x.draft === "failed").length;
  const checked = ours && letters.rows.some((x) => x.side === "out" && x.draft && !["waiting", "writing", "failed"].includes(x.draft));
  useEffect(() => {
    if (going === 0) return;
    const t = setInterval(() => void lettersApi.list().then(onRead), 2 * AGAIN_MS);
    return () => clearInterval(t);
  }, [going, onRead]);
  const download = checked ? <ButtonLink size="sm" href="/api/letters/checks.docx">All checks in one Word file</ButtonLink> : null;
  if (going > 0) return <Notice tone="quiet" title={`The AI is working on ${plural(going, "letter")}`}><Stack gap={3}><span>One after another, some minutes each. You can go on working.</span>{download}</Stack></Notice>;
  if (left === 0) return download;
  const start = async () => { setAsking(true); onRead(await lettersApi.writeAll(ours ? "ours" : "open")); setAsking(false); };
  return (
    <Notice tone="quiet" title={ours ? "Are our letters right?" : "Replies written by the app"}>
      <Stack gap={3}>
        <span>{ours ? `The app can check ${plural(left, "letter")} of ours against the contract and correct what is wrong.` : `The app can write a reply to ${plural(left, "open letter")}. A person checks each one. The app never sends a letter to the contractor.`}</span>
        <Row><Button size="sm" disabled={asking} onClick={() => void start()}>{ours ? `Check ${plural(left, "letter")}` : `Write ${plural(left, "reply", "replies")}`}</Button>{download}</Row>
      </Stack>
    </Notice>
  );
}
