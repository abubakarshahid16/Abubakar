/** The query's ask as one readable list, and honest marks instead of gates (owner, 26 Nov 2026). Invented queries only. */
import { describe, expect, it } from "vitest";
import { draftAuthor, draftEngine, querySteps } from "./technicalQueryEngine";

import { decisionFor as decisionOf, pageHeaderSplit, problemChips, readyLine as readyOf, staleSources as staleOf } from "./technicalQueryQuestion";
import { LIST_FOUND, QUESTION_KEY_WORDS_MAX, boldSplit, plainMark, citedSplit, plainStatus, queryHeadline, sharedSource, slugWords, honestMarks, notInText, readableLines, readyLine, staleSources, startingText, withRequest } from "./technicalQueryQuestion";

const found = (n: number) => Array.from({ length: n }, (_, i) => ({ question: `Invented request ${i + 1}`, filename: "Invented form.pdf", page: 1 }));

describe("what the contractor is asking", () => {
  it("starts as a lead-in from the subject and the found requests, numbered, each with its file and page", () => {
    const text = startingText({ subject: "Fw: RE: Invented tie-in details", proposed_questions: found(3) });
    expect(text).toBe("About Invented tie-in details, the contractor asks for the following:\n1. Invented request 1\n2. Invented request 2\n3. Invented request 3");
    const lines = readableLines(text, found(3));
    expect(lines[0]).toMatchObject({ kind: "lead" });
    expect(lines[2]).toEqual({ kind: "item", n: 2, text: "Invented request 2", source: "Invented form.pdf, page 1" });
  });
  it("uses the email's own question as the lead-in when there is one, and the confirmed wording when confirmed", () => {
    expect(startingText({ extracted_question_main: "Please confirm the invented items below.", proposed_questions: found(1) })).toBe("Please confirm the invented items below.\n1. Invented request 1");
    expect(startingText({ confirmed_question: "Invented confirmed.", proposed_questions: found(2) })).toBe("Invented confirmed.");
  });
  it("with nothing found on the form, the form's own question section is the ask", () => {
    expect(startingText({ proposed_question: " The form's invented question. ", proposed_questions: [] })).toBe("The form's invented question.");
  });
  it("only the first LIST_FOUND go in; the rest are counted as possibly missed requests, and one can be added as the next number", () => {
    const all = found(LIST_FOUND + 2);
    const text = startingText({ subject: "Invented", proposed_questions: all });
    expect(notInText(text, all)).toHaveLength(2);
    expect(honestMarks({ proposed_questions: all, evidence: [{ evidence_state: "proposed", match_count: 3, match_terms: 4 }] }, text).question[0]).toMatch(/^2 more lines were found on the form/);
    expect(withRequest(text, "Invented request 7").split("\n").at(-1)).toBe(`${LIST_FOUND + 1}. Invented request 7`);
  });
});

describe("honest marks", () => {
  it("says when no source was found, when the sources are weak, and when a cited book is not held; never while still searching", () => {
    expect(honestMarks({ evidence: [] }, "").evidence).toEqual(["No source found for this question yet. The reply has nothing to rest on."]);
    expect(honestMarks({ evidence: [], evidence_job: { state: "running" } }, "").evidence).toEqual([]);
    expect(honestMarks({ evidence: [{ evidence_state: "proposed", match_count: 1, match_terms: 5 }] }, "").evidence[0]).toBe("The sources have few words in common with the question. Read them before you rely on the reply."); // plain words (owner, 27 Nov 2026)
    expect(honestMarks({ evidence: [{ evidence_state: "proposed", match_count: 4, match_terms: 5 }] }, "").evidence).toEqual([]);
    const cited = honestMarks({ evidence: [{ evidence_state: "proposed", match_count: 4, match_terms: 5 }], evidence_coverage: { cited_first: ["Schedule F clause 1.1: not held among the contracts you may read", "Schedule B clause 2.1: found on page 3"] } }, "");
    expect(cited.evidence).toEqual(["The form cites schedule F clause 1.1: not held among the contracts you may read."]);
  });
  it("sources searched for a whole mail (more key words than any question holds) are said to be for the mail, not weak", () => {
    const stale = { evidence: [{ evidence_state: "proposed", match_count: 15, match_terms: QUESTION_KEY_WORDS_MAX + 190 }] };
    expect(staleSources(stale)).toBe(true);
    expect(honestMarks(stale, "").evidence).toEqual(["These sources were found for the whole email, not for this question. Press Find the sources again."]);
  });
  it("a form's own list marker is not shown as part of the request", () => {
    const f = [{ question: "- Invented line list", filename: "f.pdf", page: 2 }];
    expect(readableLines("Lead.\n1. - Invented line list", f)[1]).toEqual({ kind: "item", n: 1, text: "Invented line list", source: "f.pdf, page 2" });
  });
});

