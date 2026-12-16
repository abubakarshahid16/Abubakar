/** Live walk of release d17e373a (16 Dec 2026): no answer said which engine wrote it. The server's words are shown on every answer
 *  that carries them; an older turn without them shows nothing extra. Invented values only. */
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { UsedLine } from "./UsedLine";

describe("UsedLine: the engine that wrote the answer", () => {
  it("says the server's engine words beside the grey line", () => {
    render(<UsedLine text="Checked 1 document" engine={{ words: "the AI on this computer (inv-local:9b)" }} />);
    expect(screen.getByTestId("answer-engine")).toHaveTextContent("Written by: the AI on this computer (inv-local:9b)");
  });

  it("says it even when there is no grey line (an answer written by code)", () => {
    render(<UsedLine text={null} engine={{ words: "code, from your library's records (no AI)" }} />);
    expect(screen.getByTestId("answer-engine")).toHaveTextContent("Written by: code");
  });

  it("an older turn with no engine shows nothing extra", () => {
    render(<UsedLine text="Checked 1 document" />);
    expect(screen.queryByTestId("answer-engine")).toBeNull();
  });
});
