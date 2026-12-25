import { useState } from "react";
import { Button } from "../components/kit/Kit";

/** "Ask Claude to correct it": the engineer says what is wrong, and Claude writes the whole reply again with that remark (25 Dec 2026).
 * The new reply waits for approval like every other; the present one stays among the earlier replies. */
/** What one remark may hold (`technical_query_remark.MAX_CHARS`). */
const LONGEST = 2000;

export function TechnicalQueryRemark({ busy, startOpen = false, remark, onRemark, onWrite }: { busy: boolean; startOpen?: boolean; remark: string; onRemark: (remark: string) => void; onWrite: (remark: string) => void }) {
  const [open, setOpen] = useState(startOpen);
  if (!open) return <div className="mt-3"><Button size="sm" data-testid="remark-open" disabled={busy} onClick={() => setOpen(true)}>Ask the AI to correct this reply</Button></div>;
  return (
    <div className="mt-3 max-w-prose" data-testid="remark">
      <label htmlFor="reply-remark" className="block text-sm font-semibold text-slateish-100">What should be different?</label>
      <textarea id="reply-remark" value={remark} rows={startOpen ? 8 : 4} onChange={(event) => onRemark(event.target.value)}
        className="mt-1 w-full rounded border border-ink-500 p-3 text-sm leading-6 text-slateish-100" />
      <p className="mt-1 text-xs text-slateish-400">The AI writes the whole reply again with your remark and checks it on the pages. It takes a few minutes. The new reply waits for approval; this one is kept. Nothing is sent to the contractor.</p>
      <p className="mt-1 text-xs text-slateish-400">For an older reply, the AI may not get the old text and then starts afresh from your remark. So write the remark in full: what is wrong, what is right, and what must stay.</p>
      {remark.trim().length > LONGEST ? <p role="alert" className="mt-1 text-sm text-danger-500">{remark.trim().length} characters: the remark may hold {LONGEST}. Shorten it.</p> : null}
      <div className="mt-2 flex flex-wrap gap-2">
        <Button variant="primary" size="sm" data-testid="remark-write" disabled={busy || !remark.trim() || remark.trim().length > LONGEST} onClick={() => { onWrite(remark.trim()); setOpen(false); }}>Write it again with my remark</Button>
        <Button size="sm" onClick={() => setOpen(false)}>Cancel</Button>
      </div>
    </div>
  );
}
