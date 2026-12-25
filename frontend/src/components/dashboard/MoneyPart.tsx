/**
 * MONEY AND RISK FOR COMPANY (owner, 25 Dec 2026: "business insight", cost control, our benefit). Three things a manager can use: where money or
 * time may be asked of us and what to do so as not to lose our position (Claude's reading, one press, an engineer or contract person checks);
 * what the contract gives us, in dollars worked out by code from words proven on their page; and the days that decide about money. The
 * price cut is an estimate in whole weeks and says so, and what the app does not hold is said. A server without it, or a reader who may not see it: the part stays away.
 */
import { useCallback, useEffect, useState } from "react";

import { readMoney, startMoney, type Money, type TermPage } from "../../api/money";
import type { TodayCard } from "../../api/today";
import { formatSaudi, saudiDay } from "../../format/when";
import { Fold, LinkButton, Small, Table } from "../kit/Kit";
import { Facts, Insight, RankBars } from "../kit/KitInsight";
import { Decisions, Pair } from "../kit/KitManager";
import { dayName, dayWhen, dayWords, dollars, heldName, heldNote, heldUse, lateNote, lateTitle, NO_LATE, limitTitle, limitWords, missingWords, moneyLead, moneyTitle, paperWord, stepNote, startWords, stepRows, where } from "./moneyWords";
import type { Target } from "./needsYou";
import { ReadingAsk, Said, useReading } from "./TodayPart";
import { longDay } from "./workTargets";

type Open = (to: Target) => void;
const TITLE = "Money and risk for KJO";
const QUESTION = "Where can we lose money, and what should we do?";

const paper = (id: string): Target => ({ view: "documents", search: `?open=${encodeURIComponent(id)}` });
const Page = ({ at, onOpen }: { at: TermPage; onOpen: Open }) => <LinkButton title={at.name} onClick={() => onOpen(paper(at.document_id))}>{where(at)}</LinkButton>;

/** One button for the paper or question it is about first; the others as links. */
function actOn(c: TodayCard, onOpen: Open) {
  const all = [...c.questions.map((q) => ({ key: q.id, name: q.ref, title: undefined as string | undefined, go: `Open ${q.ref}`, onOpen: () => onOpen({ view: "technicalQueries", id: q.id }) })),
    ...(c.papers ?? []).map((p) => ({ key: `${p.document_id}-${p.page}`, name: paperWord(p.name, p.page), title: p.name, go: p.page ? `Open the paper (see page ${p.page})` : "Open the paper", onOpen: () => onOpen(paper(p.document_id)) }))];
  return { about: all.slice(1), go: all[0]?.go, onGo: all[0]?.onOpen };
}

export function MoneyPart({ today, onOpen }: { today: string; onOpen: Open }) {
  const [money, setMoney] = useState<Money | null>(null);
  useEffect(() => { let here = true; void readMoney().then((r) => { if (here && r.ok) setMoney(r.data); }); return () => { here = false; }; }, []);
  const read = useCallback(() => readMoney().then((r) => (r.ok ? { ...r, data: r.data.reading } : r)), []);
  const start = useCallback(() => startMoney().then((r) => (r.ok ? { ...r, data: r.data.reading } : r)), []);
  const reading = useReading(read, start), t = reading.today;
  if (!money || (!money.terms && !t)) return null;
  const terms = money.terms, gone = missingWords(money);
  const made = t?.state === "ready" && t.made_at ? t.made_at : null;
  const day = made ? saudiDay(made) ?? today : today, on = day === today ? "today" : longDay(day);
  const by = made ? `Claude\u2019s reading, ${on} at ${formatSaudi(made).split(", ")[1] ?? ""}` : "";
  return (
    <div className="kit-money">
      <Decisions id="money-title" title={TITLE} lead={terms ? moneyLead(terms) : undefined} decisions={(made ? t!.cards : []).map((c, i) => ({ key: `${i}-${c.title}`, title: c.title, stake: c.text ?? undefined, tone: c.tone === "risk" ? "late" as const : undefined, when: c.tone === "risk" ? "Risk" : undefined,
        note: `${c.questions.length === 0 && c.papers?.[0] ? `In ${paperWord(c.papers[0].name)}. ` : ""}${by}. The contract person checks it before anyone acts.${c.proven === false ? " The app could not prove this point from a contract, a letter or a contractor\u2019s question." : ""}`,
        who: c.tag || "nobody named yet", ...actOn(c, onOpen) }))}>
        {made ? <Said t={t!} by={`${t!.cards.length === 0 ? `${by}. ` : ""}New letters since then are not included.`} /> : null}
        {t ? <ReadingAsk reading={reading} again={!!made} question={QUESTION} busy="Claude is reading the questions, the letters and the contract. This takes a few minutes." what="Claude reads the questions, the letters and the contract, and answers in a few minutes. The contract person checks it before anyone acts." /> : null}
      </Decisions>
      {terms ? (
        <>
          <Pair>
            <Insight testId="money-held" title={moneyTitle(terms)} note={heldNote(terms)}>
              <RankBars rows={terms.held.map((h) => ({ key: h.id, name: <>{heldName(h.id)}{" "}<small className="kit-small">{heldUse(h.id, h.percent, money.missing)}. <Page at={h.at} onOpen={onOpen} /></small></>, value: h.usd, words: <strong>{dollars(h.usd)}</strong> }))} />
            </Insight>
            {terms.late ? (
              <Insight testId="money-late" title={lateTitle(terms.late)} note={lateNote(terms.late)}>
                <RankBars rows={terms.late.points.map((p) => ({ key: String(p.weeks), name: `${p.weeks} weeks late`, value: p.usd, words: <strong>{dollars(p.usd)}</strong> }))} />
              </Insight>
            ) : <Small>{NO_LATE}</Small>}
          </Pair>
          {terms.late ? (
            <Fold title="How the price cut is worked out" testId="money-steps">
              <Table scroll caption="Price cut for a late plant, step by step" columns={["Weeks late", "For each week", "US$ a week", "Added up", "US$ in all", "Where"]}
                rows={stepRows(terms.late).map((r) => ({ key: r.key, cells: [r.weeks, r.rate, r.week, r.sum, r.usd, <Page key="at" at={r.at} onOpen={onOpen} />] }))} />
              <Small>{stepNote(terms)} <Page at={terms.price_at} onOpen={onOpen} /></Small>
            </Fold>
          ) : null}
          {terms.days.length + terms.limits.length > 0 ? <Insight testId="money-days" title="Days that decide about money" note={terms.start ? <>{startWords(terms)} <Page at={terms.start.at} onOpen={onOpen} /></> : undefined}>
            <Facts rows={[
              ...terms.days.map((d) => ({ key: d.id, name: dayName(d.id), value: dayWhen(d.day, d.left), from: <>{dayWords(d.id, d.left)} <Page at={d.at} onOpen={onOpen} /></> })),
              ...(terms.limits.length > 0 ? [{ key: "claims", name: "Claims", value: limitTitle(terms.limits), from: <>{terms.limits.map((l) => <span key={l.id}>{limitWords(l.id, l.days)} <Page at={l.at} onOpen={onOpen} /> </span>)}</> }] : []),
            ]} />
          </Insight> : null}
        </>
      ) : null}
      {gone ? <Small>{gone}</Small> : null}
    </div>
  );
}
