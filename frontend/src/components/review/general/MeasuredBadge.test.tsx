import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { type GeneralMeasured, MeasuredBadge } from "./MeasuredBadge";

const BELOW: GeneralMeasured = {
  kind_label: "datasheet", found: 5.7, target: 7, verdict: "below target",
  sentence: "Measured on planted test copies of this kind: 5.7 of 10 mistakes found (target 7): below target.",
};

describe("MeasuredBadge", () => {
  it("shows the server's sentence and marks 'below target' visibly", () => {
    render(<MeasuredBadge measured={BELOW} />);
    expect(screen.getByTestId("general-measured-sentence")).toHaveTextContent(BELOW.sentence);
    expect(screen.getByTestId("general-measured-below")).toHaveTextContent("Below goal");
    expect(screen.getByTestId("general-measured")).toHaveAttribute("data-verdict", "below target");
  });

  it("does not mark a kind at or above target as below", () => {
    render(<MeasuredBadge measured={{ ...BELOW, found: 7.7, verdict: "at or above target",
      sentence: "Measured on planted test copies of this kind: 7.7 of 10 mistakes found (target 7): at or above target." }} />);
    expect(screen.queryByTestId("general-measured-below")).toBeNull();
    expect(screen.getByTestId("general-measured-sentence")).toHaveTextContent("7.7 of 10");
  });

  it("says a kind is not measured and shows no score", () => {
    render(<MeasuredBadge measured={{ kind_label: "study", found: null, target: 7, verdict: "not measured",
      sentence: "This kind has not been measured on test copies yet." }} />);
    expect(screen.getByTestId("general-measured-sentence")).toHaveTextContent("has not been measured");
    expect(screen.queryByTestId("general-measured-below")).toBeNull();
    expect(screen.getByTestId("general-measured").textContent).not.toMatch(/of 10/);
  });

  it("renders nothing for a null or empty measured", () => {
    const { container, rerender } = render(<MeasuredBadge measured={null} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<MeasuredBadge measured={undefined} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<MeasuredBadge measured={{ ...BELOW, sentence: "" }} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("says one wrong comment in the singular, in plain words (H's audit 57)", () => {
    const wrong = "A strict reader checked 1 of 49 comments wrong.";
    render(<MeasuredBadge measured={{ ...BELOW, found: 8, sentence: `Measured on 1 planted test copy. ${wrong}`,
      false_alarm: { wrong: 1, of: 49, percent: 2, target_percent: 10, within_target: true, sentence: wrong } }} />);
    expect(screen.getByTestId("general-measured-plain").textContent).toBe("On 1 test copy it found 8 of 10 known mistakes (goal 7). A strict reader checked 49 of its comments on that copy: 1 was wrong, 2%, within the 10% limit.");
  });
  it("draws the wrong-comment share exactly as the server worded it, with its N of M", () => {
    const wrong = "A strict reader checked 23 of 124 comments wrong across those test copies (19%; target 10% or less).";
    render(<MeasuredBadge measured={{ ...BELOW, sentence: `${BELOW.sentence} ${wrong}`,
      false_alarm: { wrong: 23, of: 124, percent: 19, target_percent: 10, within_target: false, sentence: wrong } }} />);
    expect(screen.getByTestId("general-measured-sentence")).toHaveTextContent("23 of 124 comments wrong across those test copies (19%; target 10% or less)");
  });
  it("says the score in plain words first, the full sentence with its version one click away (H's audit, 27 Nov 2026)", () => {
    render(<MeasuredBadge measured={{ ...BELOW, found: 5.79, sentence: "Measured on 1 planted test copy (measured 18 Nov 2026, version 0000abcd). Update 9 round cut short." }} />);
    // the sample says its size (F's gate, 27 Nov 2026): "Measured on 1 planted test copy" -> "On 1 test copy"
    expect(screen.getByTestId("general-measured-plain").textContent).toBe("On 1 test copy it found 5.7 of 10 known mistakes (goal 7).");
    expect(screen.getByTestId("general-measured-headline").textContent).toBe("Quality of datasheet reviews"); // the chip says "Below goal" (round 3)
    expect(screen.getByTestId("general-measured-plain").textContent).not.toMatch(/version|round|strict reader/);
    expect(screen.getByText("How this is measured")).toBeTruthy();
    expect(screen.getByTestId("general-measured-sentence").textContent).toContain("version 0000abcd");
  });

  it("the current target decides and an older score says which target it was checked against (owner, 30 Nov 2026)", () => {
    render(<MeasuredBadge measured={{ ...BELOW, found: 8, target: 9, measured_against: 7, verdict: "below target" }} />);
    expect(screen.getByTestId("general-measured-plain")).toHaveTextContent("found 8 of 10 known mistakes per copy, on average (goal 9).");
    expect(screen.getByTestId("general-measured-earlier")).toHaveTextContent("When it was checked, the goal was 7. Today it is 9.");
    expect(screen.getByTestId("general-measured-below")).toHaveTextContent("Below goal");
  });

  it("over the limit says so on the visible line, from the server's within_target (review of #2321)", () => {
    render(<MeasuredBadge measured={{ ...BELOW, sentence: "Measured on 2 planted test copies.", false_alarm: { wrong: 15, of: 127, percent: 12, target_percent: 10, within_target: false, sentence: "Invented." } }} />);
    expect(screen.getByTestId("general-measured-plain").textContent).toBe("On 2 test copies it found 5.7 of 10 known mistakes per copy, on average (goal 7). A strict reader checked 127 of its comments on those copies: 15 were wrong, 12%, over the 10% limit.");
  });
});
