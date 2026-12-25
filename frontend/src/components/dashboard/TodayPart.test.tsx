/** Claude's reading of the day (coordinator, 25 Dec 2026). Invented questions and words. */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { Today } from "../../api/today";
import { TodayPart } from "./TodayPart";

const READY: Today = { allowed: true, state: "ready", made_at: "2026-03-10T06:30:00Z", headline: "One reply leaves out the limit.", against: "The form may be older.", decide: { what: "Who reads it again?", who: "Piping" }, limits: null, dropped: 0, note: null,
  cards: [{ title: "The limit is missing", text: "The reply names no limit.", tone: "risk", questions: [{ id: "q1", ref: "TQ-0001" }] }] };
const calls: string[] = [];
const serve = (...answers: Array<Partial<Today> | number>) => vi.stubGlobal("fetch", vi.fn(async (_: string, init?: RequestInit) => {
  calls.push(init?.method ?? "GET");
  const a = answers.length > 1 ? answers.shift()! : answers[0]!;
  return new Response(JSON.stringify(typeof a === "number" ? {} : { ...READY, ...a }), { status: typeof a === "number" ? a : 200, headers: { "Content-Type": "application/json" } });
}));
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); calls.length = 0; });
const show = (onOpen = vi.fn()) => { render(<TodayPart day="2026-03-10" actions={<i>buttons</i>} counted={(b) => <div>counted {b}</div>} onOpen={onOpen} />); return onOpen; };
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

it("a server without it, or a reader who may not see every question, gets the counted things and no button", async () => {
  serve(404); show(); await settle();
  expect(screen.getByText("counted")).toHaveTextContent("counted buttons");
  serve({ allowed: false }); show(); await settle();
  expect(screen.queryByRole("button")).toBeNull();
  expect(screen.queryByText("The limit is missing")).toBeNull();
});

it("today's reading stands first, with its time, who checks it and what speaks against it; the counted things stay below", async () => {
  serve({}); const onOpen = show();
  expect(await screen.findByRole("heading", { name: "The limit is missing" })).toBeInTheDocument();
  expect(screen.getByText("The AI read the open questions today at 09:30. An engineer or the contract person checks each point before anyone acts.")).toBeInTheDocument();
  expect(screen.getByText("The form may be older.").closest("details")!.querySelector("summary")).toHaveTextContent("what speaks against them"); // behind a fold that names it
  expect(screen.getByRole("button", { name: "Ask again" })).toBeInTheDocument();
  expect(screen.getAllByText("buttons")).toHaveLength(1);
  expect(screen.getByTestId("counted-fold")).toHaveTextContent("counted");
  fireEvent.click(screen.getByRole("button", { name: "TQ-0001" }));
  expect(onOpen).toHaveBeenCalledWith({ view: "technicalQueries", id: "q1" });
});

it("a card that speaks of questions KJO has answered says so, whatever its words advise", async () => {
  const card = READY.cards[0]!;
  serve({ cards: [{ ...card, answered: ["TQ-0001"] }, { ...card, title: "Two", questions: [{ id: "q2", ref: "CFC-0002" }], answered: ["CFC-0002", "TQ-0001"] }, { ...card, title: "Open", questions: [], answered: [] }] }); show();
  expect(await screen.findByText("KJO has already answered TQ-0001. Read that reply before anything new is written.")).toBeVisible();
  expect(screen.getByText("KJO has already answered CFC-0002 and TQ-0001. Read those replies before anything new is written.")).toBeVisible();
  expect(screen.getAllByText(/KJO has already answered/)).toHaveLength(2);
});

it("a reading of an earlier day, or one whose every point has changed, does not stand for today", async () => {
  serve({ made_at: "2026-03-09T06:30:00Z" }); show();
  expect(await screen.findByRole("button", { name: "What should I decide today, and why?" })).toBeInTheDocument();
  expect(screen.queryByText("The limit is missing")).toBeNull();
  serve({ cards: [], dropped: 2 }); show();
  expect(await screen.findByText(/No point of the AI\u2019s reading at 09:30 can be shown now/)).toBeInTheDocument();
  expect(await screen.findByText(/2 points of the AI\u2019s reading are left out/)).toBeInTheDocument();
});

