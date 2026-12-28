/** Money and risk on the Dashboard: an invented contract. The sums and pages are the server's; the page says them, opens the paper and never fills a gap. */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { forgetLast } from "./lastFigures";

import { readMoney, type Money } from "../../api/money";
import { Decisions } from "../kit/KitManager";
import { actOn, matterOf, Why } from "./cardActs";
import { MoneyPart, rightsOf, useMoneyPart } from "./MoneyPart";
import { dollars, paperWord } from "./moneyWords";

vi.mock("../../api/money", () => ({ readMoney: vi.fn(), startMoney: vi.fn() }));
const at = (clause: string, page = 7) => ({ document_id: "w1", name: "Widget terms", page, clause });
const MONEY: Money = {
  missing: ["a list of Change Orders"],
  terms: {
    read_on: "2026-03-01", price_usd: 10_000_000, price_at: at("C 1"), unproven: 0,
    held: [{ id: "delay", percent: 1, usd: 100_000, at: at("A 7") }], start: { day: "2025-10-03", at: at("Letter 9", 1) },
    late: { from_day: "2030-09-30", cap_usd: 100_000, cap_percent: 1, cap_week: 7, points: [{ weeks: 4, usd: 40_000 }, { weeks: 7, usd: 100_000 }], at: at("A 7"),
      steps: [{ from_week: 1, to_week: 4, percent: 0.1, week_usd: 10_000, sum_percent: 0.4, sum_usd: 40_000, at: at("A 7.1") }, { from_week: 5, to_week: 7, percent: 0.2, week_usd: 20_000, sum_percent: 0.9, sum_usd: 90_000, at: at("") }] },
    days: [{ id: "conflicts", day: "2026-03-20", left: 10, at: at("A 2") }], limits: [{ id: "claim_notice", days: 21, at: at("A 5") }],
  },
  reading: { allowed: true, state: "ready", made_at: "2026-03-10T06:00:00Z", headline: "One letter can cost money.", against: "A reply may have gone out.", decide: null, limits: null, dropped: 0, note: null,
    cards: [{ title: "Widget letter", text: "The contractor wants us to pay. Our clause may say otherwise.", short: "It may cost us one pump.", do: "Answer in writing, accept nothing.", tone: "risk", questions: [], proven: true, tag: "Contracts team", papers: [{ document_id: "l5", name: "Letter 5", page: 2, quote: "COMPANY shall pay" }] },
      { title: "Pipe size", text: "A claim is announced. No sum is given.", tone: "risk", questions: [{ id: "q9", ref: "CFC-9" }], answered: ["CFC-9"], proven: false, tag: null, papers: [] }] },
};
const answer = (data: Money) => vi.mocked(readMoney).mockResolvedValue({ ok: true, data } as never);
/** The page: the first risk stands among the day's decisions, the rest in the money part. */
function Page({ onOpen }: { onOpen: () => void }) {
  const part = useMoneyPart("2026-03-10", onOpen);
  return <>{part.lead ? <Decisions id="d" title="To decide" decisions={[part.lead]} /> : null}<MoneyPart part={part} /></>;
}
const show = () => { const onOpen = vi.fn(); render(<Page onOpen={onOpen} />); return onOpen; };
beforeEach(() => { forgetLast(); return answer(MONEY); });

