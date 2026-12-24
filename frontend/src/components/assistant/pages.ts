/** What the assistant knows about the page it stands beside, and the words it reads as a wish to go somewhere. No request, no AI. */
import type { ViewId } from "../Shell";
import type { AssistantQuery } from "../../types/api";

export interface PageHelp { name: string; ask: readonly string[] }

const QUERIES = ["What needs my approval today?", "What is due next week?", "Latest CFC"] as const;
const LIBRARY = ["How many standards do we have?", "How many contracts do we have?", "How many documents do we have?"] as const;

/** The page's name as the menu says it, and questions that need no typing there. */
const PAGES: Partial<Record<ViewId, PageHelp>> = {
  dashboard: { name: "Dashboard", ask: QUERIES },
  technicalQueries: { name: "Technical Queries and CFCs", ask: QUERIES },
  documents: { name: "Documents", ask: LIBRARY },
  standards: { name: "Standards", ask: LIBRARY },
  review: { name: "Reviews", ask: ["How many reviews are signed?", ...QUERIES.slice(0, 2)] },
};

export function pageHelp(view: ViewId, title: string): PageHelp {
  return PAGES[view] ?? { name: title, ask: QUERIES };
}

const GO = /^(?:please\s+)?(?:open|go\s+to|take\s+me\s+to)\s+(?:the\s+)?(.+?)(?:\s+(?:page|screen))?\s*[.!?]*$/i;
const PLACES: readonly [RegExp, ViewId][] = [
  [/^dashboard$/i, "dashboard"], [/^(?:documents?|library)$/i, "documents"], [/^(?:standards?|rule\s*books?)$/i, "standards"],
  [/^reviews?$/i, "review"], [/^reports?$/i, "reports"], [/^deliverables?$/i, "deliverables"], [/^analysis(?:\s+hub)?$/i, "analysis"],
  [/^chat$/i, "chat"], [/^(?:technical\s+quer(?:y|ies)|tqs?(?:\s+and\s+cfcs?)?|cfcs?|queries|contractor\s+questions)(?:\s+and\s+cfcs?)?$/i, "technicalQueries"],
];

/** "Open the dashboard": the page meant, null when it is anything else ("open CFC-7" is asked of the records). */
export function pageMeant(text: string): ViewId | null {
  const to = GO.exec(text.trim())?.[1];
  return (to && PLACES.find(([words]) => words.test(to))?.[1]) || null;
}

/** Whether the person asked for one thing to be opened, so that a single query found is opened for them. */
export const asksToOpen = (text: string): boolean => GO.test(text.trim());

const SHOWN = /^\W*(?:please\s+)?(?:explain\s+(?:this|it)(?:\s+(?:query|question|tq|cfc))?|what\s+(?:is\s+)?(?:this|it)(?:\s+(?:query|question|tq|cfc))?(?:\s+about)?|what(?:\s+is|'s)\s+(?:missing|open|left)(?:\s+(?:here|in\s+this(?:\s+(?:query|question|tq|cfc))?))?|summari[sz]e\s+(?:this|it)(?:\s+(?:query|question|tq|cfc))?)\W*$/i;
/** A question the open query's own card answers, with no AI. */
export const cardAnswers = (text: string): boolean => SHOWN.test(text);

/** "TQ-09053" of a full reference: what the page's own heading says; the project's code stays out of a question. */
export const shortRef = (ref: string): string => /(?:TQ|CFC|IQ)-\d+$/i.exec(ref)?.[0] ?? ref;

const POINTS = /\b(?:this(?!\s+(?:week|month|quarter|year|morning|afternoon))|it|its|here|the\s+(?:question|query|reply|answer|contractor))\b/i;
const NAMES_ONE = /\b(?:tq|cfc|iq)[\s-]*\d/i;
/** The longest question the server takes. */
export const LONGEST = 500;

/** "What does the contract say about this?" beside an open query: the query is named in the question itself, so the person sees exactly
 *  what is asked. Its number and title only; a question about something else goes as typed. */
export function withQuery(text: string, query: Pick<AssistantQuery, "ref" | "title"> | null): string {
  if (!query || !POINTS.test(text) || NAMES_ONE.test(text)) return text;
  const head = (title: string) => `About ${shortRef(query.ref)}${title ? ` (${title})` : ""}: ${text}`;
  const whole = head(query.title);
  return whole.length <= LONGEST ? whole : head("").length <= LONGEST ? head("") : text;
}