it("a reading looked at again today stands with both times, and one before a failed run with its own date and what went wrong", async () => {
  serve({ made_at: "2026-03-09T06:30:00Z", looked_at: "2026-03-10T04:05:00Z", cards: [{ ...READY.cards[0]!, tag: "Piping lead" }] }); show();
  expect(await screen.findByText(/read the open questions on Monday 9 March at 09:30, looked at again today at 07:05: nothing new\. An engineer/)).toBeInTheDocument();
  expect(screen.getByText("Piping lead", { exact: false })).toHaveTextContent("Who: Piping lead");
  serve({ made_at: "2026-03-08T06:30:00Z", trouble: "It did not work this morning.", cards: [{ ...READY.cards[0]!, title: "Older", tag: "12 March" }] }); show();
  expect(await screen.findByText("Older")).toBeInTheDocument();
  expect(screen.getByText("It did not work this morning.")).toBeVisible();
  expect(screen.queryByText(/12 March/)).toBeNull();
});

it("one press starts it, the page asks until it is there, and a failure is said", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  serve({ state: "none", cards: [] }, { state: "running", cards: [] }, 500, {});
  show();
  fireEvent.click(await screen.findByRole("button", { name: "What should I decide today, and why?" }));
  expect(await screen.findByRole("status")).toHaveTextContent("The AI is reading the open questions");
  await act(async () => { await vi.advanceTimersByTimeAsync(5_100); }); // one answer lost: it asks again
  expect(screen.getByRole("status")).toBeInTheDocument();
  await act(async () => { await vi.advanceTimersByTimeAsync(5_100); });
  expect(await screen.findByText("The limit is missing")).toBeInTheDocument();
  expect(calls).toEqual(["GET", "POST", "GET", "GET"]);
  serve({ state: "failed", cards: [], note: null }); show();
  expect(await screen.findByText("Nothing has changed. You can ask again.")).toBeInTheDocument();
});

it("an answer with a broken card shows the counted things, and nothing breaks", async () => {
  serve({ cards: [{ title: "Half", text: null, tone: "risk", questions: null } as never] }); show(); await settle();
  expect(screen.getByText("counted")).toHaveTextContent("counted buttons");
  expect(screen.queryByText("Half")).toBeNull();
});

it("a start whose answer was lost is looked for, not started twice; one that did not start is said", async () => {
  serve({ state: "none", cards: [] }, 500, { state: "running", cards: [] }); show();
  fireEvent.click(await screen.findByRole("button", { name: "What should I decide today, and why?" }));
  expect(await screen.findByRole("status")).toBeInTheDocument();
  expect(calls).toEqual(["GET", "POST", "GET"]);
  serve({ state: "none", cards: [] }, 500, { state: "none", cards: [] }); show();
  fireEvent.click(await screen.findByRole("button", { name: "What should I decide today, and why?" }));
  expect(await screen.findByText("No answer came. If the AI is already reading, asking again starts nothing twice.")).toBeInTheDocument();
});

it("stops asking after ten minutes and says so", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  serve({ state: "running", cards: [] }); show();
  expect(await screen.findByRole("status")).toBeInTheDocument();
  for (let i = 0; i < 125; i++) await act(async () => { await vi.advanceTimersByTimeAsync(5_000); }); // each answer draws the page anew
  expect(screen.getByText(/No answer came/)).toBeInTheDocument();
  const asked = calls.length;
  await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
  expect(calls.length).toBe(asked);
});

it("what was taken back because a question changed is never called 'the AI named nothing'; a point with no quoted text says so", async () => {
  serve({ headline: null, against: null, decide: null, dropped: 0, note: "A question changed since this was written.", cards: [{ ...READY.cards[0]!, proven: false }] }); show();
  expect(await screen.findByText(/Not shown, because a question has changed since/)).toBeVisible();
  expect(screen.getByText("A question changed since this was written.")).toBeVisible();
  expect(screen.queryByText(/The AI named nothing/)).toBeNull();
  expect(screen.getByText(/^No contract, standard or contractor text is quoted for this point/)).toBeVisible();
});

it("a reading that names nothing against it says that", async () => {
  serve({ against: null }); show();
  expect(await screen.findByText(/The AI named nothing/)).toBeInTheDocument();
  serve({ cards: [], against: null }); show();
  expect(await screen.findByText("The AI\u2019s reading at 09:30; an engineer checks it.")).toBeVisible(); // no card, but a decision may stand below
  serve({ cards: [], headline: null, against: null, decide: null }); show();
  expect(await screen.findByText(/No point of the AI\u2019s reading at 09:30 can be shown now/)).toBeVisible();
});

