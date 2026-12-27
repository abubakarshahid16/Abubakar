import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { useFreshPages } from "./useFreshPages";

const load = vi.fn();
let now = "aaaaaaaaaaaa", hidden = false;
type Hot = Parameters<typeof useFreshPages>[3];
function Page({ out = false, holds = false, hot }: { out?: boolean; holds?: boolean; hot?: Hot }) {
  const newer = useFreshPages(out, () => holds, load, hot);
  return <>{out ? <main className="sign-in"><input aria-label="Email" /></main> : <><input aria-label="Reply" /><button>Ask</button><a href="/api/letters/checks.docx" onClick={(e) => e.preventDefault()}>All checks</a><nav id="sidebar-nav"><button>Chat</button></nav></>}{newer ? <p>newer</p> : null}</>;
}
const wait = () => act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
const look = async (away: boolean) => { hidden = away; await act(async () => { fireEvent(document, new Event("visibilitychange")); await vi.advanceTimersByTimeAsync(1); }); };

beforeEach(() => {
  vi.useFakeTimers(); load.mockReset(); window.sessionStorage.clear(); now = "aaaaaaaaaaaa"; hidden = false;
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

it.each(["Ask", "All checks"])("a press on %s may have begun something, a turn of the page has not", async (what) => {
  const asked = render(<Page />);
  fireEvent.click(screen.getByText(what));
  now = "bbbbbbbbbbbb";
  await wait(); await look(true);
  expect(load).not.toHaveBeenCalled();
  asked.unmount(); await look(false);
  render(<Page />);
  fireEvent.click(screen.getByRole("button", { name: "Chat" }));
  await wait(); await look(true);
  expect(load).toHaveBeenCalledTimes(1);
});

it("tries each version once: when loading does not bring it, nothing goes round in circles", async () => {
  now = "bbbbbbbbbbbb";
  render(<Page out />).unmount();
  const first = render(<Page out />);
  await wait(); first.unmount();
  render(<Page out />);
  await wait();
  expect(load).toHaveBeenCalledTimes(1);
  expect(screen.getByText("newer")).toBeInTheDocument();
});

it("loads them on an untouched sign-in page, and right after signing in when the page was being filled in", async () => {
  now = "bbbbbbbbbbbb";
  const untouched = render(<Page out />);
  await wait();
  expect(load).toHaveBeenCalledTimes(1);
  untouched.unmount(); load.mockReset(); window.sessionStorage.clear(); now = "aaaaaaaaaaaa";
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

it.each(["vite:beforeUpdate", "vite:beforeFullReload"])("begun work holds back %s, a reader gets it at once", async (event) => {
  const asked = new Map<string, () => unknown>();
  const hot = { on: (what: string, then: () => unknown) => { asked.set(what, then); }, off: (what: string) => { asked.delete(what); } } as unknown as Hot;
  const page = render(<Page hot={hot} />), said = vi.fn();
  const change = async () => { said.mockReset(); void Promise.resolve(asked.get(event)?.()).then(said); await act(async () => { await vi.advanceTimersByTimeAsync(5000); }); };
  expect(asked.has(event)).toBe(true);
  await change();
  expect(said).toHaveBeenCalled();
  fireEvent.input(screen.getByLabelText("Reply"), { target: { value: "x" } });
  await change();
  expect(said).not.toHaveBeenCalled();
  page.unmount();
  expect(asked.size).toBe(0);
});
