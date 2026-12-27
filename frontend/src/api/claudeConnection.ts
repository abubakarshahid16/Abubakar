/**
 * Is Claude connected to this computer (`GET /api/reviews/claude-connection`), and the Connect / Disconnect requests.
 * Being connected sends nothing: a document leaves only as a review's step, after the review's own list and checks.
 */
import { request, type Result } from "./core";

export interface ClaudeConnection {
  /** The switch of Claude through this computer. Off: the review uses Claude the usual way and this line is not shown. */
  enabled: boolean;
  connected: boolean;
  /** starting, running, disconnected, sign_in_needed, limit_reached, stopped_after_failures, claude_not_found, not_installed */
  state: string;
  /** One plain sentence from the server. */
  words: string;
  since: string | null;
  /** Claude-only reasoning (owner, 16 Dec 2026): AI steps waiting for the Claude app now, and the server's one sentence about it. */
  waiting?: number;
  waiting_words?: string | null;
  /** The place in the Claude app's line of the review asked about, or of the caller's own waiting question; null: not waiting. */
  place_words?: string | null;
  /** Claude-only reasoning: which engine answers the AI steps now ("Claude app (<model>)" or "waiting for the Claude app"). */
  engine_words?: string | null;
  /** the one who asks is the system owner: the engine is named, and it can be connected and disconnected here */
  manages?: boolean;
  /** The one who asks may start it again (nobody but the system owner undoes a Disconnect). */
  may_connect?: boolean;
}

const isConnection = (b: unknown): boolean => {
  if (typeof b !== "object" || b === null) return false;
  const o = b as Record<string, unknown>;
  return typeof o.enabled === "boolean" && typeof o.connected === "boolean" && typeof o.state === "string" && typeof o.words === "string";
};

const post = (path: string): Promise<Result<ClaudeConnection>> =>
  request<ClaudeConnection>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }, isConnection);

export const claudeConnection = {
  get: (runId?: string): Promise<Result<ClaudeConnection>> =>
    request<ClaudeConnection>(
      runId ? `/reviews/claude-connection?run_id=${encodeURIComponent(runId)}` : "/reviews/claude-connection",
      undefined,
      isConnection,
    ),
  connect: (): Promise<Result<ClaudeConnection>> => post("/reviews/claude-connection/connect"),
  disconnect: (): Promise<Result<ClaudeConnection>> => post("/reviews/claude-connection/disconnect"),
};
