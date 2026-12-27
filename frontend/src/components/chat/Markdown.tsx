/**
 * An answer's text, as a reader expects a chat answer to look: paragraphs,
 * bullet and numbered points, bold lead-ins ("**Partly.**", "**What I'd do:**")
 * and small superscript source numbers.
 *
 * NEVER HTML. Every piece becomes a React text node, so a model (or a
 * document) that writes `<img onerror=...>` shows those characters rather
 * than running them. Only the handful of marks the answer prompts ask for are
 * understood; anything else is shown as the characters it is.
 *
 * A source number is `[S1]` in the model's text. With `onCite` it becomes a
 * superscript button that opens that source; without it (a general answer,
 * which cites nothing) any stray marker is dropped rather than shown as a
 * reference to a document that was never read.
 */
import type { ReactNode } from "react";

import { VisualBlock } from "./visual/VisualBlock";
import { WideBlock } from "./WideBlock";
import { blockTitle } from "./blockTitle";
import {
  FENCE_CLOSE, FENCE_OPEN, calcCountWords, isBlockKind, isRuleLine, isSeparatorLine, isTableStart, normaliseText, parseCalc, serverCalc,
  type BlockKind,
} from "./visual/visualSpec";
import type { ChatEvidenceSection, VisualCheck } from "../../types/api";
import { EvidenceLabel, type EvidenceClass, UNCONFIRMED, headingLine, placeLabels, type PlacedLabel } from "./evidenceLabel";

type Block =
  | { kind: "visual"; visual: BlockKind | "table"; raw: string }
  | { kind: "code"; text: string }
  | { kind: "rule" }
  | { kind: "summary" }
  | { kind: "evidence"; label: EvidenceClass; why: string | null }
  | { kind: "heading"; level: number; text: string }
  | { kind: "list"; ordered: boolean; items: string[]; start?: number }
  | { kind: "paragraph"; lines: string[] };

