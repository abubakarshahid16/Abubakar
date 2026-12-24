/**
 * Where a question is typed. Enter sends, Shift+Enter starts a new line, and
 * the count appears as the limit comes near - the backend accepts 500
 * characters, and a question cut short silently is a different question.
 *
 * The engine picker lists what the backend says can answer, and why one
 * cannot; it never guesses. "Local model" narrows to this machine only - the
 * backend refuses to widen, so choosing it is a real privacy choice.
 */
import { useEffect, useRef, useState } from "react";

import type { ChatModels } from "../../types/api";
import { DocumentPicker, type PickedDocument } from "./DocumentPicker";
import { Button } from "../kit/Kit";

export const MAX_QUESTION = 500;

export type ModelChoice = "claude" | "local";

export function Composer({
  value,
  onChange,
  onSubmit,
  disabled,
  busy,
  hero = false,
  placeholder,
  models,
  model,
  onModelChange,
  onRecords,
  onUpload,
  picked = [],
  onPick,
  pickerOpen = false,
  onPickerOpen,
  web = false,
  onWeb,
  offNote,
}: {
  value: string;
  onChange: (v: string) => void;
  onSubmit: () => void;
  /** offline: nothing can be sent */
  disabled?: boolean;
  /** an answer is being written: typing is fine, sending waits */
  busy?: boolean;
  hero?: boolean;
  placeholder: string;
  models: ChatModels | null;
  model: ModelChoice | null;
  onModelChange: (m: ModelChoice) => void;
  onRecords: () => void;
  onUpload?: () => void;
  /** "@ a document": the documents the next answers come from */
  picked?: PickedDocument[];
  onPick?: (next: PickedDocument[]) => void;
  pickerOpen?: boolean;
  onPickerOpen?: (open: boolean) => void;
  /** the Web switch for the next question; it only ever OFFERS a search */
  web?: boolean;
  onWeb?: (on: boolean) => void;
  /** Said once, instead of the server's reason, while no engine can answer: what still works. */
  offNote?: string;
}) {
  const [menu, setMenu] = useState(false);
  const area = useRef<HTMLTextAreaElement>(null);
  const pickerButton = useRef<HTMLButtonElement>(null);
  const over = value.length > MAX_QUESTION;
  const canSend = !disabled && !busy && value.trim().length > 0 && !over;

  // Grow with the text, to a limit, rather than scrolling a two-line box.
  useEffect(() => {
    const fit = () => {
      const el = area.current;
      if (!el) return;
      el.style.height = "auto";
      if (!value) { el.style.height = ""; return; }   // an empty box is its own rows high: never keep a height measured in another look
      el.style.height = `${Math.min(el.scrollHeight, hero ? 240 : 160)}px`;
    };
    fit();
    // once more after the frame: the look's rules for the compact box land with the first paint, and a height measured before them stays too tall
    const raf = typeof requestAnimationFrame === "function" ? requestAnimationFrame(fit) : 0;
    return () => { if (raf && typeof cancelAnimationFrame === "function") cancelAnimationFrame(raf); };
  }, [value, hero]);

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (canSend) onSubmit();
      }}
      className={[
        !hero && "tight-targets",
        "rounded-[var(--radius-lg)] border border-ink-600 bg-ink-850 shadow-[var(--shadow-raised)] motion-safe:transition-shadow focus-within:border-signal-500/50 focus-within:shadow-[var(--shadow-glow)]",
        hero ? "px-4 pb-3 pt-4" : "px-3 pb-1.5 pt-2",
      ].filter(Boolean).join(" ")}
    >
      {picked.length > 0 && picked.length <= 3 && (
        <ul aria-label="Answering from" className="mb-2 flex flex-wrap gap-1.5">
          {picked.map((d) => (
            <li
              key={d.id}
              className="inline-flex items-center gap-1 rounded-[var(--radius-full)] border border-signal-500/40 bg-signal-500/10 px-2 py-0.5 text-xs text-signal-300"
            >
              @{d.name}
              {onPick && (
                <button
                  type="button"
                  aria-label={`Stop answering from ${d.name}`}
                  onClick={() => onPick(picked.filter((p) => p.id !== d.id))}
                  className="min-h-0 px-0.5 text-slateish-400 hover:text-slateish-100"
                >
                  ×
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {picked.length > 3 && (
        <div
          aria-label="Answering from"
          className="mb-2 flex min-w-0 items-center gap-2 rounded-[var(--radius-sm)] border border-signal-500/30 bg-signal-500/5 px-2.5 py-1.5 text-xs"
        >
          <span className="shrink-0 text-signal-300">{picked.length} documents selected</span>
          <span className="min-w-0 truncate text-slateish-400" title={picked.map((d) => d.name).join(" · ")}>
            {picked.map((d) => d.name).join(" · ")}
          </span>
          {onPickerOpen && (
            <button
              type="button"
              onClick={() => onPickerOpen(true)}
              className="ms-auto shrink-0 text-signal-300 underline underline-offset-2"
            >
              Change
            </button>
          )}
        </div>
      )}
      <label htmlFor="chat-question" className="sr-only">
        Your question
      </label>
      <textarea
        id="chat-question"
        ref={area}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            if (canSend) onSubmit();
          }
        }}
        disabled={disabled}
        rows={hero ? 2 : 1}
        placeholder={placeholder}
        aria-describedby="chat-question-count"
        className="block w-full resize-none bg-transparent text-[15px] leading-6 text-slateish-100 outline-none placeholder:text-slateish-500 disabled:opacity-50"
      />
      <div className="mt-1 flex flex-wrap items-center justify-between gap-2">
        <div className="relative flex items-center gap-2">
          {/* an icon keeps its own shape (the round +), never the kit's box (27 Nov 2026) */}
          <button
            type="button"
            aria-label="More options"
            aria-expanded={menu}
            aria-haspopup="true"
            onClick={() => setMenu((m) => !m)}
            className="flex h-8 w-8 min-w-8 items-center justify-center rounded-[var(--radius-full)] border border-ink-600 text-slateish-300 hover:border-signal-500/50 hover:bg-ink-800"
          >
            +
          </button>
          {onPick && onPickerOpen && (
            <Button
              ref={pickerButton}
              size="sm"
              aria-expanded={pickerOpen}
              aria-pressed={picked.length > 0}
              aria-haspopup="dialog"
              onClick={() => onPickerOpen(!pickerOpen)}
            >
              @ a document{picked.length > 0 ? ` (${picked.length})` : ""}
            </Button>
          )}
          {models && (
            <Button
              size="sm"
              aria-pressed={web}
              disabled={!models.web_available || !onWeb}
              title={models.web_available ? "Offer a web search. Nothing is sent until you approve the phrase." : models.web_reason ?? "Web search is off"}
              onClick={() => onWeb?.(!web)}
            >
              {web ? "Web search: on" : "Web search: off"}
            </Button>
          )}
          {pickerOpen && onPick && onPickerOpen && (
            <DocumentPicker
              picked={picked}
              anchorRef={pickerButton}
              onChange={onPick}
              onClose={() => onPickerOpen(false)}
            />
          )}
          {menu && (
            <div
              role="group"
              aria-label="More options"
              className="absolute bottom-10 left-0 z-30 w-60 rounded-[var(--radius-md)] border border-ink-600 bg-ink-850 p-1 shadow-[var(--shadow-floating)]"
            >
              <button
                type="button"
                onClick={() => {
                  setMenu(false);
                  onRecords();
                }}
                className="block w-full rounded-[var(--radius-sm)] px-3 py-2 text-left text-sm text-slateish-200 hover:bg-ink-700"
              >
                Search workflow records
                <span className="block text-xs text-slateish-500">Deliverables, findings, risks</span>
              </button>
              {onUpload && (
                <button
                  type="button"
                  onClick={() => {
                    setMenu(false);
                    onUpload();
                  }}
                  className="block w-full rounded-[var(--radius-sm)] px-3 py-2 text-left text-sm text-slateish-200 hover:bg-ink-700"
                >
                  Add a document
                  <span className="block text-xs text-slateish-500">Opens the Documents screen</span>
                </button>
              )}
            </div>
          )}
        </div>
        <div className="relative flex min-w-0 flex-wrap items-center gap-2">
          <span
            id="chat-question-count"
            aria-live="polite"
            className={[
              "font-mono text-xs",
              over ? "text-danger-500" : "text-slateish-500",
              value.length >= MAX_QUESTION * 0.8 ? "" : "sr-only",
            ].join(" ")}
          >
            {value.length}/{MAX_QUESTION}
            {over ? " - too long to send" : ""}
          </span>
          {models && model && (offNote ? [] : models.models).filter((m) => !m.available && m.reason).map((m) => (
            // Why a model cannot be chosen, in words, not only as a hover title.
            <span key={m.id} role="note" data-testid="model-unavailable-reason" className="text-xs text-slateish-400">
              {m.reason}
            </span>
          ))}
          {offNote && <span role="note" className="text-xs text-slateish-300">{offNote}</span>}
          {models && model && !offNote && (
            <label className="flex max-w-full min-w-0 items-center gap-1 rounded-[var(--radius-full)] border border-ink-600 px-2.5 py-1 text-xs text-slateish-300">
              <span>Answer with:</span>
              <select
                aria-label="Who answers"
                value={model}
                onChange={(e) => onModelChange(e.target.value as ModelChoice)}
                className="min-w-0 max-w-full bg-transparent text-slateish-200 outline-none"
              >
                {models.models.map((m) => (
                  <option key={m.id} value={m.id} disabled={!m.available} title={m.reason ?? undefined}>
                    {m.label}
                    {m.available ? "" : " (unavailable)"}
                  </option>
                ))}
              </select>
            </label>
          )}
          <Button variant="primary"
            type="submit"
            aria-label="Ask"
            disabled={!canSend}
          >
            <span aria-hidden>↑</span>
          </Button>
        </div>
      </div>
    </form>
  );
}

