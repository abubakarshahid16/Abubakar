import { describe, expect, it } from "vitest";
import { editOf, isTyped, replyOf, takenIn } from "./technicalQueryEdit";

const REPLY = "COMPANY accepts the lid.\n\nNotes for the engineer (not sent)\n- Check the size.\n- Check the cost.";

describe("the letter and the notes in two boxes", () => {
  it("gives the reply back as it was", () => {
    expect(editOf({ id: "d1", answer: REPLY })).toMatchObject({ letter: "COMPANY accepts the lid.", notes: "- Check the size.\n- Check the cost.", base: "d1" });
    expect(replyOf(editOf({ id: "d1", answer: REPLY }))).toBe(REPLY);
    expect(replyOf(editOf({ id: "d1", answer: "Only a letter.\n- one\n- two" }))).toBe("Only a letter.\n- one\n- two");
  });
  it("an order typed at the end stands in the letter, above the notes", () => {
    const edit = editOf({ id: "d1", answer: REPLY });
    const saved = replyOf({ ...edit, letter: `${edit.letter}\n- CONTRACTOR shall submit the drawing.` });
    expect(saved.indexOf("shall submit")).toBeLessThan(saved.indexOf("Notes for the engineer"));
    expect(editOf({ id: "d2", answer: `${REPLY}\n\nCONTRACTOR shall submit the drawing.` }).letter).toContain("shall submit");
  });
  it("a reply that comes in never takes the place of typed words", () => {
    const edit = editOf({ id: "d1", answer: REPLY });
    expect(isTyped(edit)).toBe(false);
    expect(takenIn(edit, { id: "d2", answer: "New." }).letter).toBe("New.");
    const typed = { ...edit, letter: "Mine." };
    expect(takenIn(typed, { id: "d2", answer: "New." })).toBe(typed);
  });
  it("a line typed among the notes stays a note", () => {
    const edit = editOf({ id: "d1", answer: REPLY });
    expect(editOf({ id: "d2", answer: replyOf({ ...edit, notes: `${edit.notes}\nAsk the client.` }) }).letter).toBe("COMPANY accepts the lid.");
  });
});
