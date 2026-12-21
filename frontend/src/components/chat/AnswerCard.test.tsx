/**
 * AnswerCard, at the level of one card rather than one screen.
 *
 * ChatView.test.tsx holds the transcript-level property: an extract and a
 * refusal are never both page-level answers for the same question. These are
 * the component-level obligations that make that possible — that a failed
 * upgrade is reported ON the control that started it, that a refused upgrade
 * and an absent model do not read alike, and that a missing reason renders as
 * nothing at all rather than as a dash, a "null", or an empty bullet.
 */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AnswerCard, type AnswerView, type UpgradeFailure } from "./AnswerCard";
import type { AnswerPassage } from "../../types/api";

const P1: AnswerPassage = {
  chunk_id: "norsok:p00017:c00042:aa11",
  document_id: "doc_norsok",
  filename: "NORSOKM501Rev5.pdf",
  page_start: 17,
  page_end: 17,
  section: "A.1 Coating system no. 1",
  text: "Coating system no. 1 shall have a nominal dry film thickness of 280 um.",
  highlight: null,
  match_span: null,
  chunks_joined: 1,
  kind: "prose",
  score: 6.5,
  identifier_hits: [],
  text_source: "extracted",
  ocr_min_conf: null,
  ocr_alphabet_violations: 0,
  ocr_alphabet_sample: null,
};

const P2: AnswerPassage = {
  ...P1,
  chunk_id: "norsok:p00019:c00051:bb22",
  page_start: 19,
  page_end: 19,
  section: "A.4 Coating system no. 4",
  text: "Coating system no. 4 shall have a nominal dry film thickness of 450 um.",
};

function extractView(): AnswerView {
  return {
    answer_type: "extract",
    answer: P1.text,
    reason: null,
    passage: P1,
    supporting: [],
    passages: [],
    cited: [],
    rejected_citations: [],
    model: null,
    truncated: false,
    evidence_removed: [],
    seconds: 1.2,
    examples: [],
  };
}

function refusal(over: Partial<UpgradeFailure> = {}): UpgradeFailure {
  return {
    answer_type: "insufficient_evidence",
    reason: "the generated answer cited no supplied source",
    considered: [P2],
    activeSource: null,
    onSelectSource: () => {},
    ...over,
  };
}

function renderCard(upgradeFailure: UpgradeFailure | null, onExplain?: () => void) {
  return render(
    <AnswerCard
      view={extractView()}
      onSelectSource={() => {}}
      activeSource={null}
      onExplain={onExplain}
      upgradeFailure={upgradeFailure}
    />,
  );
}

