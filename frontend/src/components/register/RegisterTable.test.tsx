/**
 * The document register's table: plain type buttons whose number is the number of rows their list holds (the fake server below
 * counts both from the same rows, as the real one does), the team filter's hidden documents said on the button, a value that could
 * not be read shown as such, and the earlier list when the server has no register. Invented documents and numbers only.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { RegisterRow } from "../../api/register";
import { EMPTY_MARK, RegisterTable, buttonWords, legendWords } from "./RegisterTable";
import { emptyWords } from "./needWords";

const BUTTONS = [["all", "All"], ["contract", "Contract"], ["drawing", "Drawing"], ["other", "Other"]] as const;

function row(id: string, button: string, teams: string[], number: string | null): RegisterRow {
  return {
    document_id: id, name: `${id}.pdf`, uploaded_at: "2026-12-01T00:00:00Z", role: null, number, title: `Title ${id}`,
    revision: number ? "04" : null, type: button === "other" ? null : button, type_words: button === "other" ? "Unknown" : button,
    discipline: null, originator: null, status: null, date: null, state: null, state_words: null, superseded_by: null,
    duplicate_of: [], teams, button,
    flags: {
      ...(number ? {} : { number: { state: "not_read", words: "could not be read", why: "no document number of a known shape" } }),
      ...(button === "other" ? { type: { state: "not_read", words: "could not be read", why: "no group names the type" } } : {}),
    },
    where: number ? { number: "file name" } : {},
  };
}

const ROWS: RegisterRow[] = [
  row("c1", "contract", ["Civil"], "999999X-1234-DW-0001-0001-001"),
  row("d1", "drawing", ["Civil"], "999999X-1234-DW-0001-0001-002"),
  row("d2", "drawing", ["Piping"], "999999X-1234-DW-0001-0001-003"),
  row("d3", "drawing", ["Piping"], null),
  row("o1", "other", [], null),
];

let calls: URL[] = [];
let status = 200;

beforeEach(() => {
  calls = [];
  status = 200;
  vi.spyOn(globalThis, "fetch").mockImplementation((input: RequestInfo | URL) => {
    const url = new URL(typeof input === "string" ? input : input.toString(), "http://x");
    calls.push(url);
    if (status !== 200) return Promise.resolve(new Response(JSON.stringify({ detail: { code: "not_found", message: "Not found." } }), { status }));
    const teams = url.searchParams.getAll("team");
    const button = url.searchParams.get("button") ?? "all";
    const base = ROWS;
    const withTeam = base.filter((r) => teams.length === 0 || r.teams.some((t) => teams.includes(t)));
    const buttons = BUTTONS.map(([id, label]) => {
      const count = withTeam.filter((r) => id === "all" || r.button === id).length;
      const every = base.filter((r) => id === "all" || r.button === id).length;
      return { id, label, count, hidden_by_team: teams.length ? every - count : 0 };
    });
    const listed = withTeam.filter((r) => button === "all" || r.button === button);
    return Promise.resolve(new Response(JSON.stringify({
      enabled: true, buttons, button, total: listed.length, offset: 0, limit: 100, rows: listed, teams: ["Civil", "Piping"],
      teams_on: teams, types: [], boundary: "Counts cover every document in the library.",
    }), { status: 200, headers: { "Content-Type": "application/json" } }));
  });
});

afterEach(() => vi.restoreAllMocks());

it("says what a team filter hides on the button", () => {
  expect(buttonWords("Drawing", 1, 2)).toBe("Drawing 1, 2 more hidden by your team filter");
  expect(buttonWords("Drawing", 3, 0)).toBe("Drawing 3");
});

it("each button's number is the number of rows its list shows, with and without a team filter", async () => {
  const onAvailable = vi.fn();
  render(<RegisterTable onAvailable={onAvailable} onOpen={() => {}} onDetails={() => {}} />);
  await screen.findByTestId("register-button-drawing");
  expect(onAvailable).toHaveBeenCalledWith(true);
  for (const id of ["all", "contract", "drawing", "other"]) {
    fireEvent.click(screen.getByTestId(`register-button-${id}`));
    await waitFor(() => expect(calls.at(-1)?.searchParams.get("button") ?? "all").toBe(id));
    const count = Number(/ (\d+)/.exec(screen.getByTestId(`register-button-${id}`).textContent ?? "")?.[1]);
    await waitFor(() => expect(screen.getByText(new RegExp(`of ${count}\\.$`))).toBeInTheDocument());
    const table = screen.queryByRole("table");
    expect(table ? within(table).getAllByRole("row").length - 1 : 0).toBe(count);
  }
  fireEvent.click(screen.getByTestId("register-button-drawing"));
  fireEvent.click(screen.getByRole("button", { name: "Civil" }));
  await waitFor(() => expect(screen.getByTestId("register-button-drawing")).toHaveTextContent("Drawing 1, 2 more hidden by your team filter"));
  await waitFor(() => expect(within(screen.getByRole("table")).getAllByRole("row").length - 1).toBe(1));
});

it("a value that could not be read is shown as such, never filled in", async () => {
  render(<RegisterTable onOpen={() => {}} onDetails={() => {}} />);
  await screen.findByTestId("register-button-all");
  // a quiet mark per cell; its words are hidden text (read aloud, copied with the cell) and its reason is on pointing; the legend says
  // the marks once in words (walk of 22 Dec 2026)
  const marks = await screen.findAllByTestId("empty-mark");
  const plain = marks.filter((m) => m.dataset.state === "not_read" && !m.textContent!.startsWith("Unknown"));
  expect(plain.length).toBeGreaterThan(0);
  for (const mark of plain) {
    expect(mark.querySelector("[aria-hidden=true]")!.textContent).toBe("?"); // what is seen
    expect(mark.querySelector(".sr-only")!.textContent).toBe("could not be read"); // what is read aloud and copied
    expect(mark.getAttribute("title")).toMatch(/^could not be read: .+/);
  }
  // the Type cell in plain words, never "Unknown ?"
  const type = marks.find((m) => m.textContent!.startsWith("Unknown"))!;
  expect(type.textContent).toBe("Unknown, could not be read");
  expect(type.querySelector(".sr-only")!.textContent).toBe(", could not be read");
  expect(type.textContent).not.toContain("?");
  expect(screen.getByTestId("register-legend").textContent).toContain("? on the paper but could not be read");
  expect(screen.getByTestId("register-legend").textContent).toContain("Nothing is filled in.");
  // the words are not shown in every cell: outside the hidden text, no cell says them
  for (const cell of screen.getAllByRole("cell")) {
    const shown = [...cell.querySelectorAll("*")].filter((e) => !e.closest(".sr-only") && e.children.length === 0).map((e) => e.textContent).join(" ");
    expect(shown).not.toContain("could not be read");
  }
});

it("a field this kind of paper does not carry is a dash, never 'could not be read'", () => {
  const row = { flags: { revision: { state: "not_applicable", words: "not on this kind of paper", why: "a query has no revision" } } } as unknown as RegisterRow;
  expect(legendWords([row])).toBe("In the table: – not on this kind of paper (a query or a letter has no revision or status). Point at a mark for the reason. Nothing is filled in.");
  expect(EMPTY_MARK.not_applicable).not.toBe(EMPTY_MARK.not_read);
  const standard = { flags: { revision: { state: "by_date", words: "known by its issue date", why: "no revision" } } } as unknown as RegisterRow;
  expect(legendWords([standard])).toContain("known by its issue date");
  expect(emptyWords(standard.flags.revision)).toBe("By its date");
  const piece = { flags: { revision: { state: "piece", words: "part of a merged file", why: "pages 5 to 6" } } } as unknown as RegisterRow;
  expect(legendWords([piece])).toContain("+ pages cut from one merged contract file");
  expect(emptyWords(piece.flags.revision)).toBe("Part of a merged file");
  expect(legendWords([{ flags: {} } as unknown as RegisterRow])).toBeNull();
});

it("W18: each row has a Review button that hands over that row's document, and none when the page gave no way to review", async () => {
  const onReview = vi.fn();
  const view = render(<RegisterTable onOpen={() => {}} onDetails={() => {}} onReview={onReview} />);
  await screen.findByTestId("register-button-all");
  const buttons = await screen.findAllByRole("button", { name: /^Review / });
  expect(buttons).toHaveLength(ROWS.length);
  fireEvent.click(screen.getByRole("button", { name: "Review Title d2" }));
  expect(onReview).toHaveBeenCalledWith("d2");
  view.unmount();
  render(<RegisterTable onOpen={() => {}} onDetails={() => {}} />);
  await screen.findByTestId("register-button-all");
  await screen.findAllByRole("button", { name: "Details" });
  expect(screen.queryByRole("button", { name: /^Review / })).toBeNull();
});

it("a server with no register leaves the page its earlier list", async () => {
  status = 404;
  const onAvailable = vi.fn();
  render(<RegisterTable onAvailable={onAvailable} onOpen={() => {}} onDetails={() => {}} />);
  await waitFor(() => expect(onAvailable).toHaveBeenCalledWith(false));
});
