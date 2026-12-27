import { expect, it } from "vitest";

import { plainWarning } from "./MetricWarning";

it("says of a file without searchable words what it is, without the app's inner words", () => {
  const said = plainWarning("lid.pdf finished processing but search can see none of it. all 1 chunks were excluded from search (most common rule: content_quality_gate); see /excluded");
  expect(said).toBe("lid.pdf was read, but search cannot find it: its text was left out of search; the file itself can be opened");
  expect(plainWarning("lid.pdf finished processing but search can see none of it. the document produced no chunks at all")).toBe("lid.pdf was read, but search cannot find it: no text was found in it");
});
