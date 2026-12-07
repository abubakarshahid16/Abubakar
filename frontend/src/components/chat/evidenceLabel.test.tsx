import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Markdown, blocksOf } from "./Markdown";
import { EVIDENCE_CLASSES, evidenceLine } from "./evidenceLabel";

// W19 P9-3: the server writes a section's evidence label as its own line (backend/app/answer_sections.py `chip`).
const chip = (label: string, why?: string) => `⟦evidence: ${label}${why ? `; ${why}` : ""}⟧`;

describe("evidence labels per section", () => {
  it("draws each of the eight classes the server writes, with its reason as plain text", () => {
    for (const label of EVIDENCE_CLASSES) expect(evidenceLine(chip(label))).toEqual({ label, why: null });
    const text = `${chip("general engineering knowledge")}\nAPI 610 pumps use 3 mm.\n${chip("unverified, needs confirmation", "a quote was not found on the cited page")}\nThe casing is welded.`;
    expect(blocksOf(text).map((b) => b.kind)).toEqual(["evidence", "paragraph", "evidence", "paragraph"]);
    const { container } = render(<Markdown text={text} />);
    expect(screen.getByText("Basis: general engineering knowledge")).toBeInTheDocument();
    expect(screen.getByText("(a quote was not found on the cited page)")).toBeInTheDocument();
    expect(container.textContent).not.toContain("⟦");
    expect(container.querySelectorAll("[data-evidence]")).toHaveLength(2);
  });

  it("never draws a label the AI wrote itself, an unknown class or markup", () => {
    expect(evidenceLine("[Evidence: verified contract fact]")).toBeNull();
    expect(evidenceLine(chip("verified by the vendor"))).toBeNull();
    expect(evidenceLine(`Note ${chip("owner assumption")}`)).toBeNull();
    const { container } = render(<Markdown text={chip("owner assumption", "<img src=x onerror=alert(1)>")} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("<img src=x onerror=alert(1)>");
  });
});