describe("where the sources and the draft stand (builder A's ready)", () => {
  const base = { evidence: "ready" as const, evidence_fresh: true, draft: "ready" as const, draft_fresh: true };
  it("says what is under way, what failed, and why no draft was written; nothing when all is ready", () => {
    expect(readyLine({ ...base, evidence: "refreshing" })).toBe("Finding the sources for this question. The reply follows.");
    expect(readyLine({ ...base, draft: "refreshing" })).toBe("Writing the reply from the sources found.");
    expect(readyLine({ ...base, draft: "not_written", draft_note: "no passage found in the contract documents you may read" })).toBe("No reply was written: no passage found in the contract documents you may read.");
    expect(readyLine({ ...base, draft_fresh: false })).toBe("The reply answers an earlier wording of the question.");
    expect(readyLine(base)).toBeNull();
    expect(readyLine(null)).toBeNull();
  });
  it("says who wrote the draft and whether it used paid credit, naming the model the run recorded", () => {
    expect(draftAuthor({ system: true, model: "invented-small:9b" })).toBe("Written by the AI on this computer (earlier version, invented-small:9b).");
    expect(draftAuthor({ system: true, model: null })).toBe("Written by an AI (model not recorded).");
    expect(draftAuthor({ system: true, model: "claude-invented" })).toBe("Written by Claude (claude-invented) through the Claude API.");
    expect(draftAuthor({ system: false, model: null })).toBe("Written by an engineer.");
    expect(draftAuthor({ model: "x" })).toBeNull(); // an older draft with no origin recorded: nothing claimed
  });
  it("the engineer's saved wording comes before the proposal", () => {
    expect(startingText({ edited_question: "Invented edit.", proposed_questions: [{ question: "Invented request", filename: "f.pdf", page: 1 }] })).toBe("Invented edit.");
  });
});

describe("the server's composed ask (builder A: the one home)", () => {
  it("is shown exactly, whatever the page's own rule would compose", () => {
    const text = "About Invented, the contractor asks for the following:\n1. a\n2. b\n3. c\n4. d\n5. e\n6. f\n7. g\n8. h";
    expect(startingText({ ready: { question: text }, proposed_questions: [{ question: "zzz", filename: null, page: null }] })).toBe(text);
  });
});

describe("only the current wording's sources count", () => {
  it("sources found for an earlier wording never make the 'whole mail' or 'weak' marks", () => {
    const q = { evidence: [
      { evidence_state: "proposed", match_count: 4, match_terms: 5, for_current_question: true },
      { evidence_state: "proposed", match_count: 9, match_terms: QUESTION_KEY_WORDS_MAX + 100, for_current_question: false },
    ] };
    expect(staleSources(q)).toBe(false);
    expect(honestMarks(q, "").evidence).toEqual([]);
  });
});

describe("keep the cited, reject the others", () => {
  it("touches only the current wording's undecided sources: never an earlier wording's, never a flagged or decided one", () => {
    const rows = [
      { id: "c1", evidence_state: "proposed", supersession_state: "current", for_current_question: true },
      { id: "o1", evidence_state: "proposed", supersession_state: "current", for_current_question: true },
      { id: "old", evidence_state: "proposed", supersession_state: "current", for_current_question: false },
      { id: "flag", evidence_state: "needs_review", supersession_state: "current", for_current_question: true },
      { id: "done", evidence_state: "rejected", supersession_state: "current", for_current_question: true },
    ];
    const split = citedSplit(rows, JSON.stringify([{ evidence_id: "c1" }, { evidence_id: "flag" }]));
    expect(split.keep.map((e) => e.id)).toEqual(["c1"]);
    expect(split.reject.map((e) => e.id)).toEqual(["o1"]);
    expect(citedSplit(rows, "not json").keep).toEqual([]); // unreadable citations: nothing is kept by guess
  });
});

