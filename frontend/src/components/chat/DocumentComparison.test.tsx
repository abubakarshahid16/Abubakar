/**
 * Package 009: two to twenty picked papers compared in chat. The screen shows the code's count sentence, the values compared by code
 * with a word for each (same, different, not comparable and why), and what was read of each paper. Invented papers only.
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { DocumentComparison as Comparison } from "../../types/api";
import { toneOfWord } from "../kit/chipWords";
import { DocumentComparison } from "./DocumentComparison";

function doc(n: number, extra: Partial<Comparison["documents"][number]> = {}): Comparison["documents"][number] {
  return {
    label: `D${n}`, document_id: `d${n}`, name: `INV-PAPER-${n}`, revision: null, document_number: null, pages_total: 30,
    pages_given: 12, pages_left_out: [], pages_cut: [], pages_unread: [], picture_readings: 0, status: "compared", ...extra,
  };
}

function value(label: string, status: Comparison["values"][number]["status"], why: string | null = null): Comparison["values"][number] {
  return {
    label, status, why,
    cells: [
      { label: "D1", document_id: "d1", value: "10", unit: "barg", page: 3, quote: `${label}: 10 barg`, source: "page text" },
      { label: "D2", document_id: "d2", value: "12", unit: "barg", page: 5, quote: `${label}: 12 barg`, source: "page text" },
    ],
  };
}

const BASE: Comparison = {
  documents: [doc(1, { revision: "B", pages_unread: [4, 5], picture_readings: 2 }), doc(2, { pages_approximate: [3] }), doc(3, { status: "still being read", pages_given: 0 })],
  values: [value("Design pressure", "different"), value("Test pressure", "cannot_compare", "gauge and absolute values are not compared")],
  values_hidden: 0,
  revisions: [],
  same_file: [],
  points: { agree: 1, differ: 2, removed: 0, removed_why: {} },
  engine: "claude",
  sentence: "Compared 2 documents. Values compared by code: 2 printed in two or more of them (1 different, 0 the same, 1 not comparable by code).",
};

describe("DocumentComparison", () => {
  it("shows the count sentence, each value with its word and every paper's value with its page", () => {
    render(<DocumentComparison comparison={BASE} />);
    const box = screen.getByTestId("documents-compare");
    expect(box).toHaveTextContent("Compared 2 documents.");
    const table = within(box).getByRole("table");
    expect(table).toHaveTextContent("Design pressure");
    expect(table).toHaveTextContent("INV-PAPER-1: 10 barg (page 3)");
    expect(table).toHaveTextContent("INV-PAPER-2: 12 barg (page 5)");
    expect(within(table).getByText("values differ")).toBeInTheDocument();
    expect(table).toHaveTextContent("“Design pressure: 10 barg”"); // the quote is shown, not on hover only
    expect(within(table).getByText("not comparable")).toBeInTheDocument();
    expect(within(table).getByText("gauge and absolute values are not compared")).toBeInTheDocument(); // the reason is shown, not hidden
    expect(box).toHaveTextContent("The same words or the AI's pairing do not prove both documents speak of the same item");
    expect(box).toHaveTextContent("or paired by the AI as one quantity (marked on the row, to be checked)");
  });

  it("says what was read of each paper: pages given, pages not read, pictures, and a paper still being read", () => {
    render(<DocumentComparison comparison={BASE} />);
    const read = screen.getByTestId("documents-compare-read");
    expect(read).toHaveTextContent("INV-PAPER-1 (revision B): 12 of 30 pages given to the AI to write the points; could not read page 4-5; 2 picture reading(s), AI, to be checked.");
    expect(read).toHaveTextContent("INV-PAPER-3: Still being read: not compared.");
    expect(read).toHaveTextContent("INV-PAPER-2: 12 of 30 pages given to the AI to write the points; page numbers approximate on page 3.");
  });

  it("shows ten values at first and the rest one press away", () => {
    const many = Array.from({ length: 14 }, (_, i) => value(`Value ${i + 1}`, "same"));
    // a match found by code is never a green "done" chip, on this page or any other (review of 3ae52368)
    expect(toneOfWord("values match")).toBe("plain");
    expect(toneOfWord("same")).toBe("plain");
    render(<DocumentComparison comparison={{ ...BASE, values: many }} />);
    expect(screen.getAllByRole("row")).toHaveLength(11); // the header and ten values
    fireEvent.click(screen.getByRole("button", { name: "Show 4 more" }));
    expect(screen.getAllByRole("row")).toHaveLength(15);
  });

  it("draws no table when no value is shared", () => {
    render(<DocumentComparison comparison={{ ...BASE, values: [] }} />);
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByTestId("documents-compare")).toHaveTextContent("Compared 2 documents.");
  });
});
