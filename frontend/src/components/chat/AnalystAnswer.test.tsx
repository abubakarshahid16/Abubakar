/** The assistant's thinking answer: the sentence first, evidence one press away, the doubt in view, and nothing unproven looks proven. Invented records only. */
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Analysis, Message, QueryRecords } from "../../types/api";
import { AssistantAnswer } from "./AssistantAnswer";
import { QueryRecordsAnswer } from "./QueryRecordsAnswer";

const analysis: Analysis = {
  headline: "In two places. The pipe material hurts most.",
  cards: [
    { title: "Off-gas pipe", text: "Annex and drawings disagree.", tag: "Hurts most", tone: "risk", questions: [{ id: "q1", ref: "TQ-1" }, { id: "q2", ref: "CFC-7" }], proven: true, on_record: 1 },
    { title: "CFC-9", text: "Old revision used.", tag: "", tone: "info", questions: [{ id: "q9", ref: "CFC-9" }], proven: false, on_record: 0 },
  ],
  why: "It fixes what is bought.", decide: { what: "Sign one material list.", who: "Materials lead" }, against: "The licensor may differ.", limits: "", chart: { title: "By subject", parts: [{ label: "Pipe", count: 4 }, { label: "Civil", count: 2 }] },
  evidence: [
    { n: 1, name: "INV-SPEC-100, clause 7.2, page 3", document_id: "spec", page: 3, clause: "7.2", quote: "The header shall be alloy steel.", found: true },
    { n: 2, name: "CFC-7", question: { id: "q2", ref: "CFC-7" }, quote: "Nobody wrote this.", found: false, where: "" },
    { n: 3, name: "CFC-9", question: { id: "q9", ref: "CFC-9" }, quote: "We allow the old revision.", found: true, where: "draft" },
  ],
  unchecked: ["450"], seconds: 90, papers: 2, pages: 5, questions: 12, closed: 1,
};
const show = (over: Partial<Message> = {}) => render(
  <AssistantAnswer question="Where do our papers disagree?" activeSource={null} onSelectSource={() => undefined} onAsk={() => undefined}
    message={{ id: "m", role: "assistant", text: "plain", answer_type: "generated", used_line: "Read 12 contractor questions you may see", notices: ["The AI's reading."], payload: { analysis }, ...over } as unknown as Message} />);

