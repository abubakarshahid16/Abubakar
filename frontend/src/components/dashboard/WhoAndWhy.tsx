/** WHO HAS THE WORK, WHETHER THE PILE GROWS AND WHAT IT IS ABOUT (owner, 24 Dec 2026, step 2 of the Dashboard). Read once a visit; when it cannot be
 *  read the parts stay away, and the rest of the page stands. Kit parts only (kitPages). */
import { useEffect, useState } from "react";

import type { DashboardBrief as Brief } from "../../api/dashboardBrief";
import { dashboardInsight, nameAPerson, type Insight as Figures, type NamedStandards } from "../../api/dashboardInsight";
import { Button, LinkButton, Notice, Row, Small, Stack, TextField } from "../kit/Kit";
import { Insight, PairBars, RankBars } from "../kit/KitInsight";
import { loads, peopleTitle, standardsNote, standardsTitle, TREND_NOTE, trendTitle, type Load } from "./insightWords";
import { dayParts, tagOf, type Target } from "./needsYou";

/** "API-610" and "API 610" are one standard. */
const bare = (name: string) => name.toUpperCase().replace(/[^A-Z0-9]/g, "");

export function WhoAndWhy({ brief, missing = [], onOpen }: { brief: Brief; /** The standards the library lacks, as the missing list names them. */ missing?: readonly string[]; onOpen: (to: Target) => void }) {
  const [figures, setFigures] = useState<Figures | null>(null);
  useEffect(() => {
    let here = true;
    void dashboardInsight().then((r) => { if (here && r.ok) setFigures(r.data); });
    return () => { here = false; };
  }, []);
  const all = brief.queries?.weeks?.every((w) => w.answered !== undefined) ? brief.queries.weeks : [];
  const from = all.findIndex((w) => w.received + (w.answered ?? 0) > 0); // from the first week in which something happened
  const weeks = from < 0 ? [] : all.slice(from);
  const open = loads(brief.work?.kinds ?? []);
  return (
    <>
      {figures && open.length > 0 ? <People rows={open} figures={figures} onSaved={setFigures} /> : null}
      {weeks.length > 0 ? (
        <Insight testId="trend" title={trendTitle(weeks)} note={TREND_NOTE}>
          <PairBars label="Questions that came in and questions answered, by week" names={["Came in", "Answered"]}
            weeks={weeks.map((w, i) => { const p = dayParts(w.from);
              return { key: w.from, name: i === weeks.length - 1 ? "Now" : `${p.date} ${p.month.slice(0, 3)}`, about: `Week from ${p.date} ${p.month}: ${w.received} came in, ${w.answered} answered`, values: [w.received, w.answered ?? 0] }; })} />
        </Insight>
      ) : null}
      {figures?.standards && figures.standards.rows.length > 0 ? <Standards standards={figures.standards} missing={missing} onOpen={onOpen} /> : null}
    </>
  );
}

function People({ rows, figures, onSaved }: { rows: Load[]; figures: Figures; onSaved: (f: Figures) => void }) {
  const [naming, setNaming] = useState<Load | null>(null);
  const [name, setName] = useState("");
  const [failed, setFailed] = useState(false);
  const [saving, setSaving] = useState(false);
  const has = (r: Load): string | undefined => figures.people[r.id];
  const save = async () => {
    setSaving(true);
    const r = await nameAPerson(naming!.id, name);
    setSaving(false);
    setFailed(!r.ok);
    if (r.ok) { onSaved(r.data); setNaming(null); }
  };
  const begin = (r: Load) => { setNaming(r); setName(has(r) ?? ""); setFailed(false); };
  return (
    <Insight testId="people" title={peopleTitle(rows, figures.people)} note="All work that is still open, and the person responsible for it.">
      <Stack gap={4}>
        <RankBars rows={rows.map((r) => ({ key: r.id, name: r.label, value: r.open, words: <>{r.open.toLocaleString("en-US")} open, {figures.may_name
          ? <LinkButton weight="semibold" tone="action" onClick={() => begin(r)}>{has(r) ?? "name a person"}{" "}<span className="sr-only">for {r.label}</span></LinkButton> : has(r) ?? "nobody yet"}</> }))} />
        {naming ? (
          <form onSubmit={(e) => { e.preventDefault(); void save(); }}>
            <Stack gap={3}>
              <TextField id="person-name" label={`Who is responsible for ${naming.label}?`} hint="A name for everybody to see. It gives nobody more access. Leave it empty to take the name away." value={name} maxLength={80} autoFocus onChange={(e) => setName(e.target.value)} />
              {failed ? <Notice tone="problem" title="The name was not saved">Nothing has changed. Try again.</Notice> : null}
              <Row gap={2}><Button type="submit" variant="primary" disabled={saving || name.trim() === (has(naming) ?? "")}>Save the name</Button><Button onClick={() => setNaming(null)}>Cancel</Button></Row>
            </Stack>
          </form>
        ) : null}
      </Stack>
    </Insight>
  );
}

function Standards({ standards, missing, onOpen }: { standards: NamedStandards; missing: readonly string[]; onOpen: (to: Target) => void }) {
  const [shown, setShown] = useState<string | null>(null);
  const lacks = new Set(missing.map(bare)), absent = standards.rows.map((r) => r.standard).filter((x) => lacks.has(bare(x)));
  const open = standards.rows.find((r) => r.standard === shown);
  return (
    <Insight testId="named-standards" title={standardsTitle(standards)} note={standardsNote(standards)}>
      <Stack gap={4}>
        <RankBars rows={standards.rows.map((r) => ({ key: r.standard, name: r.standard, value: r.queries.length,
          words: <LinkButton weight="semibold" tone="action" aria-expanded={shown === r.standard} onClick={() => setShown(shown === r.standard ? null : r.standard)}>{r.queries.length} questions{" "}<span className="sr-only">naming {r.standard}</span></LinkButton> }))} />
        {open ? <Small>{open.queries.map((q, i) => <span key={q.id}>{i ? ", " : ""}<LinkButton onClick={() => onOpen({ view: "technicalQueries", id: q.id })}>{tagOf({ ref: q.ref } as never) || "A question"}</LinkButton></span>)}</Small> : null}
        {absent.length > 0 ? <Small>Not in the library yet: {absent.join(", ")}. The app cannot check an answer against {absent.length === 1 ? "it" : "them"}.</Small> : null}
        <Small>Questions about one standard are worth reading together: one clear answer may help with several.</Small>
      </Stack>
    </Insight>
  );
}
