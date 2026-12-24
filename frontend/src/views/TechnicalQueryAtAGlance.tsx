/** WHERE THE DECISION STANDS, at the top of an opened question (walk of 24 Dec 2026: the page runs over five screens, and what holds the
 *  approval stood far down it). It counts only what the page itself lists below, and each line leads to its place. It decides nothing:
 *  the points, their reasons and the approval stay where they are, in plain sight. */
import { LinkButton, Notice } from "../components/kit/Kit";

/** The parts of the page a line leads to. */
export const PLACES = { reply: "query-reply", decide: "query-decide-first", held: "query-held", revisions: "query-revisions", points: "query-points", decision: "query-decision" } as const;

const go = (id: string) => document.getElementById(id)?.scrollIntoView?.({ block: "start", behavior: "smooth" });
const n = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;

/** `hold`: something else keeps the approval shut; its reason stands beside the Approve button. */
export interface OpenPoints { hold: boolean; decide: number; held: number; revisions: number; points: number }

export function AtAGlance({ open }: { open: OpenPoints }) {
  const lines = [
    { id: PLACES.decide, count: open.decide, words: n(open.decide, "point that COMPANY must decide first", "points that COMPANY must decide first") },
    { id: PLACES.held, count: open.held, words: n(open.held, "sentence to check beside its source", "sentences to check beside their sources") },
    { id: PLACES.revisions, count: open.revisions, words: n(open.revisions, "document whose revision is not confirmed", "documents whose revision is not confirmed") },
    { id: PLACES.points, count: open.points, words: n(open.points, "point from the app's own checks", "points from the app's own checks") },
    { id: PLACES.decision, count: open.hold ? 1 : 0, words: "The approval is held: the reason stands beside the Approve button" },
  ].filter((l) => l.count > 0);
  return (
    <div data-testid="at-a-glance" className="mt-4">
      <Notice tone={lines.length > 0 ? "warn" : "info"} title={lines.length > 0 ? "Before you approve" : "The reply waits for your decision"}>
        {lines.length > 0
          ? <ul className="list-disc space-y-1 pl-5">{lines.map((l) => <li key={l.id}><LinkButton tone="action" onClick={() => go(l.id)}>{l.words}</LinkButton></li>)}</ul>
          : <p>The app lists no open point. Read the reply, then decide.</p>}
        <p className="mt-2"><LinkButton tone="action" weight="semibold" onClick={() => go(PLACES.reply)}>Read the reply</LinkButton> · <LinkButton tone="action" weight="semibold" onClick={() => go(PLACES.decision)}>Go to the decision</LinkButton></p>
      </Notice>
    </div>
  );
}
