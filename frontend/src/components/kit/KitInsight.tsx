/**
 * THE SHARED KIT, second file: the parts of the pages that say what needs a person (owner, 24 Dec 2026: the Dashboard and Documents
 * "far better", design approved 16:42 PKT). Same rule as Kit.tsx: a page takes its look from these parts and styles nothing itself.
 * Styling lives in kitInsight.css, in the kit's own colours, for light and dark.
 */
import { useState, type CSSProperties, type ReactNode, type Ref } from "react";

import "./kitInsight.css";
import "./kitVisual.css";

/** The dark band a page opens with: its title (a plain sentence on the Dashboard), one line over it, and its main actions. */
export function Band({ title, titleId, eyebrow, lead, actions, beside, children }: {
  title: ReactNode; /** A figure that stands beside the title where there is room (`OpenBar`). */ beside?: ReactNode; titleId?: string; eyebrow?: ReactNode; lead?: ReactNode; actions?: ReactNode; children?: ReactNode;
}) {
  return (
    <section className="kit-band" aria-labelledby={titleId}>
      <div className={beside ? "kit-band__pair" : "kit-band__head"}>
        <div className="kit-band__text">
          {eyebrow ? <p className="kit-band__eyebrow">{eyebrow}</p> : null}
          <h1 id={titleId} className="kit-band__title">{title}</h1>
          {lead ? <p className="kit-band__lead">{lead}</p> : null}
        </div>
        {beside}{actions ? <div className="kit-band__actions">{actions}</div> : null}
      </div>
      {children}
    </section>
  );
}

export interface NeedItem { id: string; count: number; late?: boolean; what: string; where: string; /** Work without a clock: it stands lower and smaller, under its own line. */ quiet?: boolean }

/** What needs a person, most urgent first, with the reason for the chosen one beside it (on a phone: right under it). */
export function NeedsBoard({ label, items, chosen, onChoose, children }: {
  label: string; items: NeedItem[]; chosen: string; onChoose: (id: string) => void; children: ReactNode;
}) {
  const ordered = [...items.filter((i) => !i.quiet), ...items.filter((i) => i.quiet)];
  const at = ordered.findIndex((i) => i.id === chosen);
  const firstQuiet = ordered.findIndex((i) => i.quiet);
  // the figures' column is as wide as the longest figure, so none runs into its words
  const digits = Math.max(2, ...items.map((i) => i.count.toLocaleString("en-US").length));
  return (
    <div className="kit-needs" style={{ "--kit-digits": digits } as CSSProperties}>
      <div className="kit-needs__list" role="group" aria-label={label}>
        {firstQuiet > 0 ? <p className="kit-needs__also" style={{ order: firstQuiet * 2 - 1 }}>When there is time</p> : null}
        {ordered.map((it, i) => (
          <button key={it.id} type="button" className={`kit-part kit-need${it.late ? " kit-need--late" : ""}${it.quiet && firstQuiet > 0 ? " kit-need--quiet" : ""}`} aria-pressed={it.id === chosen} style={{ order: i * 2 }} onClick={() => onChoose(it.id)}>
            <span className={`kit-need__count${it.late ? " kit-need__count--late" : ""}`}>{it.count.toLocaleString("en-US")}</span>{" "}
            <span className="kit-need__words"><span className="kit-need__what">{it.what}</span>{" "}<span className="kit-need__where">{it.where}</span></span>
          </button>
        ))}
      </div>
      <div className="kit-needs__why" aria-live="polite" style={{ order: at * 2 + 1 }}>{children}</div>
    </div>
  );
}

export interface ReasonRow { key: string; name?: ReactNode; text: ReactNode; note?: ReactNode; tone?: "late" | "check"; onOpen?: () => void }

