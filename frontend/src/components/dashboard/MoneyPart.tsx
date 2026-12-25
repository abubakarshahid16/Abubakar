/**
 * MONEY AND RISK FOR COMPANY (owner, 25 Dec 2026: "business insight", cost control, our benefit). Three things a manager can use: where money or
 * time may be asked of us and what to do so as not to lose our position (Claude's reading, one press, an engineer or contract person checks);
 * what a delay costs and what we may hold on to, in dollars worked out by code from words proven on their page; and the days that decide about money. The
 * price cut is an estimate in whole weeks and says so, and what the app does not hold is said. A server without it, or a reader who may not see it: the part stays away.
 */
import { useCallback, useEffect, useState } from "react";

import { readMoney, startMoney, type Money, type TermPage } from "../../api/money";
import type { Today, TodayCard } from "../../api/today";
import { formatSaudi, saudiDay } from "../../format/when";
import { Fold, LinkButton, Small, Stack, Table } from "../kit/Kit";
import { Insight } from "../kit/KitInsight";
import { Decisions, type Decision } from "../kit/KitManager";
import { Curve, Meaning, PagePart, Sums, TimeLimits, TimeLine, TimeWords, WideAndNarrow } from "../kit/KitStanding";
import { curveOf, daysTitle, dollars, heldName, heldNote, heldUse, lateNote, dayInWords, meansRows, nextDay, NOT_OURS, lateTitle, NO_LATE, LATE_CLAIM, limitWords, missingWords, momentsOf, moneyTitle, paperWord, stepNote, stepRows, termsNote, where } from "./moneyWords";
import { PaperSign } from "../kit/PaperSign";
import { familyOf } from "../register/typeFamily";
import { openPage } from "../openPage";
import { LETTERS } from "../../routing";
import type { Target } from "./needsYou";
import { answeredWords, ReadingAsk, Said, useReading } from "./TodayPart";
import { longDay } from "./workTargets";

type Open = (to: Target) => void;
const TITLE = "Money and risk for KJO";
const QUESTION = "Where can we lose money, and what should we do?";

const Page = ({ at }: { at: TermPage }) => <LinkButton title={at.name} onClick={() => openPage({ documentId: at.document_id, page: at.page, name: at.name, quote: at.quote })}>{where(at)}</LinkButton>;

/** The first sentence of a longer text: what a reading of before the short lines says at once. */
export const firstSentence = (text: string) => /^.+?[.!?](?=\s+[A-Z]|$)/.exec(text)?.[0] ?? text;
const openWords = (name: string) => { const w = paperWord(name); return /^Letter L-\S+$/.test(w) ? `Open letter ${w.slice(7)}` : /^Letters /.test(w) ? "Open the letters" : "Open the paper"; };

/** The letter a text names: "L-74" and "L-00074" are the same one, "SAES-L-100" is a standard. */
const letterIn = (text: string | null | undefined) => /(?<!\bSA[A-Z]{2,3}-)\bL-0*(\d+)\b/i.exec(text ?? "")?.[1];

/** One button for the paper or question it is about first; the others as links. A point about a letter opens that letter, whatever questions it
 *  rests on too; when the letter is not among its papers, the button opens the letters. */
export function actOn(c: TodayCard, onOpen: Open) {
  const letter = letterIn(c.title) ?? letterIn(c.do), own = (name: string) => letter !== undefined && letterIn(name.replace(/\.\w+$/, "")) === letter;
  const papers = c.papers ?? [], lead = papers.some((p) => own(p.name));
  const list = letter !== undefined && !lead ? [{ key: "letters", name: "the letters", title: undefined as string | undefined, go: `Find letter L-${letter.padStart(5, "0")}`, onOpen: () => onOpen({ view: "technicalQueries", search: LETTERS }) }] : [];
  const paper = (p: (typeof papers)[number]) => ({ key: `${p.document_id}-${p.page}`, name: paperWord(p.name, p.page), title: p.name as string | undefined, go: openWords(p.name), onOpen: () => openPage({ documentId: p.document_id, page: p.page, name: p.name, quote: p.quote }) });
  const all = [...list, ...papers.filter((p) => own(p.name)).map((p) => ({ ...paper(p), go: `Open letter L-${letter!.padStart(5, "0")}` })), ...c.questions.map((q) => ({ key: q.id, name: q.ref, title: undefined as string | undefined, go: `Open ${q.ref}`, onOpen: () => onOpen({ view: "technicalQueries", id: q.id }) })),
    ...papers.filter((p) => !own(p.name)).map(paper)];
  return { rest: all.slice(1), go: all[0]?.go, onGo: all[0]?.onOpen };
}

