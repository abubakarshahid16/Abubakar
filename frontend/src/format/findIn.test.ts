import { describe, expect, it } from "vitest";
import { findIn } from "./findIn";

const rows = ["CFC-00133 cfc 133 Width of the walkway", "CFC-00134 cfc 134 Access to the tank roof", "TQ-00013 tq 13 Colour of the pipe"];
const found = (typed: string) => findIn(rows, typed, (r) => r).map((r) => r.slice(0, 9));

describe("findIn", () => {
  it("nothing typed leaves the list as it is", () => expect(found("  ")).toHaveLength(3));
  it("needs every word, in any order and any case", () => {
    expect(found("ROOF access")).toEqual(["CFC-00134"]);
    expect(found("roof walkway")).toEqual([]);
  });
  it.each(["acess", "accesss", "axcess", "accses"])("forgives one slip: %s", (typed) => expect(found(typed)).toEqual(["CFC-00134"]));
  it("does not forgive two slips or a slip in a short word", () => {
    expect(found("acesx")).toEqual([]);
    expect(found("tnk")).toEqual([]);
  });
  it("a slip is forgiven only where nothing has the words as typed", () => expect(findIn(["pipe rack", "pipes yard"], "pipe", (r) => r)).toHaveLength(2));
  it.each(["CFC-7", "cfc 7", "cfc7", "CFC-00007", "7"])("a number is the whole number: %s", (typed) => {
    const many = ["CFC-00017", "CFC-00070", "CFC-00007", "CFC-00071", "CFC-00133"], find = (rows: string[]) => findIn(rows, typed, (r) => r);
    expect(find(many)).toEqual(["CFC-00007"]);
    expect(find(many.filter((r) => r !== "CFC-00007"))).toEqual([]);
  });
  it("finds a letter by its whole reference or its own number", () => {
    const refs = ["99001-ABCDE-XYZ-L-00019 L-19", "99001-ABCDE-XYZ-L-00190 L-190"];
    for (const typed of ["99001-abcde-xyz-l-19", "L-19", "l 19", "99001-ABCDE-XYZ-L-00019"]) expect(findIn(refs, typed, (r) => r)).toEqual([refs[0]]);
  });
  it("a number is never forgiven a slip", () => {
    expect(found("133")).toEqual(["CFC-00133"]);
    expect(found("cfc 135")).toEqual([]);
    expect(found("acess 133")).toEqual([]);
  });
});
