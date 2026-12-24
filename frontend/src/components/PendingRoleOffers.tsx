/**
 * Documents page: papers with NO role whose kind the code decided. One offer for the parts of a split file, one for loose
 * papers: "N parts of one split file. Suggested use: contract document.". Shows nothing when there is no offer. An offer is never
 * a role: only the button writes one, through the existing role write (administrators only), for exactly the papers counted.
 */
import { useCallback, useEffect, useState } from "react";

import { classification as classificationApi } from "../api/documents";
import { type PendingRoleGroup, type PendingRoleSuggestions, ROLE_WORDS, pendingRoleSuggestions } from "../api/roleSuggestion";
import type { DocumentRole } from "../types/api";
import { Button, Notice } from "./kit/Kit";

const KIND_WORDS: Record<string, string> = {
  contract: "contract documents",
  standard: "standards",
  datasheet: "datasheets",
  procedure: "procedures",
  drawing: "drawings",
  transmittal: "transmittals",
  specification: "specifications",
};

/** One offer in plain words: what the group is, then the ONE role suggested for it ("4 parts of one split file. Suggested use: contract
 *  document."). A group says what it looks like only as its own description, never as a second claim beside another group's role. */
export function offerWords(g: PendingRoleGroup): string {
  const kind = KIND_WORDS[g.kind] ?? "documents of one sort";
  // a group the code read as parts of a contract says so: its role differs from loose papers of the same kind for exactly that reason
  const named = g.contract_part ? `${kind} that are parts of a contract` : kind;
  const what =
    g.scope === "package"
      ? `${g.count} ${g.count === 1 ? "part" : "parts"} of one split file (read as ${named})`
      : `${g.count} ${g.count === 1 ? "paper" : "papers"} with no use chosen (read as ${named})`;
  const guess = g.guesses > 0 ? `; ${g.guesses} ${g.guesses === 1 ? "is a guess" : "are guesses"} from the opening words` : "";
  const role = ROLE_WORDS[g.role] ?? g.role;
  return `${what}${guess}. Suggested use: ${role}.`;
}

/** `onDone` is told which papers got which role, so the page can update every count and card that shows a role. */
export function PendingRoleOffers({ onDone }: { onDone?: (documentIds: string[], role: DocumentRole) => void }) {
  const [offers, setOffers] = useState<PendingRoleSuggestions | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => setOffers(await pendingRoleSuggestions()), []);
  useEffect(() => {
    void load();
  }, [load]);
  if (!offers || offers.groups.length === 0) return null;
  const confirm = async (g: PendingRoleGroup) => {
    setBusy(true);
    setError(null);
    const r = await classificationApi.setRoleBulk({ document_ids: g.document_ids, document_role: g.role as DocumentRole });
    const failed = r.ok && Array.isArray(r.data.failed) ? r.data.failed : [];
    setBusy(false);
    if (r.ok && failed.length === 0) {
      await load();
      onDone?.(g.document_ids, g.role as DocumentRole);
    } else {
      setError("This was not saved for every paper. Try again.");
    }
  };
  return (
    <div data-testid="pending-role-offers">
      <Notice tone="warn" title={offers.total === 1 ? "The app has a suggestion for 1 paper: what it is for" : `The app has a suggestion for ${offers.total} papers: what they are for`}>
        {offers.groups.map((g) => (
          <p key={`${g.parent_id ?? "loose"}-${g.role}-${g.kind}`} data-testid="pending-role-offer">
            {offerWords(g)}{" "}
            {offers.can_confirm ? (
              <Button variant="secondary" size="sm" disabled={busy} onClick={() => void confirm(g)}>
                {g.sent < g.count ? `Save this for the first ${g.sent} of ${g.count}` : `Save this for these ${g.count}`}
              </Button>
            ) : (
              "An administrator can set it."
            )}
          </p>
        ))}
        {error && <p role="alert">{error}</p>}
      </Notice>
    </div>
  );
}
