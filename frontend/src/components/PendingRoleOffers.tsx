/**
 * Documents page: papers with NO role whose kind the code decided. One offer for the parts of a split file, one for loose
 * papers: "These N parts look like contract documents: set the role?". Shows nothing when there is no offer. An offer is never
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

export function offerWords(g: PendingRoleGroup): string {
  const named = KIND_WORDS[g.kind] ?? "documents of one sort";
  const what =
    g.scope === "package"
      ? `These ${g.count} parts of one split file look like ${named}`
      : `${g.count} ${g.count === 1 ? "paper has" : "papers have"} no role and ${g.count === 1 ? "looks" : "look"} like ${named}`;
  const guess = g.guesses > 0 ? ` (of these, ${g.guesses} ${g.guesses === 1 ? "is a guess" : "are guesses"} from the opening words)` : "";
  return `${what}${guess}. Set the role ${ROLE_WORDS[g.role] ?? g.role}?`;
}

export function PendingRoleOffers({ onDone }: { onDone?: () => void }) {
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
      onDone?.();
    } else {
      setError("The role was not set for every paper. Nothing was changed silently; try again.");
    }
  };
  return (
    <div data-testid="pending-role-offers">
      <Notice tone="warn" title={`${offers.total} papers have no role`}>
        {offers.groups.map((g) => (
          <p key={`${g.parent_id ?? "loose"}-${g.role}-${g.kind}`} data-testid="pending-role-offer">
            {offerWords(g)}{" "}
            {offers.can_confirm ? (
              <Button variant="secondary" size="sm" disabled={busy} onClick={() => void confirm(g)}>
                {g.sent < g.count ? `Set role for the first ${g.sent} of ${g.count}` : `Set role for these ${g.count}`}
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