/** Why one thing needs a person: the finding, what it means, the few rows to start with, and the one action. */
export function Reason({ title, why, decide, rows, action, foot }: { title: string; why: string; /** The question to settle. */ decide?: string; rows: ReasonRow[]; action?: ReactNode; foot?: ReactNode }) {
  return (
    <>
      <h2 className="kit-reason__title">{title}</h2>
      <p className="kit-reason__why">{why}</p>
      {decide ? <p className="kit-reason__decide"><strong>To decide:</strong> {decide}</p> : null}
      <ul className="kit-reason__rows">
        {rows.map((r) => (
          <li key={r.key}>
            {r.name ? <span className="kit-reason__name">{r.name}</span> : null}
            {r.onOpen ? <button type="button" className="kit-reason__text kit-open" onClick={r.onOpen}>{r.text}</button> : <span className="kit-reason__text">{r.text}</span>}
            {r.note ? <span className={r.tone ? `kit-reason__note kit-${r.tone}` : "kit-reason__note"}>{r.note}</span> : null}
          </li>
        ))}
      </ul>
      {action || foot ? <div className="kit-reason__foot">{action}{foot ? <span className="kit-small">{foot}</span> : null}</div> : null}
    </>
  );
}

/** Sections side by side on a wide window, one under another on a narrow one. */
export function Columns({ children }: { children: ReactNode }) {
  return <div className="kit-columns">{children}</div>;
}

/** One finding of a page: its title says what was found, the line under it what it is counted over. */
export function Insight({ title, note, children, testId }: { title: string; note?: ReactNode; children: ReactNode; testId?: string }) {
  return (
    <section className="kit-insight" data-testid={testId}>
      <h2 className="kit-insight__title">{title}</h2>
      {note ? <p className="kit-insight__note">{note}</p> : null}
      <div className="kit-insight__body">{children}</div>
    </section>
  );
}

export interface DueRow { key: string; day: string; when: string; tone?: "today"; items: Array<{ key: string; label: string; about: string; onOpen: () => void }>; more?: number }

/** The days on which something is due, soonest first: a day with nothing takes no room. */
export function DueList({ label, days }: { label: string; days: DueRow[] }) {
  return (
    <ol className="kit-due" aria-label={label}>
      {days.map((d) => (
        <li key={d.key} className={d.tone ? `kit-due__row kit-due__row--${d.tone}` : "kit-due__row"}>
          <span className="kit-due__day"><strong>{d.day}</strong> <span>{d.when}</span></span>
          <span className="kit-due__items">
            {d.items.map((q) => <button key={q.key} type="button" className="kit-part kit-due__item" title={`${q.label} ${q.about}`.trim()} onClick={q.onOpen}><strong>{q.label}</strong>{q.about ? <> <span>{q.about}</span></> : null}</button>)}
            {d.more ? <span className="kit-due__more">and {d.more} more</span> : null}
          </span>
        </li>
      ))}
    </ol>
  );
}

const share = (value: number, of: number) => `${of > 0 ? Math.max(0, Math.min(100, (value / of) * 100)) : 0}%`;

/** How far each kind has come: one bar per row, all to one scale, with the figures in words. */
export function ProgressRows({ rows, most, legend }: {
  rows: Array<{ key: string; name: string; /** What stands before the name; `tone`: the colour of the bar. */ sign?: ReactNode; tone?: string; words: string; done: number; doing: number; left: number }>; most: number;
  legend: { done: string; doing: string; left: string };
}) {
  const used = (k: "doing" | "left") => rows.some((r) => r[k] > 0);
  return (
    <>
      <ul className="kit-progress">
        {rows.map((r) => (
          <li key={r.key} className={r.tone ? `kit-tone--${r.tone}` : undefined}>
            {r.sign}
            <span className="kit-progress__line"><span className="kit-progress__name">{r.name}</span> <span>{r.words}</span></span>
            <span className="kit-progress__bar" aria-hidden="true">
              {(["done", "doing", "left"] as const).map((k) => (r[k] > 0 ? <span key={k} className={`kit-fill kit-fill--${k}`} style={{ width: share(r[k], most) }} /> : null))}
            </span>
          </li>
        ))}
      </ul>
      <p className="kit-legend" aria-hidden="true">
        <span><i className="kit-fill kit-fill--done" />{legend.done}</span>
        {used("doing") ? <span><i className="kit-fill kit-fill--doing" />{legend.doing}</span> : null}
        {used("left") ? <span><i className="kit-fill kit-fill--left" />{legend.left}</span> : null}
      </p>
    </>
  );
}

