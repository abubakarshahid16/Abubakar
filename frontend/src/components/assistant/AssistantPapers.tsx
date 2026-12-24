/** The papers a person asked to find, from the Documents page's own search: the same words, order and access; no AI. */
import type { RegisterRow } from "../../api/register";

const SHOWN = 5;

export interface FoundPapers { words: string; rows: RegisterRow[]; total: number; partial: boolean }

/** The papers that hold every word, else those that miss one (null: none does, or the search did not answer, so the question goes on to the assistant's engine). */
export async function findPapers(words: string): Promise<FoundPapers | null> {
  const { registerPage } = await import("../../api/register"); // read when first needed: it is no part of the first load
  const r = await registerPage({ q: words, sort: "best", limit: SHOWN });
  if (!r.ok || r.data.rows.length === 0) return null;
  return { words, rows: r.data.rows.slice(0, SHOWN), total: r.data.total, partial: r.data.partial_match === true };
}

export function AssistantPapers({ found, onAsk, busy }: { found: FoundPapers; onAsk: () => void; busy: boolean }) {
  const { words, rows, total, partial } = found;
  return (
    <section className="assistant-query" aria-label="Papers found">
      <p className="assistant-query__title">{total === 1 ? "One paper matches" : `${total} papers match`}</p>
      {partial && <p>No paper has all of these words. {total === 1 ? "This one has" : "These have"} all but one.</p>}
      <ul>
        {rows.map((r) => (
          <li key={r.document_id}>
            <a href={`/documents/${encodeURIComponent(r.document_id)}`}>{r.title || r.number || r.name}</a>
            <small> {[r.title ? r.number : null, r.type_words, r.revision ? `revision ${r.revision}` : null].filter(Boolean).join(" · ")}</small>
          </li>
        ))}
      </ul>
      <p>
        {total > rows.length && <><a href={`/documents?find=${encodeURIComponent(words)}`}>See all {total} in Documents</a>. </>}
        <button type="button" onClick={onAsk} disabled={busy}>Look inside the papers instead</button>
      </p>
    </section>
  );
}
