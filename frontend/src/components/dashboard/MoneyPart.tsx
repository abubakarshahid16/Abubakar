/**
 * MONEY AND RISK FOR COMPANY (owner, 25 Dec 2026: "business insight", cost control, our benefit). Three things a manager can use: where money or
 * time may be asked of us and what to do so as not to lose our position (Claude's reading, one press, an engineer or contract person checks);
 * what a delay costs and what we may hold on to, in dollars worked out by code from words proven on their page; and the days that decide about money. The
 * price cut is an estimate in whole weeks and says so, and what the app does not hold is said. A server without it, or a reader who may not see it: the part stays away.
 */
import { useCallback, useEffect } from "react";

import { useLast } from "./lastFigures";
import { readMoney, startMoney, type Money, type TermPage } from "../../api/money";
import type { Today } from "../../api/today";
import { formatSaudi, saudiDay } from "../../format/when";
import { Fold, LinkButton, Small, Stack, Table } from "../kit/Kit";
import { Insight } from "../kit/KitInsight";
import { Decisions, type Decision } from "../kit/KitManager";
import { Curve, Meaning, PagePart, Sums, TimeLimits, TimeLine, TimeWords, WideAndNarrow } from "../kit/KitStanding";
import { curveOf, daysTitle, dollars, heldName, heldNote, heldUse, lateNote, dayInWords, dayName, dayWords, gapWords, meansRows, nextDay, NOT_OURS, lateTitle, NO_LATE, LATE_CLAIM, limitWords, missingWords, momentsOf, moneyTitle, stepNote, stepRows, termsNote, where } from "./moneyWords";
import { PaperSign } from "../kit/PaperSign";
import { familyOf } from "../register/typeFamily";
import { openPage } from "../openPage";
import { actOn, firstSentence, matterOf, Why } from "./cardActs";
import type { Target } from "./needsYou";
import { answeredWords, ReadingAsk, Said, sumOf, useReading, type Point } from "./TodayPart";
import { longDay } from "./workTargets";

type Open = (to: Target) => void;
const TITLE = "Money and risk for KJO";
/** An older reading of the letters still stands, with its day, but does not lead the page. */
const FRESH_DAYS = 3;
const QUESTION = "Where can we lose money, and what should we do?";

const Page = ({ at }: { at: TermPage }) => <LinkButton title={at.name} onClick={() => openPage({ documentId: at.document_id, page: at.page, name: at.name, quote: at.quote })}>{where(at)}</LinkButton>;

/** Under the cards: one line that says whose words these are, and the longer reading behind a fold. Its title names what is in it, so what
 *  speaks against the cards is never hidden without a word; when a point was taken back, or none is left, all of it stands open. */
function Reading({ t, by, told }: { t: Today; by: string; /** The page has said already who read it, when, and who checks. */ told: boolean }) {
  const said = <Said t={t} by={t.cards.length === 0 ? `${by}.` : undefined} />;
  return (
    <div className="kit-money__reading">
      <Small>{told ? "" : `${by}. The contract person checks it before anyone acts. `}Letters that came after the reading are not in it.{t.note?.includes("Not proven") ? " Some of its figures are not proven: they are named below." : ""}</Small>
      {t.cards.length === 0 || t.dropped > 0 || told ? said : <Fold title="What to decide, what speaks against it, and what the AI could not check" testId="money-reading">{said}</Fold>}
    </div>
  );
}

