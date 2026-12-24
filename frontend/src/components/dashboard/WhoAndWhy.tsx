/** WHO HAS THE WORK, WHETHER THE PILE GROWS AND WHAT CAUSES IT (owner, 24 Dec 2026, step 2 of the Dashboard). Read once a visit; when it cannot be
 *  read the parts stay away, and the rest of the page stands. Kit parts only (kitPages). */
import { useEffect, useState } from "react";

import type { DashboardBrief as Brief } from "../../api/dashboardBrief";
import { dashboardInsight, nameAPerson, type Insight as Figures, type PeopleRow } from "../../api/dashboardInsight";
import { Button, LinkButton, Notice, Row, Small, Stack, TextField } from "../kit/Kit";
import { Insight, PairBars, RankBars } from "../kit/KitInsight";
import { clausesNote, clausesTitle, disciplineName, peopleTitle, TREND_NOTE, trendTitle } from "./insightWords";
import { dayParts, tagOf, type Target } from "./needsYou";

const key = (r: PeopleRow) => r.discipline ?? "";

export function WhoAndWhy({ brief, onOpen }: { brief: Brief; onOpen: (to: Target) => void }) {
  const [figures, setFigures] = useState<Figures | null>(null);
  useEffect(() => {
    let here = true;
    void dashboardInsight().then((r) => { if (here && r.ok) setFigures(r.data); });
    return () => { here = false; };
  }, []);
  const all = brief.queries?.weeks?.every((w) => w.answered !== undefined) ? brief.queries.weeks : [];
  const from = all.findIndex((w) => w.received + (w.answered ?? 0) > 0); // from the first week in which something happened
  const weeks = from < 0 ? [] : all.slice(from);
  return (
    <>
      {figures && figures.people.length > 0 ? <People figures={figures} onSaved={setFigures} /> : null}
      {weeks.length > 0 ? (
        <Insight testId="trend" title={trendTitle(weeks)} note={TREND_NOTE}>
          <PairBars label="Questions that came in and questions answered, by week" names={["Came in", "Answered"]}
            weeks={weeks.map((w, i) => { const p = dayParts(w.from);
              return { key: w.from, name: i === weeks.length - 1 ? "Now" : `${p.date} ${p.month.slice(0, 3)}`, about: `Week from ${p.date} ${p.month}: ${w.received} came in, ${w.answered} answered`, values: [w.received, w.answered ?? 0] }; })} />
        </Insight>
      ) : null}
      {figures && figures.clauses.rows.length > 0 ? <Clauses clauses={figures.clauses} onOpen={onOpen} /> : null}
    </>
  );
}

function People({ figures, onSaved }: { figures: Figures; onSaved: (f: Figures | null) => void }) {
  const [naming, setNaming] = useState<PeopleRow | null>(null);
  const [name, setName] = useState("");
  const [failed, setFailed] = useState(false);
  const [saving, setSaving] = useState(false);
  const save = async () => {
    setSaving(true);
    const r = await nameAPerson(naming!.discipline, name);
    setSaving(false);
    setFailed(!r.ok);
    if (r.ok) { onSaved(r.data); setNaming(null); }
  };
  const begin = (r: PeopleRow) => { setNaming(r); setName(r.name ?? ""); setFailed(false); };
  const has = (r: PeopleRow) => r.name ?? (r.named > 0 ? `${r.named} given to a person` : "Nobody yet");
  return (
    <Insight testId="people" title={peopleTitle(figures.people)} note={"Open TQs and CFCs by discipline, as the question\u2019s own number says it. Only those you may open."}>
      <Stack gap={4}>
        <RankBars rows={figures.people.map((r) => ({ key: key(r), name: disciplineName(r.discipline), value: r.open, words: <>{r.open.toLocaleString("en-US")} open{!r.name && r.named > 0 && figures.may_name ? `, ${r.named} with a person` : ""}, {figures.may_name
          ? <LinkButton weight="semibold" tone="action" onClick={() => begin(r)}>{r.name ?? "name a person"}{" "}<span className="sr-only">for {disciplineName(r.discipline)}</span></LinkButton> : has(r)}</> }))} />
        {naming ? (
          <form onSubmit={(e) => { e.preventDefault(); void save(); }}>
            <Stack gap={3}>
              <TextField id="person-name" label={`Who answers for ${disciplineName(naming.discipline)}?`} hint="A name for everybody to see. It gives nobody more access. Leave it empty to take the name away." value={name} maxLength={80} autoFocus onChange={(e) => setName(e.target.value)} />
              {failed ? <Notice tone="problem" title="The name was not saved">Nothing has changed. Try again.</Notice> : null}
              <Row gap={2}><Button type="submit" variant="primary" disabled={saving || name.trim() === (naming.name ?? "")}>Save the name</Button><Button onClick={() => setNaming(null)}>Cancel</Button></Row>
            </Stack>
          </form>
        ) : null}
      </Stack>
    </Insight>
  );
}

function Clauses({ clauses, onOpen }: { clauses: Figures["clauses"]; onOpen: (to: Target) => void }) {
  const [shown, setShown] = useState<string | null>(null);
  const open = clauses.rows.find((r) => r.clause === shown);
  return (
    <Insight testId="clauses" title={clausesTitle(clauses)} note={clausesNote(clauses)}>
      <Stack gap={4}>
        <RankBars rows={clauses.rows.map((r) => ({ key: r.clause, name: r.clause, value: r.queries.length,
          words: <LinkButton weight="semibold" tone="action" aria-expanded={shown === r.clause} onClick={() => setShown(shown === r.clause ? null : r.clause)}>{r.queries.length} questions{" "}<span className="sr-only">naming {r.clause}</span></LinkButton> }))} />
        {open ? <Small>{open.queries.map((q, i) => <span key={q.id}>{i ? ", " : ""}<LinkButton onClick={() => onOpen({ view: "technicalQueries", id: q.id })}>{tagOf({ ref: q.ref } as never) || "A question"}</LinkButton></span>)}</Small> : null}
        <Small>When many questions name one clause, one clear answer about it may settle several at once.</Small>
      </Stack>
    </Insight>
  );
}
