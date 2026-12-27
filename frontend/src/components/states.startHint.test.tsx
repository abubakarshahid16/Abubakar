import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DisconnectedState } from "./states";

describe("DisconnectedState start hint", () => {
  it("tells a manager what it means first; the command stands folded", () => {
    const { rerender } = render(<DisconnectedState />);
    expect(screen.getByRole("alert")).toHaveTextContent("Then press \u201cTry now\u201d.");
    rerender(<DisconnectedState returns />);
    expect(screen.getByText("The app is not answering at the moment")).toBeVisible();
    expect(screen.getByRole("alert")).toHaveTextContent("this page comes back by itself");
    expect(screen.getByText(/python run\.py/).closest("details")).not.toHaveAttribute("open");
  });

  it("is machine-neutral: python run.py, no drive, no backslash path, no old name", () => {
    render(<DisconnectedState />);
    const box = screen.getByRole("alert");
    const text = box.textContent ?? "";
    expect(text).toContain("python run.py");
    expect(text).not.toMatch(/[A-Za-z]:\\/);
    expect(text).not.toContain("\\");
    expect(text.toLowerCase()).not.toContain("rag_chatbot");
  });
});
