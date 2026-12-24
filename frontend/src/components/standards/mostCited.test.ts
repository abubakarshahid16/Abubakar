import { expect, it } from "vitest";

import type { MissingStandard } from "../../types/api";
import { mostCited } from "./MissingStandards";

const row = (identifier: string, citations: number, status = "MISSING_LOCALLY") =>
  ({ identifier, status, cited_by: Array.from({ length: citations }, (_, i) => `p${i}`) }) as unknown as MissingStandard;

it("puts the standard most papers cite first, and those already asked for after the others", () => {
  const got = mostCited([row("API 2", 1), row("API 9", 7, "REQUESTED"), row("API 1", 1), row("ISO 5", 4)]);
  expect(got.map((r) => r.identifier)).toEqual(["ISO 5", "API 1", "API 2", "API 9"]);
});
