/**
 * W19 P9-1: a pie or donut, and a heatmap, drawn ONLY from the server's record: every share, total and cell value was worked out by
 * code (`chat_visual_calc`). A share always names the total it is a share of. Colours come from the fixed palette.
 */
import { wrapLabel } from "../visualSpec";
import { colour, fit, formatNum, PALETTE, type DrawnArc, type DrawnHeat } from "./spec";
import { useWidth } from "./useWidth";

const W = 600;
const H = 300;
const withUnit = (n: number, unit: string | null) => (unit ? `${formatNum(n)} ${unit}` : formatNum(n));

export function ArcChart({ d }: { d: DrawnArc }) {
  const [box, width] = useWidth<HTMLDivElement>(W);
  const narrow = width < 480; // on a phone the names go under the pie, at full size, instead of beside it
  const R = 110;
  const r = d.hole ? 58 : 0;
  const c = { x: narrow ? width / 2 : 150, y: R + 20 };
  const keyAt = (i: number) => (narrow ? { x: 12, y: 2 * R + 56 + i * 20 } : { x: 290, y: 26 + i * 20 });
  const height = narrow ? 2 * R + 56 + d.slices.length * 20 : Math.max(H, 40 + d.slices.length * 20);
  const total = d.total;
  let a0 = -Math.PI / 2;
  const pt = (rad: number, a: number) => `${c.x + rad * Math.cos(a)} ${c.y + rad * Math.sin(a)}`;
  return (
    <div ref={box} className="w-full max-w-[680px]">
    <svg role="img" aria-label={`${d.hole ? "donut" : "pie"} chart of ${d.title || "values"}`} viewBox={`0 0 ${width} ${height}`} width={width} height={height}
      className="h-auto max-w-full text-slateish-300" data-testid="v1-chart" data-frame={d.hole ? "donut" : "pie"}>
      {d.slices.map((s, i) => {
        if (s.value === null || s.value <= 0) return null;
        const frac = s.value / total; // the angle of the slice: drawing only, the share shown is the server's
        const a1 = a0 + frac * Math.PI * 2;
        const large = frac > 0.5 ? 1 : 0;
        const whole = frac >= 0.9999;
        const path = whole
          ? `M ${c.x - R} ${c.y} a ${R} ${R} 0 1 0 ${2 * R} 0 a ${R} ${R} 0 1 0 ${-2 * R} 0${r ? ` M ${c.x - r} ${c.y} a ${r} ${r} 0 1 1 ${2 * r} 0 a ${r} ${r} 0 1 1 ${-2 * r} 0` : ""}`
          : r
            ? `M ${pt(R, a0)} A ${R} ${R} 0 ${large} 1 ${pt(R, a1)} L ${pt(r, a1)} A ${r} ${r} 0 ${large} 0 ${pt(r, a0)} Z`
            : `M ${c.x} ${c.y} L ${pt(R, a0)} A ${R} ${R} 0 ${large} 1 ${pt(R, a1)} Z`;
        a0 = a1;
        return (
          <path key={i} d={path} fill={colour(s.color)} fillRule="evenodd" stroke="var(--color-ink-900, #fff)" strokeWidth="1" data-testid="v1-slice">
            <title>{`${s.label}: ${withUnit(s.value, d.unit)}${s.share !== null ? ` (${formatNum(s.share)}%)` : ""}`}</title>
          </path>
        );
      })}
      {d.hole && <text x={c.x} y={c.y + 4} textAnchor="middle" fontSize="12" fill="currentColor">{withUnit(total, d.unit)}</text>}
      <g fontSize="12" fill="currentColor">
        {d.slices.map((s, i) => (
          <g key={i} transform={`translate(${keyAt(i).x} ${keyAt(i).y})`}>
            <rect width="11" height="11" y="-10" fill={colour(s.color)} />
            <text x="18"><title>{s.label}</title>{`${fit(s.label, narrow ? 16 : 28).shown}: ${s.value === null ? "no value" : withUnit(s.value, d.unit)}${s.share !== null ? ` (${formatNum(s.share)}% of ${withUnit(total, d.unit)})` : ""}`}</text>
          </g>
        ))}
      </g>
    </svg>
    </div>
  );
}

export function Heatmap({ d }: { d: DrawnHeat }) {
  const M = { l: 120, t: 18, b: 56, r: 16 };
  const cw = Math.max(18, Math.min(70, (W - M.l - M.r) / Math.max(1, d.xs.length)));
  const ch = Math.max(16, Math.min(34, 240 / Math.max(1, d.ys.length)));
  const width = M.l + cw * d.xs.length + M.r;
  const height = M.t + ch * d.ys.length + M.b;
  const [lo, hi] = d.domain;
  const shade = (v: number) => 0.12 + 0.88 * (hi > lo ? (v - lo) / (hi - lo) : 1);
  const xi = new Map(d.xs.map((x, i) => [x, i]));
  const yi = new Map(d.ys.map((y, i) => [y, i]));
  const showValues = d.cells.length <= 80;
  return (
    <div className="overflow-x-auto">
      <svg role="img" aria-label={`heatmap of ${d.title || "values"} by ${d.x_title} and ${d.y_title}`} viewBox={`0 0 ${width} ${height}`}
        width={width} className="h-auto max-w-full text-slateish-300" data-testid="v1-chart" data-frame="heat">
        <g fontSize="11" fill="currentColor">
          {d.ys.map((y, i) => <text key={`y${i}`} x={M.l - 6} y={M.t + ch * (i + 0.5) + 4} textAnchor="end"><title>{y}</title>{fit(y, 18).shown}</text>)}
          {d.xs.map((x, i) => {
            const w = wrapLabel(x, Math.max(4, Math.floor(cw / 6.5)));
            return <text key={`x${i}`} x={M.l + cw * (i + 0.5)} y={M.t + ch * d.ys.length + 14} textAnchor="middle"><title>{x}</title>{w.lines[0]}{w.lines.length > 1 || w.cut ? "…" : ""}</text>;
          })}
        </g>
        {d.cells.map((c, i) => {
          const x = xi.get(c.x);
          const y = yi.get(c.y);
          if (x === undefined || y === undefined) return null;
          return (
            <g key={i} data-testid="v1-cell">
              <rect x={M.l + cw * x} y={M.t + ch * y} width={cw - 1} height={ch - 1} fill={PALETTE[0]} fillOpacity={c.v === null ? 0.04 : shade(c.v)}>
                <title>{`${c.x}, ${c.y}: ${c.v === null ? "no value" : withUnit(c.v, d.unit)}`}</title>
              </rect>
              {showValues && c.v !== null && <text x={M.l + cw * (x + 0.5)} y={M.t + ch * (y + 0.5) + 4} textAnchor="middle" fontSize="10" fill="currentColor">{formatNum(c.v)}</text>}
            </g>
          );
        })}
        <text x={M.l} y={height - 10} fontSize="11" fill="currentColor">{`${d.title || "Value"}: lightest ${withUnit(lo, d.unit)}, darkest ${withUnit(hi, d.unit)}`}</text>
      </svg>
    </div>
  );
}
