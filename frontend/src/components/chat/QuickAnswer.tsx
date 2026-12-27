/**
 * A question the app knows whole, answered at once by code (`chat_quick.py`): each part one bold sentence and at most three points, each with
 * the page that shows it; one button for the next step; how it was counted waits behind one line.
 */
import type { QuickRecords } from "../../types/api";
import "./insight.css";

export function QuickAnswer({ quick, onAsk, disabled }: { quick: QuickRecords; onAsk?: (question: string) => void; disabled?: boolean }) {
  const { parts, next, how } = quick;
  return (
    <section aria-label="Answer from the app's records" className="insight">
      {parts.map((part) => (
        <div key={part.head} className="insight__part">
          <h2 className="insight__head">{part.head}</h2>
          {part.points.length > 0 && (
            <ul className="insight__points">
              {part.points.map((p) => (
                <li key={p.text}>{p.text}{p.to && <> <a href={p.to} aria-label={`Show: ${p.text}`}>Show</a></>}</li>
              ))}
            </ul>
          )}
        </div>
      ))}
      {next && onAsk && (
        <div className="insight__next">
          <button type="button" disabled={disabled} onClick={() => onAsk(next.ask)}>{next.label}</button>
          {next.note && <p className="insight__small">{next.note}</p>}
        </div>
      )}
      {how.length > 0 && <details><summary>How I got this</summary>{how.map((line) => <p key={line} className="insight__text">{line}</p>)}</details>}
    </section>
  );
}