/** The reason, the papers and who read it, for who wants to know more than the two lines. */
function Why({ c, by, rest }: { c: TodayCard; by: string; rest: ReturnType<typeof actOn>["rest"] }) {
  return (
    <Stack gap={2}>
      {c.text ? <Small>{c.text}</Small> : null}
      {rest.length > 0 ? <Small>It rests on: {rest.map((r, i) => <span key={r.key}>{i ? "; " : ""}<LinkButton title={r.title} onClick={r.onOpen}>{r.name}</LinkButton></span>)}</Small> : null}
      <Small>{c.questions.length === 0 && c.papers?.[0] ? `In ${paperWord(c.papers[0].name, c.papers[0].page)}. ` : ""}{by}.</Small>
    </Stack>
  );
}

/** Under the cards: one line that says whose words these are, and the longer reading behind a fold. Its title names what is in it, so what
 *  speaks against the cards is never hidden without a word; when a point was taken back, or none is left, all of it stands open. */
function Reading({ t, by }: { t: Today; by: string }) {
  const said = <Said t={t} by={t.cards.length === 0 ? `${by}.` : undefined} />;
  return (
    <div className="kit-money__reading">
      <Small>{by}. The contract person checks it before anyone acts. Letters that came later are not in it.{t.note?.includes("Not proven") ? " Some of its figures are not proven: they are named below." : ""}</Small>
      {t.cards.length === 0 || t.dropped > 0 ? said : <Fold title="What to decide, what speaks against it, and what the AI could not check" testId="money-reading">{said}</Fold>}
    </div>
  );
}

/** The money part's figures and reading, and its points as cards: the first one that is a risk stands among the day's decisions (`lead`), the others here. */
export function useMoneyPart(today: string | undefined, onOpen: Open) {
  const [money, setMoney] = useState<Money | null>(null);
  useEffect(() => { if (!today) return undefined; let here = true; void readMoney().then((r) => { if (here && r.ok) setMoney(r.data); }); return () => { here = false; }; }, [today]);
  const read = useCallback(() => readMoney().then((r) => (r.ok ? { ...r, data: r.data.reading } : r)), []);
  const start = useCallback(() => startMoney().then((r) => (r.ok ? { ...r, data: r.data.reading } : r)), []);
  const reading = useReading(read, start, !!today), t = reading.today;
  const made = t?.state === "ready" && t.made_at ? t.made_at : null;
  const day = made ? saudiDay(made) ?? today : today, on = day === today || !day ? "today" : longDay(day);
  const by = made ? `The AI\u2019s reading, ${on} at ${formatSaudi(made).split(", ")[1] ?? ""}` : "";
  const cards = (made ? t!.cards : []).map((c, i): Decision => { const { rest, ...act } = actOn(c, onOpen); return {
    key: `money-${i}`, title: c.title, stake: c.short ?? (c.text ? firstSentence(c.text) : undefined), advice: c.do ?? undefined, known: answeredWords(c), tone: c.tone === "risk" ? "late" as const : undefined, when: c.tone === "risk" ? "Risk" : "To check",
    note: c.proven === false ? "The app could not prove this point from a contract, a letter or a contractor\u2019s question." : undefined,
    who: c.tag || "nobody named yet", why: <Why c={c} by={by} rest={rest} />, ...act }; });
  const at = cards.findIndex((c) => c.when === "Risk");
  // it stands apart from the reading, among what is counted: so it says itself whose words it is, of when, and who checks
  const lead: Decision | undefined = at < 0 ? undefined : { ...cards[at]!, when: "Most at risk", sign: <PaperSign type="contract" family={familyOf("contract")} />, note: `${by}. The contract person checks it before anyone acts.${cards[at]!.note ? ` ${cards[at]!.note}` : ""}` };
  return { money, says: at < 0 ? undefined : { ids: t!.cards[at]!.questions.map((q) => q.id), time: `${on} at ${formatSaudi(made!).split(", ")[1] ?? ""}`, note: cards[at]!.note }, waiting: !today || reading.waiting, reading, made, by, lead, cards: cards.filter((_, i) => i !== at) };
}