/** A part of the band with its own finding and one small action. `panel`: its content stands on a panel of its own. */
export function BandPart({ id, title, note, action, panel, testId, children }: { id: string; title: string; note?: string; action?: ReactNode; panel?: boolean; testId?: string; children?: ReactNode }) {
  return (
    <section className="kit-band-part" aria-labelledby={id} data-testid={testId}>
      <div className="kit-band-part__head"><h2 id={id}>{title}</h2>{note ? <p>{note}</p> : null}{action}</div>
      {panel ? <div className="kit-band-part__panel">{children}</div> : children}
    </section>
  );
}

export interface HorizonMark { key: string; label: string; /** Said while it is pointed at, and to a screen reader. */ about: string; late?: boolean; /** Only an approval is left. */ ready?: boolean; /** Where it stands on the work board: the mark has the colour it has there. */ stage?: "app" | "engineer" | "send"; onOpen: () => void }
export interface HorizonDay { key: string; name: string; date: string; tone?: "late" | "today"; /** A day off with nothing due: drawn narrow. */ slim?: boolean; /** Its place among the month, for a day with nothing due: the number alone. */ short?: string; marks: HorizonMark[] }

/** How many marks stand on one another before the next column begins (what is late) or the rest is a number (a day). */
const TALL = 5;
const WIDEST = 3;

/**
 * EVERY DATED QUESTION ON ITS DAY: one pressable mark each, what is late first, then the days ahead (the design the owner approved on
 * 24 Dec 2026). A full mark has a reply to approve, a lighter one has none yet; the line under the days says what is pointed at.
 */
export function Horizon({ label, days, legend, hint, onMore, week = false }: {
  /** A week only: every day of it stands even where there is little room. */ week?: boolean; label: string; days: HorizonDay[]; legend: Array<{ key: string; look: string; words: string }>; hint: string; onMore: () => void;
}) {
  const [said, setSaid] = useState<string | null>(null);
  const wide = (d: HorizonDay) => (d.tone === "late" ? Math.min(WIDEST, Math.max(1, Math.ceil(d.marks.length / TALL))) : 1);
  const room = (d: HorizonDay) => TALL * wide(d);
  const columns = days.map((d) => (d.slim ? "minmax(20px, 0.4fr)" : d.marks.length === 0 ? "minmax(28px, 0.7fr)" : `minmax(${72 * wide(d)}px, ${wide(d)}fr)`)).join(" ");
  return (
    <div className={week ? "kit-horizon kit-horizon--week" : "kit-horizon"}>
      <ol className="kit-horizon__days" aria-label={label} style={{ "--kit-days": columns } as CSSProperties} onPointerLeave={() => setSaid(null)}>
        {days.map((d, at) => {
          const shown = d.marks.length > room(d) ? d.marks.slice(0, room(d) - 1) : d.marks;
          const more = d.marks.length - shown.length;
          return (
            <li key={d.key} className={`kit-horizon__day${d.tone ? ` kit-horizon__day--${d.tone}` : ""}${d.slim ? " kit-horizon__day--slim" : ""}${d.marks.length === 0 ? " kit-horizon__day--empty" : ""}`}>
              <span className="kit-horizon__stack" style={{ gridTemplateColumns: `repeat(${wide(d)}, minmax(0, 1fr))` }}>
                {more > 0 ? <button type="button" className="kit-part kit-mark kit-mark--more" onClick={onMore} aria-label={`${more} more, ${d.name} ${d.date}`}>+{more}</button> : null}
                {shown.map((m, i) => (
                  <button key={m.key} type="button" className={`kit-part kit-mark${m.late ? " kit-mark--late" : ""}${m.stage ? ` kit-portion--${m.stage}` : m.ready ? " kit-mark--ready" : ""}`} aria-label={m.about}
                    style={{ "--kit-at": at + i } as CSSProperties} onClick={m.onOpen} onPointerEnter={() => setSaid(m.about)} onFocus={() => setSaid(m.about)} onBlur={() => setSaid(null)}>{m.label}</button>
                ))}
              </span>
              <span className="kit-horizon__name"><strong>{d.name}</strong> {d.marks.length === 0 && d.short ? d.short : d.date}</span>
            </li>
          );
        })}
      </ol>
      <p className="kit-horizon__only">Only days with something due are drawn here.</p>
      <div className="kit-horizon__foot">
        <p className={said ? "kit-horizon__said" : "kit-horizon__said kit-horizon__said--hint"}>{said ?? hint}</p>
        <p className="kit-legend">{legend.map((l) => <span key={l.key}><i className={`kit-mark ${l.look}`} aria-hidden="true" />{l.words}</span>)}</p>
      </div>
    </div>
  );
}