describe("read in ten seconds (owner, 26 Nov 2026 22:41)", () => {
  it("one sentence: who asks, how many items, about what", () => {
    const ask = "About X, the contractor asks for the following:\n1. a\n2. b\n3. c";
    expect(queryHeadline({ subject: "Fw: Invented tie-in details-Clarification" }, ask)).toBe("The contractor asks for 3 items about Invented tie-in details.");
    expect(queryHeadline({ contractor_name: "Invented Builders", title_short: "Invented valve" }, "What is the rating?")).toBe("Invented Builders asks one question about Invented valve.");
  });
  it("a mail-subject slug reads as words (owner, 17 Dec 2026); anything else is left as written", () => {
    expect(queryHeadline({ subject: "XYZ-Pit-Depth-ABC-Yard" }, "What is the depth?")).toBe("The contractor asks one question about XYZ pit depth ABC yard.");
    expect(slugWords("HVAC-Room-Height-GIS-Substation")).toBe("HVAC room height GIS substation");
    expect(slugWords("Invented-Pump-Room")).toBe("Invented pump room");
    expect(slugWords("Pump-P101A-Seal")).toBe("Pump P101A seal");
    // codes, tags, standard numbers and dates keep their hyphens (review B of #2310)
    expect(slugWords("Pump-P-101A-Seal")).toBe("Pump P-101A seal");
    expect(slugWords("Valve-TQ-90012-Rating")).toBe("Valve TQ-90012 rating");
    for (const code of ["P-101", "TQ-90012", "ISO-9001", "SAES-A-007", "2024-12-17", "ABC-XYZ"]) expect(slugWords(code)).toBe(code);
    expect(queryHeadline({ subject: "Fw: P-101" }, "What is the rating?")).toBe("The contractor asks one question about P-101.");
    expect(slugWords("Invented tie-in details")).toBe("Invented tie-in details");
    expect(slugWords("invented-pump-room")).toBe("invented-pump-room");
    expect(slugWords("Invented")).toBe("Invented");
  });
  it("the status in everyday words; a priority only when it is not normal", () => {
    expect(plainStatus("drafting", "normal")).toBe("In progress");
    // stored as drafting, nothing queued or running, the reply is there: the server's flag makes it a person's turn
    expect(plainStatus("drafting", "normal", true)).toBe("Needs a person");
    expect(plainStatus("drafting", "high", true)).toBe("Needs a person · high priority");
    expect(plainStatus("drafting", "normal", false)).toBe("In progress");
    expect(plainStatus("awaiting_review", "normal", true)).toBe("An engineer must check it");
    expect(plainStatus("awaiting_review", "high")).toBe("An engineer must check it · high priority");
  });
  it("four steps, each with its own state", () => {
    const cited = JSON.stringify([{ label: "S1", evidence_id: "e1" }]);
    const steps = querySteps({ status: "awaiting_review", drafts: [{ citations_json: cited }], evidence: [{ for_current_question: true }], ready: { evidence: "ready", draft: "ready" } }, "x");
    expect(steps.map((s) => `${s.label}:${s.state}`)).toEqual(["Question found:done", "Sources found:done", "Reply written:done", "Approved:todo"]);
    // a reply that cites no source is never a plain tick (F's walk, 27 Nov 2026)
    expect(querySteps({ status: "awaiting_review", drafts: [{ citations_json: "[]" }], ready: { evidence: "ready", draft: "ready" } }, "x")[2])
      .toEqual({ label: "Reply written: uses no source yet", state: "warn" });
    expect(querySteps({ status: "drafting", ready: { evidence: "refreshing", draft: "none" } }, "x")[1].state).toBe("working");
  });
  it("the source is said once when every request shares it", () => {
    const one = [{ kind: "item" as const, n: 1, text: "a", source: "f.pdf, page 1" }, { kind: "item" as const, n: 2, text: "b", source: "f.pdf, page 1" }];
    expect(sharedSource(one)).toBe("f.pdf, page 1");
    expect(sharedSource([one[0], { ...one[1], source: "g.pdf, page 2" }])).toBeNull();
  });
  it("the asked phrase in bold: up to a colon, a near comma, or seven words", () => {
    expect(boldSplit("Matching line list: for the invented system")).toEqual(["Matching line list:", " for the invented system"]);
    expect(boldSplit("Piping class information for metallurgy details")).toEqual(["Piping class information for metallurgy details", ""]);
    expect(boldSplit("In order to implement the invented design note the contractor requires detailed information on the tie-in")[0]).toBe("In order to implement the invented design");
  });
});