/** A first paragraph longer than this is prose, not the answer in one sentence. */
const LEAD_LONGEST = 240;
const BULLET = /^\s*[-*•]\s+(.*)$/;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;
const HEADING = /^\s*(#{1,3})\s+(.*)$/;

export function blocksOf(text: string, evidenceSections?: readonly ChatEvidenceSection[] | null): Block[] {
  const blocks: Block[] = [];
  let paragraph: string[] = [];
  let list: { ordered: boolean; items: string[]; start?: number } | null = null;
  const flush = () => {
    if (paragraph.length) blocks.push({ kind: "paragraph", lines: paragraph });
    if (list) blocks.push({ kind: "list", ...list });
    paragraph = [];
    list = null;
  };
  // the same normalising and fence rule as the server (visual/visualSpec.ts, shared inputs in visual/fenceCases.json)
  const all = normaliseText(text).split("\n");
  // W19 P9-3: a section's evidence label comes only from the server's record, drawn above the line it names (evidenceLabel.tsx)
  const labels = placeLabels(all, evidenceSections);
  let of: PlacedLabel | null = null; // the label whose part is being read: said after the part's last line, so it is never read as the next part's
  let opened = false;
  let shown = -1; // the last line looked at
  /** Says it; one that goes on in the very next lines is said once, at the end of the last of them. A doubt is said each time. */
  const say = () => {
    const { label, why, end } = of!;
    of = null;
    let next = end + 1;
    while (next < all.length && !all[next].trim()) next++;
    if (label !== UNCONFIRMED && labels.get(next)?.label === label) return;
    flush();
    blocks.push({ kind: "evidence", label, why });
  };
  const swallowed = (at: number) => {
    for (const [start, one] of labels) if (start < at && start > shown && one !== of) { if (of) say(); of = one; }
    shown = at;
  };
  for (let at = 0; at < all.length; at++) {
    const raw = all[at];
    const line = raw.trimEnd();
    // a label inside something drawn whole (a table) is said after it, never lost
    swallowed(at);
    if (of && at > of.end) say();
    // an opening nobody labelled, with labelled parts after it, is the AI's own summing-up and says so, before the first heading or part
    if (labels.size > 0 && !opened && blocks.length + paragraph.length + (list ? 1 : 0) > 0 && (labels.has(at) || headingLine(line))) {
      flush();
      if (blocks.some((b) => b.kind !== "heading" && b.kind !== "rule")) blocks.push({ kind: "summary" });
      opened = true;
    }
    const placed = labels.get(at);
    if (placed) {
      if (of) say();
      flush();
      opened = true;
      of = placed;
    }
    // A fenced block of a kind in BLOCK_KINDS (```chart, ```diagram, ```gantt, ```timeline, ```visual, ```calc) is drawn (visual/); any other fence is shown as the characters it is.
    const fence = FENCE_OPEN.exec(line);
    if (fence) {
      flush();
      const body: string[] = [];
      for (at++; at < all.length && !FENCE_CLOSE.test(all[at]); at++) body.push(all[at]);
      const lang = fence[1].toLowerCase();
      const closed = at < all.length; // an unfinished block (the answer is still being written) is not drawn yet
      blocks.push(closed && isBlockKind(lang) ? { kind: "visual", visual: lang, raw: body.join("\n") } : { kind: "code", text: body.join("\n") });
      continue;
    }
    // A pipe table: its header line, its separator line, and the rows that follow.
    if (isTableStart(line, all[at + 1])) {
      flush();
      const rows = [line];
      let k = at + 1;
      while (k < all.length) {
        const cur = all[k];
        if (cur.includes("|") && cur.trim() !== "" && !/^ *```/.test(cur)) {
          rows.push(cur.trimEnd());
          k++;
          continue;
        }
        if (cur.trim() === "") {
          // a blank line inside a table: it goes on when the next non-blank line is one of its rows (the server's rule, `pipe_tables`)
          let m = k;
          while (m < all.length && all[m].trim() === "") m++;
          if (m < all.length && all[m].includes("|") && !/^ *```/.test(all[m]) && !isTableStart(all[m].trimEnd(), all[m + 1])) {
            k = m;
            continue;
          }
        }
        break;
      }
      at = k - 1;
      blocks.push({ kind: "visual", visual: "table", raw: rows.join("\n") });
      continue;
    }
    // A line of dashes ("---") is a rule, and a stray table separator ("|---|---|") is formatting: neither is shown as text.
    if (isRuleLine(line)) {
      flush();
      blocks.push({ kind: "rule" });
      continue;
    }
    if (line.includes("|") && isSeparatorLine(line)) {
      continue;
    }
    if (!line.trim()) {
      flush();
      continue;
    }
    const heading = HEADING.exec(line);
    const bullet = BULLET.exec(line);
    const numbered = bullet ? null : NUMBERED.exec(line);
    if (heading) {
      flush();
      blocks.push({ kind: "heading", level: heading[1].length, text: heading[2] });
    } else if (bullet || numbered) {
      const ordered = Boolean(numbered);
      if (paragraph.length || (list && list.ordered !== ordered)) flush();
      if (!list) list = { ordered, items: [], start: ordered ? Number(/\d+/.exec(line)?.[0]) || 1 : undefined }; // a list a label divides goes on counting
      list.items.push((bullet ?? numbered)![1]);
    } else if (list && /^\s{2,}/.test(raw)) {
      // an indented continuation of the previous point
      list.items[list.items.length - 1] += ` ${line.trim()}`;
    } else {
      if (list) flush();
      paragraph.push(line);
    }
  }
  flush();
  swallowed(all.length);
  if (of) say();
  return blocks;
}

