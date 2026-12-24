/** The Dashboard's brief (`GET /api/dashboard/brief`): each count is the number of rows its own page lists. The Dashboard reads it, and Ingestion its
 *  paper figures. */
import { request, type ShapeCheck } from "./core";
import type { Work } from "./dashboardWork";
import type { RegisterNeed } from "./register";

export interface BriefQuery {
  id: string;
  ref: string | null;
  kind: string | null;
  subject: string;
  title_short: string | null;
  about: string | null;
  deadline: string | null;
  /** Below 0: that many days past its deadline. */
  days_left: number | null;
  /** Where the reply stands, in the inbox's own words ("Awaiting approval", "Approved", "Failed"...). */
  status: string;
  next_action: string;
}

export interface BriefQueries {
  open: number;
  dated: number;
  undated: number;
  /** Records made to try the app, left out of every figure. Absent on an older server. */
  tests?: number;
  late: { count: number; rows: BriefQuery[] };
  waiting: { count: number; by_kind: Record<string, number>; rows: BriefQuery[] };
  /** Approved by an engineer and not sent yet. A server from before 24 Dec 2026 does not send it. */
  approved?: { count: number; rows: BriefQuery[] };
  due: Array<{ day: string; queries: BriefQuery[] }>;
  due_later: number;
  /** The last eight weeks, Sunday to Saturday, the present one last; an approval is one given in the app. A server from before 24 Dec 2026 does not send it. */
  weeks?: Array<{ from: string; received: number; approved: number; /** Approved here, or a reply on record with its day. A server from before 25 Dec 2026 does not send it. */ answered?: number }>;
}

export interface BriefDocuments {
  total: number;
  ready: number;
  reading: number;
  not_searchable: number;
  kinds: Array<{ id: string; label: string; total: number; ready: number; reading: number; not_searchable: number }>;
  added: Array<{ day: string; count: number }>;
  needs: RegisterNeed[];
  same_number: Array<{ document_id: string; number: string; title: string; files: number }>;
  /** The first few papers that cannot be searched, each with its reason. A server from before 25 Dec 2026 does not send it. */
  unsearchable?: Array<{ document_id: string; name: string; number?: string | null; why: string }>;
  boundary: string;
}

export interface BriefChange {
  at: string;
  what: "papers_added" | "values_corrected" | "query_received" | "follow_up_received" | "reply_written" | "reply_approved" | "approval_overtaken" | (string & {});
  count: number | null;
  ref: string | null;
  query_id: string | null;
}

export interface DashboardBrief {
  as_of: string;
  today: string;
  /** null: technical queries are switched off on this computer. */
  queries: BriefQueries | null;
  documents: BriefDocuments;
  changes: BriefChange[];
  /** Every kind of contractor work. A server from before 25 Dec 2026 does not send it. */
  work?: Work;
}

const isBrief: ShapeCheck = (b) =>
  !!b && typeof b === "object" && !!(b as DashboardBrief).documents && Array.isArray((b as DashboardBrief).documents.kinds) && Array.isArray((b as DashboardBrief).changes);

export const dashboardBrief = () => request<DashboardBrief>("/dashboard/brief", undefined, isBrief);
