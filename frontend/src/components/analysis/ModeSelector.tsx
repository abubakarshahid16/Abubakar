/**
 * Analysis mode + optional-section toggles.
 *
 * A real radio group in a <fieldset>: native radios already give arrow-key
 * navigation, a single tab stop and correct announcement, so nothing here is
 * re-implemented. The timing words are rough orders of magnitude for this
 * machine, not measured figures - never percentages or progress promises.
 *
 * The three optional sections are meaningless in "quote" mode (no model runs),
 * so the checkboxes are disabled there rather than hidden - the reader can still
 * see what switching mode would unlock.
 */
import { useId } from "react";

export type AnalysisMode = "quote" | "focused" | "comprehensive";

export interface AnalysisToggles {
  gaps: boolean;
  market: boolean;
  recommendation: boolean;
}

const MODES: { value: AnalysisMode; label: string; description: string }[] = [
  {
    value: "quote",
    label: "Quotes only",
    description: "The papers' own words, each with its page. A few seconds. No AI involved.",
  },
  {
    value: "focused",
    label: "Short answer",
    description: "The AI opens the papers that decide it and writes the answer. A few minutes at most.",
  },
  {
    value: "comprehensive",
    label: "Wide answer",
    description: "The AI writes a longer answer from 24 parts of pages. Several minutes.",
  },
];

/** What a kind of answer is called on the page, in a sentence. */
export const modeName = (mode: AnalysisMode): string => MODES.find((m) => m.value === mode)!.label.toLowerCase();

const TOGGLES: { key: keyof AnalysisToggles; label: string; hint: string }[] = [
  { key: "gaps", label: "Compare the papers", hint: "Shows where papers differ. You choose which paper counts as the reference." },
  {
    key: "market",
    label: "Suppliers and prices (examples only)",
    hint: "Example rows, never real prices. A web search runs only if it is switched on and you approve it.",
  },
  {
    key: "recommendation",
    label: "Add advice",
    hint: "A suggestion with its sources. An engineer must check it.",
  },
];

export function ModeSelector({
  mode,
  onChange,
  toggles,
  onToggle,
  disabled = false,
}: {
  mode: AnalysisMode;
  onChange: (m: AnalysisMode) => void;
  toggles: AnalysisToggles;
  onToggle: (k: keyof AnalysisToggles, v: boolean) => void;
  disabled?: boolean;
}) {
  const id = useId();
  const togglesDisabled = disabled || mode === "quote";

  return (
    <div className="grid gap-3">
      <fieldset
        disabled={disabled}
        className="rounded-[var(--radius-md)] border border-ink-600 bg-ink-850 p-4 disabled:opacity-60"
      >
        <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-slateish-400">
          Kind of answer
        </legend>
        {/* side by side only where each has 15rem: three were squeezed beside the menu at 800 (H, 27 Nov 2026) */}
        <div className="mt-2 grid grid-cols-[repeat(auto-fit,minmax(min(100%,15rem),1fr))] gap-2">
          {MODES.map((m) => {
            const inputId = `${id}-mode-${m.value}`;
            const descId = `${inputId}-desc`;
            const checked = mode === m.value;
            return (
              <label
                key={m.value}
                htmlFor={inputId}
                className={[
                  "flex cursor-pointer items-start gap-3 rounded-[var(--kit-radius)] border px-3 py-2",
                  checked
                    ? "border-signal-500 bg-signal-500/10 shadow-sm"
                    : "border-ink-700 hover:bg-ink-800",
                ].join(" ")}
              >
                <input
                  id={inputId}
                  type="radio"
                  name={`${id}-mode`}
                  value={m.value}
                  checked={checked}
                  onChange={() => onChange(m.value)}
                  aria-describedby={descId}
                  className="mt-1 h-4 w-4 shrink-0 accent-signal-500"
                />
                <span className="min-w-0 space-y-1">
                  <span className="block text-sm font-semibold text-slateish-100">{m.label}</span>
                  <span id={descId} className="block text-xs leading-5 text-slateish-400">
                    {m.description}
                  </span>
                </span>
              </label>
            );
          })}
        </div>
      </fieldset>

      <fieldset
        disabled={togglesDisabled}
        className="rounded-[var(--radius-md)] border border-ink-600 bg-ink-850 p-4 disabled:opacity-60"
      >
        <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-slateish-400">
          Add to the answer
        </legend>
        {mode === "quote" && (
          <p className="mt-2 rounded-[var(--kit-radius)] border border-ink-700 bg-ink-900 px-2 py-1.5 text-xs text-slateish-500">
            Quotes only shows the papers' own words. Choose Short answer or Wide answer to
            add these.
          </p>
        )}
        <div className="mt-2 grid grid-cols-[repeat(auto-fit,minmax(min(100%,15rem),1fr))] gap-2">
          {TOGGLES.map((t) => {
            const inputId = `${id}-toggle-${t.key}`;
            const hintId = `${inputId}-hint`;
            return (
              <label
                key={t.key}
                htmlFor={inputId}
                className={[
                  "flex cursor-pointer items-start gap-3 rounded-[var(--kit-radius)] border px-3 py-2",
                  toggles[t.key]
                    ? "border-signal-500/60 bg-signal-500/10"
                    : "border-ink-700 hover:bg-ink-800",
                ].join(" ")}
              >
                <input
                  id={inputId}
                  type="checkbox"
                  checked={toggles[t.key]}
                  onChange={(e) => onToggle(t.key, e.target.checked)}
                  aria-describedby={hintId}
                  className="mt-0.5 h-4 w-4 shrink-0 accent-signal-500"
                />
                <span className="min-w-0 space-y-1">
                  <span className="block text-sm font-medium text-slateish-200">{t.label}</span>
                  <span id={hintId} className="block text-xs leading-5 text-slateish-500">
                    {t.hint}
                  </span>
                </span>
              </label>
            );
          })}
        </div>
      </fieldset>
    </div>
  );
}
