/**
 * The first thing a reader sees: one question, one box, and a few ways in.
 *
 * The suggestion cards are fixed, general examples of the kinds of question
 * the chat answers - they name no document, because a card that promises an
 * answer about a file that is not loaded is a card that fails when pressed.
 * "Continue" links are the reader's own most recent conversations.
 */
import type { ConversationSummary } from "../../types/api";
import { formatDay } from "../../format/when";
import { shortTitle, tidyChats } from "../../format/plainWords";
import { GENERAL_STARTERS, type Suggestion } from "./suggestions";

/** Kept for callers that show the general examples. */
export const STARTERS = GENERAL_STARTERS;

export function ChatEmptyHeading() {
  // the page title is the menu's name (owner, 26 Nov 2026: title = menu name); the question stays as the big line under it
  return <>
    <h1 className="mb-1 text-center text-sm font-semibold text-slateish-400">Chat</h1>
    <p data-testid="chat-greeting" className="kit-greeting mb-6">What can I help with?</p>
  </>;
}

/** The ways in, under the box: starter questions and "Continue:". */
export function ChatStarters({
  onAsk,
  recent,
  onOpen,
  disabled,
  suggestions = GENERAL_STARTERS,
}: {
  onAsk: (text: string) => void;
  /** Questions made from the reader's own documents and reviews; the general examples only when there are none. */
  suggestions?: readonly Suggestion[];
  recent: ConversationSummary[];
  onOpen: (id: string) => void;
  disabled?: boolean;
}) {
  return (
    <div>
      <div className="mt-5 grid gap-2.5 sm:grid-cols-2">
        {suggestions.map((s) => (
          <button
            key={s.ask}
            type="button"
            disabled={disabled}
            onClick={() => onAsk(s.ask)}
            className="rounded-[var(--radius-md)] border border-ink-700 bg-ink-850 px-4 py-3 text-left motion-safe:transition-colors hover:border-signal-500/40 hover:bg-ink-800 disabled:opacity-50"
          >
            <span className="block text-sm text-slateish-100">{s.show ?? s.ask}</span>
            <span className="mt-0.5 block text-xs text-slateish-500">{s.kind}</span>
          </button>
        ))}
      </div>
      {tidyChats(recent, { max: 3 }).length > 0 && (
        <nav aria-label="Recent conversations" className="mt-5 flex flex-wrap items-center justify-center gap-x-4 gap-y-1 text-xs text-slateish-500">
          <span>Continue:</span>
          {tidyChats(recent, { max: 3 }).map((c) => (
            <span key={c.id} className="inline-flex max-w-full items-baseline gap-1.5">
              <button
                type="button"
                aria-label={`Continue ${c.title}`}
                onClick={() => onOpen(c.id)}
                title={c.title}
                className="min-h-0 min-w-0 max-w-full truncate text-signal-400 underline decoration-signal-500/40 underline-offset-2 hover:text-signal-300 sm:max-w-[24rem]"
              >
                {shortTitle(c.title, 36)}
              </button>
              {formatDay(c.updated_at) && <span className="whitespace-nowrap text-slateish-500">{formatDay(c.updated_at)}</span>}
            </span>
          ))}
        </nav>
      )}
    </div>
  );
}

