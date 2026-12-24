/** Every kind of contractor work (`work` of `GET /api/dashboard/brief`): the server counts each kind from the rows its own page lists, and a
 *  kind it finds in the data is here without a change of this file. */
export type WorkStage = "app" | "engineer" | "send" | "done";
export interface WorkItem {
  id: string;
  name: string;
  text: string | null;
  days_left: number | null;
  stage: WorkStage;
  /** Steps of a reviewed paper, when it is one. */
  added?: string | null;
  reviewed?: string | null;
  signed?: string | null;
  comments?: number | null;
}
export interface WorkKind {
  id: string;
  label: string;
  one: string;
  many: string;
  /** The sign and colour of the paper it stands for. */
  sign: string;
  total: number;
  /** null: this kind has no such steps recorded (letters). */
  stages: Record<WorkStage, number> | null;
  late: number;
  dated: number;
  page: "technicalQueries" | "review" | "deliverables" | "documents";
  search: string | null;
  items: WorkItem[];
}
export interface Work {
  kinds: WorkKind[];
  weeks: Array<{ from: string; counts: Record<string, number> }>;
}
