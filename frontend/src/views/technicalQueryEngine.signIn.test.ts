import { describe, expect, it } from "vitest";
import { signInNote } from "./technicalQueryEngine";

describe("signInNote", () => {
  it("speaks only in the last week and after the end", () => {
    expect(signInNote(null, "2030-02-01")).toBeNull();
    expect(signInNote("2030-02-20", "2030-02-01")).toBeNull();
    expect(signInNote("2030-02-08", "2030-02-01")).toContain("ends by 8 February");
    expect(signInNote("signed out", "2030-02-01")).toContain("not signed in");
    expect(signInNote("2030-01-31", "2030-02-01")).toContain("has ended");
  });
});