it("beside the AI's own points the one about money stands first, three at most, and the fourth stays in a fold", async () => {
  const card = READY.cards[0]!;
  serve({ cards: ["One", "Two", "Three"].map((title, i) => ({ ...card, title, questions: [{ id: `q${i}`, ref: `TQ-${i}` }] })) });
  const { container } = render(<TodayPart day="2026-03-10" lead={{ key: "m", title: "Widget letter", note: "said by the AI" }} counted={(_, lead) => <div>counted {lead?.title}</div>} onOpen={vi.fn()} />);
  await screen.findByRole("heading", { name: "Widget letter" });
  expect([...container.querySelectorAll("section.kit-decide")][0]!.querySelectorAll("h3")).toHaveLength(3);
  expect([...container.querySelectorAll(".kit-decision h3")].map((h) => h.textContent)).toEqual(["Widget letter", "One", "Two", "Three"]);
  expect(screen.getByTestId("today-more")).toHaveTextContent("Three");
  expect(screen.getByTestId("counted-fold")).not.toHaveTextContent("Widget letter"); // once on the page
});

it("nothing is drawn that would change under the reader's hand: neither the counted cards nor the AI's before both readings are known", async () => {
  serve({});
  const page = (waiting: boolean) => <TodayPart day="2026-03-10" waiting={waiting} quick="sign two letters" actions={<i>buttons</i>} counted={() => <div>counted</div>} onOpen={vi.fn()} />;
  const { rerender } = render(page(true));
  expect(screen.getByText("Reading what is to be decided.")).toBeVisible();
  expect(screen.getByText("buttons")).toBeVisible();
  await settle(); // the day's reading is here, the point about money not yet
  expect(screen.queryByText("counted")).toBeNull();
  expect(screen.queryByText("The limit is missing")).toBeNull();
  rerender(page(false));
  expect(screen.getByText("The limit is missing")).toBeVisible();
  expect(screen.getByText("Things to do, from the counts. Quickest to clear: sign two letters")).toBeVisible();
});

it("a server that does not answer keeps nobody waiting: the counted things stand after ten seconds", async () => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => undefined))); show();
  expect(screen.queryByText("counted")).toBeNull();
  await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
  expect(screen.getByText("counted")).toBeVisible();
});

it("two readings make one order: a point on a question of an earlier one is a part of it, and what KJO has answered stays in view", async () => {
  const card = READY.cards[0]!, q = (n: number, about?: string) => ({ id: `q${n}`, ref: `TQ-${n}`, about });
  serve({ note: "5 contractor questions have changed or come in since. The AI's reading.", decide: { what: "Settle it.", who: "Lead", by: "28 December" }, cards: [
    { ...card, title: "The fence moves", questions: [q(5), q(7)], answered: ["TQ-5"] },
    { ...card, title: "The tank", short: "It can cost a week.", do: "Answer it.", questions: [q(6, "which tank rule applies")] },
    { ...card, title: "The road", questions: [q(7)] }] });
  const onOpen = vi.fn();
  const { container } = render(<TodayPart day="2026-03-10" lead={{ key: "m", title: "Fence letter", stake: "Money.", note: "said of the lead alone" }} says={{ ids: ["q5"], time: "today at 09:18" }} counted={() => <div>counted</div>} onOpen={onOpen} />);
  await screen.findByRole("heading", { name: "Fence letter" });
  expect([...container.querySelectorAll(".kit-decision h3")].map((h) => h.textContent)).toEqual(["Fence letter", "The tank", "The road"]); // no chain: the road shares nothing with the letter itself
  const first = container.querySelector<HTMLElement>(".kit-decision")!;
  expect(first).toHaveTextContent("Also part of this: The fence moves");
  expect(screen.getByText("KJO has already answered TQ-5. Read that reply before anything new is written.")).toBeVisible();
  expect(first).not.toHaveTextContent("said of the lead alone"); // said once, over all of them
  expect(screen.getByText(/today at 09:30, and the letters and the contract today at 09:18 \(number 1\)\..* 5 contractor questions have changed or come in since\.$/)).toBeVisible();
  expect(screen.getByRole("button", { name: "TQ-6: which tank rule applies" })).toBeVisible();
  expect(screen.getByText("Answer it.")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Open TQ-6" }));
  expect(onOpen).toHaveBeenCalledWith({ view: "technicalQueries", id: "q6" });
});
