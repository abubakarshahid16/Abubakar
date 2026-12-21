/** "Redraft replies written by the local model on the Claude app": the server's counts and words shown as they come; the app away is
 *  said and the button is held; a started run shows "N of M redrafted". Invented values. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { RedraftLocalReplies, type RedraftStatus } from "./RedraftLocalReplies";

afterEach(() => vi.unstubAllGlobals());

const IDLE: RedraftStatus = { run: null, candidates: 3, max_per_run: 25, app: null };

function answers(...bodies: unknown[]) {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify(bodies.length > 1 ? bodies.shift() : bodies[0]), {
    status: 200, headers: { "Content-Type": "application/json" } }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("RedraftLocalReplies", () => {
  it("shows how many local replies wait and starts a run with one press", async () => {
    const started: RedraftStatus = { ...IDLE, candidates: 2, run: { id: "r1", state: "done", cap: 25, total: 1, counts: { redrafted: 1 },
      words: "1 of 1 redrafted, 0 waiting for the Claude app", note: null, created_at: "x", updated_at: "x", items: [] } };
    const fetchMock = answers(IDLE, started);
    render(<RedraftLocalReplies />);
    await waitFor(() => expect(screen.getByTestId("redraft-waiting").textContent).toContain("3 replies written by the AI on this computer are waiting."));
    fireEvent.click(screen.getByRole("button", { name: "Redraft on the Claude app" }));
    await waitFor(() => expect(screen.getByTestId("redraft-run").textContent).toContain("1 of 1 redrafted, 0 waiting for the Claude app."));
    const [url, init] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    expect(url).toContain("/technical-queries/redraft-local");
    expect(init.method).toBe("POST");
  });

  it("says the Claude app is away and holds the button", async () => {
    answers({ ...IDLE, app: "Waiting for the Claude app. Open the Claude app on this computer and try again." });
    render(<RedraftLocalReplies />);
    await waitFor(() => expect(screen.getByTestId("redraft-app").textContent).toBe("Waiting for the Claude app. Open the Claude app on this computer and try again."));
    expect((screen.getByRole("button", { name: "Redraft on the Claude app" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("a malformed answer is never shown as counts", async () => {
    answers({ unexpected: true });
    render(<RedraftLocalReplies />);
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeNull());
    expect(screen.queryByTestId("redraft-waiting")).toBeNull();
  });
});