// [S1], [S1, S2], [S1 "the exact words"] - the quoted form is the Claude
// lane's claim marker; the words were checked server-side and are shown in
// the source preview. The server shows a CHECKED quote that holds a value
// inline itself ("listed as “Class 300 RF” [S3]"); a raw quoted token keeps
// its words inline only when the answer's own checked claims name it
// (`verified`, `quotedValue`; 2 Dec 2026): an unchecked quote is never shown as the document's words.
const TOKEN = /(\$\$[^$\n]+\$\$|\$(?!\s)(?:[^$\n]*[^\s$])?\$|\*\*[^*\n]+\*\*|`[^`\n]+`|\[S\d+(?:\s*,\s*S?\d+)*(?:\s{0,3}[:,]?\s{0,3}["“][^"”\n\]]*["”]\s{0,3})?\]|(?<![\w*])\*[^*\s][^*\n]*\*(?!\w)|(?<!\w)_[^_\s][^_\n]*_(?!\w))/g;

const TEX_WORDS: Record<string, string> = {
  times: "×", cdot: "·", approx: "≈", leq: "≤", le: "≤", geq: "≥", ge: "≥", neq: "≠", pm: "±", Delta: "Δ", delta: "δ",
  rightarrow: "→", to: "→", sigma: "σ", mu: "µ", rho: "ρ", pi: "π", alpha: "α", beta: "β", theta: "θ", degree: "°",
};

/** The chat does not typeset maths (no new package). A formula the model wrote in LaTeX is shown as plain readable
 * characters instead of raw markup: `$P_{\text{bara}} = P + 1$` becomes `P_bara = P + 1`. A `$...$` span with no
 * LaTeX mark in it (a price, "$5 to $10") is not a formula and is left as written. Returns null for those. */
export function texToPlain(span: string): string | null {
  const inner = span.replace(/^\$\$?|\$\$?$/g, "").trim();
  if (!/[\\^_{}]/.test(inner)) return null;
  let t = inner;
  t = t.replace(/\\(?:text|mathrm|mathbf|textbf|mathit|operatorname)\s*\{([^{}]*)\}/g, "$1");
  for (let i = 0; i < 3; i++) t = t.replace(/\\frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}/g, "($1)/($2)");
  t = t.replace(/\\sqrt\s*\{([^{}]*)\}/g, "√($1)");
  t = t.replace(/\\(?:left|right)\b/g, "").replace(/\\[,;:! ]/g, " ");
  t = t.replace(/\\([A-Za-z]+)/g, (_m, name: string) => TEX_WORDS[name] ?? name);
  t = t.replace(/[_^]\{([^{}]*)\}/g, (m, x: string) => `${m[0]}${x}`).replace(/[{}]/g, "");
  return t.replace(/\s+/g, " ").trim();
}

/** The words of a quoted citation token to keep inline: the quote when it holds a figure the text just before it does not say
 *  (the citation's number must never stand where a value belongs). Null: the sentence already says it, or there is no quote. */
/** The source numbers and the quoted words of one citation token, in every form the server's quote check reads
 *  (`answer._QUOTED_CITATION`: `[S1 "q"]`, `[S1: "q"]`, `[S1, "q"]`, curly quotes, a space before the `]`;
 *  `backend/tests/fixtures/quote_citation_forms.json` pins both sides). */
export function parseCitation(token: string): { numbers: number[]; quote: string | null } {
  const quote = token.match(/["“]([^"”\n\]]*)["”]/)?.[1]?.trim() || null;
  const numbers = Array.from(token.replace(/["“][^"”\n\]]*["”]/, "").matchAll(/\d+/g), (m) => Number(m[0]));
  return { numbers, quote };
}

export function quotedValue(token: string, before: string, verified: readonly Claim[] = []): string | null {
  const { quote, numbers } = parseCitation(token);
  const n = numbers[0];
  if (!quote || !verified.some((c) => c.n === n && (c.quote ?? "").trim() === quote)) return null;
  // a citation that stands alone (nothing said before it on its line) is the quote itself: its words are the sentence
  if (!/[\p{L}\p{N}]/u.test(before)) return quote;
  const said = new Set(before.toLowerCase().match(/[a-z0-9]+(?:[.,][0-9]+)*/g) ?? []);
  const all = quote.toLowerCase().match(/[a-z0-9]+(?:[.,][0-9]+)*/g) ?? [];
  const figures = all.filter((w) => /\d/.test(w));
  if (figures.length) return figures.some((f) => !said.has(f)) ? quote : null;
  // no figure: the same rule as the server (`answer._shown_citation`): kept when most of its words are not in the sentence
  const words = all.filter((w) => w.length > 2);
  return words.length && words.filter((w) => !said.has(w)).length * 2 > words.length ? quote : null;
}

/** A claim the server checked on its page: its source number and the exact words quoted. */
export type Claim = { n: number; quote?: string | null };

function Inline({
  text,
  onCite,
  activeSource,
  verified = [],
}: {
  text: string;
  onCite?: (index: number) => void;
  activeSource?: number | null;
  verified?: readonly Claim[];
}) {
  const out: ReactNode[] = [];
  let last = 0;
  let key = 0;
  for (const match of text.matchAll(TOKEN)) {
    const token = match[0];
    const at = match.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    last = at + token.length;
    if (token.startsWith("$")) {
      const plain = texToPlain(token);
      out.push(plain === null ? token : <code key={key++} data-testid="formula" className="rounded bg-ink-800 px-1 font-mono text-[0.92em]">{plain}</code>);
    } else if (token.startsWith("**")) {
      out.push(<strong key={key++} className="font-semibold text-slateish-100"><Inline text={token.slice(2, -2)} onCite={onCite} activeSource={activeSource} verified={verified} /></strong>);
    } else if (token.startsWith("`")) {
      out.push(<code key={key++} className="rounded bg-ink-800 px-1 font-mono text-[0.92em]">{token.slice(1, -1)}</code>);
    } else if (token.startsWith("[S")) {
      const { numbers } = parseCitation(token);
      const value = quotedValue(token, text.slice(Math.max(0, text.lastIndexOf("\n", at) + 1), at), verified);
      if (value) out.push(`“${value}”`);
      if (!onCite) {
        // General text cites nothing: a stray marker is removed, and the
        // space it leaves before punctuation with it.
        if (out.length && typeof out[out.length - 1] === "string") {
          out[out.length - 1] = (out[out.length - 1] as string).replace(/[ \t]+$/, "");
        }
        continue;
      }
      out.push(
        <sup key={key++} className="ms-0.5">
          {numbers.map((n, i) => (
            <button
              key={`${n}-${i}`}
              type="button"
              aria-label={`Source ${n}`}
              aria-pressed={activeSource === n - 1}
              onClick={() => onCite(n - 1)}
              className={[
                // Inline in a sentence, so exempt from the 44px target floor (WCAG
                // 2.5.8 inline exception): the floor would open a gap in the line.
                "mx-px min-h-0 rounded px-0.5 font-mono text-[0.75em] font-semibold leading-none motion-safe:transition-colors",
                activeSource === n - 1 ? "bg-signal-500/20 text-signal-300" : "text-signal-400 hover:text-signal-300",
              ].join(" ")}
            >
              {n}
            </button>
          ))}
        </sup>,
      );
    } else {
      out.push(<em key={key++}>{token.slice(1, -1)}</em>);
    }
  }
  if (last < text.length) out.push(text.slice(last));
  return <>{out}</>;
}

