/**
 * One button for the owner's decision of 25 Dec 2026: contract papers, prices and letters are for the administrator only.
 *
 * It shows every such paper that a team or a person can still open, with a tick on each. Nothing changes until the person presses
 * Close and says yes; one press takes the last closing back. It closes exactly what is ticked: the other papers inside a merged file,
 * such as technical queries, stay open.
 */
import { useCallback, useEffect, useState } from "react";

import { hasArrayField, request } from "../../api/core";
import { Button, Card } from "../../components/kit/Kit";
import { formatWhen } from "../../format/when";
import { DangerAction } from "../AdminView";

interface Paper { document_id: string; filename: string; why: "contract" | "letter" | "unknown" | "file"; suggested: boolean; disciplines: string[]; people: number; stay_open: number }
interface Last { closing: string; at: string; documents: number }
type Answer = { items: Paper[]; last: Last | null };
type Done = { documents: number; still_shown_in?: string[]; last: Last | null };

const GROUPS: { why: Paper["why"]; word: string; hint?: string }[] = [
  { why: "contract", word: "Contract papers and prices", hint: "A drawing, list or query that only has \"Schedule A\" or the like in its name has no tick." },
  { why: "letter", word: "Letters", hint: "A letter that is filed as a query or a CFC has no tick, because the teams may work with it." },
  { why: "unknown", word: "Came with the contract, kind not known", hint: "The app could not tell what these are, and some may be technical papers. Those with a document number probably are, so they have no tick." },
  { why: "file", word: "Merged files that show such papers", hint: "The file itself closes. The papers inside that have no tick stay open." },
];

const papers = (n: number) => `${n.toLocaleString()} ${n === 1 ? "paper" : "papers"}`;
const openTo = (p: Paper) => [...p.disciplines, ...(p.people > 0 ? [p.people === 1 ? "1 person" : `${p.people} people`] : [])].join(", ");

export function ContractPapersSection({ onChanged }: { onChanged: () => void }) {
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [shown, setShown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  const load = useCallback(async () => {
    const r = await request<Answer>("/admin/contract-papers", undefined, hasArrayField("items"));
    if (!r.ok) { setFailure(r.disconnected ? "The app does not answer. Try again in a moment." : r.error.message); return; }
    setFailure(null);
    setAnswer(r.data);
    setTicked(new Set(r.data.items.filter((p) => p.suggested).map((p) => p.document_id)));
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function send(path: "close" | "reopen", body?: object) {
    setBusy(true); setFailure(null); setSaid(null);
    const r = await request<Done>(`/admin/contract-papers/${path}`, { method: "POST", ...(body ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}) });
    setBusy(false);
    if (!r.ok) { setFailure(r.disconnected ? "The app does not answer. Nothing may have changed: open this page again to see." : r.error.message); return; }
    const still = r.data.still_shown_in ?? [];
    const inside = `But some can still be read inside ${still.length === 1 ? "a merged file that is" : `${still.length} merged files that are`} open: ${still.slice(0, 3).join(", ")}${still.length > 3 ? " and more" : ""}. Close ${still.length === 1 ? "it" : "them"} from the list too.`;
    setSaid(path === "close"
      ? `${papers(r.data.documents)} closed. ${still.length === 0 ? "Only an administrator opens them now." : inside}`
      : `${papers(r.data.documents)} open again, as before.`);
    setShown(false);
    await load();
    onChanged();
  }
  const tick = (ids: string[], on: boolean) => setTicked((was) => { const now = new Set(was); for (const id of ids) if (on) now.add(id); else now.delete(id); return now; });

  if (answer === null) return failure ? <p role="alert" className="text-sm text-danger-500">{failure}</p> : null;
  const { items, last } = answer;
  const suggested = items.filter((p) => p.suggested).length;
  return (
    <Card>
      <div className="space-y-3" data-testid="contract-papers">
        <h3 className="text-sm font-semibold text-slateish-200">Contract papers, prices and letters</h3>
        <p className="text-sm text-slateish-300">
          {suggested > 0 ? `Teams or persons can still open ${papers(suggested)} of these kinds.` : "Every paper the app knows to be of these kinds is open to an administrator only."}
          {items.length > suggested && ` The app is not sure about ${papers(items.length - suggested)} more; ${items.length - suggested === 1 ? "it is" : "they are"} still open.`}
          {" "}New ones start closed.
        </p>
        <div className="flex flex-wrap items-center gap-3">
          {items.length > 0 && (
            <Button variant="secondary" size="sm" disabled={busy} aria-expanded={shown} onClick={() => setShown(!shown)}>
              {shown ? "Hide the list" : suggested > 0 ? "Close them to everyone but the administrator" : `Look at ${papers(items.length)} the app is not sure about`}
            </Button>
          )}
          {last && <DangerAction label={`Take back the closing of ${formatWhen(last.at)} (${papers(last.documents)})`} confirmLabel="Open again" question={`Open ${papers(last.documents)} again to those who could read them before?`} busy={busy} onConfirm={() => void send("reopen", { closing: last.closing })} />}
        </div>
        {said && <p role="status" className="text-sm text-slateish-200">{said}</p>}
        {failure && <p role="alert" className="text-sm text-danger-500">{failure}</p>}
        {shown && (
          <>
            {GROUPS.map((g) => {
              const rows = items.filter((p) => p.why === g.why);
              if (rows.length === 0) return null;
              const on = rows.filter((p) => ticked.has(p.document_id)).length;
              return (
                <fieldset key={g.why} className="space-y-1">
                  <legend className="text-sm font-medium text-slateish-200">{g.word}: {on.toLocaleString()} of {rows.length.toLocaleString()} ticked</legend>
                  {g.hint && <p className="text-xs text-slateish-400">{g.hint}</p>}
                  <div className="flex gap-3">
                    <Button variant="secondary" size="sm" onClick={() => tick(rows.map((p) => p.document_id), true)}>Tick all</Button>
                    <Button variant="secondary" size="sm" onClick={() => tick(rows.map((p) => p.document_id), false)}>No tick</Button>
                  </div>
                  <ul className="max-h-72 overflow-y-auto">
                    {rows.map((p) => (
                      <li key={p.document_id}>
                        <label className="flex items-start gap-2 py-1 text-sm text-slateish-200">
                          <input type="checkbox" checked={ticked.has(p.document_id)} onChange={(e) => tick([p.document_id], e.target.checked)} />
                          <span className="min-w-0 break-words">{p.filename}
                            <span className="block text-xs text-slateish-400">Open to {openTo(p)}{p.stay_open > 0 ? `. ${papers(p.stay_open)} inside stay open` : ""}</span>
                          </span>
                        </label>
                      </li>
                    ))}
                  </ul>
                </fieldset>
              );
            })}
            {ticked.size > 0
              ? <DangerAction label={`Close ${papers(ticked.size)}`} confirmLabel="Close" question={`Close ${papers(ticked.size)} to every team and person? Only an administrator opens them then.`} busy={busy} onConfirm={() => void send("close", { document_ids: [...ticked] })} />
              : <p className="text-sm text-slateish-400">Nothing is ticked.</p>}
          </>
        )}
      </div>
    </Card>
  );
}
