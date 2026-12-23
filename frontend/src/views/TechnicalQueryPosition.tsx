/** COMPANY's usual position on cost and schedule, OFFERED beside the draft (lead-4's final design, 27 Nov 2026): the set sentence, a quiet
 *  hint when the request mentions money or time, and ONE action that adds the sentence to the engineer's own reply. The code never puts it
 *  in a draft; the engineer reads it, decides, and saves the reply as any other edit. Kit parts only. */
import { Button, Small } from "../components/kit/Kit";
import { plainMarkdown } from "./technicalQueryPlain";

/** The reply with the sentence as its last paragraph, added once (a second press changes nothing). */
export function withPositionLine(reply: string, line: string): string {
  const text = (reply ?? "").trimEnd();
  if (!line || text.includes(line)) return reply;
  return text ? `${text}\n\n${line}` : line;
}

type Position = { line: string; hint: string | null; reply_speaks?: boolean; proposed?: string | null; proposed_label?: string };

/** The AI's PROPOSED COMPANY position for this request (goal 22, 16 Dec 2026): taken out of the reply by the server, shown labelled, and
 *  added to the engineer's own reply only by the engineer's one press (never put in by code). */
function ProposedPosition({ position, canEdit, onAdd }: { position: Position; canEdit: boolean; onAdd: (line: string) => void }) {
  if (!position.proposed) return null;
  return (
    <div data-testid="position-proposed" className="mt-6 text-sm text-slateish-300">
      <p className="font-semibold text-slateish-200">{position.proposed_label || "Proposed position, engineer to confirm"}</p>
      <p className="mt-1 whitespace-pre-wrap text-slateish-100">{plainMarkdown(position.proposed)}</p>
      <div className="mt-2">
        {canEdit
          ? <Button variant="secondary" size="sm" data-testid="position-proposed-add" onClick={() => onAdd(position.proposed ?? "")}>Add this position to the reply</Button>
          : <Small>It can be added while the reply can still be changed; this one is past that step.</Small>}
      </div>
    </div>
  );
}

export function TechnicalQueryPosition({ position, canEdit, onAdd }: {
  position: Position | null | undefined;
  /** The engineer's own reply can be written now (the editor under Redo is open to them). */
  canEdit: boolean;
  /** Adds `line` (the usual sentence, or the AI's proposed position) to the engineer's own reply. */
  onAdd: (line: string) => void;
}) {
  if (!position?.line) return null;
  const proposed = <ProposedPosition position={position} canEdit={canEdit} onAdd={onAdd} />;
  // ONE cost / schedule message (builder H's table of the 34 queries, 27 Nov 2026, 6h and 6r): when the reply already states a position,
  // only that is said; otherwise the usual sentence, headed by the hint when the request mentions money or time
  if (position.reply_speaks) {
    return (
      <>{proposed}<div data-testid="position-offer" className="mt-6 text-sm text-slateish-300">
        <p data-testid="position-reply-speaks">The reply already states a cost or schedule position. Check it is COMPANY&rsquo;s before you approve.</p>
      </div></>
    );
  }
  return (
    <>{proposed}<div data-testid="position-offer" className="mt-6 text-sm text-slateish-300">
      <p data-testid={position.hint ? "position-hint" : undefined} className="font-semibold text-slateish-200">
        {position.hint ? `${position.hint.replace(/:.*$/, ".")} COMPANY\u2019s usual position:` : "COMPANY\u2019s usual position on cost and schedule"}
      </p>
      <p className="mt-1">&ldquo;{position.line}&rdquo;</p>
      <div className="mt-2">
        {canEdit
          ? <Button variant="secondary" size="sm" data-testid="position-add" onClick={() => onAdd(position.line)}>Add COMPANY&rsquo;s usual cost/schedule sentence</Button>
          : <Small>It can be added while the reply can still be changed; this one is past that step.</Small>}
      </div>
    </div></>
  );
}
