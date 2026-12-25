/** Public news of the project (`/api/news`): pages of the public press the app found, each with its site and date. A server without it answers 404. */
import { request, type ShapeCheck } from "./client";

export interface NewsItem {
  url: string; title: string; site: string;
  /** YYYY-MM-DD or YYYY-MM; null: the page printed none. */ day: string | null;
  /** The AI's summary of the page, and its opinion of what it could mean. */ what: string | null; means: string | null;
  first_seen: string;
}
export interface News {
  on: boolean; /** May this reader set the names and have news looked for now. */ may_set: boolean;
  /** The public names that are searched: the only words that leave the computer. */ words: string[]; items: NewsItem[];
  /** The last time it worked. */ looked_at: string | null; fresh: number | null; trouble: string | null; running: boolean;
}

const isNews: ShapeCheck = (b) => { const n = b as News | null; return !!n && typeof n === "object" && Array.isArray(n.words) && Array.isArray(n.items) && n.items.every((i) => !!i && /^https?:\/\//.test(i.url) && typeof i.title === "string" && typeof i.site === "string"); };

export const readNews = () => request<News>("/news", undefined, isNews);
export const lookForNews = () => request<News>("/news", { method: "POST" }, isNews);
export const setNewsWords = (words: string) => request<News>("/news/words", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ words }) }, isNews);
