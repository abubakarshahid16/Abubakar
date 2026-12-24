import { expect, it } from "vitest";

import { withStep } from "./useAssistantThread";

const step = (label: string) => ({ label, count: null, done: false });
it("tells a counted step again in its own line, so Stop stays in sight", () => {
  const steps = ["Reading", "Opening papers (1 look-up)", "Opening papers (2 look-ups)", "Opening papers (12 look-ups)", "Checking"].reduce(withStep2, []);
  expect(steps.map((s) => [s.label, s.done])).toEqual([["Reading", true], ["Opening papers (12 look-ups)", true], ["Checking", false]]);
});
const withStep2 = (all: ReturnType<typeof step>[], label: string) => withStep(all, step(label)) as ReturnType<typeof step>[];