describe("a failed upgrade is scoped to the control that started it", () => {
  it("says the plain-language version failed, not that the documents have no answer", () => {
    renderCard(refusal(), () => {});

    expect(
      screen.getByText(/The plain-language version could not be produced/i),
    ).toBeInTheDocument();
    // The page-level refusal is a claim about the QUESTION. This card is
    // simultaneously showing a quoted answer to that question.
    expect(screen.queryByText(/The sources found do not answer this/i)).toBeNull();
    expect(screen.queryByText(/Nothing was made up to fill the gap/i)).toBeNull();
  });

  it("leaves the quoted answer completely intact", () => {
    renderCard(refusal(), () => {});

    expect(screen.getByText(P1.text)).toBeInTheDocument();
    expect(screen.getByText(/Quoted verbatim from the document/i)).toBeInTheDocument();
  });

  it("says nothing at all when there was no failed upgrade", () => {
    renderCard(null, () => {});

    expect(screen.queryByText(/could not be produced/i)).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("reports the failure even when the button is no longer on offer", () => {
    // A failed upgrade that leaves no trace is indistinguishable from a
    // button that did nothing when pressed.
    renderCard(refusal(), undefined);

    expect(
      screen.getByText(/The plain-language version could not be produced/i),
    ).toBeInTheDocument();
  });

  it("hides the stale failure while the retry is running", () => {
    render(
      <AnswerCard
        view={extractView()}
        onSelectSource={() => {}}
        activeSource={null}
        onExplain={() => {}}
        explaining
        explainSeconds={12}
        upgradeFailure={refusal()}
      />,
    );

    expect(screen.getByRole("button", { name: /Explaining… 12s/ })).toBeInTheDocument();
    expect(screen.queryByText(/could not be produced/i)).toBeNull();
  });
});

describe("what was considered stays visible, with its document and page", () => {
  // WAS: "...and the clause for each passage". The clause label is no longer
  // printed anywhere a reader meets a passage: `chunks.section` does not reset
  // at chapter or appendix boundaries, so it names the wrong heading far more
  // often than the right one. The page does not have that problem, and it is
  // what makes the citation auditable. See `clauseLabel` in ./Provenance.tsx.
  it("names the document and the page for each passage, and no clause", () => {
    renderCard(refusal(), () => {});

    const notice = screen.getByRole("status");
    expect(within(notice).getByText("NORSOKM501Rev5.pdf")).toBeInTheDocument();
    expect(within(notice).getByText("page 19")).toBeInTheDocument();
    expect(within(notice).queryByText("A.4 Coating system no. 4")).toBeNull();
  });

  it("opens the passage the reader clicked, by its index in THAT attempt", () => {
    const onSelectSource = vi.fn();
    renderCard(refusal({ considered: [P1, P2], onSelectSource }), () => {});

    const rows = within(screen.getByRole("status")).getAllByRole("button");
    rows[1].click();
    expect(onSelectSource).toHaveBeenCalledWith(1);
  });

  it("shows no evidence section when the attempt had none", () => {
    renderCard(refusal({ considered: [] }), () => {});

    expect(screen.queryByText(/What the model was given/i)).toBeNull();
  });
});

// The rule this codebase will not bend: the machine being unreachable and a
// request being rejected are different situations with different remedies,
// and they must never wear the same face.
describe("the model being down never looks like the model refusing", () => {
  const unavailable = refusal({
    answer_type: "model_unavailable",
    reason: "the local answer model could not be reached (ConnectError)",
    considered: [],
  });

  it("raises an alert with the command that fixes it", () => {
    renderCard(unavailable, () => {});

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent(/Waiting for the Claude app/i);
    expect(alert).toHaveTextContent("Open the Claude app on this computer and try again"); // no server command on a screen (owner, 27 Nov 2026)
    expect(alert).toHaveTextContent(/The problem is the connection, not your question/i);
  });

  it("does not raise an alert, or offer a command, for a refusal", () => {
    renderCard(refusal(), () => {});

    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText("ollama serve")).toBeNull();
    expect(screen.getByRole("status")).toBeInTheDocument();
  });
});

// Found 2026-09-30: a Claude request failed and the screen blamed the local
// model and told the reader to run `ollama serve`. The notice now follows the
// engine that failed, in both directions.
describe("a failed answer names the engine that failed", () => {
  const claudeDown = refusal({
    answer_type: "model_unavailable",
    provider: "claude",
    reason: "the Claude call failed partway through this answer: HTTPStatusError: 400",
    considered: [],
  });

  it("a Claude failure is not blamed on the local model and offers no ollama command", () => {
    renderCard(claudeDown, () => {});

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent(/Claude did not answer/i);
    expect(alert).toHaveTextContent(/HTTPStatusError: 400/);
    expect(alert).not.toHaveTextContent(/local answer model/i);
    expect(alert).not.toHaveTextContent(/ollama/i);
    expect(alert).not.toHaveTextContent(/not your question/i);
  });

  it("a local failure still names the local model and the command", () => {
    renderCard(
      refusal({
        answer_type: "model_unavailable",
        provider: "ollama",
        reason: "the local answer model could not be reached (ConnectError)",
        considered: [],
      }),
      () => {},
    );

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent(/Waiting for the Claude app/i);
    expect(alert).toHaveTextContent("Open the Claude app on this computer and try again"); // no server command on a screen (owner, 27 Nov 2026)
    expect(alert).not.toHaveTextContent(/Claude did not answer/i);
  });
});

// Audit 101: the reader chose Claude, the local model answered. A calm note
// says so; nothing changes for an answer that never had the keys.
describe("a Claude request answered by the local model says so", () => {
  const NOTE =
    "Claude was not available (no Claude key is set); this answer was written by the local model.";

  function renderView(over: Partial<AnswerView>) {
    return render(
      <AnswerCard view={{ ...extractView(), ...over }} onSelectSource={() => {}} activeSource={null} />,
    );
  }

  it("shows the reason as a note, not as an error", () => {
    renderView({ requested_provider: "claude", provider: "ollama", provider_note: NOTE });

    expect(screen.getByRole("note", { name: /which AI answered/i })).toHaveTextContent(NOTE);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows nothing when Claude answered", () => {
    renderView({ requested_provider: null, provider: "claude", provider_note: null });

    expect(screen.queryByRole("note", { name: /which AI answered/i })).toBeNull();
  });

  it("shows nothing when the reader chose the local model", () => {
    renderView({ requested_provider: null, provider: "ollama", provider_note: null });

    expect(screen.queryByRole("note", { name: /which AI answered/i })).toBeNull();
  });

  it("renders a turn stored before the keys existed exactly as before", () => {
    const { container } = renderView({});
    const before = container.innerHTML;

    expect(screen.queryByRole("note", { name: /which AI answered/i })).toBeNull();
    expect(before).not.toMatch(/Claude was not/i);
  });

  it("does not invent a reason when the note is missing", () => {
    renderView({ requested_provider: "claude", provider: "ollama", provider_note: null });

    expect(screen.queryByRole("note", { name: /which AI answered/i })).toBeNull();
  });
});

describe("an absent reason renders as nothing, never as a placeholder", () => {
  it("prints no null, no dash and no empty sentence for a refusal", () => {
    renderCard(refusal({ reason: null }), () => {});

    const notice = screen.getByRole("status");
    const text = notice.textContent ?? "";
    expect(text).not.toMatch(/null|undefined/i);
    expect(text).not.toMatch(/(^|\s)[-—–]\s|\.\s*\./);
    // and it still says what happened, in a whole sentence
    expect(text).toMatch(/the AI wrote nothing that could be checked\./i);
  });

  it("prints no null and no dash for an unreachable model", () => {
    renderCard(refusal({ answer_type: "model_unavailable", reason: null, considered: [] }), () => {});

    const text = screen.getByRole("alert").textContent ?? "";
    expect(text).not.toMatch(/null|undefined/i);
    expect(text).toMatch(/Waiting for the Claude app\./);
  });

  it("does not run two sentences together without a full stop", () => {
    renderCard(refusal({ reason: "the generated answer cited no supplied source" }), () => {});

    const text = screen.getByRole("status").textContent ?? "";
    expect(text).toContain("no supplied source. Nothing is shown");
    expect(text).not.toContain("no supplied source Nothing");
  });
});

describe("plan C3: a comparison renders each named side on its own", () => {
  function comparisonView(): AnswerView {
    return {
      answer_type: "comparison",
      answer:
        "SAES-W-010: Post weld heat treatment shall be carried out at 620 C." +
        "\n\n" +
        "ASME-B31-3: not found in the pages read.",
      reason: null,
      passage: null,
      supporting: [],
      passages: [P1],
      cited: [],
      rejected_citations: [],
      model: null,
      truncated: false,
      evidence_removed: [],
      seconds: 2.4,
      examples: [],
      comparison: {
        sides: [
          { name: "SAES-W-010", document_ids: [P1.document_id], answer_type: "extract" },
          { name: "ASME-B31-3", document_ids: ["doc_asme"], answer_type: "insufficient_evidence" },
        ],
      },
    };
  }

  function renderComparison() {
    return render(
      <AnswerCard view={comparisonView()} onSelectSource={() => {}} activeSource={null} />,
    );
  }

  it("shows both side names, each with its own text", () => {
    renderComparison();
    expect(screen.getByText("SAES-W-010")).toBeInTheDocument();
    expect(screen.getByText("ASME-B31-3")).toBeInTheDocument();
    expect(screen.getByText(/Post weld heat treatment shall be carried out at 620 C/)).toBeInTheDocument();
  });

  it("says not found in the pages read for the side with nothing, never a model sentence for it", () => {
    renderComparison();
    expect(screen.getByText(/Not found in the pages read\./)).toBeInTheDocument();
  });

  it("cites the side that has evidence", () => {
    renderComparison();
    expect(screen.getByText(P1.filename, { exact: false })).toBeInTheDocument();
  });

  it("never labels the whole card as written by the model - it is not one model's prose", () => {
    renderComparison();
    expect(screen.queryByText(/Written by the AI/i)).toBeNull();
    expect(screen.getByText(/Compared across 2 named sides/i)).toBeInTheDocument();
  });

  it("never says a found side does not mention the topic", () => {
    renderComparison();
    expect(screen.queryByText(/does not mention/i)).toBeNull();
  });
});

// Issue #373: sides the app FOUND from a family phrase ("the welding
// standards") are a guess, and the screen says so.
describe("issue #373: a family comparison says which standards were searched, as a guess", () => {
  const note =
    "Searched 2 standards judged to be welding standards: STD-A-001, STD-B-002. " +
    "Which standards belong to this family is a guess made by this app until a person confirms it.";

  function familyView(withFamily: boolean): AnswerView {
    return {
      answer_type: "comparison",
      answer: `${note}\n\nSTD-A-001: Heat treat at 620 C.\n\nSTD-B-002: not found in the pages read.`,
      reason: null,
      passage: null,
      supporting: [],
      passages: [P1],
      cited: [],
      rejected_citations: [],
      model: null,
      truncated: false,
      evidence_removed: [],
      seconds: 1,
      examples: [],
      comparison: {
        sides: [
          { name: "STD-A-001", document_ids: [P1.document_id], answer_type: "extract",
            text: "Heat treat at 620 C.", source_start: 0, source_count: 1 },
          { name: "STD-B-002", document_ids: ["doc_b"], answer_type: "insufficient_evidence",
            text: "STD-B-002: not found in the pages read.", source_start: 1, source_count: 0 },
        ],
        family: withFamily
          ? { label: "welding", searched: ["STD-A-001", "STD-B-002"], judged: 2,
              membership_is_a_guess: true, note }
          : null,
      },
    };
  }

  it("shows the code-written note and a header that says each was searched on its own", () => {
    render(<AnswerCard view={familyView(true)} onSelectSource={() => {}} activeSource={null} />);
    expect(screen.getByTestId("family-note").textContent).toContain("is a guess made by this app");
    expect(screen.getByText(/Searched 2 standards, each on its own/)).toBeInTheDocument();
    expect(screen.queryByText(/named sides/)).toBeNull();
  });

  it("shows no family note on an ordinary named-sides comparison", () => {
    render(<AnswerCard view={familyView(false)} onSelectSource={() => {}} activeSource={null} />);
    expect(screen.queryByTestId("family-note")).toBeNull();
    expect(screen.getByText(/Compared across 2 named sides/)).toBeInTheDocument();
  });
});

// Found 2026-10-01 on the owner's machine: a side's written text contained a
// blank line, the screen split the combined answer on blank lines, and every
// later side got the wrong text (one standard's text under the other's name).
describe("plan C3: a side's text stays under its own standard", () => {
  // a different standard's passage: P2 is the same file as P1, which could not
  // tell the two sides' sources apart
  const PB: AnswerPassage = { ...P2, document_id: "doc_other", filename: "OtherStandard.pdf" };

  function twoWrittenSides(over: Partial<AnswerView> = {}): AnswerView {
    return {
      answer_type: "comparison",
      // the combined text is NOT what the screen reads from any more
      answer: "A: one\n\ntwo\n\nB: three",
      reason: null,
      passage: null,
      supporting: [],
      passages: [P1, PB],
      cited: [],
      rejected_citations: [],
      model: null,
      truncated: false,
      evidence_removed: [],
      seconds: 3,
      examples: [],
      comparison: {
        sides: [
          {
            name: "STD-A-001",
            document_ids: [P1.document_id],
            answer_type: "generated",
            text: "Alpha opening paragraph.\n\nAlpha second paragraph [S1].",
            source_start: 0,
            source_count: 1,
          },
          {
            name: "STD-B-002",
            document_ids: [PB.document_id],
            answer_type: "generated",
            text: "Bravo only paragraph [S2].",
            source_start: 1,
            source_count: 1,
          },
        ],
      },
      ...over,
    };
  }

  function sideBlock(name: string): HTMLElement {
    return screen.getByText(name).closest("div") as HTMLElement;
  }

  it("keeps a multi-paragraph side whole and does not spill it into the next side", () => {
    render(<AnswerCard view={twoWrittenSides()} onSelectSource={() => {}} activeSource={null} />);
    const a = sideBlock("STD-A-001");
    const b = sideBlock("STD-B-002");
    expect(a).toHaveTextContent("Alpha opening paragraph.");
    expect(a).toHaveTextContent("Alpha second paragraph");
    expect(b).toHaveTextContent("Bravo only paragraph");
    expect(b).not.toHaveTextContent("Alpha");
    expect(a).not.toHaveTextContent("Bravo");
  });

  it("gives each side its own sources, in its own run", () => {
    render(<AnswerCard view={twoWrittenSides()} onSelectSource={() => {}} activeSource={null} />);
    expect(sideBlock("STD-A-001")).toHaveTextContent(P1.filename);
    expect(sideBlock("STD-A-001")).not.toHaveTextContent(PB.filename);
    expect(sideBlock("STD-B-002")).toHaveTextContent(PB.filename);
    expect(sideBlock("STD-B-002")).not.toHaveTextContent(P1.filename);
  });

  it("says a typed standard that is not in the library is not among the documents the reader can read", () => {
    const view = twoWrittenSides();
    view.comparison!.sides[1] = {
      name: "STD-C-003",
      document_ids: [],
      answer_type: "not_in_library",
      text: "STD-C-003: not among the documents you can read.",
      source_start: 1,
      source_count: 0,
    };
    render(<AnswerCard view={view} onSelectSource={() => {}} activeSource={null} />);
    expect(sideBlock("STD-C-003")).toHaveTextContent(/not among the documents you can read/i);
    expect(screen.queryByText(/Not found in the pages read/i)).toBeNull();
  });
});

describe("the retry is labelled as a retry", () => {
  it("says try again after a failure, and offers the first go otherwise", async () => {
    const onExplain = vi.fn();
    const { unmount } = renderCard(refusal(), onExplain);
    await userEvent.click(
      screen.getByRole("button", { name: /Try the plain-language version again/i }),
    );
    expect(onExplain).toHaveBeenCalledTimes(1);
    unmount();

    renderCard(null, () => {});
    expect(
      screen.getByRole("button", { name: /^Explain in plain language$/ }),
    ).toBeInTheDocument();
  });
});

// 12 Nov 2026: a Claude answer that failed with NO passages said "The quoted answer above is unaffected" - there was none.
describe("a failed answer does not point at a quoted answer that is not there", () => {
  const failed = (provider: "claude" | "ollama", passages: AnswerView["passages"]): AnswerView => ({
    ...extractView(),
    answer_type: "model_unavailable",
    provider,
    answer: null,
    passage: null,
    passages,
    reason: "the answer model would not answer (400 from api.anthropic.com (invalid_request_error: max_tokens))",
  } as AnswerView);

  it.each(["claude", "ollama"] as const)("%s, no passages: says no answer was written", (provider) => {
    render(<AnswerCard view={failed(provider, [])} onSelectSource={() => {}} activeSource={null} upgradeFailure={null} />);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent(/No answer was written for this question/);
    expect(alert).not.toHaveTextContent(/quoted answer above/i);
    expect(alert).toHaveTextContent(/invalid_request_error/);
  });

  it("with passages shown, the quoted-answer sentence stays", () => {
    render(<AnswerCard view={failed("claude", [P2])} onSelectSource={() => {}} activeSource={null} upgradeFailure={null} />);
    expect(screen.getByRole("alert")).toHaveTextContent(/quoted answer above still stands/i);
  });
});

describe("a generated answer says which AI wrote it, from the answer's own record", () => {
  const generated = (over: Partial<AnswerView>): AnswerView => ({ ...extractView(), answer_type: "generated", answer: "Invented text [S1].", passage: null, passages: [P1], cited: [1], ...over });
  it("shows the server's engine words, not the raw model string", () => {
    render(<AnswerCard view={generated({ model: "claude (through MCP) inv-app-1", engine: { words: "Claude (inv-app-1) through the Claude app" } })} onSelectSource={() => {}} activeSource={null} />);
    expect(screen.getByText(/Written by Claude \(inv-app-1\) through the Claude app/)).toBeInTheDocument();
  });
  it("an older answer with no engine record keeps the plain label", () => {
    render(<AnswerCard view={generated({ model: null, engine: null })} onSelectSource={() => {}} activeSource={null} />);
    expect(screen.getByText(/Written by the AI — not the document/)).toBeInTheDocument();
  });
});

// CLAUDE ONLY (owner, 16 Dec 2026): with the Claude app away, no card offers the AI on this computer in its place; it says it is
// waiting for the Claude app and what to do.
describe("with the Claude app away, no card offers the AI on this computer", () => {
  it.each([
    ["claude", "the Claude app is not connected"],
    ["ollama", "the local answer model could not be reached (ConnectError)"],
  ])("a failed plain-language version (provider %s) says waiting for the Claude app and offers no local choice", (provider, reason) => {
    renderCard(refusal({ answer_type: "model_unavailable", reason, considered: [], provider } as Partial<UpgradeFailure>), () => {});
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toMatch(/Claude app/);
    expect(alert.textContent).not.toMatch(/choose the AI on this computer|with the AI on this computer|start the AI/i);
    expect(screen.queryByRole("button", { name: /AI on this computer/i })).toBeNull();
  });
});
