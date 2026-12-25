/** What a letter asks and what it can cost us, in two lines: the AI's reading, each line with the letter's own words behind its page. */
import { useEffect, useState } from "react";
import type { Result } from "../../api/client";
import { lettersApi, type LetterAsks, type LetterLine, type Letters } from "../../api/letters";
import { Button, Notice, Small, Stack } from "../kit/Kit";
import { Facts, RecordPart } from "../kit/KitInsight";
import { plural } from "./letterWords";

const AGAIN_MS = 5000;
const NOT_SHOWN = "The AI could not show this in the letter\u2019s own words. Read the letter.";

/** The letter's own words under the sentence, with their page. */
function Words({ line, documentId }: { line: LetterLine; documentId: string | null }) {
  return <>The letter: &ldquo;{line.words}&rdquo; {documentId ? <a className="kit-link kit-nowrap" href={`/api/documents/${encodeURIComponent(documentId)}/original#page=${line.page}`} data-quote={line.words.replace(/^\u2026 | \u2026$/g, "")}>Page {line.page}</a> : null}</>;
}
const shown = (key: string, name: string, line: LetterLine | null, documentId: string | null, none: string) => ({
  key, name, value: line ? line.text ?? "See the letter\u2019s words" : none, missing: !line?.text, from: line ? <Words line={line} documentId={documentId} /> : undefined,
});

export function LetterAsksPart({ asks: a, documentId }: { asks: LetterAsks; documentId: string | null }) {
  return (
    <RecordPart title="In two lines">
      <Stack gap={3}>
        <Facts rows={[
          shown("asks", "They ask", a.asks, documentId, NOT_SHOWN),
          shown("stake", "It can cost us", a.stake, documentId, a.stake_none ? "The letter names no cost, delay or claim." : NOT_SHOWN),
        ]} />
        <Small>The AI&rsquo;s reading, to be checked by the contract person.{a.read < a.of ? ` It read the first ${a.read} of ${a.of} pages.` : ""}</Small>
      </Stack>
    </RecordPart>
  );
}

/** One press for all open letters; then how far it is. Gone when nothing is left to read. */
export function ReadTheLetters({ letters, onRead }: { letters: Letters; onRead: (r: Result<Letters>) => void }) {
  const [asking, setAsking] = useState(false);
  const { asks_busy: busy, asks_left: left, asks_failed: failed } = letters;
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(() => void lettersApi.list().then(onRead), AGAIN_MS); // also after an answer that failed
    return () => clearInterval(t);
  }, [busy, onRead]);
  if (busy) return <Notice tone="quiet" title="The AI is reading the open letters">{plural(left, "letter")} left. You can go on working.</Notice>;
  if (left === 0) return null;
  const start = async () => { setAsking(true); onRead(await lettersApi.asks()); setAsking(false); };
  return (
    <Notice tone={failed ? "warn" : "quiet"} title="What each open letter asks, in two lines">
      <Stack gap={3}>
        <span>{failed ?? `The AI can read ${plural(left, "open letter")} and say what the contractor asks and what it can cost us. Letters on contract and money come first.`}</span>
        <span><Button size="sm" disabled={asking} onClick={() => void start()}>{failed ? "Try again" : `Read ${plural(left, "letter")}`}</Button></span>
      </Stack>
    </Notice>
  );
}
