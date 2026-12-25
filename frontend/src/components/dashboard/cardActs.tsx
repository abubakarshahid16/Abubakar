/** What a card of the AI's reading opens, and the reason behind it: used by the day's decisions and by the reading for money. */
import type { TodayCard } from "../../api/today";
import { LinkButton, Small, Stack } from "../kit/Kit";
import { openPage } from "../openPage";
import { LETTERS } from "../../routing";
import { paperWord } from "./moneyWords";
import type { Target } from "./needsYou";

type Open = (to: Target) => void;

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
export function Why({ c, by, rest }: { c: TodayCard; /** Who read it and when, where the page does not say so over all of them. */ by?: string; rest: ReturnType<typeof actOn>["rest"] }) {
  return (
    <Stack gap={2}>
      {c.text ? <Small>{c.text}</Small> : null}
      {rest.length > 0 ? <Small>It rests on: {rest.map((r, i) => <span key={r.key}>{i ? "; " : ""}<LinkButton title={r.title} onClick={r.onOpen}>{r.name}</LinkButton></span>)}</Small> : null}
      <Small>{c.questions.length === 0 && c.papers?.[0] ? `In ${paperWord(c.papers[0].name, c.papers[0].page)}. ` : ""}{by ? `${by}.` : ""}</Small>
    </Stack>
  );
}