describe("the server's marks in everyday words", () => {
  it("says 'the AI on this computer' and 'sources'", () => {
    expect(plainMark("The AI wrote this reply from the sources it found. Nobody has kept them yet.")).toBe("The AI wrote this reply from the sources it found. Nobody has kept them yet.");
  });

  it("keeps a request that wraps onto the next line in its item, never as a line above the list (the owner's regression query, 27 Nov 2026)", () => {
    const text = "Please confirm the following invented points:\n\n1. first invented point\n2. second invented point\n3. as-built invented drawings before Mechanical\nCompletion?\n\nRegards";
    const lines = readableLines(text, []);
    expect(lines.filter((l) => l.kind === "lead").map((l) => l.text)).toEqual(["Please confirm the following invented points:", "Regards"]);
    expect(lines.find((l) => l.n === 3)?.text).toBe("as-built invented drawings before Mechanical Completion?");
  });
});

describe("a question cut for its length (builder H's table, 5)", () => {
  it("shows the old cut mark as the plain sentence the server now writes", () => {
    // the word before an old mark was cut mid-word ("pu"): it goes with the mark; a word that ended a sentence stays
    const lines = readableLines("The contractor asks about the invented pu [cut here: the rest of the section is in the attachment text]", []);
    expect(lines.map((l) => l.text)).toEqual(["The contractor asks about the invented\u2026 The rest of the question is in the email files."]);
    expect(readableLines("It is the invented pump. [cut here: the rest of the section is in the attachment text]", [])[0].text)
      .toBe("It is the invented pump.\u2026 The rest of the question is in the email files.");
  });
});

describe("A's own walk of the Queries page (27 Nov 2026)", () => {
  it("never says 'No query number' under a number the subject shows", () => {
    const shown = problemChips({ needs_person: 1, ref_type: null, contractor_name: "X", subject: "CFC-00012 - Invented pump clarification" });
    expect(shown.map((c) => c.words)).toEqual(["Query number not confirmed"]);
    expect(shown[0].why).toBe("The subject has a number, but not a full TQ, CFC or IQ number. Check which query this is.");
    expect(problemChips({ needs_person: 1, ref_type: null, contractor_name: "X", subject: "Invented pump clarification" }).map((c) => c.words))
      .toEqual(["No query number"]);
  });

  it("knows an IQ number as a query number too (IQ is the third kind)", () => {
    for (const subject of ["IQ-00031 - Invented clarification", "IQ-A-7 Invented clarification"]) {
      expect(problemChips({ needs_person: 1, ref_type: null, contractor_name: "X", subject }).map((c) => c.words))
        .toEqual(["Query number not confirmed"]);
    }
  });

  it("shows a source's page header apart, keeping every word in order", () => {
    const text = "ABC-123 SCHEDULE X - INVENTED SPECIFICATION Page 7 of 84 Rev 06 CONTRACTOR shall keep the invented record.";
    const split = pageHeaderSplit(text)!;
    expect(split).toEqual({ header: "ABC-123 SCHEDULE X - INVENTED SPECIFICATION Page 7 of 84 Rev 06", body: "CONTRACTOR shall keep the invented record." });
    expect(`${split.header} ${split.body}`).toBe(text);
    expect(pageHeaderSplit("CONTRACTOR shall keep the invented record.")).toBeNull();
    expect(pageHeaderSplit(`${"word ".repeat(30)}Page 2 of 9 the rest`)).toBeNull(); // a long lead is not a header
  });
});

describe("sources found for a longer text than the question (lead-5's 1f, 27 Nov 2026)", () => {
  const source = (terms: number) => ({ for_current_question: true, match_terms: terms, match_count: 10 });
  it("never says 'found for the whole email' when the question itself holds that many key words", () => {
    // measured on a copy of live: all 7 such banners were false, the composed question held more than 60 key words itself
    expect(staleOf({ evidence: [source(80)], ready: { question_terms: 80 } } as never)).toBe(false);
    expect(staleOf({ evidence: [source(300)], ready: { question_terms: 80 } } as never)).toBe(true); // a whole mail's words
    expect(staleOf({ evidence: [source(80)] } as never)).toBe(true); // an older server: the fixed bound, as before
  });
});

