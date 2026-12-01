/** The piece-by-piece SHA-256 gives the standard answers and Node's own, however the bytes are split. */
import { createHash } from "node:crypto";
import { describe, expect, it, vi } from "vitest";

import { Sha256, sha256OfBlob, sha256OfBytes, sha256OfFile, sha256OfFileAndParts } from "./sha256";

const node = (b: Uint8Array) => createHash("sha256").update(b).digest("hex");
const text = (s: string) => new TextEncoder().encode(s);

describe("Sha256", () => {
  it("gives the standard test values", () => {
    expect(new Sha256().hex()).toBe("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
    expect(new Sha256().update(text("abc")).hex()).toBe(
      "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    expect(new Sha256().update(text("abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq")).hex()).toBe(
      "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1");
  });

  it("matches Node's hash for every length around a block edge, split anywhere", () => {
    for (const length of [55, 56, 57, 63, 64, 65, 119, 120, 121, 1000, 4097]) {
      const bytes = new Uint8Array(length).map((_, i) => (i * 31 + length) & 0xff);
      for (const cut of [0, 1, 7, 63, 64, Math.floor(length / 2), length]) {
        const h = new Sha256().update(bytes.subarray(0, cut)).update(bytes.subarray(cut));
        expect(h.hex(), `length ${length}, cut ${cut}`).toBe(node(bytes));
      }
    }
  });

  it("hashes a file one slice at a time and reports how far it got", async () => {
    const bytes = new Uint8Array(300_001).map((_, i) => (i * 7) & 0xff);
    const seen: number[] = [];
    const file = new Blob([bytes]);
    expect(await sha256OfFile(file, 65_536, (d) => seen.push(d))).toBe(node(bytes));
    expect(seen.at(-1)).toBe(bytes.length);
    expect(await sha256OfBlob(file.slice(10, 20))).toBe(node(bytes.subarray(10, 20)));
    expect(await sha256OfFile(file, 65_536, undefined, () => true)).toBeNull();
  });

  it("reads a file once for the whole check code and each part's", async () => {
    const bytes = new Uint8Array(200_003).map((_, i) => (i * 13) & 0xff);
    const got = await sha256OfFileAndParts(new Blob([bytes]), 65_536);
    expect(got?.whole).toBe(node(bytes));
    expect(got?.parts).toEqual([0, 1, 2, 3].map((n) => node(bytes.subarray(n * 65_536, (n + 1) * 65_536))));
  });

  it("uses the browser's own hash on a secure page and the plain one otherwise, with the same answer", async () => {
    const bytes = text("invented part");
    const digest = vi.spyOn(globalThis.crypto.subtle, "digest");
    vi.stubGlobal("isSecureContext", true);
    expect(await sha256OfBytes(bytes)).toBe(node(bytes));
    expect(digest).toHaveBeenCalledTimes(1);
    vi.stubGlobal("isSecureContext", false);
    expect(await sha256OfBytes(bytes)).toBe(node(bytes));
    expect(digest).toHaveBeenCalledTimes(1);
    vi.unstubAllGlobals();
    digest.mockRestore();
  });
});