/** Two counts beside each other per week, one scale; both figures stand over their bars. */
export function PairBars({ label, names, weeks }: { label: string; names: [string, string]; weeks: Array<{ key: string; name: string; about: string; values: [number, number] }> }) {
  const most = Math.max(1, ...weeks.flatMap((w) => w.values));
  return (
    <>
      <p className="kit-legend" aria-hidden="true"><span><i className="kit-fill kit-fill--came" />{names[0]}</span><span><i className="kit-fill kit-fill--went" />{names[1]}</span></p>
      <ol className="kit-bars kit-bars--pair" aria-label={label}>
        {weeks.map((w) => (
          <li key={w.key} className="kit-pair" title={w.about}>
            <span className="kit-pair__bars">
              {w.values.map((v, i) => (
                <span key={names[i]} className="kit-bar"><span className="kit-bar__value"><span className="sr-only">{names[i]}: </span>{v.toLocaleString("en-US")}</span>
                  <span className="kit-bar__track" aria-hidden="true"><span className={i === 0 ? "kit-fill--came" : "kit-fill--went"} style={{ height: share(v, most) }} /></span></span>
              ))}
            </span>
            <span className="kit-bar__name">{w.name}</span>
          </li>
        ))}
      </ol>
    </>
  );
}

/** One upright bar per day; the figure stands over its bar. */
export function DayBars({ label, days }: { label: string; days: Array<{ key: string; name: string; value: number; strong?: boolean }> }) {
  const most = Math.max(1, ...days.map((d) => d.value));
  return (
    <ol className="kit-bars" aria-label={label}>
      {days.map((d) => (
        <li key={d.key} className={d.strong ? "kit-bar kit-bar--strong" : "kit-bar"}>
          <span className="kit-bar__value">{d.value.toLocaleString("en-US")}</span>
          <span className="kit-bar__track" aria-hidden="true"><span style={{ height: share(d.value, most) }} /></span>
          <span className="kit-bar__name">{d.name}</span>
        </li>
      ))}
    </ol>
  );
}

/** Names ranked by a count, the longest bar first. */
export function RankBars({ rows }: { rows: Array<{ key: string; name: ReactNode; value: number; /** The figure in words, with what can be pressed about it. */ words: ReactNode }> }) {
  const most = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ol className="kit-rank">
      {rows.map((r) => (
        <li key={r.key}>
          <span className="kit-rank__name">{r.name}</span>
          <span className="kit-rank__track" aria-hidden="true"><span style={{ width: share(r.value, most) }} /></span>
          <span className="kit-rank__words">{r.words}</span>
        </li>
      ))}
    </ol>
  );
}

/** What happened, newest first. */
export function Feed({ rows }: { rows: Array<{ key: string; when: string; text: ReactNode }> }) {
  return <ol className="kit-feed">{rows.map((r) => <li key={r.key}><span className="kit-feed__when">{r.when}</span> <span>{r.text}</span></li>)}</ol>;
}

