/** One bar of counted parts with its key in words: a colour is never the only sign. */
const COLOURS = ["#2a66c8", "#a82a80", "#0b7a75", "#b0651a", "#7b8796"];

export function InsightBar({ title, parts }: { title: string; parts: { label: string; count: number; stand?: string }[] }) {
  const colour = (n: number) => ({ "--part": COLOURS[n % COLOURS.length] }) as React.CSSProperties;
  return (
    <div>
      {title && <p className="insight__label">{title}</p>}
      <div className="insight__bar" aria-hidden="true">{parts.map((p, n) => <i key={n} style={{ ...colour(n), flex: p.count }} />)}</div>
      <ul className="insight__key" aria-label={title || "Parts"}>{parts.map((p, n) => <li key={n}><i aria-hidden="true" style={colour(n)} />{p.count} {p.label}{p.stand && ` (${p.stand})`}</li>)}</ul>
    </div>
  );
}
