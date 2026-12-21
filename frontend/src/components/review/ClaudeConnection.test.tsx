import { readFileSync } from "node:fs";
import { join } from "node:path";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ClaudeConnection, POLL_MS } from "./ClaudeConnection";

const get = vi.fn();
const connect = vi.fn();
const disconnect = vi.fn();
vi.mock("../../api/claudeConnection", () => ({
  claudeConnection: { get: (...a: unknown[]) => get(...a), connect: () => connect(), disconnect: () => disconnect() },
}));

const answer = (over: Record<string, unknown>) => ({
  ok: true,
  data: { enabled: true, connected: false, state: "disconnected", words: "Claude is disconnected. Press Connect Claude.", since: null, ...over },
});

beforeEach(() => { get.mockReset(); connect.mockReset(); disconnect.mockReset(); });
afterEach(() => { vi.useRealTimers(); });

describe("ClaudeConnection: is Claude connected to this computer", () => {
  it("connected: the done chip, the sentence and a Disconnect link", async () => {
    get.mockResolvedValue(answer({ connected: true, state: "running", words: "Claude is connected." }));
    render(<ClaudeConnection />);
    expect(await screen.findByText("Claude connected")).toHaveAttribute("data-word", "Claude connected");
    expect(screen.getByText("Claude connected").className).toContain("kit-chip--done");
    expect(screen.getByText("Claude is connected.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Disconnect" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Connect Claude" })).toBeNull();
  });

  it("not an administrator: the status is shown, no Connect or Disconnect button (review A of #2259)", async () => {
    get.mockResolvedValue(answer({ connected: true, state: "running", words: "Claude is connected." }));
    const { unmount } = render(<ClaudeConnection isAdmin={false} />);
    expect(await screen.findByText("Claude connected")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Disconnect" })).toBeNull();
    unmount();
    get.mockResolvedValue(answer({ connected: false, state: "disconnected", words: "Claude is disconnected. Press Connect Claude." }));
    render(<ClaudeConnection isAdmin={false} />);
    expect(await screen.findByText("Claude not connected")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Connect Claude" })).toBeNull();
  });

  it.each([
    ["disconnected", "Claude is disconnected. Press Connect Claude."],
    ["sign_in_needed", "Claude's sign-in has expired. Open Terminal, run claude, and sign in; then press Connect Claude."],
    ["limit_reached", "Claude's usage limit is reached. It will work again when the limit resets."],
    ["stopped_after_failures", "Claude stopped several times. Press Connect Claude to try again."],
    ["not_installed", "Claude is not set up on this computer yet."],
  ])("not connected (%s): the check chip, the server's sentence and Connect Claude", async (state, words) => {
    get.mockResolvedValue(answer({ state, words }));
    render(<ClaudeConnection />);
    expect(await screen.findByText(words)).toBeInTheDocument();
    expect(screen.getByText("Claude not connected").className).toContain("kit-chip--check");
    expect(screen.getByRole("button", { name: "Connect Claude" })).toBeInTheDocument();
  });

  it("Claude-only reasoning: work waiting for the app is said in the server's sentence; nothing when none waits", async () => {
    const waiting = "Waiting for the Claude app: it is not connected to this computer. Waiting now: 2 AI step(s).";
    get.mockResolvedValue(answer({ waiting: 2, waiting_words: waiting }));
    const { unmount } = render(<ClaudeConnection />);
    expect(await screen.findByText(waiting)).toBeInTheDocument();
    unmount();
    get.mockResolvedValue(answer({ waiting: 0, waiting_words: null }));
    render(<ClaudeConnection />);
    expect(await screen.findByText("Claude not connected")).toBeInTheDocument();
    expect(screen.queryByText(/Waiting for the Claude app/)).toBeNull();
  });

  it("Claude-only reasoning: the engine of the AI steps is said (Claude app with its model, or waiting), never local", async () => {
    get.mockResolvedValue(answer({ connected: true, engine_words: "Claude app (invented-model-1)" }));
    const { unmount } = render(<ClaudeConnection />);
    expect(await screen.findByText("AI steps: Claude app (invented-model-1)")).toBeInTheDocument();
    unmount();
    get.mockResolvedValue(answer({ engine_words: "waiting for the Claude app" }));
    render(<ClaudeConnection />);
    expect(await screen.findByText("AI steps: waiting for the Claude app")).toBeInTheDocument();
    expect(screen.queryByText(/local/i)).toBeNull();
  });

  it("a review's place in the Claude app's line is asked for that run and shown", async () => {
    const place = "Claude app: 3 requests ahead of this review's next step.";
    get.mockResolvedValue(answer({ place_words: place }));
    render(<ClaudeConnection runId="run-invented-1" isAdmin={false} />);
    expect(await screen.findByText(place)).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith("run-invented-1");
  });

  it("Connect Claude calls the server and shows its answer", async () => {
    get.mockResolvedValue(answer({}));
    connect.mockResolvedValue(answer({ state: "starting", words: "Claude is starting. This takes up to a few minutes." }));
    render(<ClaudeConnection />);
    fireEvent.click(await screen.findByRole("button", { name: "Connect Claude" }));
    await waitFor(() => expect(connect).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("Claude is starting. This takes up to a few minutes.")).toBeInTheDocument();
    expect(disconnect).not.toHaveBeenCalled();
  });

  it("Disconnect calls the server and shows its answer", async () => {
    get.mockResolvedValue(answer({ connected: true, state: "running", words: "Claude is connected." }));
    disconnect.mockResolvedValue(answer({}));
    render(<ClaudeConnection />);
    fireEvent.click(await screen.findByRole("button", { name: "Disconnect" }));
    await waitFor(() => expect(disconnect).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("Claude not connected")).toBeInTheDocument();
    expect(connect).not.toHaveBeenCalled();
  });

  it("a failed answer draws nothing, never an error wall", async () => {
    get.mockResolvedValue({ ok: false, disconnected: true, error: { code: "network", message: "Invented failure." } });
    const { container } = render(<ClaudeConnection />);
    await waitFor(() => expect(get).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("switched off: draws nothing (the review uses Claude the usual way)", async () => {
    get.mockResolvedValue(answer({ enabled: false, words: "Claude through this computer is switched off." }));
    const { container } = render(<ClaudeConnection />);
    await waitFor(() => expect(get).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("asks again every 15 seconds and stops asking once gone", async () => {
    vi.useFakeTimers();
    get.mockResolvedValue(answer({}));
    const { unmount } = render(<ClaudeConnection />);
    await act(async () => { await Promise.resolve(); });
    expect(get).toHaveBeenCalledTimes(1);
    await act(async () => { vi.advanceTimersByTime(POLL_MS); await Promise.resolve(); });
    expect(get).toHaveBeenCalledTimes(2);
    unmount();
    await act(async () => { vi.advanceTimersByTime(POLL_MS * 3); await Promise.resolve(); });
    expect(get).toHaveBeenCalledTimes(2);
  });

  it("uses the kit's parts only (no one-off style)", () => {
    const src = readFileSync(join(__dirname, "ClaudeConnection.tsx"), "utf8");
    expect(src).not.toMatch(/className=|<button\b|style=\{\{|rounded-full/);
  });
});
