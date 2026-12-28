/** The query page made readable (owner's Part 3, item 2, 27 Nov 2026): LOOK ONLY. Nothing here changes what the app decides or says about
 *  the evidence; it sorts the same marks into place and lays the same reply text out as a list. */

/** The marks that say how the query was made (who wrote the question and the reply): folded under "How this was made". */
const MADE = [/^The question was proposed by the system/, /^The question is an engineer's wording/, /^Written by the (?:AI on this computer|local model)/, /^Checked by an engineer: /,
  // `technical_query_run_notes.MADE`: true of most replies, so never among the points
  /^Read from a picture: /, /^Read from a table: /, /^Named, but no authority: /, /^Clause number not seen on its page: /, /^Papers not read for this reply: /];
/** The server's revision line ("The revision of A, B is not confirmed yet (Documents, Details, Save metadata)."): shown as one plain
 *  sentence per document beside the sources instead, when the page can name those documents itself. */
export const REVISION_MARK = /^The revision of .+ is not confirmed yet/;

/** Points of the app's own run (`technical_query_run_notes`): shown since 28 Dec 2026, so an older approval was given without them. */
export const RUN_POINT = /^(?:Not read, so this reply |A file of the e-mail was added after |A new e-mail from the contractor came |A paper of this query was read only |A later e-mail \(|The e-mails are longer than the AI is given|(?:Number found on no page|Page not read whole|About this run): )/;

/** What an approved reply does not know: it stands above the reply until it is sent, never only in a fold (28 Dec 2026: an unread file was
 *  named by the server, and an approved reply showed it only in a closed fold). A reply on record outside the app is not this one: it stays. */
const NOT_KNOWN = /^(?:Not read, so this reply does not know |A file of the e-mail was added after this reply |A new e-mail from the contractor came |A paper of this query was read only |A later e-mail \()/;

export function beforeSending(status: string | undefined, marks: readonly string[]): string[] {
  return status === "approved" || status === "send_pending" ? marks.filter((m) => NOT_KNOWN.test(m)) : [];
}

export function splitMarks(marks: string[], revisionShownBySource: boolean): { made: string[]; shown: string[] } {
  const made: string[] = [];
  const shown: string[] = [];
  for (const mark of marks) {
    if (MADE.some((re) => re.test(mark))) made.push(mark);
    else if (!(revisionShownBySource && REVISION_MARK.test(mark))) shown.push(mark);
  }
  return { made, shown };
}

/** The kind of a point: its words without the sentence it names ("Point 3: ...") or the detail after a short opening ("Clause check: ...");
 *  else its whole text with the numbers left out. */
function kindOf(mark: string): { key: string; label: string | null } {
  const named = /^(.+?)\.\s+Point \d+: \u201c/.exec(mark) ?? /^([^.:]{3,45}): \S/.exec(mark);
  return named ? { key: named[1].toLowerCase(), label: named[1] } : { key: mark.replace(/\d+/g, "#").toLowerCase(), label: null };
}

const sameWords = (text: string) => text.replace(/\s+/g, " ").trim().replace(/[.\s]+$/, "").toLowerCase();

export interface PointGroup { title: string; marks: string[] }

/** The points to check, each once, in their order: those of one kind under one title with their count; those that name a sentence the
 *  page already lists above (`listedAbove`) in a group of their own. Every different point is in exactly one group. */
export function pointGroups(marks: string[], listedAbove: string[] = []): { total: number; groups: PointGroup[] } {
  const once = [...new Map(marks.map((m) => [sameWords(m), m] as const).reverse()).values()].reverse();
  const above = new Set(listedAbove.map(sameWords));
  const groups = new Map<string, { label: string | null; marks: string[] }>();
  const repeated: string[] = [];
  for (const mark of once) {
    const sentence = /Point \d+: \u201c([\s\S]+)\u201d\.?\s*$/.exec(mark)?.[1];
    if (sentence && above.has(sameWords(sentence))) { repeated.push(mark); continue; }
    const { key, label } = kindOf(mark);
    const group = groups.get(key);
    if (group) group.marks.push(mark); else groups.set(key, { label, marks: [mark] });
  }
  const out = [...groups.values()].map(({ label, marks: own }) => ({ marks: own, title: own.length === 1 ? own[0]
    : label ? `${label}: ${own.length} points` : `${own[0]} And ${own.length - 1} more like it` }));
  if (repeated.length) out.push({ marks: repeated, title: `Listed above, with the sentences to check: ${repeated.length} point${repeated.length === 1 ? "" : "s"}` });
  return { total: once.length, groups: out };
}

/** A long point as [what is in plain sight, the rest]: cut after a whole sentence near the limit, else between two words; "" when it is short. */
export function shortPoint(mark: string, limit = 220): [string, string] {
  if (mark.length <= limit * 1.4) return [mark, ""];
  const head = mark.slice(0, limit);
  const stop = Math.max(...[...head.matchAll(/[.!?](?=\s)/g)].map((m) => m.index! + 1), 0);
  const at = stop > limit / 3 ? stop : head.lastIndexOf(" ") > 0 ? head.lastIndexOf(" ") : limit;
  return [mark.slice(0, at).trimEnd(), mark.slice(at).trimStart()];
}

export type ReplyBlock = { kind: "para"; text: string } | { kind: "bullet"; text: string } | { kind: "item"; n: number; title: string; body: string[] };

/** A bullet line ("* text", "- text", "\u2022 text"), as older replies wrote them (Part 3 picture review); never "**bold**". */
export const BULLET = /^[*\-\u2022]\s+(\S(?:.*\S)?)\s*$/;
export function bulletText(line: string): string | null {
  const m = BULLET.exec(line);
  return m ? m[1] : null;
}

// "1. Title", "**2. Title**", "3) Title", "1. **Title**": a numbered request's answer starts
const ITEM = /^(?:\*\*)?\s*(\d{1,2})[.)]\s+(.*\S)\s*$/;

/** The reply as blocks: a lead paragraph, each numbered answer (its first line the title, the lines under it the body) and a closing
 *  paragraph after the last answer (the set cost / schedule sentence, for one). Every word is kept, in order; only "**" marks go. */
export function replyBlocks(answer: string): ReplyBlock[] {
  const paragraphs = (answer ?? "").replace(/\r/g, "").split(/\n\s*\n/).map((p) => p.split("\n").map((l) => l.trim()).filter(Boolean)).filter((p) => p.length);
  const lastItemParagraph = paragraphs.reduce((last, lines, i) => (lines.some((l) => ITEM.test(l)) ? i : last), -1);
  const blocks: ReplyBlock[] = [];
  paragraphs.forEach((lines, p) => {
    lines.forEach((line, i) => {
      const m = ITEM.exec(line);
      const last = blocks[blocks.length - 1];
      if (m) blocks.push({ kind: "item", n: Number(m[1]), title: m[2], body: [] });
      // a line of the same paragraph, a paragraph before the last answer, or the first body under a heading-only answer ("**2. Title**",
      // no full stop): the answer's own. A one-sentence answer ("3. Not found.") keeps a later paragraph as the closing one.
      else if (last?.kind === "item" && (i > 0 || p <= lastItemParagraph || (last.body.length === 0 && !/[.?!]["')\]]?$/.test(plainTitle(last.title))))) last.body.push(line);
      else if (bulletText(line) !== null) blocks.push({ kind: "bullet", text: bulletText(line)! });
      else blocks.push({ kind: "para", text: line });
    });
  });
  return blocks;
}

export interface BoldPiece { text: string; bold: boolean }

const BREAK = "\u0000"; // between two pieces of one line: never part of a reply
const STARS = /\*+/g;
const inWord = (c: string) => /[\p{L}\p{N}]/u.test(c);
const isGap = (c: string) => c === "" || c === BREAK || /\s/.test(c);

/** ONE LINE'S WORDS WITH THE TYPING MARKS TURNED INTO BOLD, for every place that shows a reply (owner, 23 Dec 2026: "I see ** in the
 *  answer"). The line may come in several pieces (one per sentence): a mark opened in one and closed in the next makes both bold. A mark
 *  with no partner goes and its words stay. A star between two numbers or words, or with a space on both sides, is a sign the writer
 *  meant ("10**6", "2 * 3") and stays. */
export function boldRuns(texts: string[]): BoldPiece[][] {
  const line = texts.map((t) => t ?? "").join(BREAK)
    .replace(/(?<![\p{L}\p{N}_])__(?=\S)([^_\n]*?\S)__(?![\p{L}\p{N}_])/gu, "**$1**")
    .replace(/`([^`\n]+)`/g, "$1")
    .replace(/^[ \t]{0,3}#{1,6}[ \t]+(?=[^\d\s#])/gm, "");
  const cuts: Array<{ from: number; to: number }> = []; // the marks taken out
  const bold: Array<{ from: number; to: number }> = [];
  let open: { from: number; to: number } | null = null;
  for (const m of line.matchAll(STARS)) {
    const at = { from: m.index!, to: m.index! + m[0].length };
    const before = line[at.from - 1] ?? "";
    const after = line[at.to] ?? "";
    if (m[0].length === 1 ? (inWord(before) && inWord(after)) || (isGap(before) && isGap(after) && before !== "" && after !== "") : /\d/.test(before) && /\d/.test(after)) continue;
    cuts.push(at);
    if (m[0].length === 1) continue;
    if (open && !isGap(before)) { bold.push({ from: open.to, to: at.from }); open = null; }
    else if (!isGap(after)) open = at;
  }
  const out: BoldPiece[][] = [[]];
  for (let i = 0; i < line.length; i++) {
    if (line[i] === BREAK) { out.push([]); continue; }
    if (cuts.some((c) => i >= c.from && i < c.to)) continue;
    const strong = bold.some((r) => i >= r.from && i < r.to);
    const now = out[out.length - 1];
    const last = now[now.length - 1];
    if (last && last.bold === strong) last.text += line[i]; else now.push({ text: line[i], bold: strong });
  }
  return out;
}

export function boldPieces(text: string): BoldPiece[] {
  return boldRuns([text])[0];
}

/** The same words with no marks and no bold: for a line that is shown plain. */
export function plainWords(text: string | null | undefined): string {
  return boldPieces(text ?? "").map((p) => p.text).join("");
}

/** A title without its "**" marks. */
export function plainTitle(text: string): string {
  return plainWords(text).trim();
}
