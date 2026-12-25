import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { useFreshPages } from "./useFreshPages";

const load = vi.fn();
let now = "aaaaaaaaaaaa", hidden = false;
function Page({ out = false, holds = false }: { out?: boolean; holds?: boolean }) {
  const newer = useFreshPages(out, () => holds, load);
  return <>{out ? <main className="sign-in"><input aria-label="Email" /></main> : <input aria-label="Reply" />}{newer ? <p>newer</p> : null}</>;
}
const wait = () => act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
const look = async (away: boolean) => { hidden = away; await act(async () => { fireEvent(document, new Event("visibilitychange")); await vi.advanceTimersByTimeAsync(1); }); };

beforeEach(() => {
  vi.useFakeTimers(); load.mockReset(); now = "aaaaaaaaaaaa"; hidden = false;
  document.head.innerHTML = '<meta name="app-version" content="aaaaaaaaaaaa">';
  vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden);
  vi.spyOn(document, "visibilityState", "get").mockImplementation(() => (hidden ? "hidden" : "visible"));
  vi.stubGlobal("fetch", vi.fn(async () => new Response(now)));
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks(); document.head.innerHTML = ""; });

it("offers the new pages to a reader, and loads them once the tab is left", async () => {
  render(<Page />);
  await wait();
  expect(screen.queryByText("newer")).toBeNull();
  now = "bbbbbbbbbbbb";
  await wait();
  expect(screen.getByText("newer")).toBeInTheDocument();
  expect(load).not.toHaveBeenCalled();
  await look(true);
  expect(load).toHaveBeenCalledTimes(1);
});

it.each([["typed text", false], ["unsaved decisions", true]])("never loads by itself over %s", async (_, holds) => {
  render(<Page holds={holds} />);
  if (!holds) fireEvent.input(screen.getByLabelText("Reply"), { target: { value: "x" } });
  now = "bbbbbbbbbbbb";
  await wait();
  await look(true);
  expect(screen.getByText("newer")).toBeInTheDocument();
  expect(load).not.toHaveBeenCalled();
});

it("loads them on an untouched sign-in page, and right after signing in when the page was being filled in", async () => {
  now = "bbbbbbbbbbbb";
  const untouched = render(<Page out />);
  await wait();
  expect(load).toHaveBeenCalledTimes(1);
  untouched.unmount(); load.mockReset(); now = "aaaaaaaaaaaa";
  const page = render(<Page out />);
  fireEvent.input(screen.getByLabelText("Email"), { target: { value: "someone@example.com" } });
  now = "bbbbbbbbbbbb";
  await wait();
  expect(load).not.toHaveBeenCalled();
  page.rerender(<Page />);
  await wait();
  expect(load).toHaveBeenCalledTimes(1);
});

it.each(["", "<!doctype html>"])("believes only a version: %o changes nothing", async (said) => {
  now = said;
  render(<Page />);
  await wait();
  expect(screen.queryByText("newer")).toBeNull();
});
