import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { LibraryHealthSection, type LibraryHealth } from "./LibraryHealthSection";

const HEALTH: LibraryHealth = {
  of_documents: 40,
  stale_vector_documents: 3,
  stale_vectors: 90,
  re_embed_queue: { queued: 1, running: 0, done: 2, poisoned: 0 },
  kind_not_routed: 12,
  kind_needs_engineer: 7,
  kind_suggested: 20,
  kind_confirmed: 1,
  no_subjects: 30,
  no_equipment_type: null,
  no_equipment_tags: 25,
  no_discipline: 9,
  no_standard_family: 40,
  classify: { running: false, done_this_run: 0, last_reason: null, passes: { done: 5, refused: 0, not_eligible: 1, not_read: 2 }, waiting: 32 },
};

const ok = <T,>(data: T) => ({ ok: true, data }) as never;

describe("the Administration page's Library health section (owner, 16 Dec 2026)", () => {
  it("shows every count with its boundary, the engineer's waiting kinds, and nothing for a count not read", async () => {
    const api = { load: async () => ok(HEALTH), reEmbed: vi.fn(), classify: vi.fn() };
    render(<LibraryHealthSection api={api} />);
    expect(await screen.findByText(/Library health \(3 out of date, 7 waiting for an engineer\)/)).toBeInTheDocument();
    const table = screen.getByTestId("admin-library-health").querySelector("table")!;
    expect(table).toHaveTextContent("Kind waiting for an engineer7 of 40");
    expect(table).toHaveTextContent("No kind yet12 of 40");
    const cells = [...table.querySelectorAll("tbody tr")].map((r) => [...r.querySelectorAll("td")].map((c) => c.textContent));
    const equipment = cells.find((c) => c[0] === "No equipment type")!;
    expect(equipment[1]).toBe(""); // null renders as nothing, never 0
    expect(screen.getByTestId("library-classify-progress")).toHaveTextContent("5 done, 2 not read yet, 32 waiting");
  });

  it("queues the out-of-date documents and starts one classification run", async () => {
    const api = {
      load: async () => ok(HEALTH),
      reEmbed: vi.fn(async () => ok({ stale_documents: 3, queued: 2, already_queued: 1 })),
      classify: vi.fn(async () => ok({ started: true, words: "Started: up to 50 documents." })),
    };
    render(<LibraryHealthSection api={api} />);
    fireEvent.click(await screen.findByRole("button", { name: "Update out-of-date documents" }));
    expect(await screen.findByRole("status")).toHaveTextContent("2 document(s) queued");
    fireEvent.click(screen.getByRole("button", { name: "Classify 50 documents" }));
    expect(await screen.findByText("Started: up to 50 documents.")).toBeInTheDocument();
    expect(api.classify).toHaveBeenCalledWith(50);
  });

  it("says when the counts could not be loaded", async () => {
    const api = { load: async () => ({ ok: false, error: { message: "not available" } }) as never, reEmbed: vi.fn(), classify: vi.fn() };
    render(<LibraryHealthSection api={api} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("The library health could not be loaded: not available");
  });

  it("says it is counting while the server counts, then shows the numbers by itself (walk W1)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const shell = { ...HEALTH, counting: true, of_documents: null, stale_vector_documents: null, stale_vectors: null, re_embed_queue: null,
      classify: { ...HEALTH.classify, waiting: null } } as LibraryHealth;
    const load = vi.fn().mockResolvedValueOnce(ok(shell)).mockResolvedValue(ok(HEALTH));
    render(<LibraryHealthSection api={{ load, reEmbed: vi.fn(), classify: vi.fn() }} />);
    expect(await screen.findByTestId("library-health-counting")).toHaveTextContent("Counting the library");
    await vi.advanceTimersByTimeAsync(2100);
    expect(await screen.findByText(/Library health \(3 out of date/)).toBeInTheDocument();
    expect(screen.queryByTestId("library-health-counting")).toBeNull();
    vi.useRealTimers();
  });

  it("after a failed count it shows the plain reason, stops asking by itself and offers Try again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const failed = { ...HEALTH, counting: false, count_error: "The library could not be counted (OperationalError). It is tried again at 10:15.",
      of_documents: null, stale_vector_documents: null, stale_vectors: null, re_embed_queue: null, classify: { ...HEALTH.classify, waiting: null } } as LibraryHealth;
    const load = vi.fn().mockResolvedValue(ok(failed));
    render(<LibraryHealthSection api={{ load, reEmbed: vi.fn(), classify: vi.fn() }} />);
    expect(await screen.findByTestId("library-health-count-error")).toHaveTextContent("could not be counted (OperationalError)");
    expect(screen.queryByTestId("library-health-counting")).toBeNull();
    const calls = load.mock.calls.length;
    await vi.advanceTimersByTimeAsync(10_000);
    expect(load.mock.calls.length).toBe(calls); // no polling after the failure answer
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await vi.advanceTimersByTimeAsync(10);
    expect(load.mock.calls.length).toBe(calls + 1);
    vi.useRealTimers();
  });
});
