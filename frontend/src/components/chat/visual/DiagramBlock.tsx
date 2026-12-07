/**
 * A flow or block diagram as plain SVG: boxes (nodes) in columns (or rows) by how far they are from the start, and arrows (edges).
 * A loop is drawn as an arrow back; nothing here is a technical drawing, it is the AI's sketch of a flow, and says so.
 */
import { wrapLabel, type DiagramSpec } from "./visualSpec";

const NODE_H = 36;
const GAP_RANK = 70;
const GAP_NODE = 22;

export interface Placed { id: string; label: string; x: number; y: number; w: number; h: number; rank: number }

/** Each node's rank: the longest path to it from a start, leaving out an edge that closes a loop. */
export function ranks(spec: DiagramSpec): Map<string, number> {
  const out = new Map<string, string[]>();
  for (const e of spec.edges) out.set(e.from, [...(out.get(e.from) ?? []), e.to]);
  const state = new Map<string, 1 | 2>(); // 1: on the current path, 2: done
  const back = new Set<string>();
  const visit = (id: string) => {
    state.set(id, 1);
    for (const to of out.get(id) ?? []) {
      if (state.get(to) === 1) back.add(`${id}>${to}`);
      else if (!state.has(to)) visit(to);
    }
    state.set(id, 2);
  };
  const hasIn = new Set(spec.edges.map((e) => e.to));
  for (const n of spec.nodes) if (!hasIn.has(n.id)) visit(n.id);
  for (const n of spec.nodes) if (!state.has(n.id)) visit(n.id); // a pure loop has no start
  const rank = new Map<string, number>(spec.nodes.map((n) => [n.id, 0]));
  for (let pass = 0; pass < spec.nodes.length; pass++) {
    for (const e of spec.edges) {
      if (back.has(`${e.from}>${e.to}`)) continue;
      rank.set(e.to, Math.max(rank.get(e.to) ?? 0, (rank.get(e.from) ?? 0) + 1));
    }
  }
  return rank;
}

export function layout(spec: DiagramSpec): { placed: Placed[]; width: number; height: number } {
  const rank = ranks(spec);
  const layers: DiagramSpec["nodes"][] = [];
  for (const n of spec.nodes) (layers[rank.get(n.id) ?? 0] ??= []).push(n);
  const sized = (l: string) => Math.min(170, Math.max(84, l.length * 7 + 20));
  const lr = spec.direction === "LR";
  const placed: Placed[] = [];
  let cursor = 12;
  let cross = 0;
  layers.forEach((layer, r) => {
    if (!layer) return;
    const widest = Math.max(...layer.map((n) => sized(n.label)));
    let pos = 12;
    layer.forEach((n) => {
      const w = sized(n.label);
      placed.push(lr ? { id: n.id, label: n.label, x: cursor, y: pos, w, h: NODE_H, rank: r } : { id: n.id, label: n.label, x: pos, y: cursor, w, h: NODE_H, rank: r });
      pos += (lr ? NODE_H : w) + GAP_NODE;
    });
    cross = Math.max(cross, pos);
    cursor += (lr ? widest : NODE_H) + GAP_RANK;
  });
  return lr ? { placed, width: cursor - GAP_RANK + 12, height: cross } : { placed, width: cross, height: cursor - GAP_RANK + 12 };
}

export function DiagramBlock({ spec }: { spec: DiagramSpec }) {
  const { placed, width, height } = layout(spec);
  const byId = new Map(placed.map((p) => [p.id, p]));
  const lr = spec.direction === "LR";
  const summary = `flow diagram${spec.title ? `: ${spec.title}` : ""}: ${spec.nodes.map((n) => n.label).join(", ")}`;
  return (
    <div className="overflow-x-auto">
      <svg role="img" aria-label={summary} viewBox={`0 0 ${Math.max(width, 120)} ${Math.max(height, 60)}`} width={Math.max(width, 120)} className="h-auto max-w-full text-slateish-300" data-testid="diagram">
        <defs>
          <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="currentColor" /></marker>
        </defs>
        {spec.edges.map((e, i) => {
          const a = byId.get(e.from);
          const b = byId.get(e.to);
          if (!a || !b) return null;
          const back = lr ? b.x <= a.x : b.y <= a.y;
          const p1 = lr ? { x: back ? a.x + a.w / 2 : a.x + a.w, y: a.y + a.h / 2 } : { x: a.x + a.w / 2, y: back ? a.y + a.h / 2 : a.y + a.h };
          const p2 = lr ? { x: back ? b.x + b.w / 2 : b.x, y: b.y + b.h / 2 } : { x: b.x + b.w / 2, y: back ? b.y + b.h / 2 : b.y };
          const mid = { x: (p1.x + p2.x) / 2, y: (p1.y + p2.y) / 2 };
          return (
            <g key={i}>
              <line x1={p1.x} y1={p1.y} x2={p2.x} y2={p2.y} stroke="currentColor" strokeWidth="1.5" markerEnd="url(#arrow)" strokeDasharray={back ? "4 3" : undefined} />
              {e.label && <text x={mid.x} y={mid.y - 4} textAnchor="middle" fontSize="11" fill="currentColor">{e.label}</text>}
            </g>
          );
        })}
        {placed.map((p) => (
          <g key={p.id}>
            <rect x={p.x} y={p.y} width={p.w} height={p.h} rx="6" fill="var(--color-ink-800, #f3f4f6)" stroke="currentColor" strokeOpacity="0.6" />
            <text x={p.x + p.w / 2} y={p.y + p.h / 2 + 4} textAnchor="middle" fontSize="12" fill="currentColor"><title>{p.label}</title>{(() => {
              // wrap onto two lines; a label still too long is cut WITH a "…" and its full words are the tooltip
              const w = wrapLabel(p.label, 24);
              return w.lines.map((ln, k) => <tspan key={k} x={p.x + p.w / 2} dy={k === 0 ? (w.lines.length > 1 ? -5 : 0) : 13}>{ln}</tspan>);
            })()}</text>
          </g>
        ))}
      </svg>
    </div>
  );
}
