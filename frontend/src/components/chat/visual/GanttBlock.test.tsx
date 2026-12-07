/** W19: Gantt charts and timelines. Invented packages ZQ-1..ZQ-5, dates in 2031. The server records are the server's own output
 *  (ganttServerCase.json, pinned by backend/tests/test_w19_chat_gantt.py). */
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import type { VisualCheck } from "../../../types/api";
import { Markdown } from "../Markdown";
import CASE from "./ganttServerCase.json";
import { parseGantt, parseTimeline, ticks, dayOf, NAME_MAX, NOTE_MAX, TITLE_MAX } from "./ganttSpec";
import { VisualBlock } from "./VisualBlock";

const { passages, computed, missing_duration: missing, assumption } = CASE;
const checks = (c: { check: unknown }) => [c.check as VisualCheck];
const base = () => JSON.parse(computed.raw) as Record<string, unknown> & { tasks: Record<string, unknown>[] };

describe("parsing mirrors the server", () => {
  it("parses the server's own block", () => {
    const spec = parseGantt(computed.raw);
    expect(spec?.tasks.map((t) => t.id)).toEqual(["ZQ-1", "ZQ-2", "ZQ-3", "ZQ-4"]);
    expect(spec?.groups[1].parent).toBe("g1");
  });
  it.each([
    ["an unknown key", (o: ReturnType<typeof base>) => ({ ...o, colour: "red" })],
    ["a date that is not ISO", (o: ReturnType<typeof base>) => ({ ...o, tasks: [{ ...o.tasks[0], start: "03/03/2031" }] })],
    ["a date that does not exist", (o: ReturnType<typeof base>) => ({ ...o, tasks: [{ ...o.tasks[0], start: "2031-02-30" }] })],
    ["a finish before its start", (o: ReturnType<typeof base>) => ({ ...o, tasks: [{ ...o.tasks[0], start: "2031-03-10", finish: "2031-03-01" }] })],
    ["a dependency on an unknown id", (o: ReturnType<typeof base>) => ({ ...o, tasks: [{ ...o.tasks[0], depends: ["ZQ-9"] }] })],
    ["a cycle", (o: ReturnType<typeof base>) => ({ ...o, tasks: [{ ...o.tasks[0], depends: ["ZQ-4"] }, ...o.tasks.slice(1)] })],
    ["a name longer than the server's limit", (o: ReturnType<typeof base>) => ({ ...o, tasks: [{ ...o.tasks[0], label: "x".repeat(NAME_MAX + 1) }] })],
    ["an id that is a sentence", (o: ReturnType<typeof base>) => ({ ...o, tasks: [{ ...o.tasks[0], id: "this id is a whole long sentence of words" }] })],
  ])("rejects %s", (_name, change) => {
    expect(parseGantt(JSON.stringify(change(base())))).toBeNull();
  });
  it("keeps a long activity name, a long title and sentence notes, as the server does (8 Dec 2026 live)", () => {
    const o = base();
    const nm = "Commencement of Site preparation & Office Construction under the main works";
    const note = "The phase bars come from one sheet that lists only critical-path activities, so they show that span, not the whole phase.";
    const spec = parseGantt(JSON.stringify({ ...o, title: "Invented onshore package of an invented contract: level 3 schedule, critical path only",
      notes: [note, "x".repeat(NOTE_MAX + 1), note], tasks: [{ ...o.tasks[0], label: nm }, ...o.tasks.slice(1)] }));
    expect(spec?.tasks[0].label).toBe(nm);
    expect(spec?.notes).toEqual([note, note]);
    expect(spec?.title.length).toBeLessThanOrEqual(TITLE_MAX);
  });
  it("treats a blank title as no title and counts length in characters, as the server does", () => {
    const o = base();
    expect(parseGantt(JSON.stringify({ ...o, title: "   " }))?.title).toBe("");
    const astral = "\u{1F6E0}".repeat(NAME_MAX);
    expect(parseGantt(JSON.stringify({ ...o, tasks: [{ ...o.tasks[0], label: astral }, ...o.tasks.slice(1)] }))?.tasks[0].label).toBe(astral);
  });
  it("dedupes dependencies after trimming, as the server does", () => {
    const o = base();
    expect(parseGantt(JSON.stringify({ ...o, tasks: [o.tasks[0], { ...o.tasks[1], depends: [" ZQ-1", "ZQ-1"] }] }))).toBeNull();
  });
  it("draws a malformed block as the AI's own words", () => {
    render(<VisualBlock kind="gantt" raw={'{"tasks": "ZQ-1 2031-03-03"}'} passages={[]} />);
    expect(screen.getByTestId("visual-fallback")).toHaveTextContent("This Gantt chart could not be drawn");
  });
});

