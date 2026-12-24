/** Who is named for each kind of work, and the standards the open questions name most often (`GET /api/dashboard/insight`). */
import { request, type ShapeCheck } from "./client";

export interface StandardRow { standard: string; queries: Array<{ id: string; ref: string | null; kind: string | null }> }
export interface NamedStandards {
  /** `naming` of `of` open questions name a standard at all; `closed` more hold a paper this person may not open and were not read. */
  rows: StandardRow[]; naming: number; of: number; closed: number;
}
export interface Insight {
  /** {kind of work, as `Work.kinds` names it: the person}. */
  people: Record<string, string>;
  /** null: technical queries are switched off on this computer. */
  standards: NamedStandards | null;
  may_name: boolean;
}

const isInsight: ShapeCheck = (b) => !!b && typeof b === "object" && !!(b as Insight).people && !Array.isArray((b as Insight).people);

export const dashboardInsight = () => request<Insight>("/dashboard/insight", undefined, isInsight);
/** An empty name takes it away again. */
export const nameAPerson = (kind: string, name: string) =>
  request<Insight>("/dashboard/people", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kind, name }) }, isInsight);
