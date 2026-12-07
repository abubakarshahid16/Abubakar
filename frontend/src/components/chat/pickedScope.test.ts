import { describe, expect, it } from "vitest";

import type { Message } from "../../types/api";
import { lastPicked } from "./pickedScope";

function turn(role: "user" | "assistant", picked?: Message["picked"]): Message {
  return {
    id: `m_${role}_${Math.random()}`,
    conversation_id: "conv_x",
    ordinal: 1,
    role,
    text: "invented",
    resolved_question: null,
    carried_terms: [],
    answer_type: null,
    reason: null,
    explains_id: null,
    payload: null,
    created_at: "2026-12-07T00:00:00Z",
    ...(picked ? { picked } : {}),
  };
}

describe("lastPicked", () => {
  it("gives back the papers the LAST answer was asked with", () => {
    const one = [{ document_id: "d1", name: "INV-PID-700.pdf" }];
    expect(lastPicked([turn("user"), turn("assistant", one), turn("user")])).toEqual([{ id: "d1", name: "INV-PID-700.pdf" }]);
  });

  it("gives back none when the last answer was asked with none (the reader removed the pick) or there is no answer", () => {
    const one = [{ document_id: "d1", name: "INV-PID-700.pdf" }];
    expect(lastPicked([turn("assistant", one), turn("user"), turn("assistant")])).toEqual([]);
    expect(lastPicked([turn("user")])).toEqual([]);
  });
});
