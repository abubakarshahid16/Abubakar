/** H's review of the owner's real file (27 Nov 2026): Q3, a reply citing 0 sources offered to reject all 12; Q4, "Reply written" was ticked
 *  for a reply to an earlier wording. Invented values. */
import { describe, expect, it } from "vitest";

import { querySteps } from "./technicalQueryEngine";
import { citedSplit, noneConfirmed } from "./technicalQueryQuestion";

const src = (id: string, state = "proposed") => ({ id, evidence_state: state, supersession_state: "unknown", for_current_question: true });
const twelve = Array.from({ length: 12 }, (_, i) => src(`e${i}`));

describe("keep the cited, reject the others (Q3)", () => {
  it("rejects nothing when the reply cites no source", () => {
    expect(citedSplit(twelve, "[]")).toEqual({ keep: [], reject: [], ask: [], citesNone: true });
    expect(citedSplit(twelve, null)).toEqual({ keep: [], reject: [], ask: [], citesNone: true });
  });

  it("rejects nothing when the reply cites only sources of an earlier search", () => {
    const old = [...twelve, { ...src("old1"), for_current_question: false }];
    expect(citedSplit(old, JSON.stringify([{ evidence_id: "old1" }]))).toEqual({ keep: [], reject: [], ask: [], citesNone: true });
  });

  it("keeps the cited and rejects the others when the reply does cite this question's sources", () => {
    const asked = citedSplit(twelve, JSON.stringify([{ evidence_id: "e3", suggested: true }, { evidence_id: "e4" }]));
    expect([asked.ask.map((e) => e.id), asked.keep.map((e) => e.id), asked.reject.some((e) => e.id === "e3")]).toEqual([["e3"], ["e4"], false]); // a person answers it
    const earlier = twelve.map((e) => ({ ...e, for_current_question: false }));
    expect(citedSplit(earlier, JSON.stringify([{ evidence_id: "e3", suggested: true }])).ask.map((e) => e.id)).toEqual(["e3"]); // the wording changed since
    const split = citedSplit(twelve, JSON.stringify([{ evidence_id: "e3" }]));
    expect(split.citesNone).toBe(false);
    expect(split.keep.map((e) => e.id)).toEqual(["e3"]);
    expect(split.reject).toHaveLength(11);
  });
});

describe("the Reply written step (Q4)", () => {
  const base = { status: "awaiting_review", drafts: [{ citations_json: JSON.stringify([{ label: "S1", evidence_id: "e1" }]) }], evidence: twelve };
  it("is done only when the reply answers the current question", () => {
    expect(querySteps({ ...base, ready: { evidence: "ready", draft: "ready", draft_fresh: true } }, "Q?")[2].state).toBe("done");
    expect(querySteps({ ...base, ready: { evidence: "ready", draft: "ready", draft_fresh: false } }, "Q?")[2].state).toBe("stale");
    expect(querySteps({ ...base, drafts: [], ready: null }, "Q?")[2].state).toBe("todo");
  });
});

describe("approving a reply whose sources nobody confirmed", () => {
  const row = (id: string, supersession_state: string, evidence_state = "proposed") => ({ id, supersession_state, evidence_state }) as never;
  const cites = JSON.stringify([{ evidence_id: "a" }, { evidence_id: "b" }]);
  it("is refused before anything is saved, and one confirmed source is enough", () => {
    expect(noneConfirmed([row("a", "unknown"), row("b", "unknown"), row("c", "current")], cites)).toBe(true);
    expect(noneConfirmed([row("a", "unknown"), row("b", "current")], cites)).toBe(false);
    expect(noneConfirmed([row("a", "unknown"), row("b", "current", "rejected")], cites)).toBe(true);
    expect(noneConfirmed([row("a", "superseded")], cites)).toBe(false); // the server says why in its own words
    expect(noneConfirmed([], cites)).toBe(false);
    expect(noneConfirmed([row("a", "unknown")], "no json")).toBe(false);
  });
  it("a question closed because a reply existed elsewhere never shows a tick beside Approved (24 Dec 2026)", () => {
    const last = (resolution_reason: string | null) => querySteps({ status: "resolved", resolution_reason, drafts: [], evidence: [], ready: null }, "Q?")[3];
    expect(last("a reply is on record: invented log, 2026-03-04")).toEqual({ label: "Answered outside the app", state: "done" });
    expect(last("an approved COMPANY reply to this number is held in the library").label).toBe("Answered outside the app");
    expect(last("This e-mail brought several forms. Each has its own query now.").label).toBe("Closed without an approval here");
    expect(last("contractor or authorised internal confirmation")).toEqual({ label: "Approved", state: "done" });
  });
});
