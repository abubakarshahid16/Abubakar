import { useCallback, useState } from "react";

import { isSignedIn, signInCount } from "../../api/core";

/** THE FIGURES OF THE LAST VISIT TO THE PAGE, shown at once while they are read again (28 Dec 2026: every way back to the Dashboard began
 *  empty). In this tab's memory only, never stored; only for the sign-in they were read under, and for half an hour. */
const FRESH = 30 * 60_000;
const held = new Map<string, { value: unknown; signIn: number; at: number }>();

function lastOf<T>(key: string, signIn: number): T | undefined {
  const kept = held.get(key);
  if (!kept) return undefined;
  if (kept.signIn === signIn && Date.now() - kept.at < FRESH) return kept.value as T;
  held.delete(key);
  return undefined;
}

/** State that begins with what this reader last saw here. */
export function useLast<T>(key: string, empty: T): [T, (next: T) => void, /** It began with something. */ boolean] {
  // the sign-in of the moment the page opened: an answer that comes after a sign-out never reaches the next person
  const [signIn] = useState(signInCount);
  const [first] = useState(() => lastOf<T>(key, signIn));
  const [value, setValue] = useState<T>(first === undefined ? empty : first);
  const set = useCallback((next: T) => {
    const now = signInCount();
    // a page opened by its address is drawn a moment before the app knows that its reader is signed in: 0 becomes 1, the reader is the same
    const same = signIn === now || (signIn === 0 && now === 1 && isSignedIn());
    if (same && (next === null || next === undefined)) held.delete(key); // what can no longer be read is not shown from memory either
    else if (same) held.set(key, { value: next, signIn: now, at: Date.now() });
    setValue(next);
  }, [key, signIn]);
  return [value, set, first !== undefined];
}

export const forgetLast = () => held.clear();