/** The money part's figures and reading, and its points as cards: the first one that is a risk stands among the day's decisions (`lead`), the others here. */
export function useMoneyPart(today: string | undefined, onOpen: Open) {
  const [money, setMoney] = useLast<Money | null>("money", null);
  useEffect(() => { if (!today) return undefined; let here = true; void readMoney().then((r) => { if (here) setMoney(r.ok ? r.data : null); }); return () => { here = false; }; }, [today, setMoney]);
  const read = useCallback(() => readMoney().then((r) => (r.ok ? { ...r, data: r.data.reading } : r)), []);
  const start = useCallback(() => startMoney().then((r) => (r.ok ? { ...r, data: r.data.reading } : r)), []);
  const reading = useReading("money-reading", read, start, !!today), t = reading.today;
  const made = t?.state === "ready" && t.made_at ? t.made_at : null;
  const day = made ? saudiDay(made) ?? today : today, on = day === today || !day ? "today" : longDay(day);
  const by = made ? `The AI\u2019s reading, ${on} at ${formatSaudi(made).split(", ")[1] ?? ""}` : "";
  const age = day && today ? (Date.parse(today) - Date.parse(day)) / 86_400_000 : 0;
  const points = (made ? t!.cards : []).map((c, i): Point => { const { rest, ...act } = actOn(c, onOpen); return { ids: matterOf(c), card: c, by: `${by}. The contract person checks it before anyone acts.`, shown: {
    key: `money-${i}`, title: c.title, sign: <PaperSign type="contract" family={familyOf("contract")} />, proven: c.proven, sum: sumOf(c), stake: c.short ?? (c.text ? firstSentence(c.text) : undefined), advice: c.do ?? undefined, known: answeredWords(c), tone: c.tone === "risk" ? "late" as const : undefined, when: c.tone === "risk" ? "Risk" : "To check",
    note: c.proven === false ? "The app could not prove this point from a contract, a letter or a contractor\u2019s question." : undefined,
    who: c.tag || "nobody named yet", why: <Why c={c} by={by} rest={rest} />, ...act } }; });
  const cards = points.map((p) => p.shown);
  const at = age > FRESH_DAYS ? -1 : cards.findIndex((c) => c.when === "Risk" && c.proven !== false); // what is old or not proven leads nothing
  // it stands apart from the reading, among what is counted: so it says itself whose words it is, of when, and who checks
  const lead: Decision | undefined = at < 0 ? undefined : { ...cards[at]!, when: "Most at risk", note: `${by}. The contract person checks it before anyone acts.${cards[at]!.note ? ` ${cards[at]!.note}` : ""}` };
  const calm = !!made && !reading.lost && !t!.trouble && t!.dropped === 0 && t!.cards.length > 0;
  return { money, points, sure: !!made && !reading.lost && !t!.trouble && t!.dropped === 0 && t!.cards.every((c) => !!c.side) && age <= FRESH_DAYS, old: age > FRESH_DAYS, /** Nothing went wrong, nothing is running, no point was taken back: its own lines may stand behind a fold. */ calm, unproven: t?.note?.includes("Not proven") ? /Not proven[^.]*(?:\.\d[^.]*)*\./.exec(t.note)?.[0] : undefined, time: made ? `${on} at ${formatSaudi(made).split(", ")[1] ?? ""}` : undefined, waiting: !today || reading.waiting, reading, made, by, lead };
}

/** Whose words the points about money are, what speaks against them, and how to ask again. */
export function MoneyReading({ part: { reading, made, by }, told = false }: { part: ReturnType<typeof useMoneyPart>; told?: boolean }) {
  const t = reading.today;
  return <>{made ? <Reading t={t!} by={by} told={told} /> : null}
      {t ? <ReadingAsk reading={reading} again={!!made} againWords="Read the letters and the contract again" question={QUESTION} busy="The AI is reading the questions, the letters and the contract. This takes a few minutes." what={made ? "The AI reads everything again. This takes a few minutes." : "The AI reads the questions, the letters and the contract, and answers in a few minutes. The contract person checks it before anyone acts."} /> : null}</>;
}

