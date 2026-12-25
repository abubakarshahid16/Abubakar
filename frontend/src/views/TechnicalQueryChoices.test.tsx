import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Choices } from "./TechnicalQueryChoices";

const CHOICE = { n: 1, question: "Is the blue lid allowed?", for_a: "The lid book names grey only.", for_b: "Blue holds longer.",
  a: { evaluation: "COMPANY keeps the grey lid [S1].", instruction: ["Order the grey lid [S1]."], papers: [] }, b: { evaluation: "COMPANY accepts the blue lid.", instruction: [], papers: ["Lid letter 9, page 1"] } };

describe("a decision that is COMPANY's own choice", () => {
  it("shows both texts whole and sends the one that was pressed", () => {
    const onPick = vi.fn();
    render(<Choices choices={[CHOICE]} busy={false} onPick={onPick} />);
    expect(within(screen.getByTestId("choice-A")).getByText(/Order the grey lid/)).toBeInTheDocument();
    expect(within(screen.getByTestId("choice-B")).getByText("Nothing more for this point.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Use text B" }));
    expect(onPick).toHaveBeenCalledWith({ n: 1, side: "B", question: "Is the blue lid allowed?" });
  });
  it("has no button for a person who may not decide, and is empty without a choice", () => {
    const { rerender, container } = render(<Choices choices={[CHOICE]} busy={false} onPick={null} />);
    expect(screen.queryAllByRole("button")).toHaveLength(0);
    rerender(<Choices choices={[]} busy={false} onPick={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