it("shows what a delay costs, when the next money day comes, and says who acts with one button a card", async () => {
  const onOpen = show();
  expect(await screen.findByRole("img", { name: "Price cut for a late plant: 4 weeks late, US$ 40,000; 7 weeks late, US$ 100,000" })).toBeInTheDocument();
  expect(screen.getByText("Next important date: 20 March 2026, in 10 days. Contractor\u2019s last day to report conflicts")).toBeInTheDocument();
  const days = within(screen.getByRole("list", { name: "Days that decide about money" })).getAllByRole("listitem");
  expect(screen.getByText("If the contractor wants more money or time (a claim):").closest("li")).toHaveTextContent(/^If the contractor wants more money or time \(a claim\): it must tell KJO in writing within 21 days A 5, page 7$/);
  expect(screen.getByText(/^Ask the contract person before KJO refuses a claim as late/)).toBeVisible();
  expect(days.map((d) => d.textContent!.replace(/\s+/g, " ").trim().slice(0, 40))).toEqual([expect.stringMatching(/^5 months ago3 October 2025 Start/), expect.stringMatching(/^Today 10 March 2026$/), expect.stringMatching(/^in 10 days20 March 2026 Contractor.s la/)]);
  expect(screen.queryAllByText(/US\$ 100,000/).filter((x) => x.tagName !== "title").map((x) => x.tagName.toLowerCase())).toEqual(["h2", "text"]); // in the title and at the end of the curve, nowhere else
  const [letter, pipe] = screen.getAllByRole("listitem").filter((li) => li.className.includes("kit-decision"));
  expect(letter).toHaveTextContent("Who: Contracts team");
  // among the counted decisions it says itself that the AI read it, when, and who checks
  expect(within(letter!).getByText("The AI\u2019s reading, today at 09:00. The contract person checks it before anyone acts.")).toBeVisible();
  expect(screen.queryByTestId("money-held")).toBeNull(); // the only sum is the price cut, which has its own picture: no empty box
  // the page itself, with the words marked: the app's own link is pressed, which `AppFileLinks` opens
  const pressed: Array<[string | null, string | undefined, string]> = [];
  const seen = (e: MouseEvent) => { const a = (e.target as Element).closest("a"); if (a) { e.preventDefault(); pressed.push([a.getAttribute("href"), a.dataset.quote, a.title]); } };
  document.addEventListener("click", seen);
  fireEvent.click(within(letter!).getByRole("button", { name: "Open the paper" }));
  fireEvent.click(screen.getAllByRole("button", { name: "A 7, page 7" })[0]!);
  document.removeEventListener("click", seen);
  expect(pressed).toEqual([["/api/documents/l5/original#page=2", "COMPANY shall pay", "Open Letter 5"], ["/api/documents/w1/original#page=7", undefined, "Open Widget terms"]]);
  expect(document.querySelector("a[hidden]")).toBeNull();
  expect(onOpen).not.toHaveBeenCalled();
  expect(pipe).toHaveTextContent("nobody named yet");
  expect(pipe).toHaveTextContent("Known already: KJO has already answered CFC-9. Read that reply before anything new is written.");
  expect(letter).not.toHaveTextContent("already answered");
  expect(screen.getByText(/^The AI\u2019s reading, today at 09:00\. The contract person checks it before anyone acts\. Letters that came after the reading are not in it\.$/)).toBeVisible();
  // two lines to read; the reason stays one press away
  expect(within(letter!).getByText("It may cost us one pump.")).toBeVisible();
  expect(letter).toHaveTextContent("Our advice: Answer in writing, accept nothing.");
  expect(within(pipe!).getByText("A claim is announced.")).toBeInTheDocument(); // a reading of before the short lines: its first sentence
  for (const card of [letter, pipe]) expect(within(card!).getByText("Why").closest("details")).not.toHaveAttribute("open");
  expect(within(letter!).getByText("The contractor wants us to pay. Our clause may say otherwise.").closest("details")).not.toBeNull();
  // what speaks against it is behind a fold that names it
  expect(screen.getByText("A reply may have gone out.").closest("details")!.querySelector("summary")).toHaveTextContent("What to decide, what speaks against it, and what the AI could not check");
  expect(letter).toHaveTextContent("Most at risk");
  expect(screen.getByText(/^More points about money: Pipe size$/)).toBeInTheDocument();
  expect(letter).toHaveTextContent("In Letter 5, page 2.");
  expect(pipe).toHaveTextContent("The app could not prove this point from a contract, a letter or a contractor\u2019s question.");
  fireEvent.click(within(pipe!).getByRole("button", { name: "Open CFC-9" }));
  expect(onOpen).toHaveBeenLastCalledWith({ view: "technicalQueries", id: "q9" });
});

it("shows how each week is worked out, with its clause", async () => {
  show();
  const table = await screen.findByRole("table", { name: /step by step/, hidden: true });
  expect(within(table).getAllByRole("row", { hidden: true }).slice(1).map((r) => r.textContent)).toEqual(["1 to 40.1% of the price10,0004 x 0.1% = 0.4%40,000A 7.1, page 7", "5 to 70.2% of the price20,0000.4% + 3 x 0.2% = 1%, stopped at the limit of 0.9%90,000Page 7"]);
  expect(screen.getByText(/Price: US\$ 10,000,000\./)).toBeInTheDocument();
});

