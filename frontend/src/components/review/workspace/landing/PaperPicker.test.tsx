/** C.10: the grouped, searchable paper picker. Invented papers only. */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { PaperPickerList, PickerItem } from "../../../../api/paperPicker";

const load = vi.fn();
const find = vi.fn();
vi.mock("../../../../api/paperPicker", () => ({ paperPicker: { load: (...a: unknown[]) => load(...a), find: (...a: unknown[]) => find(...a) } }));

import { PICKER_PAGE, PaperPicker } from "./PaperPicker";

const item = (id: string, name: string, over: Partial<PickerItem> = {}): PickerItem => ({ id, name, number: null, title: null, role: "CONTRACTOR_SUBMITTAL", ...over });
const group = (name: string, items: PickerItem[]) => ({ name, count: items.length, items });
function list(over: Partial<Record<string, PickerItem[]>> = {}): PaperPickerList {
  const g = {
    Submittals: [item("s1", "Pump datasheet.pdf", { number: "XX-100" }), item("s2", "Valve list.pdf")],
    "Contracts and Specifications": [item("c1", "Main agreement.pdf", { role: "CONTRACT_DOCUMENT" })],
    Drawings: [item("d1", "Layout sheet.pdf", { title: "General layout" }), item("d2", "Cooling pump datasheet", { file_name: "scan-0042.pdf", title: "Impeller data" })],
    "Letters and messages": [] as PickerItem[],
    Other: [item("o1", "Site notes.pdf", { role: null })],
    Standards: [item("k1", "Piping rules.pdf", { role: "COMPANY_STANDARD" })],
    ...over,
  };
  const groups = Object.entries(g).map(([n, items]) => group(n, items as PickerItem[]));
  const total = groups.reduce((n, x) => n + x.count, 0);
  return { groups, total, boundary: `${total} documents you may open` };
}

beforeEach(() => {
  load.mockReset().mockResolvedValue({ ok: true, data: list() });
  find.mockReset().mockResolvedValue({ ok: true, data: { ids: [], partial: false } });
});

