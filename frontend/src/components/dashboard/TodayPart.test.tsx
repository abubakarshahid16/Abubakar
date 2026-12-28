/** Claude's reading of the day (coordinator, 25 Dec 2026). Invented questions and words. */
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { forgetLast } from "./lastFigures";

import type { Today, TodayCard } from "../../api/today";
import { dayOf, kjoQuestions, TodayPart, type Point } from "./TodayPart";

const READY: Today = { allowed: true, state: "ready", made_at: "2026-03-10T06:30:00Z", headline: "One reply leaves out the limit.", against: "The form may be older.", decide: { what: "Who reads it again?", who: "Piping" }, limits: null, dropped: 0, note: null,
  cards: [{ title: "The limit is missing", text: "The reply names no limit.", tone: "risk", questions: [{ id: "q1", ref: "TQ-0001" }] }] };
const calls: string[] = [];
const serve = (...answers: Array<Partial<Today> | number>) => vi.stubGlobal("fetch", vi.fn(async (_: string, init?: RequestInit) => {
  calls.push(init?.method ?? "GET");
  const a = answers.length > 1 ? answers.shift()! : answers[0]!;
  return new Response(JSON.stringify(typeof a === "number" ? {} : { ...READY, ...a }), { status: typeof a === "number" ? a : 200, headers: { "Content-Type": "application/json" } });
}));
afterEach(() => { forgetLast(); vi.unstubAllGlobals(); vi.useRealTimers(); calls.length = 0; });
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
  expect(screen.getByText("Read the questions again").closest("details")!.querySelector("summary")).toHaveTextContent("how to ask again");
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

const card = READY.cards[0]!, q = (n: number, about?: string) => ({ id: `q${n}`, ref: `TQ-${n}`, about });
const point = (over: Partial<TodayCard>): Point => { const c: TodayCard = { ...card, questions: [], ...over }; return { ids: c.questions.map((x) => x.id), card: c, shown: { key: c.title, title: c.title, stake: c.short ?? undefined, proven: c.proven } }; };

it("each point stands under the question it answers; one that names a saving too stands there as well, with its own sentence", () => {
  const money = [point({ title: "Not proven", side: "lose", proven: false }), point({ title: "Fence", side: "lose", short: "It costs.", save: "Ask for a credit.", proven: true }), point({ title: "Older money point" })];
  const { questions, rest } = kjoQuestions([point({ title: "Yard", side: "delay", tone: "info" }), point({ title: "Older point" })], { points: money, first: { of: "money", index: 1, title: "Fence" }, rights: [{ key: "r", title: "Last day" }], late: [{ key: "l", title: "Late reply" }] }, true);
  expect(questions.map((x) => x.points.map((p) => p.title))).toEqual([["Fence", "Older money point", "Not proven"], ["Ask for a credit"], ["Yard", "Late reply"], ["Last day"]]);
  expect(questions[1]!.points[0]).toMatchObject({ stake: "Goes with: Fence.", when: undefined });
  expect(questions[0]!.points[0]!.when).toBe("Decide first");
  expect(rest.map((p) => p.title)).toEqual(["Older point"]); // what it is about was not asked yet: nobody guesses
});

it("one matter is told as one: a saving is folded into its own card, no saving is lost, and a point of both readings says so", () => {
  const on = (letter: string, over: Partial<TodayCard>): Point => ({ ...point({ proven: true, ...over }), ids: [`letter-${letter}`] });
  const money = [on("74", { title: "Fence", side: "lose" }), on("12", { title: "Credit for two gates", side: "save" }), on("9", { title: "Promise", side: "lose" })];
  const day = [on("12", { title: "Gates again", side: "delay", save: "Two gates may bring a credit" }), on("12", { title: "Crane", side: "delay", save: "No crane is needed" }), on("5", { title: "Road", side: "delay", save: "Less road" }), on("6", { title: "Roof", side: "delay", save: "Less road" }), on("9", { title: "Promise again", side: "right" })];
  const { questions, first } = kjoQuestions(day, { points: money, first: { of: "money", index: 0, title: "Fence" }, rights: [{ key: "r", title: "Last day" }] }, true);
  expect(questions.map((x) => x.points.map((p) => p.title))).toEqual([["Fence", "Promise"], ["Credit for two gates", "Less road"], ["Gates again", "Road", "Roof"], ["Last day", "Promise again"]]);
  expect(questions[1]!.points[0]!.also?.map((p) => p.title)).toEqual(["Two gates may bring a credit", "No crane is needed"]);
  expect([questions[3]!.points[1]!.known, first?.title, first?.known]).toEqual(["The same matter as \u201cPromise\u201d above.", "Fence", undefined]);
});

it("a question without a point says so, and never that there is nothing", () => {
  const none = (read: boolean) => kjoQuestions([], { points: [] }, read).questions.map((x) => x.none);
  expect(none(true)[1]).toMatch(/^The AI found no point about this in the papers it read\./);
  expect(none(false)[0]).toBe("Not known now: the AI\u2019s reading for this is missing, old or not complete. Ask again below.");
  expect(none(true)[3]).toBe("No contract day that the app can prove is shown now.");
});

