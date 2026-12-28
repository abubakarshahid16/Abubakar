/** What is kept of the last visit: only for the same sign-in. Invented values only. */
import { act, renderHook } from "@testing-library/react";
import { expect, it } from "vitest";

import { setCookieSession } from "../../api/core";
import { useLast } from "./lastFigures";

const open = () => renderHook(() => useLast<string | null>("k", null));

it("keeps what was read while the app was still learning who is signed in, and forgets it with the sign-in", () => {
  const first = open(); // drawn before the app knows
  act(() => setCookieSession(true));
  act(() => first.result.current[1]("figures"));
  first.unmount();
  expect(open().result.current).toEqual(["figures", expect.any(Function), true]);
  act(() => setCookieSession(false));
  expect(open().result.current[0]).toBeNull();
});
