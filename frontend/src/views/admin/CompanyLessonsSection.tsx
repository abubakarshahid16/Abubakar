/**
 * Administration: "What the app learns from your engineers" (owner, 27 Dec 2026). Approved replies that a person changed, each with the app's
 * text, the approved text and the clause behind it. An approved answer can be wrong too, so it teaches only after a look at its clause.
 */
import { useEffect, useState } from "react";

import { decideCompanyLesson, readCompanyLessons, type CompanyLesson, type CompanyLessons, type LessonWish } from "../../api/companyLessons";
import { Button, Card, Fold, Notice, Row, Small, Stack } from "../../components/kit/Kit";
import { formatWhen } from "../../format/when";

const STATE: Record<CompanyLesson["state"], string> = {
  waits: "Not used yet", checking: "The AI is reading the clause", "in use": "Used as an example", "to check": "Engineer's answer to check", "not used": "Not used",
};
/** While an answer is checked the list is read again this often. */
const AGAIN = 5000;
const Lines = ({ text }: { text: string }) => <p className="whitespace-pre-line">{text}</p>;

function One({ of: l, busy, onWish }: { of: CompanyLesson; busy: boolean; onWish: (wish: LessonWish) => void }) {
  const check = l.state === "to check";
  return (
    <li>
      <Fold title={`${l.name}: ${STATE[l.state]}`}>
        <Stack gap={3}>
          {check ? <Notice tone="warn" title="The clause may not support this answer">{l.why ?? "Read the clause before you decide."} It teaches nothing until you decide. The approval stays as it is.</Notice>
            : l.why && <Small>{l.why}</Small>}
          {l.idle && <Notice tone="warn">{l.idle}</Notice>}
          {l.settled && l.state === "in use" && <Small>An administrator read the clause and decided to use it.</Small>}
          {l.not_all && <Small>{l.not_all}</Small>}
          {l.own_case && <Small>{l.own_case}</Small>}
          {l.reason && <div><strong>What the person wrote</strong><Lines text={l.reason} /></div>}
          <div><strong>The approved answer</strong><Lines text={l.theirs} /></div>
          {l.clauses.length > 0 && <div><strong>{l.settled || check ? "What the AI pointed to" : "The clause behind it"}</strong>{l.clauses.map((c, n) => <p key={n}>{c.paper}: &ldquo;{c.quote}&rdquo;</p>)}</div>}
          {l.ours ? <Fold title="What the app had written"><Lines text={l.ours} /></Fold> : <Small>The app&apos;s own text before the change was not kept.</Small>}
          <Fold title="The question"><Lines text={l.asks} /></Fold>
          <Small>Approved {formatWhen(l.at)}.</Small>
          <Row>
            {(l.state === "waits" || l.state === "not used") && <Button variant="primary" disabled={busy} onClick={() => onWish("use")}>Use as example</Button>}
            {check && <Button disabled={busy} onClick={() => onWish("settle")}>I read the clause: use it</Button>}
            {check && <Button disabled={busy} onClick={() => onWish("use")}>Check again</Button>}
            {l.state !== "not used" && <Button disabled={busy} onClick={() => onWish("leave")}>{l.state === "in use" ? "Take it back" : "Do not use"}</Button>}
          </Row>
        </Stack>
      </Fold>
    </li>
  );
}

export function CompanyLessonsSection() {
  const [now, setNow] = useState<CompanyLessons | null>(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const checking = Boolean(now?.lessons.some((l) => l.state === "checking"));

  useEffect(() => { let here = true; void readCompanyLessons().then((r) => { if (here && r.ok) setNow(r.data); }); return () => { here = false; }; }, []);
  useEffect(() => {
    if (!checking) return;
    let here = true;
    const timer = setInterval(() => { void readCompanyLessons().then((r) => { if (here && r.ok) setNow(r.data); }); }, AGAIN);
    return () => { here = false; clearInterval(timer); };
  }, [checking]);
  if (!now?.on) return null;

  const decide = async (l: CompanyLesson, wish: LessonWish) => {
    setBusy(true); setFailure(null);
    const r = await decideCompanyLesson(l, wish);
    setBusy(false);
    if (r.ok) setNow(r.data); else setFailure(r.error.message);
  };
  return (
    <Card title="What the app learns from your engineers">
      <Stack gap={3}>
        <p>When an engineer corrects a reply and it is approved, the correction can become an example for later replies. An engineer can be wrong too, so the AI first reads the clause behind the answer.</p>
        {now.missing && <Notice tone="warn" title="Learning waits">{now.missing}</Notice>}
        {failure && <Notice tone="problem" title="Not saved">{failure}</Notice>}
        {now.lessons.length > 0 ? <ul>{now.lessons.map((l) => <One key={`${l.source}-${l.source_id}-${l.version}`} of={l} busy={busy} onWish={(wish) => void decide(l, wish)} />)}</ul>
          : !now.missing && <p>No corrected reply is approved yet. A short remark on a wrong reply helps most.</p>}
        {!now.missing && <Small>{now.kept_out} test {now.kept_out === 1 ? "question is" : "questions are"} kept out, so that a test stays fair.</Small>}
        {now.unchanged > 0 && <Small>{now.unchanged} approved {now.unchanged === 1 ? "reply was" : "replies were"} not changed in {now.unchanged === 1 ? "its" : "their"} decision, so there is nothing to learn from {now.unchanged === 1 ? "it" : "them"}.</Small>}
        {now.hidden > 0 && <Small>{now.hidden} more corrected {now.hidden === 1 ? "reply is" : "replies are"} left out: the app does not know all their papers, or you may not open one of them.</Small>}
      </Stack>
    </Card>
  );
}
