/**
 * The Administration page's Review model section. CLAUDE ONLY (owner, 16 Dec 2026): Claude is listed as the reviewer; no picker, no Save and
 * no local model is offered; the history of older changes stays readable. Invented model names only; the server is faked.
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { formatWhen } from "../../format/when";
import { NEW_LOOK } from "../../look";
import { ReviewModelSection, type ReviewModelOptions, reviewModelApi } from "./ReviewModelSection";

const OPTIONS: ReviewModelOptions = {
  claude: [{ name: "invented-claude-lead", engine: "claude", selectable: false, why: "the method's own Claude model, as scored",
    score_words: "measured on 3 kinds", used_for: "every step but the attack" }],
  local: [
    { name: "invented-small:14b", engine: "local", selectable: true, why: null, score_words: "local model, not yet scored",
      price_words: "USD 0 (runs on this computer)", is_default: true, measured: "invented: did not finish a valve review" },
    { name: "invented-huge:35b", engine: "local", selectable: false, why: "too large for this computer (its file is over 15 GB)",
      score_words: "local model, not yet scored", price_words: "USD 0 (runs on this computer)" },
  ],
  engine_down: false,
  engine_down_words: null,
  steps: ["name", "judge"],
  answer_model: "invented-small:14b",
  used_by: "Local only runs of the general review; Automatic and Claude never use a local model.",
  stored: { default: null, steps: {}, set_by: null, set_at: null },
  history: [{ slot: "judge", old_model: null, new_model: "invented-small:14b", changed_by: "u-invented", changed_at: "2026-11-26T03:00:00+00:00" }],
};

function fake(save = vi.fn().mockResolvedValue({ ok: true, data: { stored: OPTIONS.stored } })) {
  return { load: vi.fn().mockResolvedValue({ ok: true, data: OPTIONS }), save } as unknown as typeof reviewModelApi;
}

describe("ReviewModelSection", () => {
  it("lists Claude as the reviewer and offers no local model, no picker and no Save", async () => {
    render(<ReviewModelSection api={fake()} />);
    expect(await screen.findByText(/Claude \(the reviewer\)/)).toBeInTheDocument();
    expect(screen.queryAllByTestId("review-model-local")).toHaveLength(0);
    expect(screen.queryAllByRole("combobox")).toHaveLength(0);
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    expect(document.body.textContent).not.toMatch(/AI on this computer|invented-huge/);
    expect(screen.getByTestId("review-model-history")).toHaveTextContent("judge: the default → invented-small:14b (by u-invented)");
  });

  it("says when nothing was recorded", async () => {
    const empty = { ...OPTIONS, history: [], history_since: "2026-11-26T10:34:00Z", history_since_update: "update 11" };
    render(<ReviewModelSection api={{ load: vi.fn().mockResolvedValue({ ok: true, data: empty }), save: vi.fn() } as unknown as typeof reviewModelApi} />);
    expect(await screen.findByTestId("review-model-no-history"))
      .toHaveTextContent(`No change recorded since ${formatWhen("2026-11-26T10:34:00Z")} (update 11).`);
  });
});

describe("model names are technical detail (owner's rule; H's live walk, 27 Nov 2026)", () => {
  it.runIf(NEW_LOOK)("keeps the Claude model name inside a closed fold, with the plain sentence open", async () => {
    render(<ReviewModelSection api={fake()} />);
    expect(await screen.findByTestId("review-model-plain")).toBeTruthy();
    const found = screen.queryAllByText(/invented-claude-lead/);
    expect(found.length).toBeGreaterThan(0);
    for (const el of found) expect(el.closest("details")?.open ?? false).toBe(false);
  });
});
