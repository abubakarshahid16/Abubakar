import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ItemsNotShown, itemsNotShownWords } from "./ItemsNotShown";

describe("ItemsNotShown (rule 5: counted, never named)", () => {
  it("says how many items were left out", () => {
    render(<ItemsNotShown count={3} books={1} />);
    expect(screen.getByTestId("items-not-shown").textContent).toBe(
      "3 items not shown: they rest on rule books you cannot open");
  });
  it("says nothing for a reader who opens every book", () => {
    expect(itemsNotShownWords(0, 0)).toBeNull();
    expect(itemsNotShownWords(null, undefined)).toBeNull();
  });
  it("counts the books when nothing had to be left out", () => {
    expect(itemsNotShownWords(0, 1)).toBe("1 rule book of this review you cannot open");
  });
});
