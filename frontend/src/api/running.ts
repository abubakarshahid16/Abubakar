/** Is every background job at work, is the mailbox read, how old is the backup (`GET /api/admin/running`; administrators only). */
import { hasArrayField, request } from "./core";

export interface Running {
  /** Plain sentences from the server; empty: all is well. */
  problems: string[];
  /** Jobs that had stopped by themselves and were started again in the last hour. */
  started_again: Array<{ what: string; times: number; last: string }>;
  backup: string;
  backup_at: string | null;
}

export const loadRunning = () => request<Running>("/admin/running", undefined, hasArrayField("problems"));