describe("a Gantt chart", () => {
  it("without a server record: draws only the AI's dates, no critical path, AI-made not checked", () => {
    render(<VisualBlock kind="gantt" raw={computed.raw} passages={passages} />);
    expect(screen.getByTestId("numbers-unchecked")).toHaveTextContent("AI-made, not checked");
    expect(screen.queryByTestId("critical-path")).toBeNull();
    expect(screen.queryByTestId("schedule-check")).toBeNull();
    // ZQ-3 and ZQ-4 have no date of their own: nothing is worked out on the screen, they are listed, never placed
    expect(screen.getByTestId("gantt-undated")).toHaveTextContent("ZQ-3 testing, ZQ-4 delivery");
    expect(screen.queryByTestId("gantt-bar-ZQ-3")).toBeNull();
  });

  it("with the server's record: dates worked out by code, the critical path, floats, arrows and the not-found mark", () => {
    render(<VisualBlock kind="gantt" raw={computed.raw} passages={passages} checks={checks(computed)} onCite={() => {}} />);
    expect(screen.getByTestId("critical-path")).toHaveTextContent("Critical path, worked out by code from inputs not all found in the source (AI, not checked): ZQ-2 → ZQ-4 (32 days, counted from 2031-03-03, the start of ZQ-1)");
    expect(screen.getByTestId("gantt-bar-ZQ-2")).toHaveAttribute("data-critical", "true");
    expect(screen.getByTestId("gantt-bar-ZQ-1")).not.toHaveAttribute("data-critical");
    expect(screen.getByTestId("gantt-bar-ZQ-3")).toHaveAccessibleName(/2031-03-23 to 2031-03-28 \(5 days\).*worked out by code.*Total float 7 days/);
    expect(screen.getAllByTestId("gantt-arrow")).toHaveLength(4);
    expect(screen.getByTestId("not-found-mark")).toHaveTextContent("not found in the source");
    expect(screen.getByTestId("schedule-check")).toHaveTextContent("Not found in the source: start 2031-03-25.");
    // ZQ-2's finish and ZQ-4's date come from ZQ-2's unchecked start: never plain "worked out by code"
    expect(screen.getByTestId("schedule-check")).toHaveTextContent("2 task(s) with dates not checked by code");
    expect(screen.getByTestId("schedule-check")).toHaveTextContent("working days never count");
    expect(screen.getByTestId("gantt-bar-ZQ-4")).toHaveAccessibleName(/worked out by code from an unchecked input: AI, not checked/);
    expect(screen.getByTestId("gantt-bar-ZQ-3")).toHaveAccessibleName(/Basis: to be worked out by code; worked out by code\. Worked out by code: /);
    expect(screen.getByTestId("schedule-check")).toHaveTextContent("2 worked out by code");
    const table = screen.getByTestId("gantt-table");
    expect(within(table).getByText("ZQ-3 testing").closest("tr")).toHaveTextContent("calculated by code: start = the finish of ZQ-1");
    expect(within(table).getAllByRole("button", { name: "Source 1" }).length).toBeGreaterThan(0);
  });

  it("names a date worked out from an owner's assumption, never plain worked out by code", () => {
    render(<VisualBlock kind="gantt" raw={assumption.raw} passages={passages} checks={checks(assumption)} />);
    expect(screen.getByTestId("gantt-bar-ZQ-3")).toHaveAccessibleName(/worked out by code from an owner-provided assumption/);
    expect(screen.getByTestId("gantt-bar-ZQ-1")).toHaveAccessibleName(/Basis: owner-provided assumption; owner assumption/);
    expect(screen.getByTestId("critical-path")).toHaveTextContent("worked out by code from owner-provided assumptions (to be checked)");
    // ZQ-2's finish comes from its own dates found in the source: by code; ZQ-3 and ZQ-4 follow the owner's ZQ-1: assumption
    expect(screen.getByTestId("schedule-check")).toHaveTextContent("1 worked out by code, 2 worked out by code from an owner-provided assumption, 1 owner assumption");
  });

  it("with a missing duration: no critical path, and says which task", () => {
    render(<VisualBlock kind="gantt" raw={missing.raw} passages={passages} checks={checks(missing)} />);
    expect(screen.getByTestId("no-critical-path")).toHaveTextContent("No critical path drawn: a duration is missing (ZQ-5)");
    expect(screen.queryByTestId("critical-path")).toBeNull();
    expect(screen.getByTestId("gantt-undated")).toHaveTextContent("ZQ-4 handover");
  });

  it("never shows a check the AI wrote into the block", () => {
    const forged = JSON.stringify({ ...base(), check: { state: "found" } });
    render(<VisualBlock kind="gantt" raw={forged} passages={passages} checks={checks(computed)} />);
    expect(screen.getByTestId("numbers-unchecked")).toBeInTheDocument();
    expect(screen.queryByTestId("critical-path")).toBeNull();
  });

  it("opens and closes a group with the mouse and the keyboard", async () => {
    render(<VisualBlock kind="gantt" raw={computed.raw} passages={passages} checks={checks(computed)} />);
    const group = screen.getByRole("button", { name: /Fabrication/ });
    expect(group).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(group);
    expect(group).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByTestId("gantt-bar-ZQ-1")).toBeNull();
    expect(screen.queryByTestId("gantt-bar-ZQ-3")).toBeNull(); // the nested group closes with its parent
    group.focus();
    await userEvent.keyboard("{Enter}");
    expect(group).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByTestId("gantt-bar-ZQ-1")).toBeInTheDocument();
  });

  it("zooms and filters by dates", async () => {
    render(<VisualBlock kind="gantt" raw={computed.raw} passages={passages} checks={checks(computed)} />);
    const weekWidth = Number(screen.getByTestId("gantt-svg").getAttribute("width"));
    expect(screen.getByRole("button", { name: "week" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "day" }));
    const wide = Number(screen.getByTestId("gantt-svg").getAttribute("width"));
    expect(wide).toBeGreaterThan(weekWidth);
    await userEvent.click(screen.getByRole("button", { name: "month" }));
    expect(Number(screen.getByTestId("gantt-svg").getAttribute("width"))).toBeLessThan(wide);
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2031-03-29" } });
    expect(screen.queryByTestId("gantt-bar-ZQ-1")).toBeNull();
    expect(screen.getByTestId("gantt-bar-ZQ-2")).toBeInTheDocument();
    expect(screen.getByText(/task\(s\) outside the dates chosen/)).toBeInTheDocument();
  });

  describe("in the dark theme", () => {
    afterEach(() => { delete document.documentElement.dataset.theme; });
    it("uses only the app's colour variables, so both themes apply", () => {
      document.documentElement.dataset.theme = "dark";
      const { container } = render(<VisualBlock kind="gantt" raw={computed.raw} passages={passages} checks={checks(computed)} />);
      const colours = [...container.querySelectorAll("svg *")].flatMap((el) => ["fill", "stroke"].map((a) => el.getAttribute(a)).filter((v): v is string => v !== null));
      expect(colours.length).toBeGreaterThan(10);
      expect(colours.filter((c) => !/^(var\(--color-[a-z0-9-]+\)|currentColor|none)$/.test(c))).toEqual([]);
    });
  });

  it("is drawn from a ```gantt fence in an answer, with the server's record", () => {
    render(<Markdown text={`The programme [S1]:\n\`\`\`gantt\n${computed.raw}\n\`\`\`\n`} passages={passages} visualChecks={checks(computed)} />);
    expect(screen.getByTestId("visual-block")).toHaveAttribute("data-kind", "Gantt chart");
    expect(screen.getByTestId("critical-path")).toBeInTheDocument();
  });
});

