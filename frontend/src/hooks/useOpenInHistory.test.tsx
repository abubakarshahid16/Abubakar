import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { useOpenInHistory } from "./useOpenInHistory";

beforeEach(() => window.history.replaceState({ __epcRoute: true }, "", "/"));

describe("useOpenInHistory", () => {
  it("Back closes the row, and the address and the page's own mark stay", async () => {
    const { result } = renderHook(() => useOpenInHistory("letters"));
    const entries = window.history.length;
    act(() => result.current[1]("a"));
    act(() => result.current[1]("b")); // another row: no entry of its own
    expect(window.history.length).toBe(entries + 1);
    expect(window.history.state).toMatchObject({ __epcRoute: true, openRow: { list: "letters", open: "b" } });
    window.history.back();
    await waitFor(() => expect(result.current[0]).toBeNull());
    expect(window.location.pathname).toBe("/");
  });
  it("after rows were opened and closed, one Back leaves the page", async () => {
    window.history.pushState({ __epcRoute: true }, "", "/before");
    window.history.pushState({ __epcRoute: true }, "", "/letters-page");
    const { result } = renderHook(() => useOpenInHistory("letters"));
    const entries = window.history.length;
    for (const id of ["a", "b", "c"]) { act(() => result.current[1](id)); act(() => result.current[1](null)); }
    expect(window.history.length).toBe(entries + 1);
    window.history.back();
    await waitFor(() => expect(window.location.pathname).toBe("/before"));
  });
  it("Forward opens the row again, and another list's entry is left alone", async () => {
    const { result } = renderHook(() => useOpenInHistory("letters"));
    act(() => result.current[1]("a"));
    window.history.back();
    await waitFor(() => expect(result.current[0]).toBeNull());
    window.history.forward();
    await waitFor(() => expect(result.current[0]).toBe("a"));
    window.history.replaceState({ openRow: { list: "documents", open: "x" } }, "");
    act(() => { window.dispatchEvent(new PopStateEvent("popstate")); });
    expect(result.current[0]).toBe("a");
  });
  it("a row the page was opened for makes no entry", () => {
    const { result } = renderHook(() => useOpenInHistory("letters"));
    const entries = window.history.length;
    act(() => result.current[1]("a", true));
    expect(window.history.length).toBe(entries);
  });
  it("a reload keeps the row open", () => {
    window.history.replaceState({ openRow: { list: "letters", open: "a" } }, "");
    expect(renderHook(() => useOpenInHistory("letters")).result.current[0]).toBe("a");
  });
});
