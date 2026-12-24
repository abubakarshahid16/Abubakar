/** The letters list (owner, 25 Dec 2026). Invented letters; the server is mocked. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { Letter, Letters } from "../../api/letters";

const api = vi.hoisted(() => ({ list: vi.fn(), read: vi.fn(), load: vi.fn(), choose: vi.fn(), reply: vi.fn() }));
vi.mock("../../api/letters", async (original) => ({ ...(await original<object>()), lettersApi: api }));
import { LettersList } from "./LettersList";

const letter = (n: number, more: Partial<Letter> = {}): Letter => ({
  letter: `99001-ABCDE-XYZ-L-${n}`, reference: `99001-ABCDE-XYZ-L-000${n}`, side: "in", subject: `MATTER ${n}`, dated: "2031-12-01", date_doubt: false, kind: "technical",
  kind_by_person: false, signs: [], person: null, state: "No reply yet", soon: false, due: null, due_from: null, days_late: 0, replies: [], document_id: `d${n}`, attachments: 0,
  in_log: true, log_status: "Open", ...more,
});
const FOUND = { letter: "XYZ-AB-PKG9-L-14-31", reference: "XYZ-AB-PKG9-L-0014-31", link: "proposed" as const, step: null, document_id: "r14" };
const DATA: Letters = {
  rows: [letter(15), letter(16, { days_late: 6, due: "2031-12-14", due_from: "your log", kind: "contract", signs: ["claim"], person: "AB" }),
    letter(17, { state: "Reply found, to confirm", replies: [FOUND] }), letter(18, { state: "Answered" }), letter(19, { side: "out", state: null })],
  counts: {}, late: 1, hidden: 2, problems: { no_file: ["99001-ABCDE-XYZ-L-15"], used_twice: [] }, log_loaded_at: "2031-12-20T00:00:00Z", may_change: true,
};
const ok = (data: unknown) => Promise.resolve({ ok: true, data });
const subjects = () => within(screen.getByRole("table", { name: "Letters" })).getAllByRole("button").map((b) => b.textContent);

beforeEach(() => { Object.values(api).forEach((f) => f.mockReset()); api.list.mockImplementation(() => ok(DATA)); api.read.mockImplementation(() => ok(DATA)); });

it("opens on what is not answered, the latest past its date first, and every count equals its list", async () => {
  render(<LettersList />);
  expect((await screen.findByTestId("letters-summary")).textContent).toBe("3 letters not answered yet. 1 past the date asked for.");
  expect(subjects()).toEqual(["MATTER 16", "MATTER 15", "MATTER 17"]);
  for (const [name, count] of [["Past the date", 1], ["Finished", 1], ["Our letters", 1], ["All", 5]] as const) {
    fireEvent.click(screen.getByRole("button", { name: `${name} (${count})` }));
    expect(subjects()).toHaveLength(count);
  }
  expect(screen.getByText("2 more letters you may not open are not shown.")).toBeTruthy();
  expect(screen.getByTestId("letters-problems").textContent).toContain("What does not fit (1)");
});

it("finds a letter by the number of its reply", async () => {
  render(<LettersList />);
  fireEvent.change(await screen.findByLabelText("Find a letter"), { target: { value: "0014-31" } });
  expect(subjects()).toEqual(["MATTER 17"]);
});

it("a person confirms a found reply, and a claim is said to be a person's to decide", async () => {
  api.reply.mockImplementation(() => ok({ ...DATA, rows: [letter(17, { state: "Answered", replies: [{ ...FOUND, link: "confirmed" }] })] }));
  render(<LettersList />);
  fireEvent.click(await screen.findByRole("button", { name: "MATTER 16" }));
  expect(screen.getByRole("note").textContent).toContain("The app writes no reply to it.");
  expect(screen.getByText("Reply asked for: 14 Dec 2031, 6 days ago (your log).")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "← All letters" }));
  fireEvent.click(screen.getByRole("button", { name: "MATTER 17" }));
  fireEvent.click(screen.getByRole("button", { name: "Yes, it answers it" }));
  expect(api.reply).toHaveBeenCalledWith("99001-ABCDE-XYZ-L-17", FOUND.letter, true);
  expect(await screen.findByText("Answered")).toBeTruthy();
});

it("a refused change is said and the letter stays open", async () => {
  api.choose.mockResolvedValue({ ok: false, error: { message: "an administrator is required" } });
  render(<LettersList />);
  fireEvent.click(await screen.findByRole("button", { name: "MATTER 15" }));
  fireEvent.change(screen.getByLabelText("With"), { target: { value: "Invented Person" } });
  fireEvent.click(screen.getByRole("button", { name: "Save the name" }));
  expect((await screen.findByRole("alert")).textContent).toBe("an administrator is required");
  expect(screen.getByText("MATTER 15")).toBeTruthy();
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
  fireEvent.click(await screen.findByRole("button", { name: "MATTER 17" }));
  expect(screen.queryByRole("button", { name: "Yes, it answers it" })).toBeNull();
  expect(screen.queryByLabelText("With")).toBeNull();
});
