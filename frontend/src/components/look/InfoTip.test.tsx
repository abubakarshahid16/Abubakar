import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { plainWarningFor } from "../dashboard/MetricWarning";
import { InfoTip, ReviewCountChips } from "./LookParts";

describe("InfoTip: a note behind an info icon", () => {
  it("hides the note until the icon is pressed, and can sit inside a sentence", () => {
    const { container } = render(<p>Counts show what each review holds.<InfoTip label="What the counts show">The long note.</InfoTip></p>);
    expect(screen.queryByText("The long note.")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "What the counts show" }));
    expect(screen.getByText("The long note.")).toBeInTheDocument();
    expect(container.querySelector("p details")).toBeNull();
  });
});

describe("ReviewCountChips: the same words on every page", () => {
  it("shows comments and to-confirm as one chip, with the points behind the icon", () => {
    render(<ReviewCountChips counts={{ points: 112, comments: 50, confirmations: 39, issued: { comments: 50, confirmations: 35, waiting: 4 } }} />);
    expect(screen.getByText("50 comments · 39 to confirm")).toBeInTheDocument(); // the review's own count, as its tab (walk d17e373a)
    fireEvent.click(screen.getByRole("button", { name: "What these numbers count" }));
    expect(screen.getByRole("note")).toHaveTextContent("112 points reviewed.");
  });
});

describe("dashboard warnings: manager words first, technical words for an administrator", () => {
  const w = { code: "ai_steps_model", message: "The AI review steps: They run on a different model than the one set." };
  it("a manager does not read model words or 'Technical detail'", () => {
    const text = plainWarningFor(w, false);
    expect(text).toBe("Some review steps use a different AI than planned. An administrator can check this.");
    expect(text).not.toMatch(/Technical detail|on this computer/);
  });
  it("an administrator is told where the detail is", () => {
    expect(plainWarningFor(w, true)).toMatch(/An administrator can check which/);
  });
  it("the equation warning needs no technical clause", () => {
    expect(plainWarningFor({ code: "equation_pages", message: "31 pages are equation-heavy" })).toBe("31 pages are mostly equations. Open the page picture to read them.");
  });
});
