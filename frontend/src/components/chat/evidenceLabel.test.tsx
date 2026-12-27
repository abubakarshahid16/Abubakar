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
  it("draws each of the eight classes from the server's record, under the part it names", () => {
    const lines = ["Pumps of this size run near two thousand rpm.", "", "The casing is welded."];
    for (const label of EVIDENCE_CLASSES) expect(placeLabels(lines, [rec(lines, 0, label)]).get(0)?.label).toBe(label);
    const sections = [rec(lines, 0, "general engineering knowledge"), rec(lines, 2, "unverified, needs confirmation", "a quote was not found on the cited page")];
    expect(blocksOf(lines.join("\n"), sections).map((b) => b.kind)).toEqual(["paragraph", "evidence", "paragraph", "evidence"]);
    const { container } = render(<Markdown text={lines.join("\n")} evidenceSections={sections} />);
    expect(screen.getByText("General engineering knowledge, not from your papers")).toBeInTheDocument();
    expect(screen.getByText("Not confirmed: check before using")).toHaveAttribute("title", "a quote was not found on the cited page");
    expect(container.querySelectorAll("[data-evidence]")).toHaveLength(2);
  });

  it("finds a line that moved by its hash, and draws a label before a table, never inside it", () => {
    const lines = ["Intro.", "| A | B |", "|---|---|", "| x | 1 |"];
    const moved = { ...rec(lines, 1, "source-supported AI interpretation"), line: 0 };
    expect([...placeLabels(lines, [moved]).keys()]).toEqual([1]);
    const kinds = blocksOf(lines.join("\n"), [rec(lines, 1, "verified contract fact")]).map((b) => b.kind);
    expect(kinds).toEqual(["paragraph", "summary", "visual", "evidence"]);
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
    expect(container.querySelector("[data-evidence]")).toHaveAttribute("title", "<img src=x onerror=alert(1)>");
  });

  it("the answer is read first: every label stands after its part, the same one is said once", () => {
    const lines = ["**Yes, within 30 days.**", "", "The notice is written.", "", "Nobody knows the rest."];
    const same = "verified contract fact";
    const { container } = render(<Markdown text={lines.join("\n")} evidenceSections={[rec(lines, 0, same), rec(lines, 2, same), rec(lines, 4, "unverified, needs confirmation")]} />);
    expect([...container.querySelectorAll("p")].map((p) => p.textContent)).toEqual([
      "Yes, within 30 days.", "The notice is written.", "From the contract, words found on the page", "Nobody knows the rest.", "Not confirmed: check before using"]);
    expect(container.querySelector(".answer-lead")).toHaveTextContent("Yes, within 30 days.");
  });

  it("an opening nobody labelled says it is the AI's summary when labelled parts follow", () => {
    const lines = ["**Yes, within 30 days.**", "", "The notice is written."];
    const { container } = render(<Markdown text={lines.join("\n")} evidenceSections={[rec(lines, 2, "verified contract fact")]} />);
    expect([...container.querySelectorAll("p")].map((p) => p.textContent)).toEqual([
      "Yes, within 30 days.", "AI summary of the points below, to be checked", "The notice is written.", "From the contract, words found on the page"]);
  });

  it("a label stands under its own part, before the next part's heading, and a doubt is said in each part", () => {
    const lines = ["## Rule", "The notice is written.", "", "## Advice", "Send it early.", "", "## Cost", "It costs 5.", "", "## Time", "It takes 6."];
    const doubt = "unverified, needs confirmation";
    const { container } = render(<Markdown text={lines.join("\n")} evidenceSections={[rec(lines, 1, "verified contract fact"), rec(lines, 7, doubt), rec(lines, 10, doubt)]} />);
    const seen = [...container.querySelectorAll("h1,h2,h3,h4,h5,h6,p")].map((p) => p.textContent);
    expect(seen).toEqual(["Rule", "The notice is written.", "From the contract, words found on the page", "Advice", "Send it early.",
      "Cost", "It costs 5.", "Not confirmed: check before using", "Time", "It takes 6.", "Not confirmed: check before using"]);
  });

  it("a rule, a bold heading and a deep heading never take a label to the wrong part", () => {
    const doubt = "unverified, needs confirmation", sure = "verified contract fact";
    const seen = (lines: string[], sections: ChatEvidenceSection[]) => {
      const { container, unmount } = render(<Markdown text={lines.join("\n")} evidenceSections={sections} />);
      const words = [...container.querySelectorAll("h1,h2,h3,h4,h5,h6,p")].map((p) => p.textContent);
      unmount();
      return words;
    };
    const NOT = "Not confirmed: check before using", IS = "From the contract, words found on the page";
    const ruled = ["A costs 5.", "", "---", "", "B costs 6.", "", "C is written."];
    expect(seen(ruled, [{ ...rec(ruled, 0, doubt), until: 4 }, { ...rec(ruled, 6, sure), until: 6 }])).toEqual(["A costs 5.", "B costs 6.", NOT, "C is written.", IS]);
    const bold = ["**Cost**", "It costs 55.", "", "**Notice**", "It is written."];
    expect(seen(bold, [rec(bold, 1, doubt), rec(bold, 4, sure)]).join("|")).toMatch(/It costs 55\.\|Not confirmed: check before using\|.*Notice.*It is written\.\|From the contract/);
    const opening = ["**Yes, that is allowed.**", "", "## Details", "It is written."];
    expect(seen(opening, [{ ...rec(opening, 3, sure), until: 3 }])).toEqual(["Yes, that is allowed.", "AI summary of the points below, to be checked", "Details", "It is written.", IS]);
  });

  it("a label that falls inside a table is said after the table", () => {
    const lines = ["| A | B |", "|---|---|", "| x | 1 |", "| y | 2 |"];
    const kinds = blocksOf(lines.join("\n"), [{ ...rec(lines, 0, "verified contract fact"), until: 2 }, { ...rec(lines, 3, "unverified, needs confirmation"), until: 3 }]);
    expect(kinds.map((b) => (b.kind === "evidence" ? b.label : b.kind))).toEqual(["visual", "verified contract fact", "unverified, needs confirmation"]);
  });

  it("a long first paragraph is prose, not the answer in one sentence", () => {
    const { container } = render(<Markdown text={"word ".repeat(80)} />);
    expect(container.querySelector(".answer-lead")).toBeNull();
  });
});