it("says what is missing and what was left out", async () => {
  answer({ ...MONEY, terms: { ...MONEY.terms!, unproven: 2, late: null } });
  show();
  expect(await screen.findByText(/No file name in the app looks like: a list of Change Orders\. They may be here under another name/)).toBeInTheDocument();
  expect(screen.getByText(/could not prove every weekly rate/)).toBeInTheDocument();
  expect(screen.getByText(/2 terms are left out/)).toBeInTheDocument();
  expect(screen.getByText("What protects KJO in this contract of US$ 10.0 million")).toBeInTheDocument();
});

it("says that a day has passed, that a bond was not seen, and shows no empty part", async () => {
  const terms = MONEY.terms!;
  answer({ ...MONEY, missing: ["the bank\u2019s signed bonds"], terms: { ...terms, held: [{ id: "bond", percent: 4, usd: 400_000, at: at("A 5.2") }], days: [{ ...terms.days[0]!, day: "2026-03-01", left: -9 }] } });
  const { unmount } = render(<Page onOpen={vi.fn()} />);
  expect(await screen.findByText(/The days for the contractor to report conflicts in KJO\u2019s design papers are over/)).toBeInTheDocument();
  expect(screen.getByText(/its bank pays KJO up to this much\. The contract asks for a promise equal to 4% of the price\. The app has not seen the signed bond/)).toBeInTheDocument();
  expect(document.body.textContent).toContain("(bond) If the contractor");
  unmount();
  answer({ ...MONEY, reading: { ...MONEY.reading, cards: [], dropped: 2, headline: null }, terms: { ...terms, days: [], limits: [] } });
  show();
  expect(await screen.findByText(/No point of the AI\u2019s reading at 09:00 can be shown now/)).toBeInTheDocument();
  expect(screen.queryByTestId("money-days")).toBeNull();
});

it("stays away from who may see neither", async () => {
  answer({ missing: [], terms: null, reading: { ...MONEY.reading, allowed: false, state: "none", cards: [] } });
  const { container } = render(<Page onOpen={vi.fn()} />);
  await vi.waitFor(() => expect(readMoney).toHaveBeenCalled());
  expect(container).toBeEmptyDOMElement();
});

it("what runs out next: the contract's next day and the days for a claim, each opening its page; without a contract nothing", () => {
  const terms = MONEY.terms!, [day, claim] = rightsOf({ ...MONEY, terms: { ...terms, days: [{ ...terms.days[0]!, means: { for_us: "Later it pays itself.", do: "Note the day." } }] } });
  expect(day).toMatchObject({ title: "Contractor\u2019s last day to report conflicts", when: "20 March 2026, in 10 days", stake: "Later it pays itself.", advice: "Note the day.", go: "Open the contract page" });
  expect(claim).toMatchObject({ title: "A claim: 21 days to tell KJO" });
  expect(rightsOf(MONEY)[0]!.stake).toBe("Until then the contractor can report conflicts in KJO\u2019s design papers.");
  expect(rightsOf({ ...MONEY, terms: null })).toEqual([]);
});

it("answers what a date and a delay mean, in the words of the private file; without them it invents none", async () => {
  const terms = MONEY.terms!, means = { happens: "The contractor has until then.", for_us: "Later it pays itself.", do: "Note the day.", who: "The engineer." };
  answer({ ...MONEY, terms: { ...terms, late: { ...terms.late!, means: { for_us: "We get no more than this." } }, days: [{ ...terms.days[0]!, means }], limits: [{ ...terms.limits[0]!, means: { for_us: "Told later, it is lost." } }] } });
  const { unmount } = render(<Page onOpen={vi.fn()} />);
  const day = within((await screen.findByText("What happens")).closest("dl")!);
  expect(day.getAllByRole("definition").map((d) => d.textContent)).toEqual([...Object.values(means), "20 March 2026"]);
  expect(screen.queryByText("Until then the contractor can report conflicts in KJO\u2019s design papers.")).toBeNull(); // said once
  expect(screen.getByText("We get no more than this.")).toBeVisible();
  expect(screen.getByText(/within 21 days\. Told later, it is lost\./)).toBeVisible();
  expect(screen.getByRole("heading", { name: "If the contractor finishes late, KJO can cut the price by up to US$ 100,000" })).toBeVisible();
  expect(screen.getByText(/^This is what the contractor loses\. The app does not know what a late finish costs KJO\./)).toBeVisible();
  unmount(); answer(MONEY); show();
  await screen.findByText(/^Next important date/);
  expect(screen.queryByText("What it means for KJO")).toBeNull();
  expect(screen.getByText("Until then the contractor can report conflicts in KJO\u2019s design papers.")).toBeVisible();
});

