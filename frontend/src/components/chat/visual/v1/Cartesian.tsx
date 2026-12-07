/**
 * W19 P9-1: a chart on x and y axes (bars grouped, stacked or horizontal, lines, areas, points, rules, text; a second axis on the
 * right), drawn ONLY from the server's record (`DrawnCartesian`): every height, stack, bin and mean was worked out by code. This
 * file maps those values to pixels and nothing else. Every word is a React text node; colours come from the fixed palette.
 */
import { niceTicks } from "../ChartBlock";
import { axisTitle, wrapLabel } from "../visualSpec";
import { colour, fit, formatNum, type DrawnCartesian, type DrawnLayer, type Pt } from "./spec";
import { useWidth } from "./useWidth";

/** the least room one written category name needs along the axis (pixels); fewer names are written when they do not fit */
const PITCH = { across: 30, down: 14 };

type Scale = (v: number) => number;

function ticks(domain: [number, number]) {
  const t = niceTicks(domain[0], domain[1] > domain[0] ? domain[1] : domain[0] + 1);
  return { t, lo: t[0], hi: t[t.length - 1] };
}

const withUnit = (n: number, unit: string | null) => (unit ? `${formatNum(n)} ${unit}` : formatNum(n));

export function Cartesian({ d }: { d: DrawnCartesian }) {
  const [box, W] = useWidth<HTMLDivElement>(600);
  const H = W < 480 ? 360 : 320; // taller when narrow, so the plot keeps its height under wrapped names
  const right = d.y.right;
  const M = { l: d.horizontal ? 130 : 62, r: right ? 62 : 18, t: 16, b: 60 };
  const left = ticks(d.y.left.domain);
  const rightT = right ? ticks(right.domain) : null;
  const plotW = W - M.l - M.r;
  const plotH = H - M.t - M.b;
  // the value axis: up the page, or along it for horizontal bars
  const val = (t: { lo: number; hi: number }): Scale => (d.horizontal
    ? (v) => M.l + ((v - t.lo) / (t.hi - t.lo)) * plotW
    : (v) => H - M.b - ((v - t.lo) / (t.hi - t.lo)) * plotH);
  const yl = val(left);
  const yr = rightT ? val(rightT) : yl;
  const band = d.x.scale === "band" ? d.x.domain : null;
  const lin = d.x.scale === "linear" ? ticks(d.x.domain) : null;
  const span = d.horizontal ? plotH : plotW;
  const step = band ? span / Math.max(1, band.length) : 0;
  const at = new Map((band ?? []).map((k, i) => [k, i]));
  const pos = (x: Pt["x"]): number | null => {
    if (band) {
      const i = at.get(String(x));
      return i === undefined ? null : (d.horizontal ? M.t : M.l) + step * (i + 0.5);
    }
    return typeof x === "number" && lin ? M.l + ((x - lin.lo) / (lin.hi - lin.lo)) * plotW : null;
  };
  const scaleOf = (l: DrawnLayer) => (l.axis === "right" ? yr : yl);
  const unitOf = (l: DrawnLayer) => (l.axis === "right" ? right?.unit ?? null : d.y.left.unit);
  // side-by-side slots of the bars in one category: each unstacked bar series has one, a stacked bar layer one in all
  const slots: string[] = [];
  d.layers.forEach((l, li) => { if (l.mark === "bar") (l.stacked ? [`${li}`] : l.series.map((_, si) => `${li}-${si}`)).forEach((s) => slots.push(s)); });
  const slotW = band ? (step * 0.76) / Math.max(1, slots.length) : 8;
  const sizes = d.layers.flatMap((l) => l.series.flatMap((s) => s.points.map((p) => p.size).filter((v): v is number => v !== undefined)));
  const [smin, smax] = sizes.length ? [Math.min(...sizes), Math.max(...sizes)] : [0, 1];
  const radius = (p: Pt) => (p.size === undefined ? 4 : 3 + 11 * Math.sqrt(smax > smin ? (p.size - smin) / (smax - smin) : 0.5));
  // which side's axis a series is read against, said in the legend when there is a right axis
  const legend = [...new Map(d.layers.flatMap((l) => l.series.map((s) => [`${s.name}${right && l.axis === "right" ? " (right axis)" : ""}`, s.color] as const))).entries()];
  // when the names do not all fit along the axis, one in `every` is written; each bar's own name stays in its tooltip and Show data
  // across the page a name needs room for its longest line (names wrap at 16 letters), down the page one line
  const longest = band ? Math.min(16, Math.max(1, ...band.map((k) => k.length))) : 1;
  const pitch = d.horizontal ? PITCH.down : Math.max(PITCH.across, longest * 6.6 + 10);
  const every = band ? Math.max(1, Math.ceil(band.length / Math.max(1, Math.floor(span / pitch)))) : 1;
  const zero = (t: { lo: number; hi: number }) => t.lo < 0 && t.hi > 0;
  const summary = `chart: ${d.layers.map((l) => l.mark).join(" and ")} of ${d.y.left.title || "values"} by ${d.x.title || "item"}`;

  const rect = (c: number, w: number, a: number, b: number) => (d.horizontal
    ? { x: Math.min(a, b), y: c - w / 2, width: Math.max(1, Math.abs(b - a)), height: Math.max(1, w - 1) }
    : { x: c - w / 2, y: Math.min(a, b), width: Math.max(1, w - 1), height: Math.max(1, Math.abs(b - a)) });
  const xy = (c: number, v: number) => (d.horizontal ? [v, c] : [c, v]);

  function drawLayer(l: DrawnLayer, li: number) {
    const s = scaleOf(l);
    const unit = unitOf(l);
    return l.series.map((ser, si) => {
      const fill = colour(ser.color);
      // the tooltip states the server's numbers: the value as stated, and for a normalised stack its share worked out by code
      const amount = (p: Pt) => (p.y === null ? "no value" : p.share !== undefined ? `${formatNum(p.value ?? 0)} (${formatNum(p.share)}% of its total, worked out by code)` : withUnit(p.value ?? p.y, unit));
      const tip = (p: Pt) => `${p.x === null ? "" : `${typeof p.x === "number" ? formatNum(p.x) : p.x}, `}${ser.name ? `${ser.name}: ` : ""}${amount(p)}${p.label ? ` (${p.label})` : ""}`;
      const key = `${li}-${si}`;
      if (l.mark === "bar") {
        const slot = slots.indexOf(l.stacked ? `${li}` : key);
        return ser.points.map((p, i) => {
          const c = pos(p.x);
          if (c === null || p.y === null) return null;
          const centre = c - (slotW * slots.length) / 2 + slotW * (slot + 0.5);
          return <rect key={`${key}-${i}`} {...rect(centre, slotW, s(p.y0 ?? 0), s(p.y))} fill={fill} data-testid="v1-bar"><title>{tip(p)}</title></rect>;
        });
      }
      if (l.mark === "rule") {
        return ser.points.map((p, i) => {
          const c = pos(p.x);
          const v = p.y === null ? null : s(p.y);
          const [x1, y1, x2, y2] = v !== null && c === null
            ? (d.horizontal ? [v, M.t, v, H - M.b] : [M.l, v, W - M.r, v])
            : c !== null && v === null ? (d.horizontal ? [M.l, c, W - M.r, c] : [c, M.t, c, H - M.b])
              : c !== null && v !== null ? [...xy(c - step / 2, v), ...xy(c + step / 2, v)] : [0, 0, 0, 0];
          if (x1 === 0 && x2 === 0) return null;
          return (
            <g key={`${key}-${i}`} data-testid="v1-rule">
              <line x1={x1} y1={y1} x2={x2} y2={y2} stroke={fill} strokeWidth="1.5" strokeDasharray="5 3"><title>{tip(p)}</title></line>
              {p.label && <text x={x2 - 2} y={y2 - 4} textAnchor="end" fontSize="10" fill="currentColor">{fit(p.label, 30).shown}</text>}
            </g>
          );
        });
      }
      const placed = ser.points.map((p) => ({ p, c: pos(p.x) })).filter((q): q is { p: Pt; c: number } => q.c !== null)
        .sort((a, b) => a.c - b.c);
      if (l.mark === "text") {
        return placed.map(({ p, c }, i) => p.y === null ? null : (
          <text key={`${key}-${i}`} x={xy(c, s(p.y))[0]} y={xy(c, s(p.y))[1] - 6} textAnchor="middle" fontSize="11" fill="currentColor" data-testid="v1-text">
            <title>{tip(p)}</title>{fit(p.label ?? "", 24).shown}
          </text>
        ));
      }
      // a null breaks a line or an area: a missing value is never drawn as 0
      const runs: { p: Pt; c: number }[][] = [[]];
      placed.forEach((q) => (q.p.y === null ? runs.push([]) : runs[runs.length - 1].push(q)));
      const dots = placed.filter((q) => q.p.y !== null).map(({ p, c }, i) => (
        <circle key={`${key}-dot-${i}`} cx={xy(c, s(p.y as number))[0]} cy={xy(c, s(p.y as number))[1]} r={l.mark === "point" ? radius(p) : 3}
          fill={fill} fillOpacity={l.mark === "point" ? 0.8 : 1} data-testid={`v1-${l.mark}-dot`}><title>{tip(p)}</title></circle>
      ));
      return (
        <g key={key}>
          {l.mark === "area" && runs.filter((r) => r.length > 1).map((r, k) => (
            <polygon key={k} fill={fill} fillOpacity="0.35" data-testid="v1-area"
              points={[...r.map(({ p, c }) => xy(c, s(p.y as number))), ...[...r].reverse().map(({ p, c }) => xy(c, s(p.y0 ?? 0)))].map((q) => q.join(",")).join(" ")} />
          ))}
          {(l.mark === "line" || l.mark === "area") && runs.filter((r) => r.length > 1).map((r, k) => (
            <polyline key={`l${k}`} fill="none" stroke={fill} strokeWidth="2" data-testid="v1-line"
              points={r.map(({ p, c }) => xy(c, s(p.y as number)).join(",")).join(" ")} />
          ))}
          {dots}
        </g>
      );
    });
  }

  const valTicks = (t: { t: number[] }, sc: Scale, side: "left" | "right") => t.t.map((v) => (d.horizontal
    ? <text key={`${side}${v}`} x={sc(v)} y={H - M.b + 16} textAnchor="middle">{formatNum(v)}</text>
    : (
      <g key={`${side}${v}`}>
        {side === "left" && <line x1={M.l} x2={W - M.r} y1={sc(v)} y2={sc(v)} stroke="currentColor" strokeOpacity="0.12" />}
        <text x={side === "left" ? M.l - 6 : W - M.r + 6} y={sc(v) + 4} textAnchor={side === "left" ? "end" : "start"}>{formatNum(v)}</text>
      </g>
    )));

  return (
    <div ref={box} className="w-full max-w-[680px]">
      <svg role="img" aria-label={summary} viewBox={`0 0 ${W} ${H}`} width={W} height={H} className="h-auto max-w-full text-slateish-300" data-testid="v1-chart" data-frame="cartesian">
        <g fontSize="11" fill="currentColor">
          {valTicks(left, yl, "left")}
          {rightT && valTicks(rightT, yr, "right")}
          {band && band.map((k, i) => {
            if (i % every !== 0) return null;
            const c = (d.horizontal ? M.t : M.l) + step * (i + 0.5);
            const w = wrapLabel(k, d.horizontal ? 20 : Math.max(6, Math.floor((step * every) / 6.3)));
            return d.horizontal
              ? <text key={i} x={M.l - 6} y={c + 4} textAnchor="end"><title>{k}</title>{w.lines[0]}{w.lines.length > 1 || w.cut ? "…" : ""}</text>
              : <text key={i} x={c} y={H - M.b + 16} textAnchor="middle"><title>{k}</title>{w.lines.map((ln, j) => <tspan key={j} x={c} dy={j === 0 ? 0 : 12}>{ln}</tspan>)}</text>;
          })}
          {lin && lin.t.map((v) => <text key={`x${v}`} x={M.l + ((v - lin.lo) / (lin.hi - lin.lo)) * plotW} y={H - M.b + 16} textAnchor="middle">{formatNum(v)}</text>)}
          <line x1={M.l} x2={M.l} y1={M.t} y2={H - M.b} stroke="currentColor" strokeOpacity="0.5" />
          <line x1={M.l} x2={W - M.r} y1={H - M.b} y2={H - M.b} stroke="currentColor" strokeOpacity="0.5" />
          {right && <line x1={W - M.r} x2={W - M.r} y1={M.t} y2={H - M.b} stroke="currentColor" strokeOpacity="0.5" />}
          {zero(left) && (d.horizontal
            ? <line x1={yl(0)} x2={yl(0)} y1={M.t} y2={H - M.b} stroke="currentColor" strokeOpacity="0.7" data-testid="v1-zero" />
            : <line x1={M.l} x2={W - M.r} y1={yl(0)} y2={yl(0)} stroke="currentColor" strokeOpacity="0.7" data-testid="v1-zero" />)}
          {d.horizontal ? (
            <text x={(M.l + W - M.r) / 2} y={H - 8} textAnchor="middle" fontWeight="600">{fit(axisTitle(d.y.left.title || "Value", d.y.left.unit)).shown}</text>
          ) : (
            <>
              <text transform={`translate(14 ${(M.t + H - M.b) / 2}) rotate(-90)`} textAnchor="middle" fontWeight="600">{fit(axisTitle(d.y.left.title || "Value", d.y.left.unit), 40).shown}</text>
              {right && <text transform={`translate(${W - 10} ${(M.t + H - M.b) / 2}) rotate(90)`} textAnchor="middle" fontWeight="600" data-testid="v1-right-axis">{fit(axisTitle(right.title || "Value", right.unit), 40).shown}</text>}
              {d.x.title && <text x={(M.l + W - M.r) / 2} y={H - 8} textAnchor="middle" fontWeight="600">{fit(axisTitle(d.x.title, d.x.unit)).shown}</text>}
            </>
          )}
        </g>
        {d.layers.map(drawLayer)}
      </svg>
      {every > 1 && (
        <p className="mt-1 text-xs text-slateish-400" data-testid="v1-names-thinned">Not every name fits along the axis: one in {every} is written. Each bar's own name is in its tooltip and in Show data.</p>
      )}
      {(legend.length > 1 || right) && (
        <ul className="mt-1 flex flex-wrap gap-3 text-xs text-slateish-300" aria-label="Legend">
          {legend.map(([name, c]) => (
            <li key={name} className="inline-flex items-center gap-1"><span aria-hidden="true" className="inline-block size-2.5" style={{ background: colour(c) }} />{fit(name).shown}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
