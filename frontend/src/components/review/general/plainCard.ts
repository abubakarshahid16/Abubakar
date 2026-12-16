/**
 * Plain words for a comment card and a point row (owner, 17 Dec 2026: "for a manager this is not easy to understand").
 *
 * Nothing here rewrites the AI's words. `splitAsk` only CUTS the stored text at an existing sentence boundary, where the request
 * sentence starts: the finding before it, the request after it. Both parts together are the stored text, word for word.
 */
import { useEffect, useRef, useState } from "react";

/** True while the element is narrower than `px` (its own width, not the screen's: a tab can sit in a panel). Unknown width (no layout,
 *  as in tests) counts as wide. */
export function useNarrow(px: number) {
  const ref = useRef<HTMLDivElement>(null);
  const [narrow, setNarrow] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => { const w = el.clientWidth; setNarrow(w > 0 && w < px); });
    ro.observe(el);
    return () => ro.disconnect();
  }, [px]);
  return [ref, narrow] as const;
}

/** Words that open a request sentence ("Please confirm ...", "Provide ...", "Vendor to state ..."). */
const ASK_VERBS = "confirm|provide|state|clarify|revise|advise|submit|indicate|specify|justify|explain|verify|amend|correct|update|resubmit";
const ASK_START = new RegExp(`^(?:please|kindly|we ask|(?:${ASK_VERBS})\\b|\\S+(?: \\S+)? (?:to|is to|is asked to) (?:${ASK_VERBS})\\b)`, "i");

/** The finding and the request of a stored ask, cut at the LAST sentence that is a request, and only when at least one sentence comes
 *  before it (review of #2309: a finding that merely starts with a verb is never labelled "Asked:"). `asked` is "" when there is no such
 *  cut: the whole text is then the finding. finding + asked is always the stored text, word for word. */
export function splitAsk(text: string): { finding: string; asked: string } {
  const t = text ?? "";
  // a sentence boundary: ". ", "? " or "! " (also before a line break), then the next sentence; the first sentence is never a cut
  const boundary = /[.!?]\s+(?=\S)/g;
  let cut: { end: number; at: number } | null = null;
  for (let m = boundary.exec(t); m; m = boundary.exec(t)) {
    const at = m.index + m[0].length;
    if (ASK_START.test(t.slice(at))) cut = { end: m.index + 1, at };
  }
  return cut ? { finding: t.slice(0, cut.end).trim(), asked: t.slice(cut.at).trim() } : { finding: t.trim(), asked: "" };
}

/** The code-written head of an ask on a company-issued paper ("Contract gap for COMPANY: ..."; `paper_issuer.headed`). */
const COMPANY_HEAD = /^Contract gap for [^:\n]{1,80}:\s*/;

/** The ask without the code's "Contract gap for COMPANY:" head; `head` is the cut head ("" when none). The card says who is asked in
 *  plain words instead, and shows the stored text, head included, under Details. */
export function withoutCompanyHead(text: string): { body: string; head: string } {
  const m = (text ?? "").match(COMPANY_HEAD);
  return m ? { body: text.slice(m[0].length), head: m[0].trim() } : { body: text ?? "", head: "" };
}

/** The mark of a card or row in plain words: the default mark is said as a draft. Any other mark is drawn as the server wrote it. */
export function draftMark(mark: string): string {
  return mark === "AI, to be checked" ? "AI draft, to be checked" : mark;
}
