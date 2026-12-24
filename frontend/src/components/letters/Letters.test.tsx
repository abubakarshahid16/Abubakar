/** The letters list (owner, 25 Dec 2026). Invented letters; the server is mocked. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { Letter, Letters } from "../../api/letters";

const api = vi.hoisted(() => ({ list: vi.fn(), read: vi.fn(), load: vi.fn(), choose: vi.fn(), reply: vi.fn() }));
vi.mock("../../api/letters", async (original) => ({ ...(await original<object>()), lettersApi: api }));
import { LettersList } from "./LettersList";
import { calmTitle, tasks, weeks } from "./letterWords";

const letter = (n: number, more: Partial<Letter> = {}): Letter => ({
  letter: `99001-ABCDE-XYZ-L-${n}`, reference: `99001-ABCDE-XYZ-L-000${n}`, side: "in", subject: `MATTER ${n}`, dated: "2031-12-01", date_doubt: false, kind: "technical",
  kind_by_person: false, signs: [], person: null, state: "No reply yet", soon: false, due: null, due_from: null, due_doubt: false, days_late: 0, replies: [], document_id: `d${n}`, attachments: 0,
  in_log: true, log_status: "Open", ...more,
});
const FOUND = { letter: "XYZ-AB-PKG9-L-14-31", reference: "XYZ-AB-PKG9-L-0014-31", link: "proposed" as const, step: null, document_id: "r14" };
const DATA: Letters = {
  rows: [letter(15), letter(16, { days_late: 6, due: "2031-12-14", due_from: "your log", kind: "contract", signs: ["claim"], person: "AB" }),
    letter(17, { state: "Reply found, to confirm", replies: [FOUND] }), letter(18, { state: "Answered" }), letter(20, { state: "Reply written, not sent", days_late: 9, due: "2031-12-11" }), letter(19, { side: "out", state: null })],
  counts: {}, late: 1, hidden: 2, problems: { no_file: ["99001-ABCDE-XYZ-L-15"], used_twice: [] }, log_loaded_at: "2031-12-20T00:00:00Z", may_change: true,
};
const ok = (data: unknown) => Promise.resolve({ ok: true, data });
const list = () => screen.getByRole("table", { name: "Letters" });
const subjects = () => within(list()).getAllByRole("button").map((b) => /Matter \d+/.exec(b.textContent ?? "")?.[0]);
const choose = (n: number) => fireEvent.click(within(list()).getByRole("button", { name: new RegExp(`Matter ${n}`) }));

beforeEach(() => { Object.values(api).forEach((f) => f.mockReset()); api.list.mockImplementation(() => ok(DATA)); api.read.mockImplementation(() => ok(DATA)); });

it("says what needs a reply first, keeps a written reply that is not sent apart, and every count equals its list", async () => {
  render(<LettersList />);
  expect((await screen.findByRole("heading", { level: 1 })).textContent).toBe("2 contractor letters still need a reply");
  expect(screen.getByTestId("letters-written-line").textContent).toBe("1 more has a written reply that is not signed and sent. The contractor still has no answer, and it is past the date.");
  expect(subjects()).toEqual(["Matter 16", "Matter 15"]);
  for (const [filter, count] of [["late", 1], ["confirm", 1], ["written", 1], ["done", 1], ["ours", 1], ["all", 6]] as const) {
    fireEvent.click(screen.getByTestId(`letters-${filter}`));
    expect(screen.getByTestId(`letters-${filter}`).textContent).toMatch(new RegExp(` ${count}$`));
    expect(subjects()).toHaveLength(count);
  }
  expect(screen.getByText("2 more letters you may not open are not shown.")).toBeTruthy();
  expect(screen.getByTestId("letters-problems").textContent).toContain("(1)");
});

it("a thing to do first opens exactly the letters it counts", async () => {
  render(<LettersList />);
  const task = (await screen.findByRole("heading", { name: "Answer 1 letter on contract, money or claims" })).closest("li")!;
  fireEvent.click(within(task).getByRole("button", { name: "Show this letter" }));
  expect(subjects()).toEqual(["Matter 16"]);
  fireEvent.click(screen.getByRole("button", { name: "Get 1 written reply signed and sent" }));
  expect(subjects()).toEqual(["Matter 20"]);
});

it("contract letters come first, then the letter that waits longest, then the most late ones", () => {
  const rows = [letter(1, { kind: "staff", days_late: 9 }), letter(2, { kind: "vendor_list", days_late: 1 }), letter(3, { kind: "vendor_list", days_late: 1 }), letter(4, { kind: "contract" }), letter(6, { kind: "access", days_late: 30 }), letter(5, { state: "Answered" })];
  expect(tasks(rows).map((t) => [t.kind, t.letters.length, t.late])).toEqual([["contract", 1, 0], ["access", 1, 1], ["vendor_list", 2, 2], ["staff", 1, 1]]);
});

it("puts letters in the week of their own date, theirs and ours apart", () => {
  expect(weeks([letter(1, { dated: "2031-12-07" }), letter(2, { dated: "2031-12-13" }), letter(3, { dated: "2031-12-14", side: "out" }), letter(4, { dated: null })]))
    .toEqual([{ key: "2031-12-07", name: "7 Dec", came: 2, went: 0 }, { key: "2031-12-14", name: "14 Dec", came: 0, went: 1 }]);
});

it("reads capitals as a title and leaves abbreviations and numbers alone", () => {
  expect(calmTitle("REQUEST FOR ACCESS TO CLIENT'S SAP SYSTEM REV.00 AND 38MM PIPES")).toBe("Request for Access to Client's SAP System REV.00 and 38MM Pipes");
  expect(calmTitle("Already written well")).toBe("Already written well");
});

it("a reply date before the letter's own date is asked about, never called late", async () => {
  api.list.mockImplementation(() => ok({ ...DATA, rows: [letter(15, { due: "2031-11-20", due_from: "your log", due_doubt: true })] }));
  render(<LettersList />);
  expect(within(await screen.findByRole("table", { name: "Letters" })).getByText("Check the date")).toBeTruthy();
  expect(screen.getByText("None is past its date.", { exact: false })).toBeTruthy();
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
  expect(screen.getByRole("note").textContent).toContain("The app writes no reply to it.");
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
