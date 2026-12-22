import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { askAgain } from "./askAgain";

describe("askAgain", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  it("never asks again while an answer is still on its way", async () => {
    let answer: (v?: unknown) => void = () => undefined;
    const ask = vi.fn(() => new Promise((resolve) => { answer = resolve; }));
    const stop = askAgain(ask, 2000, true);
    await vi.advanceTimersByTimeAsync(30000);
    expect(ask).toHaveBeenCalledTimes(1);
    answer();
    await vi.advanceTimersByTimeAsync(2000);
    expect(ask).toHaveBeenCalledTimes(2);
    stop();
  });

  it("asks again after an answer that never comes", async () => {
    const ask = vi.fn(() => new Promise(() => undefined));
    const stop = askAgain(ask, 1000, true);
    await vi.advanceTimersByTimeAsync(59000);
    expect(ask).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(2500);
    expect(ask).toHaveBeenCalledTimes(2);
    stop();
  });

  it("goes on after a failed answer, and stops when told", async () => {
    const ask = vi.fn(() => Promise.reject(new Error("invented")));
    const stop = askAgain(ask, 1000);
    expect(ask).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(2100);
    expect(ask).toHaveBeenCalledTimes(2);
    stop();
    await vi.advanceTimersByTimeAsync(5000);
    expect(ask).toHaveBeenCalledTimes(2);
  });
});
