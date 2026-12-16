/**
 * Quote-mode lists must not reuse a React key when two passages come from the
 * same document and page (the same evidence id can appear twice).
 */
import { render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ClaimTable } from "./ClaimTable";
import { GapAnalysisCard } from "./GapAnalysisCard";
import type { ClaimCluster, ClaimRow, GapAnalysis } from "../../types/analysis";

function row(over: Partial<ClaimRow> = {}): ClaimRow {
  return {
    evidence_id: "ev_aaaabbbbccccdddd",
    filename: "Example-Spec.pdf",
    page_start: 3,
    section: "1.1",
    exact_span: "The coating shall be 280 um thick.",
    raw_value: "280",
    raw_unit: "um",
    normalized_value: 280,
    normalized_unit: "µm",
    ...over,
  };
}

function dupKeyCalls(spy: { mock: { calls: unknown[][] } }) {
  return spy.mock.calls.filter((c) => String(c[0]).includes("two children with the same key"));
}

describe("Quote-mode results: unique keys", () => {
  afterEach(() => vi.restoreAllMocks());

  it("ClaimTable: two passages of the same document and page", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    const clusters: ClaimCluster[] = [
      { facet: "DFT", label: "possible_conflict", rows: [row(), row({ exact_span: "Another sentence, same page." })] },
    ];
    render(<ClaimTable clusters={clusters} onCite={vi.fn()} />);
    expect(dupKeyCalls(spy)).toHaveLength(0);
  });

  it("GapAnalysisCard: the same source cited twice for one item", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    const gaps: GapAnalysis = {
      applicability: "applicable",
      baseline: { kind: "document", document_id: "doc_a", section: null, text: null },
      items: [
        {
          facet: "DFT",
          status: "possible_gap",
          baseline_citation_id: "ev_base",
          baseline_span: "Baseline words.",
          project_citation_ids: ["ev_same", "ev_same"],
          note: null,
        },
      ],
    };
    render(<GapAnalysisCard gaps={gaps} documents={[{ id: "doc_a", filename: "A.pdf" }]} onCite={vi.fn()} />);
    expect(dupKeyCalls(spy)).toHaveLength(0);
  });
});
