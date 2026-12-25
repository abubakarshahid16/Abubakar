import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StreamingAnswer } from "./AssistantAnswer";

const show = (first?: string, text = "") => render(<StreamingAnswer steps={[]} text={text} first={first} onStop={() => undefined} stopping={false} seconds={3} />);

describe("the first sentence of an answer that is still being written", () => {
  it("is shown and marked as not checked", () => {
    show("Two clauses decide it.");
    expect(screen.getByText("Two clauses decide it.")).toBeTruthy();
    expect(screen.getByText(/not checked yet/)).toBeTruthy();
  });
  it("is not shown before it came, after it was taken back, or beside the text of another way", () => {
    for (const [first, text] of [[undefined, ""], ["", ""], ["Two clauses decide it.", "Written another way."]] as const) {
      const { unmount } = show(first, text);
      expect(screen.queryByText(/not checked yet/)).toBeNull();
      unmount();
    }
  });
});