it("writes sums as a manager reads them", () => expect([dollars(2_500_000_000), dollars(12_345_678), dollars(950)]).toEqual(["US$ 2.50 billion", "US$ 12.3 million", "US$ 950"]));

describe("the names of papers on a card", () => {
  it.each([
    ["Letters 90001-ABC-XYZ-L-00012 90001-ABC-XYZ-L-00012, b), page 2", 2, "Letter L-00012, page 2"],
    ["Letters 90001-ABC-XYZ-L-00007 XYZ-TR-P9-L-0003-26, f, page 2", 2, "Letters L-00007 and L-0003-26, page 2"],
    ["SCHEDULE J, clause 1010, page 308", 308, "Schedule J, 1010, page 308"],
    ["Invented Plant Project - SCHEDULE A - General Terms, clause 9.6, page 23", 23, "Schedule A, 9.6, page 23"],
    ["PRO_DOC-123456C-0000-CN-0001-0001_Drain & Vent Rules, page 6", 6, "Drain & Vent Rules, page 6"],
    ["PRO_GEN_ Oil-Required-First-Filling, page 2", 2, "Oil Required First Filling, page 2"],
    ["Pump data sheet, Rev 2, page 4", 4, "Pump data sheet, Rev 2, page 4"],
    ["Design note", null, "Design note"],
    ["SAES-L-310.pdf, page 5", 5, "SAES-L-310, page 5"],
    ["PUMP-L-101 line list, page 1", 1, "PUMP-L-101 line list, page 1"],
    ["CFC-57_Rev A, page 1", 1, "CFC-57_Rev A, page 1"],
    ["ASTM_A_105_Forgings, page 2", 2, "ASTM_A_105_Forgings, page 2"],
    ["PRO_DOC-123456C-0000-CN-0001-0001_Rev 07", null, "PRO_DOC-123456C-0000-CN-0001-0001_Rev 07"],
    ["API_DOC-610_Pumps", null, "API_DOC-610_Pumps"],
    ["XYZ-CFC_57_Valves", null, "XYZ-CFC_57_Valves"],
    ["SAES_L_310_Invented title", null, "SAES_L_310_Invented title"],
    ["Procedure for welding, painting, page 3", 3, "Procedure for welding, painting, page 3"],
    ["TQ 12345-ABCDE-XYZ-L-00077", 2, "Letter L-00077, page 2"],
    ["TQ TQ-00003 - 12345-ABCDE-XYZ-TQ-00008, RESPONSE", 1, "TQ-8, the response, page 1"],
    ["TQ 12345-ABCDE-XYZ-L-00077 annex", 2, "TQ 12345-ABCDE-XYZ-L-00077 annex, page 2"],
  ])("%s", (name, page, words) => { expect(paperWord(name, page)).toBe(words); });

  it("shows where a long name is cut", () => {
    expect(paperWord("A very long invented title of a paper about many different things in a plant", 3)).toBe("A very long invented title of a paper about\u2026, page 3");
  });
});

