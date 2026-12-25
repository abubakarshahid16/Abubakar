/**
 * THE PROJECT IN THE PUBLIC NEWS (owner, 25 Dec 2026): the newest reports the app found in the public press, each with its site and date, opened on
 * the page itself. It is the press, not a project record, and says so. An administrator types the public names to search for; without them nothing
 * is searched, and nobody else sees an empty part.
 */
import { useCallback, useEffect, useState } from "react";

import { lookForNews, readNews, setNewsWords, type News } from "../../api/news";
import { formatSaudi } from "../../format/when";
import { Button, Fold, Notice, Small, TextField } from "../kit/Kit";
import { Feed, Insight } from "../kit/KitInsight";
import { dayParts } from "./needsYou";

const ASK_AGAIN = 5_000;
const TRIES = 150; // a search and the opening of its pages take a few minutes
const SHOWN = 4;

const dated = (day: string | null) => {
  if (!day) return "Date not given";
  const p = dayParts(day.length === 7 ? `${day}-01` : day);
  return day.length === 7 ? `${p.month} ${day.slice(0, 4)}` : `${p.date} ${p.month.slice(0, 3)} ${day.slice(0, 4)}`;
};

function Reports({ items }: { items: News["items"] }) {
  return (
    <Feed rows={items.map((i) => ({ key: i.url, when: dated(i.day), text: (
      <>
        <a className="kit-link" href={i.url} target="_blank" rel="noopener noreferrer">{i.title}</a> <Small>{i.site}</Small>
        {i.what ? <p>{i.what}</p> : null}
        {i.means ? <p><strong>What it could mean for us:</strong> {i.means}</p> : null}
      </>
    ) }))} />
  );
}

export function NewsPart() {
  const [news, setNews] = useState<News | null>(null);
  const [typed, setTyped] = useState<string | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const [asked, setAsked] = useState(0);
  useEffect(() => { let here = true; void readNews().then((r) => { if (here && r.ok) setNews(r.data); }); return () => { here = false; }; }, []);
  const running = !!news?.running && asked < TRIES;
  useEffect(() => {
    if (!running) return undefined;
    let here = true;
    const t = setTimeout(() => void readNews().then((r) => { if (!here) return; if (r.ok) setNews(r.data); setAsked((n) => n + 1); }), ASK_AGAIN);
    return () => { here = false; clearTimeout(t); };
  }, [running, asked]);
  const send = useCallback(async (go: () => ReturnType<typeof readNews>) => {
    setRefused(null); setAsked(0);
    const r = await go();
    if (r.ok) { setNews(r.data); setTyped(null); } else setRefused(r.error.message);
  }, []);
  if (!news || (news.items.length === 0 && !news.may_set)) return null;
  const words = typed ?? news.words.join(", "), first = news.items.slice(0, SHOWN), rest = news.items.slice(SHOWN);
  const looked = news.looked_at ? `Last looked for on ${formatSaudi(news.looked_at)} Saudi time${news.fresh === null ? "" : news.fresh === 0 ? ", nothing new" : `, ${news.fresh} new`}.` : "";
  return (
    <Insight testId="news" title="The project in the public news" note={`From public web pages, not project records. The AI wrote the summaries: open the page before you rely on one. ${looked}`.trim()}>
      {news.items.length === 0 ? <Small>{news.words.length === 0 ? "Nothing is searched yet. Type the public names of the project below." : news.running ? "Looking for news now. This takes a few minutes." : news.looked_at ? "No report was found." : "News was not looked for yet."}</Small> : <Reports items={first} />}
      {rest.length > 0 ? <Fold title={`${rest.length} older ${rest.length === 1 ? "report" : "reports"}`} testId="news-more"><Reports items={rest} /></Fold> : null}
      {news.trouble ? <Notice tone="problem" title="The last search did not work">{news.trouble}</Notice> : null}
      {news.running && news.items.length > 0 ? <p role="status"><Small>Looking for news now. You can go on working.</Small></p> : null}
      {news.may_set ? (
        <Fold title="What is searched" testId="news-words">
          <TextField id="news-names" label="Public names of the project" value={words} maxLength={400} onChange={(e) => setTyped(e.target.value)}
            hint="Up to 6 names with commas between them, letters only. These words are the only thing that leaves this computer. The app looks once every morning." />
          {refused ? <Notice tone="problem" title="Not saved">{refused}</Notice> : null}
          <p className="kit-ask">
            <Button variant="primary" disabled={typed === null || running} onClick={() => void send(() => setNewsWords(words))}>Save and look now</Button>
            <Button disabled={news.words.length === 0 || running || !news.on || typed !== null} onClick={() => void send(lookForNews)}>Look now</Button>
            {news.on ? null : <Small>The search is switched off, or the AI is not connected.</Small>}
          </p>
        </Fold>
      ) : null}
    </Insight>
  );
}
