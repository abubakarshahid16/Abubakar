/** H's audit of the Analysis page (27 Nov 2026): #28 a one-off green subtitle under the title; #33 a hand-made pill notice; #32 "On" in
 *  mono capitals. */
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AnalysisHeader } from "./AnalysisHeader";
import { RunPlan } from "./AnalysisRunPlan";
import { enginesFor } from "./analysisModel";

describe("the Analysis page in one kit", () => {
  it("has the shared page opening with one plain line, no one-off subtitle, and no market notice at the top (it is in the market panel)", () => {
    render(<AnalysisHeader />);
    expect(screen.getByRole("heading", { level: 1, name: "Analysis Hub" }).className).toContain("kit-band__title");
    expect(screen.queryByText("Ask about your documents")).toBeNull();
    expect(screen.queryByText("Market rule")).toBeNull();
  });

  it("says On and Off in the body face, not mono capitals", () => {
    render(<RunPlan mode="focused" engines={enginesFor("focused", { gaps: false, market: false, recommendation: false } as Parameters<typeof enginesFor>[1])} />);
    for (const word of screen.getAllByText(/^(On|Off)$/)) expect(word.className).not.toMatch(/font-mono|uppercase/);
  });
});
