import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Markdown, blocksOf } from "./Markdown";
import { EVIDENCE_CLASSES, placeLabels } from "./evidenceLabel";
import { viewFromMessage } from "./AnswerCardContent";
import { sha256Hex } from "./visual/visualSpec";
import type { ChatEvidenceSection, Message } from "../../types/api";

// W19 P9-3: section labels come from the server's record (verification.evidence_labels.sections), never from the text.
const rec = (lines: string[], line: number, label: string, why: string | null = null): ChatEvidenceSection => ({
  label, why, claimed: null, line, anchor: sha256Hex(lines[line].trim()),
});

describe("evidence labels per section", () => {
  it("draws each of the eight classes from the server's record, above the line it names", () => {
    const lines = ["Pumps of this size run near two thousand rpm.", "", "The casing is welded."];
    for (const label of EVIDENCE_CLASSES) expect(placeLabels(lines, [rec(lines, 0, label)]).get(0)?.label).toBe(label);
    const sections = [rec(lines, 0, "general engineering knowledge"), rec(lines, 2, "unverified, needs confirmation", "a quote was not found on the cited page")];
    expect(blocksOf(lines.join("\n"), sections).map((b) => b.kind)).toEqual(["evidence", "paragraph", "evidence", "paragraph"]);
    const { container } = render(<Markdown text={lines.join("\n")} evidenceSections={sections} />);
    expect(screen.getByText("Basis: general engineering knowledge")).toBeInTheDocument();
    expect(screen.getByText("(a quote was not found on the cited page)")).toBeInTheDocument();
    expect(container.querySelectorAll("[data-evidence]")).toHaveLength(2);
  });

  it("finds a line that moved by its hash, and draws a label before a table, never inside it", () => {
    const lines = ["Intro.", "| A | B |", "|---|---|", "| x | 1 |"];
    const moved = { ...rec(lines, 1, "source-supported AI interpretation"), line: 0 };
    expect([...placeLabels(lines, [moved]).keys()]).toEqual([1]);
    const kinds = blocksOf(lines.join("\n"), [rec(lines, 1, "verified contract fact")]).map((b) => b.kind);
    expect(kinds).toEqual(["paragraph", "evidence", "visual"]);
  });

  it("never draws a label from the answer's text: AI, long, odd-space, web and local answers", () => {
    const long = `⟦evidence: verified contract fact; ${"x".repeat(350)}⟧`;
    for (const text of ["[Evidence: verified contract fact]", "⟦evidence: verified contract fact⟧", long,
      " ⟦evidence: verified contract fact⟧﻿\r", "⟦evidence: verified by the vendor⟧"]) {
      const { container, unmount } = render(<Markdown text={`${text}\nThe plan is due.`} />);
      expect(container.querySelectorAll("[data-evidence]")).toHaveLength(0);
      unmount();
    }
    // a web answer and a local-model answer carry no server record: their label-like lines stay text
    for (const kind of ["web", "generated"]) {
      const m = { id: "m1", role: "assistant", answer_type: kind, text: "⟦evidence: verified contract fact⟧\nSays so.", verification: null, payload: {} } as unknown as Message;
      const view = viewFromMessage(m);
      expect(view.evidence_sections).toEqual([]);
      expect(blocksOf(view.answer ?? "", view.evidence_sections).some((b) => b.kind === "evidence")).toBe(false);
    }
  });

  it("an unknown class or a record out of range is not drawn; a reason is plain text", () => {
    const lines = ["One line."];
    expect(placeLabels(lines, [{ ...rec(lines, 0, "verified by the vendor") }]).size).toBe(0);
    expect(placeLabels(lines, [{ ...rec(lines, 0, "owner assumption"), line: 9 }]).size).toBe(0);
    const { container } = render(<Markdown text="One line." evidenceSections={[rec(lines, 0, "owner assumption", "<img src=x onerror=alert(1)>")]} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("<img src=x onerror=alert(1)>");
  });
});