describe("PaperPicker", () => {
  it("shows six groups, Standards last and folded, each with a count equal to what it lists", async () => {
    render(<PaperPicker chosen="" onChoose={vi.fn()} />);
    await screen.findByText("7 documents you may open");
    const names = ["Submittals", "Contracts and Specifications", "Drawings", "Letters and messages", "Other", "Standards"];
    expect(screen.getAllByTestId(/^picker-group-/).map((g) => g.getAttribute("data-testid"))).toEqual(names.map((n) => `picker-group-${n}`));
    expect(screen.getByRole("button", { name: "Submittals (2)" })).toHaveAttribute("aria-expanded", "true");
    expect(within(screen.getByTestId("picker-group-Submittals")).getAllByRole("button").length).toBe(1 + 2); // heading + two papers
    expect(screen.getByRole("button", { name: "Drawings (2)" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByTestId("picker-group-Letters and messages")).toHaveTextContent("Letters and messages (0): none yet");
    await userEvent.click(screen.getByRole("button", { name: "Drawings (2)" }));
    expect(screen.getByRole("button", { name: /Layout sheet/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Standards (1)" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: /Piping rules/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Standards (1)" }));
    expect(screen.getByRole("button", { name: /Piping rules/ })).toBeInTheDocument();
  });

  it("filters by title, file name or number across every group, and says how many match", async () => {
    render(<PaperPicker chosen="" onChoose={vi.fn()} />);
    await screen.findByText("7 documents you may open");
    await userEvent.type(screen.getByLabelText("Find a document"), "layout");
    expect(screen.getByText("1 of 7 match")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Layout sheet/ })).toBeInTheDocument(); // title match; group opened by the search
    expect(screen.getByRole("button", { name: "Drawings (1 of 2)" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Pump datasheet/ })).toBeNull();
    await userEvent.clear(screen.getByLabelText("Find a document"));
    await userEvent.type(screen.getByLabelText("Find a document"), "xx-100");
    expect(screen.getByRole("button", { name: /Pump datasheet/ })).toBeInTheDocument(); // number match
    await userEvent.clear(screen.getByLabelText("Find a document"));
    await userEvent.type(screen.getByLabelText("Find a document"), "nothing like this");
    expect(screen.getByText("0 of 7 match")).toBeInTheDocument();
  });

  it("finds a renamed document by its file name, and a document by a title word that is not in its name", async () => {
    render(<PaperPicker chosen="" onChoose={vi.fn()} />);
    await screen.findByText("7 documents you may open");
    await userEvent.type(screen.getByLabelText("Find a document"), "scan-0042");
    expect(screen.getByRole("button", { name: /Cooling pump datasheet/ })).toBeInTheDocument(); // the shown name is different
    await userEvent.clear(screen.getByLabelText("Find a document"));
    await userEvent.type(screen.getByLabelText("Find a document"), "impeller");
    expect(screen.getByText("1 of 7 match")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Cooling pump datasheet/ })).toBeInTheDocument(); // "impeller" is only in its title
  });

  it("the title stands first and the file under it", async () => {
    render(<PaperPicker chosen="" onChoose={vi.fn()} />);
    await screen.findByText("7 documents you may open");
    await userEvent.click(screen.getByRole("button", { name: "Drawings (2)" }));
    expect(screen.getByRole("button", { name: /General layout/ })).toHaveTextContent(/^General layout\s*File: Layout sheet\.pdf$/);
  });

  it("chooses a paper, says which, and a second press clears it", async () => {
    const onChoose = vi.fn();
    const { rerender } = render(<PaperPicker chosen="" onChoose={onChoose} />);
    await userEvent.click(await screen.findByRole("button", { name: /Valve list/ }));
    expect(onChoose).toHaveBeenCalledWith(expect.objectContaining({ id: "s2" }));
    rerender(<PaperPicker chosen="s2" onChoose={onChoose} />);
    expect(screen.getByText("Chosen: Valve list.pdf")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Valve list/ }));
    expect(onChoose).toHaveBeenLastCalledWith(null);
  });

  it("has no cap: a group of 120 shows its first rows and Show more reaches every one", async () => {
    const many = Array.from({ length: 120 }, (_, i) => item(`m${i}`, `Paper ${i}.pdf`));
    load.mockResolvedValue({ ok: true, data: list({ Submittals: many }) });
    render(<PaperPicker chosen="" onChoose={vi.fn()} />);
    expect(await screen.findByRole("button", { name: "Submittals (120)" })).toBeInTheDocument();
    const rows = () => within(screen.getByTestId("picker-group-Submittals")).getAllByRole("button").length - 2; // heading and the Show more link
    expect(rows()).toBe(PICKER_PAGE);
    await userEvent.click(screen.getByRole("button", { name: /Show 50 more/ }));
    await userEvent.click(screen.getByRole("button", { name: /Show 20 more/ }));
    expect(within(screen.getByTestId("picker-group-Submittals")).getAllByRole("button").length - 1).toBe(120);
    // and a search reaches the last one at once
    await userEvent.type(screen.getByLabelText("Find a document"), "paper 119");
    expect(screen.getByRole("button", { name: /Paper 119\.pdf/ })).toBeInTheDocument();
  });

  it("says a failed load is a failed load, never an empty list, and tries again", async () => {
    load.mockResolvedValueOnce({ ok: false, disconnected: false, error: { code: "internal", message: "Something went wrong." } });
    render(<PaperPicker chosen="" onChoose={vi.fn()} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("The list of documents could not be loaded");
    expect(screen.queryByText(/No documents to choose from/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("7 documents you may open")).toBeInTheDocument();
  });

  it("says so when the reader may open no document", async () => {
    load.mockResolvedValue({ ok: true, data: { groups: [], total: 0, boundary: "0 documents you may open" } });
    render(<PaperPicker chosen="" onChoose={vi.fn()} />);
    expect(await screen.findByText(/No documents to choose from yet/)).toBeInTheDocument();
  });

  it("lists what the Documents page finds for the same words, and says when no paper has them all", async () => {
    find.mockResolvedValue({ ok: true, data: { ids: ["d1", "not-in-the-list"], partial: true } });
    render(<PaperPicker chosen="" onChoose={vi.fn()} />);
    await screen.findByText("7 documents you may open");
    await userEvent.type(screen.getByLabelText("Find a document"), "fire water pump");
    expect(await screen.findByText("1 of 7 match. None has every word: these miss one of them")).toBeInTheDocument();
    expect(find).toHaveBeenLastCalledWith("fire water pump");
    expect(screen.getByRole("button", { name: /Layout sheet/ })).toBeInTheDocument();
  });

  it("keeps its own matches when the server cannot be asked", async () => {
    find.mockResolvedValue({ ok: false, error: { message: "away" } });
    render(<PaperPicker chosen="" onChoose={vi.fn()} />);
    await screen.findByText("7 documents you may open");
    await userEvent.type(screen.getByLabelText("Find a document"), "layout");
    expect(await screen.findByText("1 of 7 match")).toBeInTheDocument();
  });
});
