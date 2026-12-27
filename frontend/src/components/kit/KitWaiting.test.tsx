import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { LONG_MS, LONG_WORDS, Waiting } from "./KitWaiting";

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

it("says what is coming, and keeps the shapes from a screen reader", () => {
  const { container } = render(<Waiting label="Loading your papers" rows={3} />);
  expect(screen.getByRole("status")).toHaveTextContent("Loading your papers…");
  expect(container.querySelector("[aria-hidden]")!.children).toHaveLength(3);
});

it("a long wait says that the app is busy, not before", () => {
  render(<Waiting label="Loading your papers" />);
  act(() => { vi.advanceTimersByTime(LONG_MS - 1); });
  expect(screen.getByRole("status")).not.toHaveTextContent(LONG_WORDS);
  act(() => { vi.advanceTimersByTime(1); });
  expect(screen.getByRole("status")).toHaveTextContent(LONG_WORDS);
});

it("a page that opened before leaves no timer behind", () => {
  render(<Waiting label="Loading" shape="page" />).unmount();
  expect(vi.getTimerCount()).toBe(0);
});
