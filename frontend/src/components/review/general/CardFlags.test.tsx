import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CardFlags, PARTLY_FLAG, cardFlags } from "./CardFlags";

describe("CardFlags", () => {
  it("shows only the flags that have their own words", () => {
    const flags = [PARTLY_FLAG, "same clause as row 4, 7", "the paper may state it on its own page (whole-paper check)"];
    expect(cardFlags(flags)).toEqual([PARTLY_FLAG, "same clause as row 4, 7"]);
    render(<CardFlags flags={flags} />);
    expect(screen.getAllByTestId("card-flag").map((e) => e.textContent)).toEqual([PARTLY_FLAG, "same clause as row 4, 7"]);
  });

  it("renders nothing without flags", () => {
    const { container } = render(<CardFlags flags={undefined} />);
    expect(container.textContent).toBe("");
  });
});
