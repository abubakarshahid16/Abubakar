/** What a card of the AI's reading opens, and the reason behind it: used by the day's decisions and by the reading for money. */
import type { TodayCard } from "../../api/today";
import { LinkButton, Small, Stack } from "../kit/Kit";
import { openPage } from "../openPage";
import { letterSearch } from "../../routing";
import { paperWord } from "./moneyWords";
import type { Target } from "./needsYou";

type Open = (to: Target) => void;

/** The first sentence of a longer text: what a reading of before the short lines says at once. */
export const firstSentence = (text: string) => /^.+?[.!?](?=\s+[A-Z]|$)/.exec(text)?.[0] ?? text;
const openWords = (name: string) => { const w = paperWord(name); return /^Letter L-\S+$/.test(w) ? `Open letter ${w.slice(7)}` : /^Letters /.test(w) ? "Open the letters" : "Open the paper"; };

/** One button for what it is about first; the others as links. The server says which letter that is (`card_letters`): ours and the contractor's
 *  numbers both count from 1, so the page never guesses one from a sentence. A question its title names comes before a letter. */
export function actOn(c: TodayCard, onOpen: Open) {
  const papers = c.papers ?? [], letters = c.letters ?? [];
  const letter = (l: (typeof letters)[number]) => ({ key: `letter-${l.letter}`, only: l.quoted === false, name: l.ours ? `KJO letter ${l.ref}` : `letter ${l.ref}`, title: undefined as string | undefined, go: l.ours ? `Open KJO letter ${l.ref}` : `Open letter ${l.ref}`, onOpen: () => onOpen({ view: "technicalQueries", search: letterSearch(l.letter) }) });
  const question = (q: (typeof c.questions)[number]) => ({ key: q.id, only: false, name: q.ref, title: undefined as string | undefined, go: `Open ${q.ref}`, onOpen: () => onOpen({ view: "technicalQueries", id: q.id }) });
  const paper = (p: (typeof papers)[number]) => ({ key: `${p.document_id}-${p.page}`, only: false, name: paperWord(p.name, p.page), title: p.name as string | undefined, go: openWords(p.name), onOpen: () => openPage({ documentId: p.document_id, page: p.page, name: p.name, quote: p.quote }) });
  const own = c.questions.filter((q) => !q.beside), inTitle = own.filter((q) => c.title.includes(q.ref)), next = letters[0]?.named === false && letters.length > 1; // the letter it proves something from stands before one that is a next step only
  const named = next ? [] : letters.filter((l) => l.named !== false);
  const all = [...inTitle.map(question), ...named.map(letter), ...own.filter((q) => !inTitle.includes(q)).map(question), ...letters.filter((l) => !named.includes(l)).map(letter), ...papers.map(paper)];
  return { rest: all.slice(1), go: all[0]?.go, onGo: all[0]?.onOpen };
}
/** What makes two points one matter: a question, or the contractor's letter they are about. A letter that is only quoted counts where nothing else does. */
export function matterOf(c: TodayCard): string[] {
  const own = c.questions.filter((q) => !q.beside).map((q) => q.id), theirs = (c.letters ?? []).filter((l) => !l.ours), named = theirs.filter((l, i) => l.named !== false && (i === 0 || l.quoted !== false)); // the one it is about, and what it quotes: one that is only a next step joins no two cards
  return [...own, ...(named.length > 0 || own.length > 0 ? named : theirs.slice(0, 1)).map((l) => `letter-${l.letter}`)];
}

/** The reason, the papers and who read it, for who wants to know more than the two lines. */
export function Why({ c, by, rest }: { c: TodayCard; /** Who read it and when, where the page does not say so over all of them. */ by?: string; rest: ReturnType<typeof actOn>["rest"] }) {
  const links = (them: typeof rest) => them.map((r, i) => <span key={r.key}>{i ? "; " : ""}<LinkButton title={r.title} onClick={r.onOpen}>{r.name}</LinkButton></span>);
  const behind = rest.filter((r) => !r.only), named = rest.filter((r) => r.only); // a letter it only names proves nothing on the card
  return (
    <Stack gap={2}>
      {c.text ? <Small>{c.text}</Small> : null}
      {behind.length > 0 ? <Small>It rests on: {links(behind)}</Small> : null}
      {named.length > 0 ? <Small>It also names: {links(named)}</Small> : null}
      {c.questions.some((q) => q.beside) ? <Small>The AI also put {c.questions.filter((q) => q.beside).map((q) => q.ref).join(", ")} here. No quote on this card shows that it is about this letter.</Small> : null}
      <Small>{/* with several papers no page is called the place of the facts: the links above name them */ c.questions.length === 0 && c.papers?.length === 1 && c.papers[0] ? `In ${paperWord(c.papers[0].name, c.papers[0].page)}. ` : ""}{by ? `${by}.` : ""}</Small>
    </Stack>
  );
}
