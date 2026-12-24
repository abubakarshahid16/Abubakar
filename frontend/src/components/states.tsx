/**
 * Shared loading / empty / error / disconnected states.
 *
 * The rule these exist to enforce: when the backend is unreachable the UI says
 * so plainly. It never spins forever, and it never keeps showing the last
 * numbers it saw as though they were live. A stale number presented as current
 * is the same class of lie as a status field that reports work it is not doing.
 */
import { StatusChip } from "./look/LookParts";
import type { ChipTone } from "./look/lookTone";
import { NEW_LOOK } from "../look";
import type { ReactNode } from "react";

import { START_BACKEND_COMMAND } from "../../../contracts/runtime";
import type { ApiError } from "../types/api";

export type StatusTone = "good" | "warn" | "danger" | "neutral";
const STATUS_ICON: Record<StatusTone, string> = { good: "✓", warn: "!", danger: "×", neutral: "•" };
const STATUS_CLASS: Record<StatusTone, string> = { good: "text-signal-400", warn: "text-warn-500", danger: "text-danger-500", neutral: "text-slateish-300" };

/** Shared status language: an icon and a word, never colour alone. */
const CHIP_OF: Record<StatusTone, ChipTone> = { good: "done", warn: "check", danger: "late", neutral: "plain" };

export function StatusBadge({ tone, children }: { tone: StatusTone; children: ReactNode }) {
  // the new look (owner, 26 Nov 2026): the same word, as a chip in the spec's colour (never colour alone)
  if (NEW_LOOK) return <StatusChip tone={CHIP_OF[tone]}>{children}</StatusChip>;
  return <span className={`inline-flex items-center gap-1.5 ${STATUS_CLASS[tone]}`}>
    <span aria-hidden="true" className="font-mono">{STATUS_ICON[tone]}</span><span>{children}</span>
  </span>;
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-3 text-slateish-400" role="status" aria-live="polite">
      <span
        aria-hidden="true"
        className="inline-block h-4 w-4 motion-safe:animate-spin rounded-full border-2 border-ink-500 border-t-signal-400"
      />
      <span className="text-sm">{label}…</span>
    </div>
  );
}

export function EmptyState({
  title,
  hint,
  action,
}: {
  title: string;
  hint?: string;
  action?: ReactNode;
}) {
  return (
    <div className="rounded-lg bg-ink-850/60 px-4 py-5 text-center">{/* readability round 3: a quiet empty state, no dashed box */}
      <p className="text-slateish-300">{title}</p>
      {hint && <p className="mt-1 text-sm text-slateish-400">{hint}</p>}
      {action && <div className="mt-4 flex justify-center">{action}</div>}
    </div>
  );
}

export function ZeroResultsState({ message }: { message: string }) {
  return <p role="status" className="mt-2 rounded-[var(--radius-xs)] border border-ink-700 bg-ink-850 px-3 py-2 text-xs text-slateish-400">{message}</p>;
}

export function InlineErrorState({ message }: { message: string }) {
  return <p role="alert" className="mt-4 rounded-[var(--radius-xs)] border border-danger-500/40 bg-danger-500/10 px-3 py-2 text-sm text-danger-500">{message}</p>;
}

/** A human title per error code.
 *
 *  Never the code itself and never a raw HTTP status. "code: internal" and
 *  "HTTP 502" tell a reader nothing they can act on, and on a client-facing
 *  screen they read as the product being broken rather than as a condition
 *  with a cause. The code still reaches the backend log, where it is useful.
 */
const ERROR_TITLES: Record<string, string> = {
  not_found: "Not found",
  invalid_parameter: "That request was not valid",
  unknown_parameter: "That request was not valid",
  confirm_required: "Confirmation needed",
  not_pdf: "That file is not a PDF",
  encrypted_pdf: "That PDF is password protected",
  unsupported_office: "That file type is not supported yet",
  not_docx: "That is not a Word document",
  too_large: "That file is too large",
  duplicate: "Already uploaded",
  extract_failed: "This document could not be read",
  chunk_failed: "This document could not be prepared",
  embed_failed: "This document could not be indexed",
  model_unavailable: "Waiting for the Claude app",
  disk_full: "There is not enough disk space",
  no_searchable_content: "Nothing in this document is searchable",
  upload_changed: "The file arrived changed",
  upload_incomplete: "Part of the file has not arrived yet",
  upload_busy: "This upload is already being finished",
  reading_not_stoppable: "This document is not being read",
  uploader_only: "Only the person who uploaded it can do this",
  internal: "Something went wrong",
};

export function ErrorState({ error, onRetry }: { error: ApiError; onRetry?: () => void }) {
  return (
    <div
      role="alert"
      className="rounded-lg border border-danger-500/50 bg-danger-500/10 p-4 text-sm"
    >
      <p className="font-medium text-danger-500">{ERROR_TITLES[error.code] ?? "That did not work"}</p>
      <p className="mt-1 text-slateish-300">{error.message}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="mt-3 rounded border border-ink-500 px-3 py-1 text-slateish-200 hover:bg-ink-700"
        >
          Try again
        </button>
      )}
    </div>
  );
}

/**
 * Shown whenever the API cannot be reached: nobody may mistake it for a quiet app. A manager reads what it means and that the page
 * comes back by itself where the shell asks again every few seconds (`returns`); the commands stand folded, for the person who keeps the app running.
 */
export function DisconnectedState({ onRetry, returns = false }: { onRetry?: () => void; /** The page asks again by itself (the shell does). */ returns?: boolean }) {
  return (
    <div
      role="alert"
      className="rounded-lg border border-warn-500/50 bg-warn-500/10 p-5 text-sm"
    >
      <p className="font-medium text-warn-500">The app is not answering at the moment</p>
      <p className="mt-2 text-slateish-300">
        It may be getting an update, which takes a few minutes. {returns ? "You do not have to do anything: this page comes back by itself." : "Then press \u201cTry now\u201d."} Figures you saw before may be out of date.
      </p>
      <p className="mt-2 text-slateish-300">Still here after 15 minutes? Tell the person who keeps the app running.</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="mt-3 rounded border border-warn-500/60 px-3 py-1 text-warn-500 hover:bg-warn-500/15"
        >
          Try now
        </button>
      )}
      <details className="mt-3 text-slateish-300">
        <summary className="cursor-pointer">For the person who keeps the app running</summary>
        <p className="mt-2">Start it again on its computer:</p>
        <pre className="mt-2 overflow-x-auto rounded bg-ink-900 p-3 font-mono text-xs text-slateish-300">
{START_BACKEND_COMMAND}
        </pre>
      </details>
    </div>
  );
}

export function NotBuiltYet({ name }: { name: string }) {
  return (
    <div className="rounded-lg border border-dashed border-ink-600 bg-ink-850/60 p-12 text-center">
      <p className="text-lg text-slateish-300">{name}</p>
      <p className="mt-2 text-sm text-slateish-400">
        Not built yet. This screen is a placeholder so the navigation is honest
        about what exists.
      </p>
    </div>
  );
}