describe("a timeline", () => {
  const raw = JSON.stringify({ title: "ZQ-4 letters", lanes: [{ id: "L1", label: "Site" }], events: [
    { id: "E1", label: "ZQ-4 delivery", lane: "L1", date: "2031-05-15", date_basis: "stated", sources: [2] },
    { id: "E2", label: "ZQ-4 handover", lane: "L1", date_basis: "stated", sources: [] }], sources: [2] });
  it("draws dated events and lists the undated one", () => {
    render(<VisualBlock kind="timeline" raw={raw} passages={passages} />);
    expect(screen.getByTestId("timeline-event-E1")).toHaveAccessibleName(/ZQ-4 delivery: 2031-05-15.*AI-made, not checked/);
    expect(screen.getByTestId("timeline-undated")).toHaveTextContent("ZQ-4 handover");
  });
  it("rejects an event in an unknown lane", () => {
    expect(parseTimeline(raw.replace('"lane":"L1","date"', '"lane":"L9","date"'))).toBeNull();
  });
});

describe("reviewer B (#2224 at fe66da0b)", () => {
  it("labels the whole range at day zoom, thinned by pixels, never cut off", () => {
    const [a, z] = [dayOf("2031-01-01") as number, dayOf("2033-06-30") as number];
    const t = ticks(a, z, "day");
    expect(t[t.length - 1].day).toBeGreaterThan(z - 3);
    expect(t.every((x, i) => i === 0 || (x.day - t[i - 1].day) * 28 >= 24)).toBe(true);
    const y = ticks(a, z, "year");
    expect(y.map((x) => x.label)).toEqual(["2031", "2032", "2033"]);
  });
  it("a chart with no date draws no axis and no controls, only the list", () => {
    const raw = JSON.stringify({ tasks: [{ id: "A", label: "ZQ-1 survey" }, { id: "B", label: "ZQ-2 survey" }], sources: [1] });
    render(<VisualBlock kind="gantt" raw={raw} passages={passages} />);
    expect(screen.queryByTestId("gantt-svg")).toBeNull();
    expect(screen.queryByRole("group", { name: "Zoom" })).toBeNull();
    expect(screen.queryByLabelText("From")).toBeNull();
    expect(screen.getByTestId("gantt-undated")).toHaveTextContent("ZQ-1 survey, ZQ-2 survey");
  });
  it("a timeline with no date draws only the list", () => {
    render(<VisualBlock kind="timeline" raw={JSON.stringify({ events: [{ id: "E", label: "ZQ-4 letter" }] })} passages={[]} />);
    expect(screen.queryByTestId("timeline-svg")).toBeNull();
    expect(screen.getByTestId("gantt-undated")).toHaveTextContent("ZQ-4 letter");
  });
  it("says basis and planning terms in plain words, and a keyboard reaches each bar's details", async () => {
    render(<VisualBlock kind="gantt" raw={computed.raw} passages={passages} checks={checks(computed)} />);
    expect(screen.getByTestId("gantt-gloss")).toHaveTextContent("Total float: the days a task can slip without delaying the end");
    const table = screen.getByTestId("gantt-table");
    expect(within(table).getByText("ZQ-1 fabrication").closest("tr")).toHaveTextContent("stated in the source");
    expect(within(table).getByText("ZQ-3 testing").closest("tr")).toHaveTextContent("to be worked out by code");
    const bar = screen.getByTestId("gantt-bar-ZQ-1");
    expect(bar).toHaveAttribute("tabindex", "0");
    await userEvent.tab();
    while (document.activeElement !== bar) await userEvent.tab();
    expect(screen.getByTestId("gantt-focus-detail")).toHaveTextContent("ZQ-1 fabrication: 2031-03-03 to 2031-03-23 (20 days)");
  });
});

