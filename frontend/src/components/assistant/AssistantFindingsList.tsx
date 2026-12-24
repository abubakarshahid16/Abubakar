/** What the contractors' questions tell the business: what was counted, what it means, what to decide, and its own records. */
import { useEffect, useState } from "react";

import { api } from "../../api/client";
import type { AssistantFindings } from "../../types/api";

export function useAssistantFindings(on: boolean): AssistantFindings | null {
  const [found, setFound] = useState<AssistantFindings | null>(null);
  useEffect(() => {
    if (!on) return;
    let gone = false;
    void api.assistantFindings().then((r) => { if (!gone && r.ok) setFound(r.data); });
    return () => { gone = true; };
  }, [on]);
  return found;
}

export function AssistantFindingsList({ found, onAsk, disabled }: { found: AssistantFindings; onAsk: (question: string) => void; disabled?: boolean }) {
  if (found.findings.length === 0) return null;
  return (
    <section className="assistant-findings" aria-label="What your records show">
      <h2>What your records show</h2>
      {found.findings.map((f) => (
        <details key={f.key}>
          <summary>{f.title}</summary>
          <p>{f.means}</p>
          <p><strong>To decide:</strong> {f.decide}</p>
          <ul>
            {f.queries.map((q) => <li key={q.id}><a href={`/technicalQueries/${encodeURIComponent(q.id)}`}>{q.ref}</a>{q.title && ` ${q.title}`}</li>)}
          </ul>
          {f.more > 0 && (f.ask
            ? <button type="button" disabled={disabled} onClick={() => onAsk(f.ask!)}>Show all {f.queries.length + f.more}</button>
            : <p className="assistant-note">{f.more} more are not named here.</p>)}
        </details>
      ))}
      {found.boundary && <p className="assistant-note">{found.boundary}</p>}
    </section>
  );
}
