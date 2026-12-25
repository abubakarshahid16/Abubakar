/**
 * WHAT THE ASSISTANT LEARNED (owner, 25 Dec 2026: "it does not learn from your corrections yet"). After "No" the reader writes what is right; an
 * administrator's words are used at once, others wait for one. Every correction stands on one list and can be taken back. Counts learn nothing:
 * they come from the records.
 */
import { useEffect, useState } from "react";

import { changeLesson, correctAnswer, readLearned, setWay, type Learned, type Lesson } from "../../api/learned";
import { formatSaudi } from "../../format/when";
import { Button, Fold, Notice, Small, TextField } from "../kit/Kit";

const STATE: Record<Lesson["state"], string> = { "in use": "Used for new answers", waits: "Waits for an administrator", "taken back": "Not used any more" };

/** Under an answer the reader called wrong. */
export function CorrectionBox({ messageId }: { messageId: string }) {
  const [said, setSaid] = useState("");
  const [kept, setKept] = useState<Lesson["state"] | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true); setRefused(null);
    const r = await correctAnswer(messageId, said);
    setBusy(false);
    if (r.ok) setKept(r.data.may_approve ? "in use" : "waits"); else setRefused(r.error.message);
  };
  if (kept) return <p role="status"><Small>{kept === "in use" ? "Thank you. The next answers will use this." : "Thank you. The AI uses this once an administrator approves it."} You can see it, or take it back, under &ldquo;What I learned&rdquo; when you press Ask on any page.</Small></p>;
  return (
    <form className="assistant-correct" onSubmit={(e) => { e.preventDefault(); if (said.trim()) void save(); }}>
      <TextField id={`right-${messageId}`} label="What is right?" value={said} maxLength={600} onChange={(e) => setSaid(e.target.value)} hint="In a few words. The AI will remember it for the next answers." />
      {refused ? <Notice tone="problem" title="Not saved">{refused}</Notice> : null}
      <Button type="submit" variant="primary" disabled={busy || !said.trim()}>{busy ? "Saving…" : "Remember this"}</Button>
    </form>
  );
}

function One({ of: l, mayApprove, busy, onChange }: { of: Lesson; mayApprove: boolean; busy: boolean; onChange: (state: "in use" | "taken back") => void }) {
  return (
    <li>
      <p><strong>{l.said}</strong></p>
      {l.question ? <p><Small>To the question: {l.question}</Small></p> : null}
      <p><Small>{STATE[l.state]}. {l.mine ? "Written by you" : l.by ? `Written by ${l.by}` : "Written by a user"}, {formatSaudi(l.at)} Saudi time.</Small></p>
      {l.state !== "in use" && mayApprove ? <Button disabled={busy} onClick={() => onChange("in use")}>{l.state === "waits" ? "Approve and use" : "Use it again"}</Button> : null}
      {l.state !== "taken back" ? <Button disabled={busy} onClick={() => onChange("taken back")}>{l.state === "waits" ? "Do not use" : "Take it back"}</Button> : null}
    </li>
  );
}

/** In the assistant's first view: all corrections this reader may see, and how they like answers. */
export function LearnedList() {
  const [all, setAll] = useState<Learned | null>(null);
  const [typed, setTyped] = useState<string | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { let here = true; void readLearned().then((r) => { if (here && r.ok) setAll(r.data); }); return () => { here = false; }; }, []);
  const go = async (ask: () => ReturnType<typeof readLearned>) => {
    setBusy(true); setRefused(null);
    const r = await ask();
    setBusy(false);
    if (r.ok) { setAll(r.data); setTyped(null); } else setRefused(r.error.message);
  };
  if (!all?.on) return null;
  const waiting = all.lessons.filter((l) => l.state === "waits").length;
  return (
    <Fold title={waiting > 0 && all.may_approve ? `What I learned (${waiting} to approve)` : "What I learned"} testId="learned">
      <TextField id="answer-way" label="How do you like your answers?" value={typed ?? all.way} maxLength={300} onChange={(e) => setTyped(e.target.value)} hint="For example: short, with the cost first. Only for your own questions." />
      <p><Button disabled={busy || typed === null} onClick={() => void go(() => setWay(typed ?? ""))}>Save</Button></p>
      {refused ? <Notice tone="problem" title="Not saved">{refused}</Notice> : null}
      {all.lessons.length === 0
        ? <p><Small>No corrections yet. Press &ldquo;No&rdquo; under an answer that is wrong and write what is right.</Small></p>
        : <ul className="assistant-lessons">{all.lessons.map((l) => <One key={l.id} of={l} mayApprove={all.may_approve} busy={busy} onChange={(state) => void go(() => changeLesson(l.id, state))} />)}</ul>}
    </Fold>
  );
}