describe("the thinking answer", () => {
  it("says the answer first, links each question, and marks a reply on record", () => {
    show();
    expect(screen.getByRole("heading", { level: 2, name: analysis.headline })).toBeInTheDocument();
    const [pipe, old] = within(screen.getByRole("region", { name: /records and papers/ })).getAllByRole("listitem").filter((x) => x.className === "insight__card");
    expect(within(pipe).getByRole("link", { name: "CFC-7" })).toHaveAttribute("href", "/technicalQueries/q2");
    expect(pipe).toHaveTextContent("1 of 2 have a KJO reply on record: compare first");
    expect(within(old).getByRole("link", { name: "CFC-9" })).toHaveAttribute("href", "/technicalQueries/q9");
    expect(screen.getByRole("list", { name: "By subject" })).toHaveTextContent("4 Pipe2 Civil");
    expect(screen.getByText("The AI's reading.")).toBeInTheDocument();
  });

  it("links on the card itself the page it rests on, and gives one step, why, by when and what follows", () => {
    const [first, ...rest] = analysis.cards;
    show({ payload: { analysis: { ...analysis, cards: [{ ...first, sources: [1, 2] }, ...rest], decide: { what: "Ask for a new schedule.", who: "Project manager", by: "9 January", why: "It shows the lost days.", then: "Answer the letter." } } } } as unknown as Partial<Message>);
    const card = screen.getByRole("heading", { level: 3, name: "Off-gas pipe" }).closest("li")!;
    expect(within(card).getByRole("link", { name: analysis.evidence[0].name })).toHaveAttribute("href", "/api/documents/spec/original#page=3");
    expect(within(card).queryByText("Nobody wrote this.")).toBeNull();
    const step = screen.getByText("Decide:").closest("p")!;
    expect(step).toHaveTextContent("Decide: Ask for a new schedule. (Project manager, by 9 January) Why this first: It shows the lost days. Then: Answer the letter.");
  });

  it("shows the pages right under an answer of one sentence, and not twice when a card carries them", () => {
    const more = [...analysis.evidence, { ...analysis.evidence[0], n: 4 }, { ...analysis.evidence[0], n: 5, name: "INV-SPEC-200, page 9", page: 9, found: false }];
    const { unmount } = show({ payload: { analysis: { ...analysis, cards: [], evidence: more } } } as unknown as Partial<Message>);
    const line = screen.getByText(/^Page:/);
    expect(within(line).getAllByRole("link")).toHaveLength(1); // each page once, and never one whose words were not found
    expect(within(line).getByRole("link", { name: analysis.evidence[0].name })).toHaveAttribute("href", "/api/documents/spec/original#page=3");
    unmount();
    show({ payload: { analysis: { ...analysis, cards: [{ ...analysis.cards[0], sources: [1] }] } } } as unknown as Partial<Message>);
    expect(screen.queryByText(/^Pages?:/)).toBeNull();
  });

  it("opens a quote on its page and says which words were not found", () => {
    show();
    const all = screen.getAllByRole("link", { name: analysis.evidence[0].name }); // under the sentence, since no card carries it, and beside its quote
    expect(all).toHaveLength(2);
    for (const one of all) expect(one).toHaveAttribute("href", "/api/documents/spec/original#page=3");
    expect(screen.getByText("Sources: the exact words (1 not found)")).toBeInTheDocument();
    expect(screen.getByText("These words were not found there.")).toBeInTheDocument();
    expect(screen.getByText("Our own reply is not proof.")).toBeInTheDocument();
    expect(screen.getByText("The licensor may differ.").closest("details")).toBeNull(); // the doubt stays in view
  });

  it("never lets an unproven card or number look proven", () => {
    show();
    expect(screen.getAllByText(/No quote stands behind this point/)).toHaveLength(1);
    expect(screen.getByText("450").closest("p")).toHaveTextContent("Check before using: 450");
    expect(screen.getByText(/1 question has a file that may not be used/)).toBeInTheDocument();
  });

  it("shows a sum the app did again, quietly, apart from what is not proven", () => {
    show({ payload: { analysis: { ...analysis, sums: [{ result: "400", sum: "0.2 ÷ 100 × 1,400,000 ÷ 7", gives: "400" }] } } } as unknown as Partial<Message>);
    expect(screen.getByText(/The app did the sum again/)).toHaveTextContent("0.2 ÷ 100 × 1,400,000 ÷ 7 = 400. Check the unit.");
    expect(screen.getByText("450").closest("p")).toHaveTextContent("Check before using: 450");
  });

  it("shows where the questions stand, so an approved one is never taken for open", () => {
    const questions = ["Approved", "Approved", "Awaiting approval"].map((status, n) => ({ id: `s${n}`, ref: `TQ-${n + 20}`, status }));
    show({ payload: { analysis: { ...analysis, cards: [{ ...analysis.cards[0], title: "One", questions }, { ...analysis.cards[0], title: "One", questions: questions.slice(0, 1) }] } } } as unknown as Partial<Message>);
    expect(screen.getByText("3 questions: 2 approved, 1 for an engineer to check")).toBeInTheDocument();
    expect(screen.getByText("approved")).toBeInTheDocument();
  });

  it("says so when no doubt was named, and puts the app's rule beside advice to approve", () => {
    show({ payload: { analysis: { ...analysis, against: "", check_first: "Check first.", settled: ["TQ-1"], named: 3, chart: { title: "Open", parts: [{ label: "Pipe", count: 2, stand: "1 approved, 1 awaiting approval" }] } } } } as unknown as Partial<Message>);
    expect(screen.getByText(/The AI named nothing/)).toBeInTheDocument();
    expect(screen.getByText("Check first.").closest("details")).toBeNull();
    expect(screen.getByText("Not open any more:").parentElement).toHaveTextContent("TQ-1 (approved, sent, closed, or a KJO reply is on record).");
    expect(screen.getByText(/2 Pipe/)).toHaveTextContent("2 Pipe (1 approved, 1 awaiting approval)");
  });

  it("is not shown once the answer is withheld", () => {
    show({ payload: { analysis, withheld: true } } as unknown as Partial<Message>);
    expect(screen.queryByText(analysis.headline)).toBeNull();
  });
});

describe("a counted answer", () => {
  const row = (n: number) => ({ id: `q${n}`, ref: `INV-ABC-TQ-0000${n}`, short: `TQ-${n}`, title: `Invented title ${n}`, received: null, status: "Awaiting approval", deadline: null, late: false, next_action: "" });
  const records: QueryRecords = {
    summary: "**5 contractor questions** wait.\n1 open one has no confirmed deadline.\nCheck first.\nNot counted: 1 test record.\nCounted on 24 Dec 2026 over every contractor question in the app.",
    rows: [1, 2, 3, 4, 5].map(row), more: 0, view: "waiting", view_count: 5, start: 0, caution: ["Check first."], how: ["Not counted: 1 test record."], kinds: [{ kind: "TQ", count: 4 }, { kind: "CFC", count: 1 }],
  };
  it("shows three cards with short numbers, the bar, the warning and whose questions were counted", () => {
    render(<QueryRecordsAnswer records={records} />);
    const cards = within(screen.getByRole("list", { name: "Queries in this answer" }));
    expect(cards.getAllByRole("link").map((x) => x.textContent)).toEqual(["TQ-1", "TQ-2", "TQ-3"]);
    expect(cards.getByRole("link", { name: "TQ-1" })).toHaveAttribute("title", "INV-ABC-TQ-00001");
    expect(screen.getByText("Show 2 more")).toBeInTheDocument();
    expect(screen.getByText("4 TQs")).toBeInTheDocument();
    expect(screen.getByText("1 open one has no confirmed deadline.").closest("details")).toBeNull();
    expect(screen.getByText("Check first.").closest("details")).toBeNull();
    expect(screen.getByText(/Counted on 24 Dec 2026/).closest("details")).toBeNull();
    expect(screen.getByText(/1 test record/).closest("details")).not.toBeNull();
  });
});
