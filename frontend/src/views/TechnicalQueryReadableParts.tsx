/** The query page made readable (owner's Part 3, item 2, 27 Nov 2026), kit parts only: the reply as a real numbered list, the revision
 *  of each source document in one plain sentence with "How to confirm" folded, and how the query was made in one closed fold. LOOK ONLY:
 *  the same words, marks and actions as before. */
import { leadParagraphs } from "./technicalQueryQuestion";
import type { ReactElement } from "react";

import { Fold } from "../components/kit/Kit";
import { SourceText } from "./TechnicalQuerySourceLinks";
import { boldPieces, bulletText, plainTitle, plainWords, pointGroups, shortPoint, replyBlocks } from "./technicalQueryReadable";

function Inline({ text }: { text: string }) {
  return <>{boldPieces(text).map((p, i) => (p.bold ? <strong key={i} className="font-semibold">{p.text}</strong> : <SourceText key={i} text={p.text} />))}</>;
}

/** An answer's lines under its title: bullet lines as a list, the others as paragraphs. */
function Body({ lines }: { lines: string[] }) {
  const out: ReactElement[] = [];
  let run: string[] = [];
  const flush = () => {
    if (run.length) out.push(<ul key={`u-${out.length}`} className="mt-1 list-disc space-y-1 pl-5">{run.map((t, k) => <li key={k}><Inline text={t} /></li>)}</ul>);
    run = [];
  };
  lines.forEach((line, j) => {
    const bullet = bulletText(line);
    if (bullet !== null) run.push(bullet);
    else {
      flush();
      // a long line is shown as short paragraphs of whole sentences; the words and their order never change (H's table, 8 and W)
      leadParagraphs(line).forEach((piece, k) => out.push(<p key={`l-${j}-${k}`} className="mt-1"><Inline text={piece} /></p>));
    }
  });
  flush();
  return <>{out}</>;
}

/** The proposed-position markers the reply prompt asks for: never shown raw (owner's live CFC, 16 Dec 2026); what they hold is shown in
 *  a labelled box. A label written after a marker by an older check is part of the marker line. */
const POSITION_START = /^\s*\[\[PROPOSED POSITION\]\]([^\n]*)$/;
const POSITION_END = /^\s*\[\[END PROPOSED POSITION\]\]([^\n]*)$/;
export const POSITION_BOX_TITLE = "Company position: engineer to confirm";
/** How many points of the Basis section show before the rest are folded (owner's live CFC, 16 Dec 2026: "too long"). */
export const BASIS_SHOWN = 3;

/** The reply in parts: plain text, and the text between a pair of proposed-position markers. Nothing is dropped but the markers. */
export function replyParts(answer: string): Array<{ position: boolean; text: string }> {
  const parts: Array<{ position: boolean; text: string }> = [];
  let current: { position: boolean; lines: string[] } = { position: false, lines: [] };
  const close = () => { if (current.lines.join("").trim()) parts.push({ position: current.position, text: current.lines.join("\n") }); };
  for (const line of (answer ?? "").replace(/\r/g, "").split("\n")) {
    // a label an older check wrote after a marker ("(no source given ...)") is kept, inside the box (#2294 review A)
    const start = POSITION_START.exec(line);
    const end = start ? null : POSITION_END.exec(line);
    if (start) { close(); current = { position: true, lines: start[1].trim() ? [start[1].trim()] : [] }; }
    else if (end) { if (end[1].trim()) current.lines.push(end[1].trim()); close(); current = { position: false, lines: [] }; }
    else current.lines.push(line);
  }
  close();
  return parts;
}

