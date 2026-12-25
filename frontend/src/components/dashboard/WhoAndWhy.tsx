/** WHO HAS THE WORK, WHETHER THE PILE GROWS AND WHAT IT IS ABOUT (owner, 24 Dec 2026, step 2 of the Dashboard). Read once a visit; when it cannot be
 *  read the parts stay away, and the rest of the page stands. Kit parts only (kitPages). */
import { useState } from "react";

import type { DashboardBrief as Brief } from "../../api/dashboardBrief";
import { nameAPerson, type Insight as Figures, type NamedStandards } from "../../api/dashboardInsight";
import { Button, LinkButton, Notice, Row, Small, Stack, TextField } from "../kit/Kit";
import { Insight, PairBars, RankBars } from "../kit/KitInsight";
import { loads, peopleTitle, standardsNote, standardsTitle, TREND_NOTE, trendTitle, type Load } from "./insightWords";
import { dayParts, tagOf, type Target } from "./needsYou";

/** Whether the pile grows: what came in against what was answered, week by week. */
export function Trend({ brief }: { brief: Brief }) {
  const all = brief.queries?.weeks?.every((w) => w.answered !== undefined) ? brief.queries.weeks : [];
  const from = all.findIndex((w) => w.received + (w.answered ?? 0) > 0); // from the first week in which something happened
  const weeks = from < 0 ? [] : all.slice(from);
  return weeks.length === 0 ? null : (
    <Insight testId="trend" title={trendTitle(weeks)} note={TREND_NOTE}>
      <PairBars label="Questions that came in and replies approved or on record, by week" names={["Came in", "Approved or on record"]}
        weeks={weeks.map((w, i) => { const p = dayParts(w.from);
          return { key: w.from, name: i === weeks.length - 1 ? "Now" : `${p.date} ${p.month.slice(0, 3)}`, about: `Week from ${p.date} ${p.month}: ${w.received} came in, ${w.answered} approved or on record`, values: [w.received, w.answered ?? 0] }; })} />
    </Insight>
  );
}

/** `naming`: the kind of work somebody asked to name a person for, elsewhere on the page. */
export function WhoHasIt({ brief, figures, onFigures, naming = null, onNamed }: {
  brief: Brief; figures: Figures | null; onFigures: (f: Figures) => void; naming?: string | null; onNamed?: () => void;
}) {
  const open = loads(brief.work?.kinds ?? []);
  return (
    <>
      {figures && open.length > 0 ? <People key={naming ?? "none"} rows={open} figures={figures} onSaved={onFigures} asked={open.find((r) => r.id === naming) ?? null} onDone={onNamed} /> : null}
    </>
  );
}
/** The standards the open questions name most. */
export function NamedMost({ figures, onOpen }: { figures: Figures | null; onOpen: (to: Target) => void }) {
  return figures?.standards && figures.standards.rows.length > 0 ? <Standards standards={figures.standards} onOpen={onOpen} /> : null;
}

function People({ rows, figures, onSaved, asked, onDone }: { rows: Load[]; figures: Figures; onSaved: (f: Figures) => void; asked: Load | null; onDone?: () => void }) {
  const [naming, setNaming] = useState<Load | null>(asked);
  const [name, setName] = useState(asked ? figures.people[asked.id] ?? "" : "");
  const close = () => { setNaming(null); onDone?.(); };
  const [failed, setFailed] = useState(false);
  const [saving, setSaving] = useState(false);
  const has = (r: Load): string | undefined => figures.people[r.id];
  const save = async () => {
    setSaving(true);
    const r = await nameAPerson(naming!.id, name);
    setSaving(false);
    setFailed(!r.ok);
    if (r.ok) { onSaved(r.data); close(); }
  };
  const begin = (r: Load) => { setNaming(r); setName(has(r) ?? ""); setFailed(false); };
  return (
    <Insight testId="people" title={peopleTitle(rows, figures.people)} note="Work that still waits for a reply, a review or a signature. Other mail is not listed: the app does not know which of it still waits.">
      <Stack gap={4}>
        <RankBars rows={rows.map((r) => ({ key: r.id, name: r.label, value: r.open, words: <>{r.open.toLocaleString("en-US")} open, {figures.may_name
          ? <LinkButton weight="semibold" tone="action" onClick={() => begin(r)}>{has(r) ?? "name a person"}{" "}<span className="sr-only">for {r.label}</span></LinkButton> : has(r) ?? "nobody yet"}</> }))} />
        {naming ? (
          <form onSubmit={(e) => { e.preventDefault(); void save(); }}>
            <Stack gap={3}>
              <TextField id="person-name" label={`Who is responsible for ${naming.label}?`} hint="Choose a person with an account, or write another name. Everybody sees it. It gives nobody more access. Leave it empty to take the name away." value={name} maxLength={80} autoFocus list="person-names" autoComplete="off" onChange={(e) => setName(e.target.value)} />
              <datalist id="person-names">{figures.accounts?.map((a) => <option key={a} value={a} />)}</datalist>
              {failed ? <Notice tone="problem" title="The name was not saved">Nothing has changed. Try again.</Notice> : null}
              <Row gap={2}><Button type="submit" variant="primary" disabled={saving || name.trim() === (has(naming) ?? "")}>Save the name</Button><Button onClick={close}>Cancel</Button></Row>
            </Stack>
          </form>
        ) : null}
      </Stack>
    </Insight>
  );
}

function Standards({ standards, onOpen }: { standards: NamedStandards; onOpen: (to: Target) => void }) {
  const [shown, setShown] = useState<string | null>(null);
  const absent = standards.rows.filter((r) => r.held === false).map((r) => r.standard);
  const open = standards.rows.find((r) => r.standard === shown);
  return (
    <Insight testId="named-standards" title={standardsTitle(standards)} note={standardsNote(standards)}>
      <Stack gap={4}>
        <RankBars rows={standards.rows.map((r) => ({ key: r.standard, name: r.standard, value: r.queries.length,
          words: <LinkButton weight="semibold" tone="action" aria-expanded={shown === r.standard} onClick={() => setShown(shown === r.standard ? null : r.standard)}>{r.queries.length} questions{" "}<span className="sr-only">naming {r.standard}</span></LinkButton> }))} />
        {open ? <Small>{open.queries.map((q, i) => <span key={q.id}>{i ? ", " : ""}<LinkButton onClick={() => onOpen({ view: "technicalQueries", id: q.id })}>{tagOf({ ref: q.ref } as never) || "A question"}</LinkButton></span>)}</Small> : null}
        {absent.length > 0 ? <Small>The app holds no copy of {absent.join(", ")}, so it cannot check an answer against {absent.length === 1 ? "it" : "them"}.</Small> : null}
        <Small>Questions about one standard are worth reading together: one clear answer may help with several.</Small>
      </Stack>
    </Insight>
  );
}
