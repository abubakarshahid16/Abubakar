import { afterEach, expect, it, vi } from "vitest";

import { READ_LIMIT_MS, request } from "./core";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

/** A server that never answers; the limit is passed by hand. */
function silentServer() {
  const over = new AbortController();
  const asked = vi.spyOn(AbortSignal, "timeout").mockReturnValue(over.signal);
  const fetched = vi.fn((_: string, init: RequestInit) => new Promise((_ok, no) => { init.signal?.addEventListener("abort", () => no(new DOMException("over", "TimeoutError"))); }));
  vi.stubGlobal("fetch", fetched);
  return { over, asked, fetched };
}

it("a read that is never answered ends with plain words, and does not say that the server is gone", async () => {
  const { over, asked } = silentServer();
  const answer = request("/documents");
  expect(asked).toHaveBeenCalledWith(READ_LIMIT_MS);
  over.abort();
  const got = await answer;
  expect(got).toMatchObject({ ok: false, disconnected: false });
  expect(!got.ok && got.error.message).toMatch(/busy/);
});

it("an answer that breaks off at the limit half way says the same", async () => {
  const { over } = silentServer();
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, status: 200, json: async () => { over.abort(); throw new DOMException("over", "TimeoutError"); } })));
  const got = await request("/documents");
  expect(!got.ok && got.error.message).toMatch(/busy/);
});

it("a change, or a read with the caller's own signal, is never cut off", async () => {
  const { asked, fetched } = silentServer();
  const own = new AbortController();
  void request("/documents", { method: "POST", body: "{}" });
  void request("/documents", { signal: own.signal });
  expect(asked).not.toHaveBeenCalled();
  expect(fetched.mock.calls.map(([, init]) => init.signal)).toEqual([undefined, own.signal]);
});
