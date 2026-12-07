/**
 * The Administration page's Quality section (owner, 7 Dec 2026): how well each kind of paper scored when the review was tried on
 * practice copies with known mistakes. These scores are for administrators, so they are drawn only here and never on a manager's
 * review page. The numbers come from the server (`GET /api/admin/quality`); nothing is worked out on this side. A kind with no score
 * says "not measured yet", never a number.
 */
import { useEffect, useState } from "react";

import { request } from "../../api/core";
import { InfoFold } from "../../components/look/LookParts";
import { StatusChip, Table } from "../../components/kit/Kit";

export interface QualityRow {
  kind: string;
  equipment_type: string | null;
  kind_label: string;
  found: number | null;
  target: number | null;
  measured_against?: number | null;
  verdict: "at or above target" | "below target" | "not measured";
  sentence: string;
  false_alarm?: { wrong: number; of: number; percent: number; target_percent: number; within_target: boolean } | null;
}

const isRows = (b: unknown): boolean => typeof b === "object" && b !== null && Array.isArray((b as { rows: unknown }).rows);

export const qualityApi = {
  load: () => request<{ rows: QualityRow[] }>("/admin/quality", undefined, isRows),
};

/** The server's verdict in a word; a verdict this screen does not know is "Not recorded", never read as a pass. */
const VERDICT_WORDS: Record<string, string> = { "at or above target": "On target", "below target": "Below target", "not measured": "Not measured yet" };

/** One decimal, never rounded up (6.96 is said as 6.9, as the server does). */
const oneDecimal = (n: number): string => (Math.floor(Math.round(n * 10 * 1e6) / 1e6) / 10).toFixed(1);

export function QualitySection({ api = qualityApi }: { api?: typeof qualityApi }) {
  const [rows, setRows] = useState<QualityRow[] | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  useEffect(() => {
    void api.load().then((r) => {
      if (r.ok) setRows(r.data.rows);
      else setFailure(r.error.message);
    });
  }, [api]);

  const below = (rows ?? []).filter((r) => r.verdict === "below target").length;
  const title = rows === null ? "Quality of the AI reviews" : `Quality of the AI reviews (${rows.length} kinds, ${below} below target)`;
  return (
    <section aria-labelledby="admin-quality-heading" data-testid="admin-quality" className="space-y-3">
      <h2 id="admin-quality-heading" className="text-sm font-semibold text-slateish-200">Quality</h2>
      <InfoFold title={title}>
        <p className="text-sm text-slateish-300">
          How many of the known mistakes each kind of paper found when it was tried on practice copies. For administrators only.
          Every score is out of 10.
        </p>
        {failure && <p role="alert" className="mt-2 text-xs text-warn-500">The scores could not be loaded: {failure}</p>}
        {rows !== null && rows.length === 0 && <p className="mt-2 text-sm text-slateish-300">No score has been recorded yet.</p>}
        {rows !== null && rows.length > 0 && (
          <div className="mt-2">
            <Table
              caption="Quality score of each kind of paper" numeric={["Found of 10", "Target"]}
              columns={["Kind of paper", "Found of 10", "Target", "Result", "Wrong comments"]}
              rows={rows.map((r) => ({
                key: `${r.kind}-${r.equipment_type ?? ""}`,
                cells: [
                  r.kind_label,
                  r.found === null ? "" : oneDecimal(r.found),
                  r.target ?? "",
                  <StatusChip key="w" word={VERDICT_WORDS[r.verdict] ?? "Not recorded"} />,
                  r.false_alarm ? `${r.false_alarm.wrong} of ${r.false_alarm.of}` : "",
                ],
              }))}
            />
          </div>
        )}
      </InfoFold>
    </section>
  );
}