export function Markdown({
  text,
  onCite,
  activeSource = null,
  verified = [],
  passages = [],
  visualChecks = [],
  evidenceSections = null,
  className = "",
}: {
  text: string;
  onCite?: (index: number) => void;
  activeSource?: number | null;
  /** The text of each source, source n at index n - 1: what a chart's or table's numbers are checked against. */
  passages?: readonly string[];
  /** The server's number checks of the answer's blocks (the message's `visual_checks`), matched to each block by hash. */
  visualChecks?: readonly VisualCheck[];
  /** The answer's checked claims: a raw quoted citation shows its words inline only when it is one of them. */
  verified?: readonly Claim[];
  /** W19 P9-3: the server's section labels (`verification.evidence_labels.sections`); the only source of a drawn label. */
  evidenceSections?: readonly ChatEvidenceSection[] | null;
  className?: string;
}) {
  const blocks = blocksOf(text, evidenceSections);
  // the answer itself, when it comes in one short paragraph: read first, so drawn larger
  const opening = blocks.find((b) => b.kind !== "evidence");
  const lead = opening?.kind === "paragraph" && opening.lines.join(" ").replace(/\[S\d[^\]]*\]/g, "").length <= LEAD_LONGEST ? opening : null;
  const calcTotal = answerCalcCounts(blocks, visualChecks);
  return (
    <div className={`chat-markdown space-y-3 text-[15px] leading-7 text-slateish-200 ${className}`}>
      {blocks.map((b, i) => {
        if (b.kind === "visual") return <WideBlock key={i} label={blockTitle(b.visual, b.raw)} render={() => <VisualBlock kind={b.visual} raw={b.raw} passages={passages} checks={visualChecks} onCite={onCite} />} />;
        if (b.kind === "rule") return <hr key={i} />;
        if (b.kind === "summary") return <p key={i} className="answer-basis text-slateish-400">AI summary of the points below, to be checked</p>;
        if (b.kind === "evidence") return <EvidenceLabel key={i} label={b.label} why={b.why} />;
        if (b.kind === "code") return <pre key={i} className="overflow-x-auto whitespace-pre-wrap rounded bg-ink-800 p-2 text-xs">{b.text}</pre>;
        if (b.kind === "heading") {
          return (
            <p key={i} role="heading" aria-level={b.level + 2} className="font-semibold text-slateish-100">
              <Inline text={b.text} onCite={onCite} activeSource={activeSource} verified={verified} />
            </p>
          );
        }
        if (b.kind === "list") {
          const List = b.ordered ? "ol" : "ul";
          return (
            <List key={i} {...(b.ordered && (b.start ?? 1) > 1 ? { start: b.start } : {})} className={`${b.ordered ? "list-decimal" : "list-disc"} space-y-1 ps-6 marker:text-slateish-500`}>
              {b.items.map((item, j) => (
                <li key={j}>
                  <Inline text={item} onCite={onCite} activeSource={activeSource} verified={verified} />
                </li>
              ))}
            </List>
          );
        }
        return (
          <p key={i} className={b === lead ? "answer-lead" : undefined}>
            {b.lines.map((line, j) => (
              <span key={j}>
                {j > 0 && <br />}
                <Inline text={line} onCite={onCite} activeSource={activeSource} verified={verified} />
              </span>
            ))}
          </p>
        );
      })}
      {calcTotal && <p className="text-xs text-slateish-400" data-testid="calc-answer-counts">Calculations in this answer: {calcTotal}</p>}
    </div>
  );
}

/** Goal 6: the answer's count of calculations over ALL its ```calc blocks (shown when it has more than one; one block states its
 *  own): from the server's records only, a block with none counted as not checked. Null when the answer has fewer than two. */
function answerCalcCounts(blocks: Block[], checks: readonly VisualCheck[]): string | null {
  const calc = blocks.filter((b): b is Extract<Block, { kind: "visual" }> => b.kind === "visual" && b.visual === "calc");
  if (calc.length < 2) return null;
  const sum = { total: 0, agree: 0, differ: 0, not_checked: 0 };
  for (const b of calc) {
    const spec = parseCalc(b.raw);
    const record = serverCalc(b.raw, checks);
    const n = spec?.items.length ?? 0;
    if (record && record.items.length === n) {
      sum.total += record.counts.total; sum.agree += record.counts.agree; sum.differ += record.counts.differ; sum.not_checked += record.counts.not_checked;
    } else {
      sum.total += n; sum.not_checked += n;
    }
  }
  return calcCountWords(sum);
}