export function MoneyPart({ part: { money, reading, made, by, lead, cards } }: { part: ReturnType<typeof useMoneyPart> }) {
  const t = reading.today;
  if (!money || (!money.terms && !t)) return null;
  const terms = money.terms, gone = missingWords(money), late = terms?.late ?? null, next = terms ? nextDay(terms) : undefined;
  const held = (terms?.held ?? []).filter((h) => h.id !== "delay" || !late); // the price cut has its own picture
  const said = made ? <Reading t={t!} by={by} /> : null;
  return (
    <PagePart id="money-title" title={TITLE}>
      {terms ? (
        <>
          <Small>{termsNote(terms)}</Small>
          <WideAndNarrow>
            {late ? (
              <Insight testId="money-late" title={lateTitle(late)} note={<>{lateNote(late)} <Page at={late.at} /></>}>
                <Meaning label="What a late finish means" rows={meansRows(late.means)} />
                <Curve label="Price cut for a late plant" unit="weeks late" points={curveOf(late)} />
                <Small>{NOT_OURS}</Small>
                <Fold title="How the price cut is worked out" testId="money-steps">
                  <Table scroll caption="Price cut for a late plant, step by step" columns={["Weeks late", "For each week", "US$ a week", "Added up", "US$ in all", "Where"]}
                    rows={stepRows(late).map((r) => ({ key: r.key, cells: [r.weeks, r.rate, r.week, r.sum, r.usd, <Page key="at" at={r.at} />] }))} />
                  <Small>{stepNote(terms)} <Page at={terms.price_at} /></Small>
                </Fold>
              </Insight>
            ) : <Insight testId="money-late" title="What a delay costs is not shown"><Small>{NO_LATE}</Small></Insight>}
            {held.length > 0 ? <Insight testId="money-held" title={moneyTitle(terms)} note={heldNote()}>
              <Sums rows={held.map((h) => ({ key: h.id, sum: dollars(h.usd), name: heldName(h.id), words: <>{heldUse(h.id, h.percent, money.missing)}. {h.means?.for_us ? `${h.means.for_us} ` : null}<Page at={h.at} /></> }))} />
            </Insight> : null}
          </WideAndNarrow>
          {terms.days.length + terms.limits.length > 0 ? (
            <Insight testId="money-days" title={daysTitle(terms)}>
              <Stack gap={4}>
                {next ? <Meaning label={`What ${dayInWords(next.day)} means`} rows={meansRows(next.means, dayInWords(next.day))} /> : null}
                <TimeLine label="Days that decide about money" moments={momentsOf(terms).map((m) => ({ key: m.key, when: m.when, name: m.name, gap: m.gap, state: m.state, words: <TimeWords lines={m.lines} source={m.at ? <Page at={m.at} /> : null} /> }))} />
                {terms.limits.length > 0 ? <TimeLimits rows={terms.limits.flatMap((l) => { const w = limitWords(l.id, l.days); return w ? [{ key: l.id, name: w.name, words: l.means?.for_us ? `${w.words}. ${l.means.for_us}` : w.words, source: <Page at={l.at} /> }] : []; })} note={terms.limits.some((l) => l.id === "claim_notice") ? LATE_CLAIM : undefined} /> : null}
              </Stack>
            </Insight>
          ) : null}
        </>
      ) : null}
      {cards.length > 0 ? <Fold title={`${cards.length} more ${cards.length === 1 ? "point" : "points"} about money: ${cards.map((c) => c.title).join("; ")}`} testId="money-more"><Decisions id="money-more-title" title={lead ? "After the point among today\u2019s decisions" : "What the AI found"} decisions={cards} /></Fold> : null}
      {said}
      {t ? <ReadingAsk reading={reading} again={!!made} question={QUESTION} busy="The AI is reading the questions, the letters and the contract. This takes a few minutes." what={made ? "The AI reads everything again. This takes a few minutes." : "The AI reads the questions, the letters and the contract, and answers in a few minutes. The contract person checks it before anyone acts."} /> : null}
      {gone ? <Small>{gone}</Small> : null}
    </PagePart>
  );
}
