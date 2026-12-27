import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import type { Analysis } from "../../types/api";
import { AnalystAnswer } from "./AnalystAnswer";

afterEach(cleanup);

const base: Analysis = { headline: "All ask for pressure.", cards: [], why: "", decide: { what: "", who: "" }, against: "", limits: "", chart: null, evidence: [], unchecked: [], seconds: 9, papers: 2, pages: 3, questions: 0, closed: 0 };
const card = (id: string, name: string, proven = true): Analysis["cards"][number] => ({ title: `About ${name}`, text: "It asks for 10 bar.", tag: "", tone: "info", questions: [], proven, on_record: 0, paper: { document_id: id, name } });

it("shows a card for each paper with how far it was read, what to watch, and what is missing", () => {
  render(<AnalystAnswer analysis={{ ...base, cards: [card("p1", "Pump paper"), card("p2", "Valve paper", false)],
    watch: [{ text: "They differ.", sources: [1], proven: true }, { text: "A guess.", sources: [], proven: false }], left_out: 2,
    read: [{ document_id: "p1", name: "Pump paper", pages: 3, of: 12, told: true }, { document_id: "p2", name: "Valve paper", pages: 0, of: 4, told: true }, { document_id: "p3", name: "Cable paper", pages: 1, of: 1, told: false }] }} />);
  expect(screen.getByText("Pump paper").closest("a")?.getAttribute("href")).toContain("p1");
  expect(screen.getByText("3 of 12 pages opened")).toBeTruthy();
  expect(screen.getByText("Not opened, so do not rely on this card.")).toBeTruthy();
  expect(screen.getByText(/They differ\.$/)).toBeTruthy();
  expect(screen.getByText(/A guess\. \(no quote/)).toBeTruthy();
  expect(screen.getByText(/Cable paper: 1 of 1 pages opened\. No summary of it was written\./)).toBeTruthy();
  expect(screen.getByText(/2 of the papers you ticked could not be read/)).toBeTruthy();
});

it("a plain answer shows none of it", () => {
  render(<AnalystAnswer analysis={base} />);
  expect(screen.queryByText(/To watch/)).toBeNull();
  expect(document.querySelector(".insight__read")).toBeNull();
});