describe("the button of a point about a letter", () => {
  const card = (title: string, papers: string[], more: object = {}) => ({ title, text: null, tone: "risk", questions: [{ id: "q5", ref: "TQ-5" }], papers: papers.map((name, i) => ({ document_id: `d${i}`, name, page: 1 })), ...more });
  const theirs = { letter: "INV-ABC-XYZ-L-74", ref: "L-00074", ours: false }, ours = { letter: "XYZ-ABC-INV-L-33-31", ref: "L-0033-31", ours: true };
  it("opens the letter the server names, says when it is KJO's own, and never guesses one from a sentence", () => {
    const onOpen = vi.fn(), act = actOn(card("Answer the letter", ["0817_INV.pdf"], { letters: [theirs, ours], do: "Check our letter L-0033-31." }), onOpen);
    act.onGo!();
    expect([act.go, act.rest.map((r) => r.name), onOpen.mock.calls[0]![0]]).toEqual(["Open letter L-00074", ["KJO letter L-0033-31", "TQ-5", "0817_INV, page 1"], { view: "technicalQueries", search: "?kind=LETTER&letter=INV-ABC-XYZ-L-74" }]);
    expect(actOn(card("Check our reply", [], { letters: [ours] }), vi.fn()).go).toBe("Open KJO letter L-0033-31");
    expect(actOn(card("Answer letter L-74", ["INV-L-00174.pdf"]), vi.fn()).go).toBe("Open TQ-5");
  });
  it("puts a letter it only quotes after its question, and a question only our draft connects nowhere near the button", () => {
    const quoted = { ...theirs, named: false }, act = actOn(card("Decide the pipe", [], { letters: [quoted] }), vi.fn());
    expect([act.go, act.rest.map((r) => r.name)]).toEqual(["Open TQ-5", ["letter L-00074"]]);
    const aside = card("Seek a credit", [], { letters: [theirs], questions: [{ id: "q5", ref: "TQ-5", beside: true }] });
    expect([actOn(aside, vi.fn()).go, actOn(aside, vi.fn()).rest, matterOf(aside)]).toEqual(["Open letter L-00074", [], ["letter-INV-ABC-XYZ-L-74"]]);
    expect([matterOf(card("Decide the pipe", [], { letters: [quoted] })), matterOf(card("A", [], { letters: [quoted], questions: [] }))]).toEqual([["q5"], ["letter-INV-ABC-XYZ-L-74"]]);
    const step = card("Decide the pipe", [], { letters: [{ ...theirs, named: false }, { ...theirs, letter: "INV-9", ref: "L-00009", quoted: false }] });
    expect([actOn(step, vi.fn()).go, actOn(step, vi.fn()).rest.map((r) => r.name), matterOf(step)]).toEqual(["Open TQ-5", ["letter L-00074", "letter L-00009"], ["q5"]]);
    expect(matterOf({ ...step, questions: [] })).toEqual(["letter-INV-ABC-XYZ-L-74"]);
    const more = card("Seek a credit", [], { questions: [], letters: [theirs, { ...ours, quoted: false }] });
    const { container, unmount } = render(<Why c={more} rest={actOn(more, vi.fn()).rest} />);
    expect(container.textContent).toContain("It also names: KJO letter"); // named, not quoted: the card does not rest on it
    expect(container.textContent).not.toContain("It rests on");
    unmount();
    render(<Why c={aside} rest={[]} />);
    expect(screen.getByText(/also put TQ-5 here\. No quote on this card shows/)).toBeTruthy();
  });
  it("opens the question first when the title names it", () => {
    expect(actOn(card("Answer TQ-5 now", [], { letters: [theirs] }), vi.fn()).go).toBe("Open TQ-5");
  });
});

it("the next day's meaning is left out only where the rights that run out are really on the page", async () => {
  const at = MONEY.terms!.days[0]!.at, means = { for_us: "After it KJO pays nothing for a conflict.", do: "Note each report.", who: "Contract person" };
  answer({ ...MONEY, terms: { ...MONEY.terms!, days: [{ id: "conflicts", day: "2026-03-20", left: 10, at, means }] } } as never);
  function Part({ rights }: { rights: boolean }) { return <MoneyPart part={useMoneyPart("2026-03-10", () => undefined)} told rightsTold={rights} />; }
  const { unmount } = render(<Part rights={false} />);
  expect(await screen.findByText(means.for_us)).toBeInTheDocument(); // the reading of the day is allowed, but shows nothing yet
  expect(screen.getByText(/^Next important date: 20 March 2026/)).toBeInTheDocument();
  unmount();
  render(<Part rights />);
  expect(await screen.findByText("The contract\u2019s dates")).toBeInTheDocument();
  expect(screen.queryByText(means.for_us)).toBeNull();
});