it("says \"none found\" only after both readings are whole and sorted, and lets the matter lead that the server names", () => {
  const card = { title: "A", text: "T.", tone: "risk", proven: true, questions: [], papers: [], side: "delay" } as unknown as TodayCard;
  const t = { allowed: true, state: "ready", made_at: "2026-03-10T05:00:00+00:00", cards: [card], dropped: 0, headline: "H" } as unknown as Today;
  const sure = (day: Partial<Today>, money: boolean | undefined) => dayOf({ ...t, ...day }, "2026-03-10", { points: [], sure: money }, vi.fn()).sure;
  expect(sure({}, true)).toBe(true);
  expect([sure({}, false), sure({}, undefined), sure({ dropped: 1 }, true), sure({ trouble: "x" }, true), sure({ cards: [{ ...card, side: undefined }] }, true), sure({ made_at: "2026-03-01T05:00:00+00:00" }, true)]).toEqual(Array(6).fill(false));
  const point = (title: string, proven: boolean, tone = "risk") => ({ ids: [title], by: `by ${title}`, card: { ...card, title, proven, tone } as TodayCard, shown: { key: title, title } });
  // which one leads is the server's word (`first_matter`): found by its place and title, by its title alone after a new reading, never chosen here
  const first = (of: "day" | "money" | null, index: number | null, title: string | null) => { const got = kjoQuestions([point("yard", true), point("road", true)], { points: [point("money", true)], first: { of, index, title } }, true); return [got.first?.title, got.by, got.first?.first]; };
  expect(first("day", 1, "road")).toEqual(["road", "by road", true]);
  expect(first("day", 0, "road")).toEqual(["road", "by road", true]);
  expect(first("money", 0, "money")).toEqual(["money", "by money", true]);
  expect([first("money", 0, "gone"), first(null, null, null)]).toEqual([[undefined, undefined, undefined], [undefined, undefined, undefined]]);
  const unsorted = (tone: string) => { const p = point("old", true, tone), got = kjoQuestions([], { points: [{ ...p, card: { ...p.card, side: undefined } }] }, false); return [got.questions[0]!.points.length, got.rest.length]; };
  expect([unsorted("risk"), unsorted("calm")]).toEqual([[1, 0], [0, 1]]); // a saving of an older money reading is no risk
  expect(kjoQuestions([], { points: [point("money", false)] }, true).questions.flatMap((q) => q.points.map((p) => p.first))).toEqual([undefined]);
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

it("a point on a question of an earlier one of the same kind is a part of it, whole; nothing of a card is lost, and a sum is named only when proven", async () => {
  serve({ note: "5 contractor questions have changed or come in since. Not proven, check before using: 4,000.", decide: { what: "Settle it.", who: "Lead", by: "28 December" }, cards: [
    { ...card, title: "The fence moves", text: "Its whole reason.", short: "It may cost KJO.", side: "lose", questions: [q(5), q(7)], answered: ["TQ-5"] },
    { ...card, title: "The tank", side: "delay", sum: "US$ 900", do: "Answer it.", questions: [q(6, "which tank rule applies")] }] });
  const onOpen = vi.fn(), letter = point({ title: "Fence letter", side: "lose", questions: [q(5)] });
  render(<TodayPart day="2026-03-10" beside={{ points: [letter], first: { of: "money", index: 0, title: "Fence letter" }, time: "today at 09:18" }} counted={() => <div>counted</div>} onOpen={onOpen} />);
  const lose = within((await screen.findByRole("heading", { name: "Where can KJO lose money?" })).closest("section")!);
  // it leads the page, so here it is named with what belongs to it, and told whole behind its name
  expect(lose.getByText(/^Fence letter, with: The fence moves/)).toBeVisible();
  expect(lose.getByText("Also part of this: The fence moves")).toBeInTheDocument();
  for (const kept of ["Its whole reason.", "It may cost KJO.", "no sum known"]) expect(lose.getByText(kept, { exact: false })).toBeInTheDocument();
  expect(lose.getAllByText("KJO has already answered TQ-5. Read that reply before anything new is written.")[0]).toBeVisible(); // beside the first point, not only behind the fold
  fireEvent.click(lose.getByText("TQ-7"));
  expect(onOpen).toHaveBeenLastCalledWith({ view: "technicalQueries", id: "q7" });
  expect(screen.getByText(/today at 09:30, and the letters and the contract today at 09:18\. An engineer/)).toBeVisible();
  expect(screen.getByText(/^5 contractor questions have changed or come in since\. Not proven/)).toBeVisible();
  expect(screen.getByText(/US\$ 900, as the AI read it in the paper\./)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Open TQ-6" }));
  expect(onOpen).toHaveBeenLastCalledWith({ view: "technicalQueries", id: "q6" });
});
