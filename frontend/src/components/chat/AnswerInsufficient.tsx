import type { AnswerView } from "./AnswerCardContent";
import { PassageLocation } from "./EvidencePanel";
import { asSentence, sourcesOf } from "./AnswerCardContent";
import { NOT_DETERMINED } from "./AnswerVerdict";
import { Button } from "../kit/Kit";

export function InsufficientAnswer({ view, onSelectSource }: { view: AnswerView; onSelectSource: (i: number) => void }) {
  const sources = sourcesOf(view);
  return <div className="surface-card rounded-[var(--radius-md)] border border-ink-600 bg-ink-850 p-4"><p className="text-sm font-semibold text-slateish-200">{NOT_DETERMINED}</p><p className="mt-1 text-sm text-slateish-400">{asSentence(view.reason ?? "nothing credible was retrieved")} Nothing was made up to fill the gap. This does not mean your papers are silent: ask again with other words, or name the paper.</p>{sources.length > 0 && <div className="mt-3"><p className="text-xs uppercase tracking-wide text-slateish-500">What was looked at, so you can decide for yourself</p><ul className="mt-1.5 space-y-1">{sources.map((p, i) => <li key={p.chunk_id}><Button variant="secondary" size="sm" onClick={() => onSelectSource(i)}><PassageLocation passage={p} /></Button></li>)}</ul></div>}</div>;
}