describe("the axis", () => {
  it("ticks by month and by quarter", () => {
    const [a, z] = [dayOf("2031-01-15") as number, dayOf("2031-07-20") as number];
    expect(ticks(a, z, "month").map((t) => t.label)).toEqual(["Feb 2031", "Mar 2031", "Apr 2031", "May 2031", "Jun 2031", "Jul 2031"]);
    expect(ticks(a, z, "quarter").map((t) => t.label)).toEqual(["Q2 2031", "Q3 2031"]);
  });
});

describe("bar options", () => {
  const chart = (o: object) => JSON.stringify({ type: "bar", title: "Weights", y_label: "Weight", unit: "t", labels: ["ZQ-1", "ZQ-2"],
    series: [{ name: "Steel", values: [12, 15] }, { name: "Piping", values: [4, 6] }], sources: [1], ...o });
  it("draws horizontal and stacked bars", () => {
    const { unmount } = render(<VisualBlock kind="chart" raw={chart({ orientation: "horizontal", stacked: true })} passages={[]} />);
    expect(screen.getAllByTestId("horizontal-bar")).toHaveLength(4);
    unmount();
    render(<VisualBlock kind="chart" raw={chart({ stacked: true })} passages={[]} />);
    expect(screen.getAllByTestId("stacked-bar")).toHaveLength(4);
  });
  it("rejects bar options on another kind, and a stacked negative", () => {
    const { unmount } = render(<VisualBlock kind="chart" raw={chart({ type: "line", stacked: true })} passages={[]} />);
    expect(screen.getByTestId("visual-fallback")).toBeInTheDocument();
    unmount();
    render(<VisualBlock kind="chart" raw={chart({ stacked: true, series: [{ name: "Steel", values: [12, -15] }] })} passages={[]} />);
    expect(screen.getByTestId("visual-fallback")).toBeInTheDocument();
  });
});
