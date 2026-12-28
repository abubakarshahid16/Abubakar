/** The letters list (owner, 25 Dec 2026). Invented letters; the server is mocked. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Letter, Letters } from "../../api/letters";

const api = vi.hoisted(() => ({ list: vi.fn(), read: vi.fn(), load: vi.fn(), choose: vi.fn(), reply: vi.fn(), asks: vi.fn(), draft: vi.fn(), write: vi.fn(), stopDraft: vi.fn(), edit: vi.fn(), approve: vi.fn(), writeAll: vi.fn(), stage: vi.fn(), history: vi.fn() }));
vi.mock("../../api/letters", async (original) => ({ ...(await original<object>()), lettersApi: api }));
import { LettersList } from "./LettersList";
import { calmTitle, initials, tasks, trend, unsentReplies, weeks, type Week } from "./letterWords";

const letter = (n: number, more: Partial<Letter> = {}): Letter => ({
  letter: `99001-ABCDE-XYZ-L-${n}`, reference: `99001-ABCDE-XYZ-L-000${n}`, side: "in", subject: `MATTER ${n}`, dated: "2031-12-01", date_doubt: false, unread: false, with_question: false, kind: "technical",
  kind_by_person: false, signs: [], person: null, person_from_log: false, state: "No reply yet", soon: false, due: null, due_from: null, due_doubt: false, days_late: 0, replies: [], document_id: `d${n}`, attachments: 0,
  in_log: true, log_status: "Open", mails: [], asks: null, draft: null, ...more,
});
const FOUND = { letter: "XYZ-AB-PKG9-L-14-31", reference: "XYZ-AB-PKG9-L-0014-31", link: "proposed" as const, step: null, document_id: "r14" };
const DATA: Letters = {
  rows: [letter(15), letter(16, { days_late: 6, due: "2031-12-14", due_from: "your log", kind: "contract", signs: ["claim"], person: "AB" }),
    letter(17, { state: "Reply found, to confirm", replies: [FOUND] }), letter(18, { state: "Answered" }), letter(20, { state: "Reply written, not sent", days_late: 9, due: "2031-12-11" }), letter(19, { side: "out", state: null })],
  counts: {}, late: 1, hidden: 2, problems: { no_file: ["99001-ABCDE-XYZ-L-15"], used_twice: [] }, waiting: 0, log_loaded_at: "2031-12-20T00:00:00Z", may_change: true, asks_left: 0, asks_busy: false, asks_failed: null,
};
const ok = (data: unknown) => Promise.resolve({ ok: true, data });
const list = () => screen.getByRole("table", { name: "Letters" });
const subjects = () => within(list()).getAllByRole("button").map((b) => /Matter \d+/.exec(b.textContent ?? "")?.[0]);
const choose = (n: number) => fireEvent.click(within(list()).getByRole("button", { name: new RegExp(`Matter ${n}`) }));

afterEach(() => { vi.useRealTimers(); });
beforeEach(() => { window.history.replaceState(null, "", "/"); vi.useFakeTimers({ toFake: ["Date"], now: new Date("2032-01-05T08:00:00Z") }); Object.values(api).forEach((f) => f.mockReset()); api.list.mockImplementation(() => ok(DATA)); api.read.mockImplementation(() => ok(DATA)); api.draft.mockImplementation((of: string) => ok({ letter: of, kind: "reply", step: null, pages_read: null, failed: null, text: null, check_mails: [] })); });

it("says what needs a reply first, keeps a written reply that is not sent apart, and every count equals its list", async () => {
  render(<LettersList />);
  expect((await screen.findByRole("heading", { level: 1 })).textContent).toBe("2 contractor letters past their date still wait for an answer");
  expect(screen.getByText("1 has no reply yet")).toBeTruthy();
  expect(screen.getByText(/1 more needs a reply; for it no known date has passed/)).toBeTruthy();
  expect(screen.getByTestId("letters-written-line").textContent).toBe("1 more has a written reply that is not signed and sent.");
  expect(subjects()).toEqual(["Matter 16", "Matter 15"]);
  for (const [filter, count] of [["late", 2], ["confirm", 1], ["written", 1], ["done", 1], ["ours", 1], ["all", 6]] as const) {
    fireEvent.click(screen.getByTestId(`letters-${filter}`));
    expect(screen.getByTestId(`letters-${filter}`).textContent).toMatch(new RegExp(` ${count}$`));
    expect(subjects()).toHaveLength(count);
  }
  expect(screen.getByText("2 more letters you may not open are not shown.")).toBeTruthy();
  expect(screen.getByTestId("letters-problems").textContent).toContain("(1)");
});

it("finds a letter with a typing mistake, and says when another list has it", async () => {
  render(<LettersList />);
  await screen.findByRole("table", { name: "Letters" });
  const find = (words: string) => fireEvent.change(screen.getByRole("textbox", { name: "Find" }), { target: { value: words } });
  find("mater 16");
  expect(subjects()).toEqual(["Matter 16"]);
  find("matter 18"); // it is finished
  expect(screen.getByTestId("letters-count").textContent).toBe("0 letters");
  fireEvent.click(screen.getByRole("button", { name: "Show the 1 found in all letters" }));
  expect(subjects()).toEqual(["Matter 18"]);
});

it("a forgiven slip never hides the letter that has the word as typed in another list", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(15, { person: "Khaw" }), letter(18, { state: "Answered", person: "Khan" })] }));
  render(<LettersList />);
  await screen.findByRole("table", { name: "Letters" });
  fireEvent.change(screen.getByRole("textbox", { name: "Find" }), { target: { value: "khan" } });
  fireEvent.click(screen.getByRole("button", { name: "Show the 1 found in all letters" }));
  expect(subjects()).toEqual(["Matter 18"]);
});

it("a reload shows the letter that was open, not the one the address began with", async () => {
  window.history.replaceState({ openRow: { list: "letters", open: letter(16).letter } }, "", "/");
  render(<LettersList asked={letter(15).letter} />);
  expect((await screen.findByRole("complementary", { name: "The chosen letter" })).textContent).toContain("Matter 16");
});

it("a letter that was closed stays closed after a reload", async () => {
  window.history.replaceState({ openRow: { list: "letters", open: null } }, "", "/");
  render(<LettersList asked={letter(15).letter} />);
  await screen.findByRole("table", { name: "Letters" });
  expect(screen.queryByRole("complementary", { name: "The chosen letter" })).toBeNull();
});

it("the browser's Back closes a letter and leaves the list as it was", async () => {
  render(<LettersList />);
  await screen.findByRole("table", { name: "Letters" });
  choose(16);
  expect(screen.getByRole("complementary", { name: "The chosen letter" })).toBeTruthy();
  window.history.back();
  await waitFor(() => expect(screen.queryByRole("complementary", { name: "The chosen letter" })).toBeNull());
  expect(subjects()).toEqual(["Matter 16", "Matter 15"]);
});

it("opens with the late ones when the Dashboard's late letters were pressed", async () => {
  const seen = vi.fn();
  Element.prototype.scrollIntoView = seen;
  render(<LettersList start="late" />);
  await screen.findByRole("table", { name: "Letters" });
  expect(screen.getByTestId("letters-late").getAttribute("aria-pressed")).toBe("true");
  expect(subjects()).toHaveLength(2);
  await waitFor(() => expect(seen).toHaveBeenCalledTimes(1)); // the page scrolls after the table is drawn: on a busy machine a moment later
});

it("opens the letter a Dashboard button asked for, in its own list; one that is not here is looked for by its number", async () => {
  const { unmount } = render(<LettersList asked="XYZ-AB-PKG9-L-19" />);
  await waitFor(() => expect((screen.getByRole("textbox", { name: "Find" }) as HTMLInputElement).value).toBe("XYZ-AB-PKG9-L-19"));
  expect(screen.getByTestId("letters-all").getAttribute("aria-pressed")).toBe("true");
  unmount();
  render(<LettersList asked="99001-ABCDE-XYZ-L-20" />);
  await waitFor(() => expect(screen.getByTestId("letters-written").getAttribute("aria-pressed")).toBe("true"));
  expect(await screen.findByRole("heading", { name: "Matter 20" })).toBeTruthy();
});

it("loaded letters the app has still to read are said, not listed", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, rows: [], counts: {}, hidden: 0, problems: {}, waiting: 3 }));
  render(<LettersList />);
  expect(await screen.findByRole("heading", { name: "No letters yet" })).toBeTruthy();
  expect(screen.getByText("3 letters still being read")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Look again" }));
  await waitFor(() => expect(screen.queryByText("3 letters still being read")).toBeNull());
});

it("a thing to do first opens exactly the letters it counts", async () => {
  render(<LettersList />);
  const task = (await screen.findByRole("heading", { name: "Answer 1 letter on contract, money or claims" })).closest("li")!;
  fireEvent.click(within(task).getByRole("button", { name: "Show this letter" }));
  expect(subjects()).toEqual(["Matter 16"]);
  const send = screen.getByRole("heading", { name: "Check, then send, 1 written reply" }).closest("li")!;
  expect(screen.getAllByRole("listitem").indexOf(send)).toBeLessThan(screen.getAllByRole("listitem").indexOf(task));
  fireEvent.click(within(send).getByRole("button", { name: "Show this letter" }));
  expect(subjects()).toEqual(["Matter 20"]);
});

it("contract letters come first, then the letter that waits longest, then the most late ones", () => {
  const rows = [letter(1, { kind: "staff", days_late: 9 }), letter(2, { kind: "vendor_list", days_late: 1 }), letter(3, { kind: "vendor_list", days_late: 1 }), letter(4, { kind: "contract" }), letter(6, { kind: "access", days_late: 30 }), letter(5, { state: "Answered" })];
  expect(tasks(rows).map((t) => [t.kind, t.letters.length, t.late])).toEqual([["contract", 1, 0], ["access", 1, 1], ["vendor_list", 2, 2], ["staff", 1, 1]]);
});

it("puts letters in the week of their own date, theirs and ours apart", () => {
  expect(weeks([letter(1, { dated: "2031-12-07" }), letter(2, { dated: "2031-12-13" }), letter(3, { dated: "2031-12-14", side: "out" }), letter(4, { dated: null })]))
    .toEqual([{ key: "2031-12-07", name: "7 Dec", came: 2, went: 0, unsent: 0 }, { key: "2031-12-14", name: "14 Dec", came: 0, went: 1, unsent: 0 }]);
});

it("the graph's title follows the newest three weeks, not an old backlog", () => {
  const week = (name: string, came: number, went: number): Week => ({ key: name, name, came, went, unsent: 0 });
  const old = [week("1 Nov", 30, 1), week("8 Nov", 20, 2)];
  expect(trend([...old, week("15 Nov", 3, 1), week("22 Nov", 2, 9), week("29 Nov", 1, 0)])).toBe("More written than came in: 6 came in, 10 written since 15 Nov");
  expect(trend(old)).toBe("Letters come in faster than we write: 50 came in, 3 written since 1 Nov");
  expect(trend([week("1 Nov", 2, 2)])).toBe("As many written as came in since 1 Nov: 2");
});

it("a task says what answering it gains, and asks for a name where nobody has a letter", async () => {
  const rows = [letter(1, { kind: "contract", days_late: 4, person: "AB" }), letter(2, { kind: "contract" }), letter(3, { days_late: 2, person: "CD" })];
  api.list.mockImplementation(() => ok({ ...DATA, rows }));
  const { unmount } = render(<LettersList />);
  const card = async (name: string) => (await screen.findByRole("heading", { name })).closest("li")!;
  expect((await card("Answer 1 letter on technical matters")).textContent).toContain("Who: CD");
  const contract = await card("Answer 2 letters on contract, money or claims");
  expect(contract.textContent).toContain("Once answered, the late letters drop from 2 to 1.");
  fireEvent.click(within(contract).getByRole("button", { name: /^Nobody has 1 of the 2 yet: name a person: / }));
  expect(screen.getByRole("heading", { name: "Matter 2" })).toBeTruthy();
  expect(screen.getByLabelText("Who has it")).toBeTruthy();
  unmount();
  api.list.mockImplementation(() => ok({ ...DATA, rows, may_change: false }));
  render(<LettersList />);
  expect((await card("Answer 2 letters on contract, money or claims")).textContent).toContain("Who: ABNobody has 1 of the 2 yet");
  expect(screen.queryByRole("button", { name: /name a person/ })).toBeNull();
});

it("the list says once that the log holds only initials, and no row repeats them", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(1, { person: "AB/CDE", person_from_log: true }), letter(2, { person: "AB/CDE", person_from_log: true }), letter(3)] }));
  render(<LettersList />);
  await screen.findByRole("table", { name: "Letters" });
  expect(screen.getAllByText(/AB\/CDE/)).toHaveLength(1);
  expect(screen.getByText(/only initials for who has some letters: AB\/CDE\. The app does not know whose they are\. Open a letter/)).toBeTruthy();
  expect(list().textContent).toContain("No name yet");
  const card = screen.getByRole("heading", { name: "Answer 3 letters on technical matters" }).closest("li")!;
  expect(card.textContent).toContain("Who: no name yet, only initials in your log");
  expect(card.textContent).toContain("Nobody has 1 of the 3 yet");
  choose(1);
  expect(screen.getByText(/These are initials from your log/)).toBeTruthy();
});

it("initials that only stand in the log are called initials, a name a person set is not", () => {
  expect(initials(letter(1, { person: "AB/CDE", person_from_log: true }))).toBe("AB/CDE");
  expect(initials(letter(1, { person: "Ada Example", person_from_log: true }))).toBeNull();
  expect(initials(letter(1, { person: "AB/CDE" }))).toBeNull();
});

it("written replies alone keep their card, and the one letter is not told as two", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(20, { state: "Reply written, not sent", days_late: 9, due: "2031-12-11" }), letter(18, { state: "Answered" })] }));
  render(<LettersList />);
  expect((await screen.findByRole("heading", { level: 1 })).textContent).toBe("1 contractor letter past its date still waits for an answer");
  expect(screen.getByTestId("letters-written-line").textContent).toMatch(/^1 has a written reply/);
  expect(screen.getByRole("heading", { name: "Check, then send, 1 written reply" })).toBeTruthy();
});

it("a reply that is there comes before the one the app could write, and a text the app does not hold is said", async () => {
  const away = { letter: "XYZ-AB-PKG9-L-7-31", reference: "XYZ-AB-PKG9-L-0007-31", link: "confirmed" as const, step: "Reply written, not sent", document_id: null };
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(15), letter(20, { state: "Reply written, not sent", days_late: 9, replies: [away] })] }));
  render(<LettersList />);
  const card = (await screen.findByRole("heading", { name: "Check, then send, 1 written reply" })).closest("li")!;
  expect(card.textContent).toContain("Its text can't be read in the app: load the file first.");
  expect(card.textContent).toContain('Our advice: Load the missing file first, at the end of this page under "Load letters or a newer log". Then check');
  fireEvent.click(within(card).getByRole("button", { name: "L-20" }));
  expect(screen.getByTestId("letters-written").getAttribute("aria-pressed")).toBe("true"); // the record and the list are the same letter's
  expect(subjects()).toEqual(["Matter 20"]);
  expect(screen.getByText(/Its text is not in the app: .* Load its file at the foot of this page/)).toBeTruthy();
  const press = await screen.findByRole("button", { name: "Write one to compare" });
  expect(screen.getByRole("heading", { name: "Replies" }).compareDocumentPosition(press) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Write the reply" })).toBeNull();
});

it("a reply that is there but may not be opened, or came with an e-mail, is never called missing", async () => {
  const shut = { letter: "hidden-0", reference: "A reply you may not open", link: "confirmed" as const, step: "Reply written, not sent", document_id: null };
  const mail = { letter: "XYZ-AB-PKG9-L-9-31", reference: "XYZ-AB-PKG9-L-0009-31", link: "confirmed" as const, step: "Reply written, not sent", document_id: null, with_question: true };
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(20, { state: "Reply written, not sent", replies: [shut] }), letter(21, { state: "Reply written, not sent", replies: [mail] })] }));
  render(<LettersList />);
  fireEvent.click(await screen.findByRole("button", { name: "L-21" }));
  expect(screen.getByText("Its file came with a TQ or CFC e-mail and is kept there.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "L-20" }));
  expect(document.body.textContent).not.toMatch(/texts? (is not|can't be read) in the app/);
});

it("a file with the reply's number in which no letter was read is not taken for its text", async () => {
  const scan = { letter: "XYZ-AB-PKG9-L-9-31", reference: "XYZ-AB-PKG9-L-0009-31", link: "confirmed" as const, step: "Reply written, not sent", document_id: null, with_question: false, unread: true };
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(21, { state: "Reply written, not sent", replies: [scan] })] }));
  render(<LettersList />);
  const card = (await screen.findByRole("heading", { name: "Check, then send, 1 written reply" })).closest("li")!;
  expect(card.textContent).toContain("Its text can't be read in the app: load the file first.");
  fireEvent.click(within(card).getByRole("button", { name: "L-21" }));
  expect(screen.getByText(/A file with this number is in the app, but no letter could be read in it yet\./)).toBeTruthy();
  expect(document.body.textContent).not.toMatch(/came with a TQ or CFC e-mail and is kept/);
});

it("a late letter with a found reply still waits after the others are answered, and the card does not deny it", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(20, { days_late: 3 }), letter(21, { days_late: 2, state: "Reply found, to confirm", replies: [FOUND] })] }));
  render(<LettersList />);
  expect(await screen.findByText(/Once answered, no letter without a written reply is late\./)).toBeTruthy();
});

it("a letter only the log knows says so and cannot be opened", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(15, { document_id: null })] }));
  render(<LettersList />);
  expect(within(await screen.findByRole("table", { name: "Letters" })).getByText(/The letter itself is not in the app/)).toBeTruthy();
  choose(15);
  expect(screen.queryByRole("link", { name: "Open the letter" })).toBeNull();
});

it("reads capitals as a title and leaves abbreviations and numbers alone", () => {
  expect(calmTitle("REQUEST FOR ACCESS TO CLIENT'S SAP SYSTEM REV.00 AND 38MM PIPES")).toBe("Request for Access to Client's SAP System REV.00 and 38MM Pipes");
  expect(calmTitle("Already written well")).toBe("Already written well");
});

it("a reply date before the letter's own date is asked about, never called late", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(15, { due: "2031-11-20", due_from: "your log", due_doubt: true })] }));
  render(<LettersList />);
  expect(within(await screen.findByRole("table", { name: "Letters" })).getByText("Check the date")).toBeTruthy();
  expect(screen.getByText(/For 1 letter no sure reply date is known/)).toBeTruthy();
  choose(15);
  expect(screen.getByText("Check the dates")).toBeTruthy();
});

it("finds a letter by the number of its reply", async () => {
  render(<LettersList />);
  await screen.findByRole("table", { name: "Letters" });
  fireEvent.click(screen.getByTestId("letters-all"));
  fireEvent.change(screen.getByPlaceholderText("Number, subject or person"), { target: { value: "0014-31" } });
  expect(subjects()).toEqual(["Matter 17"]);
});

it("a person confirms a found reply, and a claim is said to be a person's to decide", async () => {
  api.reply.mockImplementation(() => ok({ ...DATA, rows: [letter(17, { state: "Answered", replies: [{ ...FOUND, link: "confirmed" }] })] }));
  render(<LettersList />);
  await screen.findByRole("table", { name: "Letters" });
  choose(16);
  expect(screen.getByText(/The letter speaks of: claim. The app writes a proposal only/)).toBeTruthy();
  expect(screen.getByText("14 Dec 2031, 6 days late")).toBeTruthy();
  fireEvent.click(screen.getByTestId("letters-confirm"));
  choose(17);
  fireEvent.click(screen.getByRole("button", { name: "Yes, it answers it" }));
  expect(api.reply).toHaveBeenCalledWith("99001-ABCDE-XYZ-L-17", FOUND.letter, true);
  expect(await screen.findByText("Answered")).toBeTruthy();
});

it("a refused change is said and the letter stays open", async () => {
  api.choose.mockResolvedValue({ ok: false, error: { message: "an administrator is required" } });
  render(<LettersList />);
  await screen.findByRole("table", { name: "Letters" });
  choose(15);
  fireEvent.change(screen.getByLabelText("Who has it"), { target: { value: "Invented Person" } });
  fireEvent.click(screen.getByRole("button", { name: "Save the name" }));
  expect((await screen.findByRole("alert")).textContent).toBe("an administrator is required");
  expect(screen.getByRole("heading", { level: 2, name: "Matter 15" })).toBeTruthy();
});

it("loads a folder one file at a time, passes over what it can't read, and a refused file stops nothing", async () => {
  api.load.mockImplementation(async (f: File) => f.name === "b.pdf" ? { ok: false, error: { message: "The server did not answer." } } : { ok: true, data: { filename: f.name, state: "loaded", words: "loaded", letter: "x" } });
  render(<LettersList />);
  fireEvent.change(await screen.findByTestId("letters-folder"), { target: { files: ["a.pdf", "b.pdf", "c.docx", "d.zip", ".DS_Store"].map((n) => new File(["x"], n)) } });
  await waitFor(() => expect(screen.getByTestId("letters-loaded").textContent).toBe("2 of 3 in place, 1 not loaded. 1 other file was passed over (only PDF, Word and Excel are read)."));
  expect(api.load).toHaveBeenCalledTimes(3);
  expect(api.read).toHaveBeenCalled();
});

it("someone who may not change anything sees the list and no way to change it", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, may_change: false }));
  render(<LettersList />);
  await screen.findByRole("table", { name: "Letters" });
  fireEvent.click(screen.getByTestId("letters-confirm"));
  choose(17);
  expect(screen.queryByRole("button", { name: "Yes, it answers it" })).toBeNull();
  expect(screen.queryByLabelText("Who has it")).toBeNull();
});

it("shows the e-mails a letter came with, and names their files that are not in the app", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(15, { mails: [{ at: "2031-12-02T08:00:00Z", subject: "Pumps", body: "Which pressure?", left_out: ["list.xlsx"] }] })] }));
  render(<LettersList />);
  await screen.findByRole("table", { name: "Letters" });
  choose(15);
  expect(screen.getByText("2 Dec 2031, 11:00: Pumps")).toBeTruthy();
  expect(screen.getByText("Which pressure?")).toBeTruthy();
  expect(screen.getByText("Not in the app: list.xlsx. Open the e-mail to read it.")).toBeTruthy();
});

it("claims nothing it does not know: no side, no date, no letter that may be opened", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(15, { side: null }), letter(16, { side: null })] }));
  const first = render(<LettersList />);
  expect((await screen.findByRole("heading", { level: 1 })).textContent).toBe("2 letters still need a reply");
  expect(screen.getByText(/For 2 letters no sure reply date is known\..*the numbers do not say who wrote them/)).toBeTruthy();
  expect(screen.queryByText(/contractor letter|None late|No letter has a date/)).toBeNull();
  first.unmount();
  api.list.mockImplementation(() => ok({ ...DATA, rows: [], hidden: 5, may_change: false }));
  render(<LettersList />);
  expect((await screen.findByRole("heading", { level: 1 })).textContent).toBe("No letter that you may open");
  expect(screen.getByText(/holds 5 letters you may not open/)).toBeTruthy();
});

it("says how many replies of ours the letters with a written reply wait for", async () => {
  const waits = (n: number, ...to: string[]) => letter(n, { state: "Reply written, not sent", replies: to.map((r) => ({ letter: r, reference: r, link: "confirmed", step: "Reply written, not sent", document_id: null })) });
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(15), waits(20, "R-1"), waits(21, "R-1", "R-2"), waits(22, "R-2")] }));
  render(<LettersList />);
  expect((await screen.findByTestId("letters-written-line")).textContent).toBe("3 more wait only for 2 replies of ours, which are written but not signed and sent. The contractor still has no answer.");
  expect(screen.getByRole("heading", { name: "Check, then send, 2 written replies" }).closest("li")!.textContent).toContain("3 letters get their answer");
  expect(unsentReplies([waits(20, "R-1"), letter(23, { state: "Reply written, not sent" })])).toBeNull();
});

it("does not promise that nothing is late while a written reply is still past its date", async () => {
  render(<LettersList />);
  const card = (await screen.findByRole("heading", { name: "Answer 1 letter on contract, money or claims" })).closest("li")!;
  expect(card.textContent).toContain("Once answered, no letter without a written reply is late.");
});

it("keeps the report of the first load when the first letters come in", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, rows: [] }));
  api.load.mockImplementation((f: File) => ok({ filename: f.name, state: "refused", words: "its name has no letter number", letter: null }));
  render(<LettersList />);
  fireEvent.change(await screen.findByTestId("letters-files"), { target: { files: [new File(["x"], "cv.pdf")] } });
  expect(await screen.findByRole("table", { name: "Letters" })).toBeTruthy();
  expect(screen.getByTestId("letters-results").textContent).toContain("its name has no letter number");
});

it("a week without a letter keeps its place", () => {
  expect(weeks([letter(1, { dated: "2031-11-09" }), letter(2, { dated: "2031-11-30" })]).map((w) => [w.name, w.came])).toEqual([["9 Nov", 1], ["16 Nov", 0], ["23 Nov", 0], ["30 Nov", 1]]);
});

it("a letter dated in the future stands in no week, and the words say so", async () => {
  expect(weeks([letter(1, { dated: "2031-12-07" }), letter(2, { dated: "2033-12-13" }), letter(3, { dated: "2031-12-08", date_doubt: true })]).map((w) => w.came)).toEqual([1]);
  api.list.mockImplementation(() => ok({ ...DATA, rows: [...DATA.rows, letter(21, { dated: "2033-01-01" })] }));
  render(<LettersList />);
  expect(await screen.findByText(/Left out: 1 letter whose own date cannot be right/)).toBeTruthy();
});

it("a file no letter was read in yet can be opened, and the row says so", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(15, { unread: true })] }));
  render(<LettersList />);
  await screen.findByRole("table", { name: "Letters" });
  expect(list().textContent).toContain("Its file is not read yet");
  choose(15);
  expect(await screen.findByRole("link", { name: "Open the file" })).toBeTruthy();
});

it("a letter whose e-mail stands among the questions says where its file is", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(15, { document_id: null, with_question: true })] }));
  render(<LettersList />);
  await screen.findByRole("table", { name: "Letters" });
  expect(list().textContent).toContain("Its file is with a TQ or CFC e-mail");
  choose(15);
  expect(await screen.findByText(/stands among the TQs and CFCs: open it there/)).toBeTruthy();
});

const LINES = { asks: { text: "Approve the vendor.", words: "we request your approval of the vendor", page: 2 }, stake: null, stake_none: true, read: 3, of: 3 };

it("shows the two lines as the AI's reading, with the page they stand on, and says plainly what is not proven or not named", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(15, { asks: LINES }), letter(16, { asks: { ...LINES, asks: null, stake_none: false, read: 20, of: 31 } })] }));
  render(<LettersList />);
  await screen.findByRole("table", { name: "Letters" });
  choose(15);
  const [page, below] = screen.getAllByRole("link", { name: "Page 2", hidden: true });
  expect(page.getAttribute("href")).toBe("/api/documents/d15/original#page=2");
  expect(page.getAttribute("data-quote")).toBe("we request your approval of the vendor");
  expect(page.closest("dd")!.textContent).toBe("Approve the vendor.Page 2");
  expect(below.closest("details")!.textContent).toContain("They ask: The letter: \u201cwe request your approval of the vendor\u201d Page 2");
  expect(screen.getByText("The AI found no cost, delay or claim in it.")).toBeTruthy();
  expect(screen.getByText(/The AI.s reading, to be checked by the contract person\.$/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  choose(16);
  expect(screen.getAllByText(/could not show this in the letter.s own words/)).toHaveLength(2);
  expect(screen.getByText(/It read the first 20 of 31 pages/)).toBeTruthy();
});

it("the AI reads only after a press, says how far it is, and is offered to administrators only", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, asks_left: 2 }));
  api.asks.mockImplementation(() => ok({ ...DATA, asks_left: 2, asks_busy: true }));
  const { unmount } = render(<LettersList />);
  const press = await screen.findByRole("button", { name: "Read 2 letters" });
  expect(api.asks).not.toHaveBeenCalled();
  fireEvent.click(press);
  expect(await screen.findByText("The AI is reading the open letters")).toBeTruthy();
  unmount();
  api.list.mockImplementation(() => ok({ ...DATA, asks_left: 2, may_change: false }));
  render(<LettersList />);
  await screen.findByRole("table", { name: "Letters" });
  expect(screen.queryByRole("button", { name: "Read 2 letters" })).toBeNull();
});

it("a letter with a text by the app is read in the list's place, and Back brings the list again", async () => {
  api.draft.mockImplementation(() => new Promise(() => undefined));
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(15, { draft: "written" }), letter(16)] }));
  const { container } = render(<LettersList />);
  await screen.findByRole("table", { name: "Letters" });
  choose(16);
  expect(container.querySelector(".kit-desk--wide")).toBeNull();
  choose(15);
  expect(container.querySelector(".kit-desk--wide")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Back to the list" }));
  expect(container.querySelector(".kit-desk--wide")).toBeNull();
});

it("names the written replies that a newer letter of the contractor may have overtaken, before they are sent", async () => {
  const waits = (n: number, more: Partial<Letter> = {}) => letter(n, { state: "Reply written, not sent", ...more });
  const old = waits(21, { newer: [{ letter: "99001-ABCDE-XYZ-L-24", reference: "99001-ABCDE-XYZ-L-00024" }] });
  api.list.mockImplementation(() => ok({ ...DATA, rows: [waits(20, { days_late: 9, due: "2031-12-11" }), old, letter(24)] }));
  render(<LettersList />);
  const card = (await screen.findByRole("heading", { name: "Check, then send, 2 written replies" })).closest("li")!;
  expect(card.textContent).toContain("L-24 came after L-21, whose reply is not sent.");
  expect(card.textContent).toContain("First check that each reply still fits");
  expect(within(card).getAllByRole("button")[0].textContent).toBe("L-21"); // what may be out of date is read first
  fireEvent.click(within(card).getByRole("button", { name: "L-21" }));
  expect(await screen.findByText("The written reply may be out of date")).toBeTruthy();
});

it("a date in the letter that could not be read is shown, and the list asks to check it", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(15, { unread_dates: ["Reply date: 05/01/2032"] })] }));
  render(<LettersList />);
  expect(within(await screen.findByRole("table", { name: "Letters" })).getByText("Check the date")).toBeTruthy();
  choose(15);
  expect(screen.getByText(/Reply date: 05\/01\/2032\. Read it on the letter/)).toBeTruthy();
});

it("a person marks where a letter stands: reply needed, and the next step with one press", async () => {
  const stood = { ...DATA, rows: [letter(15, { step: 1, step_name: "Received", reply_needed: null })] };
  api.list.mockImplementation(() => ok(stood));
  api.draft.mockImplementation(() => ok(null));
  api.stage.mockImplementation(() => ok(stood));
  render(<LettersList asked={letter(15).letter} />);
  expect(await screen.findByText("Step 1 of 7: Received")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Reply needed" }));
  expect(api.stage).toHaveBeenCalledWith(letter(15).letter, { reply_needed: true });
  await waitFor(() => expect(screen.getByRole("button", { name: "Mark: with document control" }).hasAttribute("disabled")).toBe(false));
  fireEvent.click(screen.getByRole("button", { name: "Mark: with document control" }));
  expect(api.stage).toHaveBeenCalledWith(letter(15).letter, { step: 2 });
});

it("the signed reply is loaded and linked from the letter itself", async () => {
  const stood = { ...DATA, rows: [letter(15, { step: 5, step_name: "Under signature", reply_needed: true })] };
  api.list.mockImplementation(() => ok(stood));
  api.draft.mockImplementation(() => ok(null));
  api.load.mockImplementation(() => ok({ filename: "a.pdf", state: "loaded", words: "loaded", letter: "XYZ-AB-PKG9-L-14-31" }));
  api.reply.mockImplementation(() => ok(stood));
  render(<LettersList asked={letter(15).letter} />);
  fireEvent.change(await screen.findByLabelText("Load the signed reply"), { target: { files: [new File(["x"], "a.pdf")] } });
  await waitFor(() => expect(api.reply).toHaveBeenCalledWith(letter(15).letter, "XYZ-AB-PKG9-L-14-31", true));
  expect(await screen.findByText("Loaded and linked as the reply: XYZ-AB-PKG9-L-14-31")).toBeTruthy();
});
