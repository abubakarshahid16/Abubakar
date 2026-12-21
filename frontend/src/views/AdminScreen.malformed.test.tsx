/** ONE odd answer must never blank the Administration page (owner, 17 Dec 2026): every endpoint the screen reads answers with a shape it
 *  did not expect (an empty object, an array, null, a string, lists that are null) and the screen still draws; each section says it could
 *  not load. Invented data only. */
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AdminScreen } from "./AdminScreen";

const ANSWERS: [string, unknown][] = [
  ["an empty object", {}],
  ["a bare list", []],
  ["null", null],
  ["a string", "oops"],
  ["lists that are null", { users: null, disciplines: null, documents: null, items: null, rules: null, tables: null, results: null, kinds: null, claude: null, local: null, steps: null, classify: null }],
  ["the counting shell with null counts", { counting: true, of_documents: null, re_embed_queue: null, classify: { running: false, passes: {}, waiting: null } }],
];

afterEach(() => vi.unstubAllGlobals());

describe("the Administration page survives any malformed answer", () => {
  it.each(ANSWERS)("every endpoint answers %s", async (_name, body) => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } })));
    const errors = vi.spyOn(console, "error").mockImplementation(() => undefined);
    render(<AdminScreen />);
    expect(await screen.findByRole("heading", { name: /Administration/i, level: 1 })).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 200));
    expect(screen.getByRole("heading", { name: /Administration/i, level: 1 })).toBeInTheDocument();
    expect(screen.queryByText(/Something went wrong/)).toBeNull();
    // each section says for itself that it could not load (users, disciplines, documents), never silently empty
    if (["an empty object", "a bare list", "null", "a string", "lists that are null"].includes(_name)) {
      expect(screen.getAllByText(/The answer could not be read\. Try again\./).length).toBeGreaterThanOrEqual(3);
      expect(screen.getAllByRole("button", { name: "Try again" }).length).toBeGreaterThanOrEqual(3);
    }
    errors.mockRestore();
  });
});
