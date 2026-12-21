/**
 * The Administration page's Review model section (planner 25 Nov 2026 22:40; lead-4, 26 Nov 2026): the local model of the
 * general review's Local only runs, one default and, where wanted, one per step. Saved in the app's database by the server
 * (`PUT /api/admin/review-model`), never in a settings file.
 *
 * WHAT THIS SCREEN DOES NOT DECIDE: which model may be chosen. The server says so for each model (approved, priced, installed,
 * small enough) and gives the reason when not; this file only shows it. Claude stays the main engine: its models are listed as
 * the method's own, as scored, with no picker. A local model always says the server's rough-draft label, with its own note.
 */
import { useCallback, useEffect, useState } from "react";

import { request } from "../../api/core";
import { InfoFold } from "../../components/look/LookParts";
import { formatWhen } from "../../format/when";
import { NEW_LOOK } from "../../look";

export interface ReviewModelOption {
  name: string;
  engine: "claude" | "local";
  selectable: boolean;
  why: string | null;
  score_words: string;
  used_for?: string;
  price_words?: string;
  is_default?: boolean | null;
  measured?: string | null;
}
export interface ReviewModelOptions {
  claude: ReviewModelOption[];
  local: ReviewModelOption[];
  engine_down: boolean;
  engine_down_words: string | null;
  steps: string[];
  answer_model: string;
  /** Set when ANSWER_MODEL names a model that cannot be used here and the code's default is used instead: the reason. */
  answer_model_why?: string | null;
  used_by: string;
  stored: { default: string | null; steps: Record<string, string>; set_by: string | null; set_at: string | null };
  /** The latest changes, newest first (ids only: the slot, the models, the administrator's id, the time). */
  history?: { slot: string; old_model: string | null; new_model: string | null; changed_by: string | null; changed_at: string }[];
  /** Since when changes are kept (UTC) and the update that brought the history; an empty history says so. */
  history_since?: string | null;
  history_since_update?: string | null;
}

const isOptions = (b: unknown): boolean =>
  typeof b === "object" && b !== null && Array.isArray((b as ReviewModelOptions).claude)
  && Array.isArray((b as ReviewModelOptions).local) && Array.isArray((b as ReviewModelOptions).steps)
  && typeof (b as ReviewModelOptions).stored === "object" && (b as ReviewModelOptions).stored !== null;

export const reviewModelApi = {
  load: () => request<ReviewModelOptions>("/admin/review-model", undefined, isOptions),
  save: (choice: { default: string | null; steps: Record<string, string> }) =>
    request<{ stored: ReviewModelOptions["stored"] }>("/admin/review-model", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(choice),
    }),
};

export function ReviewModelSection({ api = reviewModelApi }: { api?: typeof reviewModelApi }) {
  const [options, setOptions] = useState<ReviewModelOptions | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  const load = useCallback(async () => {
    const r = await api.load();
    if (!r.ok) { setFailure(r.error.message); return; }
    setFailure(null);
    setOptions(r.data);
  }, [api]);
  useEffect(() => { void load(); }, [load]);

  // CLAUDE ONLY (owner, 16 Dec 2026): no local model is chosen for a review; the list shows Claude's models as scored.
  const lists = options && (
    <div className="space-y-1">
      <h3 className="text-xs font-semibold text-slateish-300">Claude (the reviewer)</h3>
      <ul className="space-y-0.5 text-xs text-slateish-300">
        {options.claude.map((m) => (
          <li key={m.name}><span className="font-mono">{m.name}</span>: {m.used_for}; {m.score_words}. {m.why}.</li>
        ))}
      </ul>
    </div>
  );

  return (
    <section aria-labelledby="admin-review-model-heading" data-testid="admin-review-model" className="space-y-3">
      <h2 id="admin-review-model-heading" className="text-sm font-semibold text-slateish-200">Which AI reviews</h2>
      {failure && <p role="alert" className="text-xs text-warn-500">The review model setting could not be loaded: {failure}</p>}
      {options && (
        <>
          <p data-testid="review-model-plain" className="text-sm text-slateish-200">
            Every review is written by Claude through the Claude app. There is no other AI to choose. When the app is away, the review waits for it.
          </p>
          {NEW_LOOK ? <InfoFold title="Every AI and how it was measured">{lists}</InfoFold> : lists}
          {(options.history ?? []).length === 0 && options.history_since && (
            <p data-testid="review-model-no-history" className="text-xs text-slateish-400">
              No change recorded since {formatWhen(options.history_since)}{options.history_since_update ? ` (${options.history_since_update})` : ""}.
            </p>
          )}
          {(options.history ?? []).length > 0 && (
            <div className="space-y-1">
              <h3 className="text-xs font-semibold text-slateish-300">Latest changes</h3>
              <ul data-testid="review-model-history" className="space-y-0.5 text-xs text-slateish-400">
                {(options.history ?? []).map((h) => (
                  <li key={`${h.changed_at}-${h.slot}`}>
                    {formatWhen(h.changed_at)} · {h.slot}: {h.old_model ?? "the default"} → {h.new_model ?? "the default"}
                    {h.changed_by ? ` (by ${h.changed_by})` : ""}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </section>
  );
}
