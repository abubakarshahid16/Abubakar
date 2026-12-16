/** An INVENTED general review for the plain-words check and its screenshots (owner, 17 Dec 2026). No practice or live data: every
 *  name, number and sentence here is made up. The AI's and the server's own sentences are short and plain here only so the check
 *  measures OUR words; real AI text is never edited by the page. */
import type { GeneralLine, GeneralReview, SignoffStatus } from "../../../api/generalReview";

const card = (n: number, over: Partial<GeneralLine> = {}): GeneralLine => ({
  n, field: `Invented field ${n}`, page: n + 2, label: "Question", shown_label: "AI opinion: not met", comment: `The invented value on page ${n + 2} is blank.`,
  quote: `Invented value ${n}: blank`, item_id: `X${n}`, standard: "STD-INV-1", clause: `5.${n}`, source: "held standard",
  severity: "Check a value", title: `Invented checklist item ${n}`, paper_says: `Invented value ${n}: blank`, rule_says: `STD-INV-1 clause 5.${n} asks for the value.`,
  we_ask: `The invented value ${n} is blank on the sheet. Please state the value.`,
  applies_to: [{ page: n + 2, field: `Invented field ${n}`, quote: `Invented value ${n}: blank` }], proven: "AI, to be checked",
  ...over,
} as GeneralLine);

export function mockSignoff(over: Partial<SignoffStatus> = {}): SignoffStatus {
  return {
    state: "not_signed", undecided_count: 10, codes: ["Approved", "Approved with Comments", "Rejected"], can_sign: false, may_sign: true, may_sign_words: null, signed: null,
    undecided: [...Array.from({ length: 8 }, (_, i) => ({ part: "comment" as const, n: i + 1, title: `T${i}` })), { part: "confirmation", n: 1, title: "P1" }, { part: "confirmation", n: 2, title: "P2" }],
    ...over,
  };
}

export function mockReview(over: Partial<GeneralReview> = {}): GeneralReview {
  const comments = [
    card(1, { severity: "Must fix", proven: "compared by code", shown_label: "Fail, compared by code", compared: "12 bar <= 10 bar: false", we_ask: "The invented set pressure is 12 bar. The invented limit is 10 bar. Please revise the set pressure." }),
    card(2), card(3, { severity: "Missing information", standard: "", rule_says: "Engineering practice. Invented." }),
  ];
  const confirmations = [card(4, { severity: "Please confirm", shown_label: "Question", we_ask: "Please confirm the invented rating." })];
  return {
    paper_document_id: "doc-inv", run_id: "run-inv", method: "aim-1", mark: "AI, to be checked", status: "completed",
    identity: { kind: "datasheet", equipment_type: null, subject: null },
    counts: {
      points: 45, comments: 3, confirmations: 1, by_label: {}, boundary: "this paper, this review",
      by_severity: { "Must fix": 1, "Check a value": 1, "Missing information": 1, "Clarification question": 0, "Recommendation": 0, "Please confirm": 1 },
      issued: { points: 45, in_file: 15, not_issued: 30, rows: 4, comments: 3, confirmations: 1, waiting: 21,
        sentence: "45 points reviewed. 15 in the contractor's file. 30 not issued.", rows_words: "4 rows for the contractor" },
    },
    comments, confirmations, points: [...comments, ...confirmations, card(5, { severity: undefined, title: undefined, shown_label: "AI opinion: met" })],
    books: [], not_held: [], unlisted_books: { count: 0, sentence: null },
    checklist: { key: null, items: null, reused: null, built_from: null },
    cost: { usd: 0 }, completeness: { ok: true, page: 45, database: 45, file_rows: 45, sentence: null },
    engine: { local: false, written_by: { sentence: "Written by Claude (claude-opus-5-5) through the Claude app. Steps: invented.", steps: [
      { step: "name", words: "Claude (claude-opus-5-5) through the Claude app" }, { step: "judge", words: "Claude (claude-opus-5-5) through the Claude app" }, { step: "checklist", words: "code" },
    ] } },
    steps_not_applied: [{ step: "aim_edit", why: "timeout", sentence: "The editor did not run." }],
    pages_not_read: [{ where: "page 9", why: "no_text", sentence: "Page 9 was not read." }],
    measured: { kind_label: "contract document", found: 5, target: 9, measured_against: 7, verdict: "below target",
      sentence: "Measured on 2 planted test copies.", false_alarm: { wrong: 10, of: 127, percent: 8, target_percent: 10, within_target: true, sentence: "Invented." } },
    signoff: mockSignoff(),
    ...over,
  } as unknown as GeneralReview;
}