/** Reports of others: what one could mean first and largest, the report's own title below it, where and when it stood small. */
export function PressList({ rows }: { rows: Array<{ key: string; lead: string | null; leadName: string; title: ReactNode; words: string | null; source: ReactNode }> }) {
  return (
    <ol className="kit-press-list">
      {rows.map((r) => (
        <li key={r.key}>
          {r.lead ? <p className="kit-press-list__lead"><small>{r.leadName}</small> {r.lead}</p> : null}
          <p className="kit-press-list__title">{r.title}</p>
          {r.words ? <p>{r.words}</p> : null}
          <p className="kit-press-list__source">{r.source}</p>
        </li>
      ))}
    </ol>
  );
}

/** What a person has to settle: one low tile each, the figure first. */
export function NeedTiles({ label, tiles }: { label: string; tiles: Array<{ id: string; count: number; what: string; words: string; pressed: boolean; onPress: () => void }> }) {
  return (
    <div className="kit-tile-group" role="group" aria-label={label}>
      <h2 className="kit-tile-group__name">{label}</h2>
      <div className="kit-need-tiles">
        {tiles.map((t) => (
          <button key={t.id} type="button" className="kit-part kit-need-tile" aria-pressed={t.pressed} onClick={t.onPress} data-testid={`need-${t.id}`}>
            <span className="kit-need-tile__count">{t.count.toLocaleString("en-US")}</span>{" "}
            <span className="kit-need-tile__text"><span className="kit-need-tile__what">{t.what}</span>{" "}<span className="kit-need-tile__words">{t.words}</span></span>
          </button>
        ))}
      </div>
    </div>
  );
}

/** What the app does by itself, said as how far it came: one quiet line of its own. A part with nothing left opens nothing. */
export function ReadTiles({ label, tiles }: { label: string; tiles: Array<{ id: string; what: string; words: string; rest: string; pressed: boolean; onPress?: () => void }> }) {
  return (
    <div className="kit-read" role="group" aria-label={label}>
      <h2 className="kit-read__name">{label}</h2>
      {tiles.map((t) => (
        <button key={t.id} type="button" className="kit-part kit-read__part" aria-pressed={t.pressed} disabled={!t.onPress} onClick={t.onPress} data-testid={`need-${t.id}`}>
          {t.what}: {t.words.charAt(0).toLowerCase() + t.words.slice(1)}{t.rest ? <>. <span className="kit-read__rest">{t.rest}</span></> : null}
        </button>
      ))}
    </div>
  );
}

