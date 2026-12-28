/** Claude's own reading of what to decide today (`/api/assistant/today`), started by one press. A server without it answers 404: the page
 *  then shows its counted figures only. */
import { request, type ShapeCheck } from "./client";

export interface TodayCard { title: string; text: string | null; tone: string; questions: Array<{ id: string; ref: string; /** What it is about, in words. */ about?: string | null; /** No quote from the contractor's own question connects it with the card's letter. */ beside?: boolean }>;
  /** False: no contract, standard or contractor text is quoted for it. */ proven?: boolean; /** A date or a mark; for the money question, who acts. */ tag?: string | null; /** The pages its quoted words stand on. */ papers?: Array<{ document_id: string; name: string; page: number | null; quote?: string | null }>;
  /** The letters it is about, the contractor's first; an older server names none. */ letters?: Array<{ letter: string; ref: string; ours: boolean; /** False: only quoted, no word of the card names it. */ named?: boolean; /** False: named only, so the card does not rest on it. */ quoted?: boolean }>;
  /** What is at stake, and the next step: one line each. A reading made before 25 Dec 2026, 12:00 has none. */ short?: string | null; do?: string | null;
  /** What it is about for KJO; null in an older reading. */ side?: "lose" | "save" | "delay" | "right" | null; /** What KJO can save or claim in the same matter. */ save?: string | null; /** The amount it is about, as a paper prints it; null: none is proven. */ sum?: string | null;
  /** The questions it speaks of that KJO has answered already. */ answered?: string[] }
export interface Today {
  /** Only who may open every question may see or start it. */ allowed: boolean;
  state: "none" | "running" | "ready" | "failed";
  made_at: string | null; headline: string | null; cards: TodayCard[];
  /** What speaks against it. Null too, with the headline, when a question it names changed since. */ against: string | null; decide: { what: string | null; who: string | null; by?: string | null; why?: string | null; then?: string | null } | null; limits: string | null;
  /** Cards left out because a question in them changed after `made_at`. */ dropped: number; note: string | null;
  /** The app looked again by itself then and found nothing new. */ looked_at?: string | null; /** What went wrong since the reading that is shown, which keeps its own time. */ trouble?: string | null;
}

const STATES = ["none", "running", "ready", "failed"];
export const isToday: ShapeCheck = (b) => { const t = b as Today | null; return !!t && typeof t === "object" && typeof t.allowed === "boolean" && (!t.allowed || (STATES.includes(t.state) && (t.state !== "ready" || (Array.isArray(t.cards) && t.cards.every((c) => !!c && typeof c.title === "string" && Array.isArray(c.questions) && c.questions.every((q) => !!q && !!q.id && !!q.ref)))))); };

/** WHICH matter comes first: the server's one rule (`first_matter`), the same for this page and the assistant. Null names: nothing is proven. */
export interface First { of: "day" | "money" | null; index: number | null; title: string | null }
const isFirst: ShapeCheck = (b) => { const f = b as First | null; return !!f && typeof f === "object" && "of" in f && "title" in f; };
export const readFirst = () => request<First>("/assistant/first", undefined, isFirst);

export const readToday = () => request<Today>("/assistant/today", undefined, isToday);
export const startToday = () => request<Today>("/assistant/today", { method: "POST" }, isToday);