/** A paragraph that is only a heading ("**Basis**", "Basis:"): its plain words. */
function headingWords(text: string): string | null {
  const t = text.trim();
  if (/^\*\*[^*]+\*\*:?$/.test(t) || /^#{1,6}\s/.test(t)) return plainTitle(t.replace(/^#{1,6}\s+/, "")).replace(/:$/, "").trim();
  return /^[A-Z][A-Za-z /]{1,40}:$/.test(t) ? t.replace(/:$/, "").trim() : null;
}

/** The reply: each numbered answer a list item (its title in bold, its lines under it), the lead and closing paragraphs as paragraphs;
 *  a proposed position in its own labelled box; the Basis section's points after the third folded, never removed. */
export function ReplyText({ answer }: { answer: string }) {
  const parts = replyParts(answer);
  return (
    <div data-testid="reply-text" className="mt-2 max-w-prose text-base text-slateish-100">
      {parts.map((part, k) => part.position
        ? <div key={k} data-testid="reply-position-box" className="mt-3 rounded border border-dashed border-ink-600 p-2"><p className="text-xs font-semibold text-slateish-200">{POSITION_BOX_TITLE}</p><ReplyBlocks answer={part.text} /></div>
        : <ReplyBlocks key={k} answer={part.text} />)}
    </div>
  );
}

function ReplyBlocks({ answer }: { answer: string }) {
  const all = replyBlocks(answer);
  // the Basis section: from its heading to the next heading; its points after the third go into one fold
  const start = all.findIndex((b) => b.kind === "para" && /^basis$/i.test(headingWords(b.text) ?? ""));
  let end = all.length;
  if (start >= 0) {
    const next = all.findIndex((b, i) => i > start && b.kind === "para" && headingWords(b.text) !== null);
    if (next > 0) end = next;
  }
  const folded = start >= 0 && end - start - 1 > BASIS_SHOWN ? all.slice(start + 1 + BASIS_SHOWN, end) : [];
  const blocks = folded.length ? [...all.slice(0, start + 1 + BASIS_SHOWN)] : all;
  const out = renderBlocks(blocks);
  if (folded.length) {
    out.push(<Fold key="basis-more" testId="basis-more" title={`Show ${folded.length} more basis point${folded.length === 1 ? "" : "s"}`}>{renderBlocks(folded)}</Fold>);
    out.push(...renderBlocks(all.slice(end)).map((el, i) => <span key={`after-${i}`}>{el}</span>));
  }
  return <>{out}</>;
}

function renderBlocks(blocks: ReturnType<typeof replyBlocks>): ReactElement[] {
  const out: ReactElement[] = [];
  let items: ReactElement[] = [];
  let bullets: ReactElement[] = [];
  const flush = () => {
    if (items.length) out.push(<ol key={`ol-${out.length}`} className="mt-2 list-decimal space-y-3 pl-6">{items}</ol>);
    if (bullets.length) out.push(<ul key={`ul-${out.length}`} className="mt-2 list-disc space-y-1 pl-6">{bullets}</ul>);
    items = [];
    bullets = [];
  };
  blocks.forEach((b, i) => {
    if (b.kind === "item") {
      if (bullets.length) flush(); // keep the reply's own order
      items.push(
        <li key={`i-${i}`} value={b.n}>
          <p className="font-semibold text-slateish-100">{plainTitle(b.title)}</p>
          <Body lines={b.body} />
        </li>,
      );
    } else if (b.kind === "bullet") {
      if (items.length) flush();
      bullets.push(<li key={`b-${i}`}><Inline text={b.text} /></li>);
    } else {
      flush();
      leadParagraphs(b.text).forEach((piece, k) => out.push(<p key={`p-${i}-${k}`} className="mt-2"><Inline text={piece} /></p>));
    }
  });
  flush();
  return out;
}

/** One plain sentence per cited document whose revision is not confirmed, with "How to confirm" folded under it. */
export function RevisionLines({ documents, isAdmin }: { documents: string[]; isAdmin: boolean }) {
  if (!documents.length) return null;
  return (
    <div data-testid="revision-lines" className="mt-6 text-base text-slateish-200">
      {/* one sentence for every such document, said once (builder H's table of the 34 queries, 27 Nov 2026, 7d) */}
      {documents.length === 1
        ? <p data-testid="revision-line" className="mt-1">We have not yet checked that {documents[0]} is the current revision.</p>
        : <>
            <p data-testid="revision-line" className="mt-1">We have not yet checked that these {documents.length} are the current revisions:</p>
            <ul className="mt-1 list-disc pl-5">{documents.map((name) => <li key={name}>{name}</li>)}</ul>
          </>}
      <Fold title="How to confirm" testId="revision-how">
        {isAdmin
          ? "Check it is the current revision, then press “Confirm source document” on its source. Or save it under Documents, Details."
          : "An administrator confirms it under Documents, Details. Until then, a reviewer checks the revision by hand."}
      </Fold>
    </div>
  );
}

/** One point: a long one (a check that lists all it found) says what it is in plain sight and opens to the rest (23 Dec 2026: one ran over half a page). */
function Point({ mark }: { mark: string }) {
  const [head, rest] = shortPoint(plainWords(mark));
  return rest ? <>{head} <Fold title="Show the rest of this point" testId="point-rest">{rest}</Fold></> : <>{head}</>;
}

/** What to check before approval: each point once; several of one kind are one line with their count, which opens to all of them. */
export function PointsToCheck({ marks, listedAbove }: { marks: string[]; listedAbove?: string[] }) {
  const { total, groups } = pointGroups(marks, listedAbove);
  const open = groups.filter((g) => g.title !== g.marks[0]);
  return (
    <>
      <h4 className="text-base font-semibold text-slateish-100">{`${total} point${total === 1 ? "" : "s"} to check before approval`}</h4>
      <ul className="mt-2 max-w-prose list-disc space-y-1 pl-5 text-base">
        {groups.map((g) => open.includes(g)
          ? <li key={g.title} className="list-none"><Fold title={plainWords(g.title)} testId="question-mark-group"><ul className="list-disc space-y-1 pl-5">{g.marks.map((mark) => <li key={mark} data-testid="question-mark"><Point mark={mark} /></li>)}</ul></Fold></li>
          : <li key={g.title} data-testid="question-mark"><Point mark={g.title} /></li>)}
      </ul>
    </>
  );
}

/** How this query was made (who proposed the question, who wrote the reply), in one closed fold. */
export function MadeFold({ lines }: { lines: string[] }) {
  if (!lines.length) return null;
  return (
    <div className="mt-2">
      <Fold title="How this was made" testId="how-made">
        {lines.map((line) => <p key={line} data-testid="how-made-line">{line}</p>)}
      </Fold>
    </div>
  );
}