describe("an old reply after a stopped rewrite (A's scope of fault 2, 27 Nov 2026)", () => {
  it("says a new reply was not written and the one below is older", () => {
    const note = "no source answers the question closely enough. Keep a source by hand, then press Write the reply again (under Redo)";
    expect(readyOf({ evidence: "ready", draft: "ready", draft_fresh: true, draft_old: true, draft_note: note } as never))
      .toBe(`A new reply was not written: ${note}. The reply below is an older one.`);
    expect(readyOf({ evidence: "ready", draft: "ready", draft_fresh: true, draft_old: false } as never)).toBeNull();
  });
});

describe("an old reply is never offered for approval (H's read of #2020)", () => {
  it("offers no Approve for an old reply, even awaiting review", () => {
    const q = { status: "awaiting_review", can_review: true, drafts: [{}] };
    expect(decisionOf(q).kind).toBe("decide");
    expect(decisionOf({ ...q, ready: { draft_old: true } }).kind).toBe("none");
  });
});

describe("the reply step and who wrote the reply (owner's second reviewer, 1 Dec 2026)", () => {
  it("never ticks Reply written when the only reply is an old one whose rewrite was stopped", () => {
    const cited = JSON.stringify([{ evidence_id: "e1" }]);
    const step = querySteps({ status: "drafting", drafts: [{ citations_json: cited }], evidence: [{ for_current_question: true }],
      ready: { evidence: "ready", draft: "ready", draft_fresh: true, draft_old: true } }, "x")[2];
    expect(step.state).not.toBe("done");
    expect(step.label).toBe("Reply written: only an old reply, not the one to send");
    const fresh = querySteps({ status: "awaiting_review", drafts: [{ citations_json: cited }], evidence: [{ for_current_question: true }],
      ready: { evidence: "ready", draft: "ready", draft_fresh: true, draft_old: false } }, "x")[2];
    expect(fresh).toEqual({ label: "Reply written", state: "done" });
  });

  it("says plainly whether Claude (through the app or the API), the local model or an engineer wrote it, with the model the run recorded", () => {
    // owner, 16 Dec 2026: every answer shows WHICH MODEL generated it, from the run record (the draft's stored model), never a setting
    expect(draftEngine({ system: true, model: "claude (through MCP) invented-model" })).toBe("Written by Claude (invented-model) through the Claude app.");
    expect(draftEngine({ system: true, model: "claude (through MCP)" })).toBe("Written by Claude (model not recorded) through the Claude app.");
    expect(draftEngine({ system: true, model: "claude-invented-5" })).toBe("Written by Claude (claude-invented-5) through the Claude API.");
    expect(draftEngine({ system: true, model: "invented-small:9b" })).toBe("Written by the AI on this computer (earlier version, invented-small:9b).");
    expect(draftEngine({ system: false, model: null })).toBe("Written by an engineer.");
    expect(draftEngine({ system: true, model: null })).toBe("Written by an AI (model not recorded).");  // never a guess from the settings
    expect(draftAuthor({ system: true, model: "claude (through MCP) invented-model" })).toMatch(/through the Claude app\.$/);
  });
});

describe("approvalHold (8 Dec 2026)", () => {
  it("reads the server's hold first, then the marks that always hold; nothing else holds", async () => {
    const { approvalHold } = await import("./technicalQueryQuestion");
    expect(approvalHold({ approval_hold: "Invented hold.", marks: [] })).toBe("Invented hold.");
    expect(approvalHold({ marks: ["A quote in this reply is not in its source."] })).toContain("A quote is not in its source");
    expect(approvalHold({ marks: ["Quote check: 2 points in this reply, 3 quotes: 1 found in its source, 2 not found."] })).toContain("A quote");
    expect(approvalHold({ marks: ["This reply speaks as “I”, not as COMPANY."] })).toContain("not COMPANY");
    expect(approvalHold({ marks: ["Quote check: 1 point, 1 quote: 1 found, 0 not found."] })).toBeNull();
    expect(approvalHold({ marks: ["The reply ends mid-sentence. Finish it yourself, then approve."] })).toBeNull();
    expect(approvalHold(null)).toBeNull();
    for (const text of [approvalHold({ marks: ["A quote in this reply is not in its source."] }), approvalHold({ marks: ["This reply speaks as \u201cI\u201d, not as COMPANY."] })]) expect((text ?? "").split(/\s+/).length).toBeLessThanOrEqual(15);
  });
});
