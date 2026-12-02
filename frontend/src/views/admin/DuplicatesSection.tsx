/**
 * Corrective action 3 (owner, 2 Dec 2026): the Administration page's list of documents held twice, with the evidence (pages that
 * match, number and revision), and the two decisions: keep a link, or undo it. Nothing here deletes or merges a document: both stay
 * in the library with their own access; a link only lets search show one copy to a person who may open both. Every decision is
 * recorded under the administrator's name (`/api/admin/duplicates`). The check runs by itself when the app is idle; it can be paused.
 */
import { useCallback, useEffect, useState } from "react";

import { hasArrayField, request } from "../../api/core";
import { Button, Card, Notice, Row, SelectField, Small, Stack, Table } from "../../components/kit/Kit";

type Relation = "same_content" | "near_same_content" | "part_of" | "revision_of";
type State = "linked" | "suggested" | "confirmed" | "undone" | "withdrawn";

interface Side { id: string; name: string | null; held: boolean; pages: number | null; number: string | null; revision: string | null }
interface Link {
  id: number; relation: Relation; state: State; document: Side; other: Side; pages_matched: number; pages_close: number;
  numbers_differ: boolean; words: string; found_at: string; decided_by: string | null;
}
interface Progress { documents: number; to_fingerprint: number; to_check: number; paused: boolean; switched_on: boolean }
interface Counts { links: Record<Relation, Record<State, number>>; progress: Progress }

export const RELATION_WORDS: Record<Relation, string> = {
  same_content: "Same content",
  near_same_content: "Same content, extra pages",
  part_of: "Part of a larger document",
  revision_of: "Another revision",
};
export const STATE_WORDS: Record<State, string> = {
  linked: "Linked",
  suggested: "Waiting for you: the numbers differ",
  confirmed: "Kept by an administrator",
  undone: "Undone",
  withdrawn: "No longer the same",
};

const nf = new Intl.NumberFormat("en-GB");

function sideWords(side: Side): string {
  const name = side.name ?? "a document no longer held";
  const bits = [side.number, side.revision ? `revision ${side.revision}` : null, side.pages != null ? `${nf.format(side.pages)} pages` : null]
    .filter(Boolean);
  return bits.length ? `${name} (${bits.join(", ")})` : name;
}

export function DuplicatesSection() {
  const [counts, setCounts] = useState<Counts | null | "off">(null);
  const [links, setLinks] = useState<Link[] | null>(null);
  const [relation, setRelation] = useState<Relation | "">("same_content");
  const [failure, setFailure] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    const c = await request<Counts>("/admin/duplicates/count");
    if (!c.ok) {
      if (!c.disconnected && c.error.code === "not_found") setCounts("off");
      else setFailure(c.disconnected ? "The app's server is not running, so the list cannot be read." : c.error.message);
      return;
    }
    if (!c.data?.links || !c.data?.progress) { setFailure("The app's server sent an answer this page cannot read."); return; }
    setCounts(c.data);
    const query = relation ? `?relation=${relation}` : "";
    const l = await request<{ links: Link[] }>(`/admin/duplicates${query}`, undefined, hasArrayField("links"));
    if (l.ok) { setLinks(l.data.links); setFailure(null); } else setFailure(l.error.message);
  }, [relation]);
  useEffect(() => { void load(); }, [load]);

  async function decide(link: Link, action: "confirm" | "undo") {
    setBusy(`${action}-${link.id}`);
    const r = await request<{ state: State }>(`/admin/duplicates/${link.id}/${action}`, { method: "POST" });
    setBusy(null);
    if (!r.ok) { setFailure(r.error.message); return; }
    await load();
  }

  async function pause(paused: boolean) {
    setBusy("pause");
    const r = await request<{ progress: Progress }>("/admin/duplicates/scan", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ paused }),
    });
    setBusy(null);
    if (!r.ok) { setFailure(r.error.message); return; }
    await load();
  }

  if (counts === "off") return null;
  const progress = counts?.progress;
  const total = (rel: Relation) => (counts
    ? Object.entries(counts.links[rel] ?? {}).filter(([s]) => s === "linked" || s === "confirmed" || s === "suggested")
      .reduce((sum, [, n]) => sum + n, 0)
    : 0);
  return (
    <div data-testid="admin-duplicates">
      <Card title="Documents held twice" labelledBy="admin-duplicates-title">
        <Stack gap={3}>
        <Small>
          The same document can arrive twice: scanned again, saved again, sent by e-mail, or split from a larger file. The app compares
          the words on every page and links the copies. Nothing is deleted or merged: each copy keeps its own access. Search shows one
          copy only to a person who may open both. Two revisions of one document are never treated as copies.
        </Small>
        {failure && <Notice tone="problem">{failure}</Notice>}
        {counts === null && !failure && <Small>Reading the list…</Small>}
        {progress && (
          <div data-testid="admin-duplicates-progress">
            <Small>
              {!progress.switched_on
                ? "The check is switched off."
                : progress.to_fingerprint + progress.to_check === 0
                  ? `All ${nf.format(progress.documents)} documents have been compared.`
                  : `${nf.format(progress.to_fingerprint + progress.to_check)} of ${nf.format(progress.documents)} documents still to compare`
                    + (progress.paused ? " (paused)." : " (when the app is idle).")}
              {` Same content: ${nf.format(total("same_content") + total("near_same_content"))}. Part of a larger document: `
                + `${nf.format(total("part_of"))}. Revisions: ${nf.format(total("revision_of"))}.`}
            </Small>
          </div>
        )}
        {progress?.switched_on && (
          <Button size="sm" disabled={busy !== null} onClick={() => void pause(!progress.paused)}>
            {progress.paused ? "Resume the check" : "Pause the check"}
          </Button>
        )}
        <SelectField id="admin-duplicates-relation" label="Show" value={relation}
          onChange={(e) => setRelation(e.target.value as Relation | "")}>
          <option value="">Everything found</option>
          {(Object.keys(RELATION_WORDS) as Relation[]).map((rel) => <option key={rel} value={rel}>{RELATION_WORDS[rel]}</option>)}
        </SelectField>
        {links !== null && links.length === 0 && <Small>Nothing found of this sort.</Small>}
        {links !== null && links.length > 0 && (
          <Table
            caption="Documents held twice, and why they are linked"
            columns={["What", "This document", "Is linked to", "Why", "State", ""]}
            rows={links.map((link) => ({
              key: String(link.id),
              cells: [
                RELATION_WORDS[link.relation],
                sideWords(link.document),
                sideWords(link.other),
                link.words + (link.numbers_differ ? ". The recorded document numbers differ." : "."),
                STATE_WORDS[link.state] + (link.decided_by ? ` (${link.decided_by})` : ""),
                <Row key="actions" label={`Decide on link ${link.id}`}>
                  {link.state !== "confirmed" && (
                    <Button size="sm" disabled={busy !== null} onClick={() => void decide(link, "confirm")}>
                      {busy === `confirm-${link.id}` ? "Keeping…" : "Keep the link"}
                    </Button>
                  )}
                  {link.state !== "undone" && link.state !== "withdrawn" && (
                    <Button size="sm" disabled={busy !== null} onClick={() => void decide(link, "undo")}>
                      {busy === `undo-${link.id}` ? "Undoing…" : "Undo the link"}
                    </Button>
                  )}
                </Row>,
              ],
            }))}
          />
        )}
        </Stack>
      </Card>
    </div>
  );
}
