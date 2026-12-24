/** Who has the open questions, and the contract clauses they name most often (`GET /api/dashboard/insight`). */
import { request, type ShapeCheck } from "./client";

export interface PeopleRow {
  /** null: the questions whose number carries no discipline. */
  discipline: string | null;
  open: number;
  /** The person named for the discipline; `named`: how many of its open questions have a person at all. */
  name: string | null;
  named: number;
}
export interface ClauseRow { clause: string; queries: Array<{ id: string; ref: string | null; kind: string | null }> }
export interface Insight {
  people: PeopleRow[];
  /** `naming` of `of` open questions name a clause at all; `closed` more hold a paper this person may not open and were not read. */
  clauses: { rows: ClauseRow[]; naming: number; of: number; closed: number };
  may_name: boolean;
}

const isInsight: ShapeCheck = (b) => b === null || (!!b && typeof b === "object" && Array.isArray((b as Insight).people) && Array.isArray((b as Insight).clauses?.rows));

export const dashboardInsight = () => request<Insight | null>("/dashboard/insight", undefined, isInsight);
/** An empty name takes it away again. */
export const nameAPerson = (discipline: string | null, name: string) =>
  request<Insight | null>("/dashboard/people", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ discipline, name }) }, isInsight);
