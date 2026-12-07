/**
 * The Administration page's "Project facts" section (owner order W19 section 9). Dates and notes that a PERSON confirmed (the owner
 * provisionally, an engineer, or read from a named page), kept apart from what the contract says. A change never overwrites: the old
 * line stays in the history, marked "replaced". Administrators write; the server decides who may read what.
 */
import { useCallback, useEffect, useState } from "react";

import { hasArrayField, request } from "../../api/core";
import { Button, Card, SelectField, TextField } from "../../components/kit/Kit";
import type { DocumentRole } from "../../types/api";

/** The contract role, typed so a wrong role name fails the type check (it was "contract" once: the list came back 422). */
const CONTRACT_ROLE: DocumentRole = "CONTRACT_DOCUMENT";

interface Fact {
  id: number; kind: string; kind_words: string; value: string; basis: string; basis_label: string;
  note: string | null; entered_by: string; entered_at: string; superseded_by: number | null; current: boolean;
}
interface Listing { items: Fact[]; kinds: { kind: string; words: string }[]; bases: string[] }
interface Contract { id: string; filename: string }

const BASIS_WORDS: Record<string, string> = {
  "owner-provided provisional": "Owner's provisional date (not from the contract)",
  "engineer-confirmed": "Confirmed by an engineer (not from the contract)",
  "from document": "Read from a page of a document",
};

export function ProjectFactsSection() {
  const [contracts, setContracts] = useState<Contract[] | null>(null);
  const [scope, setScope] = useState("");
  const [listing, setListing] = useState<Listing | null>(null);
  const [history, setHistory] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [replacing, setReplacing] = useState<Fact | null>(null);
  const [kind, setKind] = useState("effective_date");
  const [value, setValue] = useState("");
  const [basis, setBasis] = useState("owner-provided provisional");
  const [docId, setDocId] = useState("");
  const [page, setPage] = useState("");
  const [note, setNote] = useState("");

  useEffect(() => {
    void request<Contract[]>(`/documents?document_role=${CONTRACT_ROLE}&limit=200`, undefined, (b) => Array.isArray(b)).then((r) => {
      if (r.ok) setContracts(r.data); else setFailure(r.error.message);
    });
  }, []);

  const load = useCallback(async () => {
    if (!scope) { setListing(null); return; }
    const r = await request<Listing>(`/project-facts?scope_id=${encodeURIComponent(scope)}&history=${history}`, undefined, hasArrayField("items"));
    if (r.ok) { setListing(r.data); setFailure(null); } else setFailure(r.error.message);
  }, [scope, history]);
  useEffect(() => { void load(); }, [load]);

  async function save() {
    setBusy(true); setFailure(null);
    const path = replacing ? `/project-facts/${replacing.id}/supersede` : "/project-facts";
    const r = await request<Fact>(path, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        scope_id: scope, kind, value, basis, note: note || null,
        basis_document_id: basis === "from document" ? docId || null : null,
        basis_page: basis === "from document" && page ? Number(page) : null,
      }),
    });
    setBusy(false);
    if (r.ok) { setValue(""); setNote(""); setReplacing(null); await load(); } else setFailure(r.error.message);
  }

  function startReplace(f: Fact) { setReplacing(f); setKind(f.kind); setValue(f.value); setBasis(f.basis); setNote(""); }

  return (
    <div data-testid="project-facts"><Card title="Project facts" labelledBy="project-facts-title">
      <p className="mt-1 text-xs text-slateish-400">
        Dates a person has confirmed for a contract, such as the effective date or the notice to proceed. They are kept apart from
        what the contract says and are always shown with where they come from. Changing one keeps the old line in the history.
      </p>
      {failure && <p role="alert" className="mt-2 text-sm text-danger-500">{failure}</p>}
      <SelectField id="pf-contract" label="Contract" value={scope}
        onChange={(e) => { setScope(e.target.value); setReplacing(null); }}>
        <option value="">Choose a contract…</option>
        {(contracts ?? []).map((c) => <option key={c.id} value={c.id}>{c.filename}</option>)}
      </SelectField>
      {contracts !== null && contracts.length === 0 && <p className="mt-2 text-sm text-slateish-400">No contract is held that you may open.</p>}
      {scope && listing && (
        <>
          <label className="mt-2 flex items-center gap-2 text-xs text-slateish-400">
            <input type="checkbox" checked={history} onChange={(e) => setHistory(e.target.checked)} /> Show replaced lines too
          </label>
          {listing.items.length === 0 ? (
            <p data-testid="project-facts-empty" className="mt-2 text-sm text-slateish-400">No project facts entered yet.</p>
          ) : (
            <ul className="mt-2 divide-y divide-ink-700/70">
              {listing.items.map((f) => (
                <li key={f.id} data-testid="project-fact-row" className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                  <span className={f.current ? "text-slateish-200" : "text-slateish-400 line-through"}>
                    {f.kind_words}: <strong>{f.value}</strong>
                    <span className="ml-2 text-xs text-slateish-400">{BASIS_WORDS[f.basis] ?? f.basis}{f.basis === "from document" ? ` (${f.basis_label})` : ""}</span>
                    {f.note ? <span className="ml-2 text-xs text-slateish-400">{f.note}</span> : null}
                    {!f.current ? <span className="ml-2 text-xs">replaced</span> : null}
                  </span>
                  {f.current && <Button variant="secondary" size="sm" onClick={() => startReplace(f)}>Replace</Button>}
                </li>
              ))}
            </ul>
          )}
          <div className="mt-3 grid gap-2 text-sm text-slateish-200">
            <h3 className="font-semibold">{replacing ? `Replace the ${replacing.kind_words}` : "Add a fact"}</h3>
            <SelectField id="pf-kind" label="Kind" value={kind} disabled={replacing !== null} onChange={(e) => setKind(e.target.value)}>
              {listing.kinds.map((k) => <option key={k.kind} value={k.kind}>{k.words}</option>)}
            </SelectField>
            <TextField id="pf-value" label="Value" hint="Year-month-day, for example 2031-03-01" value={value} onChange={(e) => setValue(e.target.value)} />
            <SelectField id="pf-basis" label="Basis" hint="Where it comes from" value={basis} onChange={(e) => setBasis(e.target.value)}>
              {listing.bases.map((b) => <option key={b} value={b}>{BASIS_WORDS[b] ?? b}</option>)}
            </SelectField>
            {basis === "from document" && (
              <>
                <SelectField id="pf-doc" label="Document" value={docId} onChange={(e) => setDocId(e.target.value)}>
                  <option value="">Which document…</option>
                  {(contracts ?? []).map((c) => <option key={c.id} value={c.id}>{c.filename}</option>)}
                </SelectField>
                <TextField id="pf-page" label="Page" value={page} onChange={(e) => setPage(e.target.value)} />
              </>
            )}
            <TextField id="pf-note" label="Note" hint="Optional" value={note} onChange={(e) => setNote(e.target.value)} />
            <span className="flex gap-2">
              <Button variant="primary" size="sm" disabled={busy || !value} onClick={() => void save()}>{busy ? "Saving…" : replacing ? "Save the replacement" : "Add"}</Button>
              {replacing && <Button variant="secondary" size="sm" onClick={() => setReplacing(null)}>Cancel</Button>}
            </span>
          </div>
        </>
      )}
    </Card></div>
  );
}
