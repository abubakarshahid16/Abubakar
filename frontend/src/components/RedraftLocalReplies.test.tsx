/** "Redraft replies written by the local model on the Claude app": the server's counts and words shown as they come; the app away is
 *  said once and the button is held; the page looks again (and on window focus) so Start comes back with the app; reasons listed with
 *  counts. Invented values. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { LOOK_AGAIN_MS, RedraftLocalReplies, type RedraftRun, type RedraftStatus } from "./RedraftLocalReplies";

afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

const WAIT = "Waiting for the Claude app. Open the Claude app on this computer and try again.";
const IDLE: RedraftStatus = { run: null, candidates: 3, max_per_run: 25, app: null };
const RUN: RedraftRun = { id: "r1", state: "done", cap: 25, total: 1, counts: { redrafted: 1 }, words: "1 of 1 redrafted", note: null,
  created_at: "x", updated_at: "x", items: [] };

function answers(...bodies: unknown[]) {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify(bodies.length > 1 ? bodies.shift() : bodies[0]), {
    status: 200, headers: { "Content-Type": "application/json" } }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("RedraftLocalReplies", () => {
  it("shows how many local replies wait and starts a run with one press", async () => {
    const fetchMock = answers(IDLE, { ...IDLE, candidates: 2, run: RUN });
    render(<RedraftLocalReplies />);
    await waitFor(() => expect(screen.getByTestId("redraft-waiting").textContent).toContain("3 replies written by the AI on this computer are waiting."));
    fireEvent.click(screen.getByRole("button", { name: "Redraft on the Claude app" }));
    await waitFor(() => expect(screen.getByTestId("redraft-run").textContent).toContain("1 of 1 redrafted."));
    const [url, init] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    expect(url).toContain("/technical-queries/redraft-local");
    expect(init.method).toBe("POST");
    expect(screen.getByTestId("redraft-local").className).toContain("text-base");  // 16px body
  });

  it("says the Claude app is away once and holds the button", async () => {
    answers({ ...IDLE, app: WAIT, run: { ...RUN, state: "waiting_app", note: WAIT, words: "0 of 1 redrafted, 1 still to do (waiting for the Claude app)",
      counts: { redrafted: 0, waiting_app: 1 }, items: [{ query_id: "q1", state: "waiting_app", words: "waiting for the Claude app",
        previous_draft_id: null, new_draft_id: null }] } });
    render(<RedraftLocalReplies />);
    await waitFor(() => expect(screen.getByTestId("redraft-app").textContent).toBe(WAIT));
    expect(screen.getAllByText(WAIT)).toHaveLength(1);
    expect((screen.getByRole("button", { name: "Redraft on the Claude app" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Resume" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("looks again on its own and on window focus, so Start comes back when the app does", async () => {
    // Fake clock: the 15 s look-again is advanced by hand and awaited (no real-time race); the waits below end when the page really
    // shows the condition, with a generous ceiling for a loaded runner (22 Dec 2026: the 1 s default expired in CI).
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const SLOW = { timeout: 8000 };
    const fetchMock = answers({ ...IDLE, app: WAIT }, IDLE, IDLE);
    render(<RedraftLocalReplies />);
    await waitFor(() => expect(screen.getByTestId("redraft-app")).toBeTruthy(), SLOW);
    expect(fetchMock.mock.calls.length).toBe(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(LOOK_AGAIN_MS.waiting + 10); });
    await waitFor(() => expect(screen.queryByTestId("redraft-app")).toBeNull(), SLOW);
    expect(screen.queryByRole("status")).toBeNull();
    expect((screen.getByRole("button", { name: "Redraft on the Claude app" }) as HTMLButtonElement).disabled).toBe(false);
    const before = fetchMock.mock.calls.length;
    act(() => { window.dispatchEvent(new Event("focus")); });
    await waitFor(() => expect(fetchMock.mock.calls.length).toBe(before + 1), SLOW);
  }, 20000);

  it("lists why queries were skipped or not written, with counts that add up", async () => {
    const item = (state: string, words: string) => ({ query_id: `q-${state}-${words.length}`, state, words, previous_draft_id: null, new_draft_id: null });
    answers({ ...IDLE, run: { ...RUN, total: 4, words: "1 of 4 redrafted, 1 skipped, 2 not written",
      counts: { redrafted: 1, skipped: 1, not_written: 2 }, items: [
        item("redrafted", "redrafted by the Claude app"), item("skipped", "skipped (a person is writing its reply now)"),
        item("not_written", "not written; the query is back as it was (the Claude app wrote no reply; the query says why)"),
        { ...item("not_written", "not written; the query is back as it was (the Claude app wrote no reply; the query says why)"), query_id: "q-x" }] } });
    render(<RedraftLocalReplies />);
    await waitFor(() => expect(screen.getByTestId("redraft-reasons")).toBeTruthy());
    const lines = [...screen.getByTestId("redraft-reasons").querySelectorAll("li")].map((li) => li.textContent);
    expect(lines).toEqual(["1 query: skipped (a person is writing its reply now)",
      "2 queries: not written; the query is back as it was (the Claude app wrote no reply; the query says why)"]);
    expect(screen.getByTestId("redraft-run").textContent).toContain("1 of 4 redrafted, 1 skipped, 2 not written.");
  });

  it("a malformed answer is never shown as counts", async () => {
    answers({ unexpected: true });
    render(<RedraftLocalReplies />);
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeNull());
    expect(screen.queryByTestId("redraft-waiting")).toBeNull();
  });
});