export function MoneyPart({ part, told = false, rightsTold = false }: { part: ReturnType<typeof useMoneyPart>; /** The reading of the money stands among the day's decisions. */ told?: boolean; /** The rights that run out are on the page above: the next day's meaning is not said again here. */ rightsTold?: boolean }) {
  const { money, points, reading, lead } = part, t = reading.today;
  if (!money || (!money.terms && !t)) return null;
  const terms = money.terms, gone = missingWords(money), late = terms?.late ?? null, next = terms ? nextDay(terms) : undefined;
  const held = (terms?.held ?? []).filter((h) => h.id !== "delay" || !late); // the price cut has its own picture
  const meaning = next ? <Meaning label={`What ${dayInWords(next.day)} means`} rows={meansRows(next.means, dayInWords(next.day))} /> : null;
  const limits = terms && terms.limits.length > 0 ? <TimeLimits rows={terms.limits.flatMap((l) => { const w = limitWords(l.id, l.days); return w ? [{ key: l.id, name: w.name, words: l.means?.for_us ? `${w.words}. ${l.means.for_us}` : w.words, source: <Page at={l.at} /> }] : []; })} note={terms.limits.some((l) => l.id === "claim_notice") ? LATE_CLAIM : undefined} /> : null;
  return (
    <PagePart id="money-title" title={TITLE}>
      {terms ? (
        <>
          <Small>{termsNote(terms)}</Small>
          <WideAndNarrow>
            {late ? (
              <Insight testId="money-late" title={lateTitle(late)} note={<>{lateNote(late)} <Page at={late.at} /></>}>
                <Curve label="Price cut for a late plant" unit="weeks late" points={curveOf(late)} />
                <Small>{NOT_OURS}</Small>
                <Meaning label="What a late finish means" rows={meansRows(late.means)} />
                <Fold title="How the price cut is worked out" testId="money-steps">
                  <Table scroll caption="Price cut for a late plant, step by step" columns={["Weeks late", "For each week", "US$ a week", "Added up", "US$ in all", "Where"]}
                    rows={stepRows(late).map((r) => ({ key: r.key, cells: [r.weeks, r.rate, r.week, r.sum, r.usd, <Page key="at" at={r.at} />] }))} />
                  <Small>{stepNote(terms)} <Page at={terms.price_at} /></Small>
                </Fold>
              </Insight>
            ) : <Insight testId="money-late" title="What a delay costs is not shown"><Small>{NO_LATE}</Small></Insight>}
            {held.length > 0 ? <Insight testId="money-held" title={moneyTitle(terms)} note={heldNote()}>
              <Stack gap={4}><Sums rows={held.map((h) => ({ key: h.id, sum: dollars(h.usd), name: heldName(h.id), words: <>{heldUse(h.id, h.percent, money.missing)}. {h.means?.for_us ? `${h.means.for_us} ` : null}<Page at={h.at} /></> }))} />{limits}</Stack>
            </Insight> : null}
          </WideAndNarrow>
          {terms.days.length + (held.length > 0 ? 0 : terms.limits.length) > 0 ? (
            <Insight testId="money-days" title={rightsTold ? "The contract\u2019s dates" : daysTitle(terms)}>
              <Stack gap={4}>
                {next && meansRows(next.means).length > 0 && !rightsTold ? meaning : null /* told among the rights that run out */}
                <TimeLine label="Days that decide about money" moments={momentsOf(terms).map((m) => ({ key: m.key, when: m.when, name: m.name, gap: m.gap, state: m.state, words: <TimeWords lines={m.lines} source={m.at ? <Page at={m.at} /> : null} /> }))} />
                {held.length > 0 ? null : limits}
              </Stack>
            </Insight>
          ) : null}
        </>
      ) : null}
      {!told && points.length > (lead ? 1 : 0) ? <Fold title={`More points about money: ${points.filter((p) => p.shown.key !== lead?.key).map((p) => p.shown.title).join("; ")}`} testId="money-more"><Decisions id="money-more-title" title={lead ? "After the point among today\u2019s decisions" : "What the AI found"} decisions={points.filter((p) => p.shown.key !== lead?.key).map((p) => p.shown)} /></Fold> : null}
      {told ? null : <MoneyReading part={part} />}
      {gone ? <Small>{gone}</Small> : null}
    </PagePart>
  );
}

/** What runs out next: the contract's next day, and how long the contractor has for a claim, each opening its page. */
export function rightsOf(money: Money | null): Decision[] {
  const t = money?.terms, d = t ? nextDay(t) : undefined, l = t?.limits.find((x) => x.id === "claim_notice"), claim = l ? limitWords(l.id, l.days) : null;
  const open = (at: TermPage) => ({ go: "Open the contract page", onGo: () => openPage({ documentId: at.document_id, page: at.page, name: at.name, quote: at.quote }) }), sign = <PaperSign type="contract" family={familyOf("contract")} />;
  return [
    ...(d ? [{ key: `right-${d.id}`, title: dayName(d.id), sign, when: d.left === 0 ? "Today" : `${dayInWords(d.day)}, ${gapWords(d)}`, tone: d.left <= 7 ? "late" as const : "soon" as const, stake: d.means?.for_us ?? dayWords(d.id, d.left)[0], advice: d.means?.do ?? undefined, who: d.means?.who ?? undefined, ...open(d.at) }] : []),
    ...(l && claim ? [{ key: "right-claim", title: `A claim: ${l.days} days to tell KJO`, sign, stake: `${claim.name}, ${claim.words}.${l.means?.for_us ? ` ${l.means.for_us}` : ""}`, advice: "Note the day of the event and the day each letter came.", ...open(l.at) }] : []),
  ];
}

/** The contract's next day for the first view: how many days are left, of all its days since the start of the work. */
export function runsOut(money: Money | null): { left: number; of?: number; name: string; when: string; words?: string; onGo: () => void } | undefined {
  const t = money?.terms, d = t ? nextDay(t) : undefined;
  return t && d ? { left: d.left, of: t.start ? Math.round((Date.parse(d.day) - Date.parse(t.start.day)) / 86_400_000) : undefined, name: dayName(d.id), when: dayInWords(d.day), words: d.means?.happens ?? dayWords(d.id, d.left)[0], onGo: () => openPage({ documentId: d.at.document_id, page: d.at.page, name: d.at.name, quote: d.at.quote }) } : undefined;
}
