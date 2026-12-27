/** Every kind of contractor work (`work` of `GET /api/dashboard/brief`): the server counts each kind from the rows its own page lists, and a
 *  kind it finds in the data is here without a change of this file. */
import type { BriefQuery } from "./dashboardBrief";

export type WorkStage = "app" | "engineer" | "send" | "record" | "done";
export interface WorkItem {
  id: string;
  name: string;
  text: string | null;
  days_left: number | null;
  /** A question: the day its mail came; null when it was opened from a paper loaded into the app. */
  came?: string | null;
  stage: WorkStage;
  /** A question: the line its subject is read from, as in every other list. */
  query?: BriefQuery | null;
  /** A reviewed paper: the day of each step it has passed. */
  document_id?: string | null;
  reviewed_run?: boolean;
  added?: string | null;
  reviewed?: string | null;
  signed?: string | null;
  comments?: number | null;
  /** What tells it apart from another paper of the same title. */
  apart?: string | null;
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
  /** Of the late ones: approved, only the sending is left. */
  late_to_send: number;
  dated: number;
  /** Of the late ones: COMPANY's text stands in the form, unsigned. */
  late_with_text?: number;
  /** Of those with a reply on record: the app does not hold it. */
  record_not_held?: number;
  /** Letters, as their own page counts them: how many still need a reply, and how many open ones are late. Absent or null: not counted there. */
  answer_wanted?: number | null;
  answer_late?: number;
  /** Letters whose reply is written and not sent (the contractor still waits), and how many of them are past their date. */
  answer_written?: number;
  answer_written_late?: number;
  /** Of those that wait for an engineer: the same paper already waits as a submittal or a review. */
  twice?: number;
  stopped: number;
  /** Due in the next seven days, the late ones left out. */
  soon: { app: number; engineer: number; send: number; first: string } | null;
  /** The day the longest waiting one came or was reviewed; `not_timed`: open ones whose day the app does not know. */
  since: string | null;
  not_timed: number;
  /** Days left of every open one with a date, the longest late first. A server from before 25 Dec 2026, 15:00, does not send it. */
  days?: number[];
  page: "technicalQueries" | "review" | "deliverables" | "documents";
  search: string | null;
  items: WorkItem[];
}
export interface Work {
  kinds: WorkKind[];
  weeks: Array<{ from: string; counts: Record<string, number> }>;
}