/** The search field of a band. */
export function BandSearch({ id, label, value, placeholder, onChange }: { id: string; label: string; value: string; placeholder?: string; onChange: (value: string) => void }) {
  return (
    <div className="kit-band-search">
      <label htmlFor={id}>{label}</label>
      <input id={id} type="search" value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

/** The line over a list: what it holds, and at the other end how it is shown. */
export function ListBar({ children, views, label }: { children: ReactNode; views: ReactNode; label: string }) {
  return <div className="kit-list-bar"><div>{children}</div><div role="group" aria-label={label}>{views}</div></div>;
}

/** A list with the record of the chosen row beside it (under it on a narrow window). `busy`: another list was asked for; the old one
 *  stands back until it is here, with the words over it. */
export function ListAndRecord({ list, record, label, busy, wide = false }: { list: ReactNode; record: ReactNode; label: string; busy?: string; /** The record is something to read: it stands in the list's place until it is closed. */ wide?: boolean }) {
  return (
    <div className={wide && record ? "kit-desk kit-desk--wide" : "kit-desk"}>
      <div className={busy ? "kit-desk__list kit-desk__list--busy" : "kit-desk__list"}>
        <p className="kit-busy" role="status">{busy ? <><i aria-hidden="true" />{busy}</> : null}</p>
        <div aria-busy={busy ? true : undefined}>{list}</div>
      </div>
      {record ? <aside className="kit-desk__record" aria-label={label}>{record}</aside> : null}
    </div>
  );
}

/** A table whose rows open a record: the chosen row is marked, its first cell is the button; a press anywhere on the row opens it too. */
export function RecordTable({ caption, columns, rows, wide = false }: {
  /** More than four columns: the first keeps a third, the others share the rest. */ wide?: boolean;
  caption: string; columns: Array<{ key: string; label: string; sort?: "ascending" | "descending" | null; onSort?: () => void }>;
  rows: Array<{ key: string; chosen: boolean; onChoose: () => void; /** The sign of what it is. */ sign?: ReactNode; /** The title. */ first: ReactNode; /** The number and what else tells the row apart. */ second: ReactNode; /** Said in the second line where the third column has no room. */ tight?: ReactNode; /** What is still to settle, last in the line. */ note?: ReactNode; /** A box to tick it with others. */ pick?: { label: string; on: boolean; onToggle: () => void }; /** Stands under the row before it. */ under?: boolean; /** Rows folded under this one. */ more?: { label: string; open: boolean; onToggle: () => void }; cells: ReactNode[] }>;
}) {
  return (
    <div className="kit-record-wrap">
      <table className={wide ? "kit-table kit-record-table kit-record-table--wide" : "kit-table kit-record-table"}>
        <caption className="sr-only">{caption}</caption>
        <thead><tr>{columns.map((c) => (
          <th key={c.key} scope="col" aria-sort={c.sort ?? undefined}>
            {c.onSort ? <button type="button" className="kit-part kit-sort" onClick={c.onSort}>{c.label}<span aria-hidden="true">{c.sort === "ascending" ? " ↑" : c.sort === "descending" ? " ↓" : ""}</span></button> : c.label}
          </th>
        ))}</tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.key} data-chosen={r.chosen || undefined} data-under={r.under || undefined} onClick={(e) => { if (!(e.target as Element).closest("button, a, input, label")) r.onChoose(); }}>
            <td className={r.pick ? "kit-record-pick" : undefined}>
              {r.pick ? <label><input type="checkbox" checked={r.pick.on} aria-label={r.pick.label} onChange={r.pick.onToggle} /></label> : null}
              <button type="button" className={`kit-part kit-record-open${r.sign ? " kit-record-open--sign" : ""}`} aria-current={r.chosen ? "true" : undefined} onClick={r.onChoose}>
                {r.sign}<span className="kit-record-open__first">{r.first}</span>{" "}<span className="kit-record-open__second">{r.second}{r.tight ? <span className="kit-record-open__tight">, {r.tight}</span> : null}{r.note}</span>
              </button>
              {r.more ? <button type="button" className="kit-part kit-record-more" aria-expanded={r.more.open} onClick={r.more.onToggle}>{r.more.label}</button> : null}
            </td>
            {r.cells.map((cell, i) => <td key={i} data-label={columns[i + 1]?.label}>{cell}</td>)}
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}

/** The head of a record: its number, its title, one line on what it is, and what can be done with it. */
export function RecordHead({ number, title, sign, children, actions, titleRef }: { number: ReactNode; sign?: ReactNode; title: string; children?: ReactNode; actions?: ReactNode; titleRef?: Ref<HTMLHeadingElement> }) {
  return (
    <header className={sign ? "kit-record-head kit-record-head--sign" : "kit-record-head"}>
      {sign}
      <p className="kit-record-head__number">{number}</p>
      <h2 className="kit-record-head__title" ref={titleRef} tabIndex={-1}>{title}</h2>
      {children ? <p className="kit-record-head__about">{children}</p> : null}
      {actions ? <div className="kit-row kit-gap-2">{actions}</div> : null}
    </header>
  );
}

/** Something to read, and beside it what to do about it (under it on a narrow window). */
export function ReadBeside({ paper, beside }: { paper: ReactNode; beside: ReactNode }) {
  return <div className="kit-read"><div>{paper}</div><div>{beside}</div></div>;
}

/** What is done, what comes next, what is left: `at` is the step that is on, `left` the earlier steps that were not taken. */
export function Steps({ label, names, at, left = [] }: { label: string; names: string[]; at: number; left?: number[] }) {
  const done = (i: number) => i < at && !left.includes(i);
  return (
    <ol className="kit-way" aria-label={label}>
      {names.map((name, i) => <li key={name} data-at={done(i) ? "done" : undefined} aria-current={i === at ? "step" : undefined}>{i + 1}. {name}{done(i) ? <span className="sr-only"> (done)</span> : null}</li>)}
    </ol>
  );
}

/** A letter as it reads on paper. */
export function Paper({ label, children }: { label: string; children: ReactNode }) {
  return <article className="kit-paper" aria-label={label}>{children}</article>;
}

/** Points to decide, numbered: each a question with what follows from yes and from no. */
export function Choices({ rows }: { rows: Array<{ key: string; question: ReactNode; yes?: ReactNode; no?: ReactNode; more?: ReactNode }> }) {
  return (
    <ol className="kit-choices">
      {rows.map((r) => <li key={r.key}><div><strong>{r.question}</strong>{r.yes ? <span><strong>Yes:</strong> {r.yes}</span> : null}{r.no ? <span><strong>No:</strong> {r.no}</span> : null}{r.more}</div></li>)}
    </ol>
  );
}

/** A part of a record with its small heading. */
export function RecordPart({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  return <section className="kit-record-part"><h3>{title}</h3>{note ? <p className="kit-small">{note}</p> : null}{children}</section>;
}

/** Names and values, each value with where it was read (or why it is empty). */
export function Facts({ rows }: { rows: Array<{ key: string; name: string; value: ReactNode; from?: ReactNode; missing?: boolean }> }) {
  return (
    <dl className="kit-facts">
      {rows.map((r) => (
        <div key={r.key}><dt>{r.name}</dt><dd><span className={r.missing ? "kit-facts__missing" : "kit-facts__value"}>{r.value}</span>{r.from ? <span className="kit-facts__from">{r.from}</span> : null}</dd></div>
      ))}
    </dl>
  );
}

/** Files side by side in one record: each opens its own, with what tells them apart. */
export function Files({ rows }: { rows: Array<{ key: string; name: string; note: string; onOpen: () => void }> }) {
  return (
    <ul className="kit-files">
      {rows.map((r) => <li key={r.key}><button type="button" className="kit-open" onClick={r.onOpen}>{r.name}</button><span className="kit-small">{r.note}</span></li>)}
    </ul>
  );
}

/** Choices in one flow, kept beside their own kind by a wider gap: name and count, no boxes. */
export function ChipGroups({ label, first, last, groups }: { label: string; first?: ReactNode; last?: ReactNode; groups: Array<{ name: string; chips: ReactNode }> }) {
  return (
    <div className="kit-chip-groups" role="group" aria-label={label}>
      {first}
      {groups.map((g) => <div key={g.name} className="kit-chip-group" role="group" aria-label={g.name}>{g.chips}</div>)}
      {last}
    </div>
  );
}

/** One choice of `ChipGroups`: its name, and how many papers its list holds. */
export function CountChip({ name, count, pressed, onPress, testId }: { name: string; count: string; pressed: boolean; onPress: () => void; testId?: string }) {
  return <button type="button" className="kit-part kit-count-chip" aria-pressed={pressed} onClick={onPress} data-testid={testId}>{name} <span>{count}</span></button>;
}

/** Something asked for is on its way, said over the page where it is seen from any place in a long list. It shows after a moment, so a
 *  quick answer brings no flicker. */
export function OnItsWay({ children }: { children: ReactNode }) {
  return <p className="kit-busy kit-on-its-way" role="status">{children ? <><i aria-hidden="true" />{children}</> : null}</p>;
}

/** What still asks for a look, on the row's second line; the full sentence on pointing. */
export function RowNote({ children, why }: { children: ReactNode; why: string }) {
  return <>{" "}<span className="kit-record-note" title={why}>{children}</span></>;
}

/** What a row is, in its family's colour. */
export function TypeLabel({ children, family }: { children: ReactNode; family: string }) {
  return <span className={`kit-type kit-tone--${family}`}>{children}</span>;
}
