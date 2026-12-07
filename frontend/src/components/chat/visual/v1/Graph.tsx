/**
 * W19 P9-1: boxes and arrows (a flow, a block diagram, a tree, a hub), placed BY CODE: no coordinate comes from the AI. Layered and
 * tree layouts rank the boxes by their distance from a start (a loop is drawn as a dashed arrow back), grid puts them in rows,
 * radial on a circle. Groups are boxes around their members. Every word is a React text node; it is a sketch, never a drawing.
 */
import { useId } from "react";

import { ranks } from "../DiagramBlock";
import { wrapLabel, type DiagramSpec } from "../visualSpec";
import type { GraphV1 } from "./spec";

const NODE_H = 38;
/** how far a loop's curve bows out past the boxes */
const LOOP = 56;
const GAP_RANK = 74;
const GAP_NODE = 24;

interface Box { id: string; label: string; group?: string; shape?: string; x: number; y: number; w: number; h: number }

const sized = (label: string) => Math.min(180, Math.max(84, Math.min(label.length, 26) * 7 + 22));

export function place(spec: GraphV1): { boxes: Box[]; width: number; height: number } {
  const lr = spec.direction === "LR";
  const n = spec.nodes.length;
  if (spec.layout === "grid" || spec.layout === "radial") {
    if (spec.layout === "grid") {
      const cols = Math.max(1, Math.ceil(Math.sqrt(n)));
      const boxes = spec.nodes.map((nd, i) => ({ ...nd, w: 170, h: NODE_H, x: 12 + (i % cols) * (170 + GAP_NODE), y: 12 + Math.floor(i / cols) * (NODE_H + GAP_NODE) }));
      return { boxes, width: 24 + cols * (170 + GAP_NODE), height: 24 + Math.ceil(n / cols) * (NODE_H + GAP_NODE) };
    }
    const R = Math.max(90, n * 28);
    const c = R + 100;
    const boxes = spec.nodes.map((nd, i) => {
      const w = sized(nd.label);
      const a = (i / Math.max(1, n)) * Math.PI * 2 - Math.PI / 2;
      return { ...nd, w, h: NODE_H, x: n === 1 ? c - w / 2 : c + R * Math.cos(a) - w / 2, y: n === 1 ? c - NODE_H / 2 : c + R * Math.sin(a) - NODE_H / 2 };
    });
    return { boxes, width: 2 * c, height: 2 * c };
  }
  const rank = ranks({ title: "", direction: spec.direction, nodes: spec.nodes, edges: spec.edges.map((e) => ({ from: e.from, to: e.to, label: e.label ?? null })), sources: [] } as DiagramSpec);
  const layers: GraphV1["nodes"][] = [];
  for (const nd of spec.nodes) (layers[rank.get(nd.id) ?? 0] ??= []).push(nd);
  const order = new Map((spec.groups ?? []).map((g, i) => [g.id, i]));
  const boxes: Box[] = [];
  let cursor = 12;
  let cross = 0;
  for (const layer of layers) {
    if (!layer) continue;
    // members of one group sit together in a rank, so its box can hold them
    const sorted = [...layer].sort((a, b) => (order.get(a.group ?? "") ?? -1) - (order.get(b.group ?? "") ?? -1));
    let p = 28;
    for (const nd of sorted) {
      const w = sized(nd.label);
      boxes.push(lr ? { ...nd, x: cursor + 16, y: p, w, h: NODE_H } : { ...nd, x: p, y: cursor + 16, w, h: NODE_H });
      p += (lr ? NODE_H : w) + GAP_NODE;
    }
    cross = Math.max(cross, p);
    cursor += (lr ? Math.max(...sorted.map((x) => sized(x.label))) : NODE_H) + GAP_RANK;
  }
  return lr ? { boxes, width: cursor - GAP_RANK + 44, height: cross + 16 } : { boxes, width: cross + 16, height: cursor - GAP_RANK + 44 };
}

function groupBoxes(spec: GraphV1, boxes: Box[]) {
  const groups = spec.groups ?? [];
  const parent = new Map(groups.map((g) => [g.id, g.parent]));
  // the chain of groups a group sits in; a loop (a group inside itself, which the server refuses) stops at the first repeat
  const chain = (start?: string) => {
    const seen: string[] = [];
    for (let g = start; g && !seen.includes(g) && seen.length <= groups.length; g = parent.get(g)) seen.push(g);
    return seen;
  };
  const within = (gid: string, nodeGroup?: string) => chain(nodeGroup).includes(gid);
  const depth = (gid: string) => chain(gid).length - 1;
  const maxDepth = Math.max(0, ...groups.map((g) => depth(g.id)));
  return groups.map((g) => {
    const mine = boxes.filter((b) => within(g.id, b.group));
    if (!mine.length) return null;
    const pad = 8 + 8 * (maxDepth - depth(g.id));
    const x = Math.min(...mine.map((b) => b.x)) - pad;
    const y = Math.min(...mine.map((b) => b.y)) - pad - 12;
    return { ...g, x, y, w: Math.max(...mine.map((b) => b.x + b.w)) + pad - x, h: Math.max(...mine.map((b) => b.y + b.h)) + pad - y };
  }).filter((g): g is NonNullable<typeof g> => g !== null);
}

function Shape({ b }: { b: Box }) {
  if (b.shape === "diamond") {
    const cx = b.x + b.w / 2;
    const cy = b.y + b.h / 2;
    return <polygon points={`${cx},${b.y - 6} ${b.x + b.w + 6},${cy} ${cx},${b.y + b.h + 6} ${b.x - 6},${cy}`} fill="var(--color-ink-800, #f3f4f6)" stroke="currentColor" strokeOpacity="0.6" />;
  }
  return <rect x={b.x} y={b.y} width={b.w} height={b.h} rx={b.shape === "round" ? b.h / 2 : 6} fill="var(--color-ink-800, #f3f4f6)" stroke="currentColor" strokeOpacity="0.6" />;
}

export function Graph({ spec }: { spec: GraphV1 }) {
  const marker = `v1-arrow-${useId().replace(/[^A-Za-z0-9_-]/g, "")}`;
  const { boxes, width, height } = place(spec);
  const byId = new Map(boxes.map((b) => [b.id, b]));
  const frames = groupBoxes(spec, boxes);
  const minX = Math.min(0, ...frames.map((f) => f.x - 4));
  const minY = Math.min(0, ...frames.map((f) => f.y - 4));
  const lr = spec.direction === "LR";
  const summary = `diagram${spec.title ? `: ${spec.title}` : ""}: ${spec.nodes.map((nd) => nd.label).join(", ")}`;
  const centre = (b: Box) => ({ x: b.x + b.w / 2, y: b.y + b.h / 2 });
  return (
    <div className="overflow-x-auto">
      <svg role="img" aria-label={summary} viewBox={`${minX} ${minY} ${Math.max(width - minX + (lr ? 0 : LOOP), 140)} ${Math.max(height - minY + (lr ? LOOP : 0), 70)}`} width={Math.max(width - minX + (lr ? 0 : LOOP), 140)}
        className="h-auto max-w-full text-slateish-300" data-testid="v1-graph" data-layout={spec.layout}>
        <defs>
          <marker id={marker} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="currentColor" /></marker>
        </defs>
        {frames.map((f) => (
          <g key={f.id} data-testid="v1-group">
            <rect x={f.x} y={f.y} width={f.w} height={f.h} rx="8" fill="none" stroke="currentColor" strokeOpacity="0.35" strokeDasharray="3 3" />
            <text x={f.x + 6} y={f.y + 12} fontSize="10" fill="currentColor"><title>{f.label}</title>{wrapLabel(f.label, 28).lines[0]}</text>
          </g>
        ))}
        {spec.edges.map((e, i) => {
          const a = byId.get(e.from);
          const b = byId.get(e.to);
          if (!a || !b) return null;
          const ca = centre(a);
          const cb = centre(b);
          const layered = spec.layout === "layered" || spec.layout === "tree";
          const back = layered && (lr ? b.x <= a.x : b.y <= a.y);
          // a loop goes back: drawn as a dashed curve round the boxes (below them, or to their right), never over a forward arrow
          const p1 = back ? (lr ? { x: ca.x, y: a.y + a.h } : { x: a.x + a.w, y: ca.y }) : layered ? (lr ? { x: a.x + a.w, y: ca.y } : { x: ca.x, y: a.y + a.h }) : ca;
          const p2 = back ? (lr ? { x: cb.x, y: b.y + b.h } : { x: b.x + b.w, y: cb.y }) : layered ? (lr ? { x: b.x, y: cb.y } : { x: cb.x, y: b.y }) : cb;
          const bend = back ? (lr ? { x: (p1.x + p2.x) / 2, y: Math.max(p1.y, p2.y) + LOOP } : { x: Math.max(p1.x, p2.x) + LOOP, y: (p1.y + p2.y) / 2 }) : null;
          // a loop's label sits just outside the middle of its curve (the curve's middle is half way to the bend)
          const tag = bend ? (lr ? { x: bend.x, y: bend.y - LOOP / 2 + 14 } : { x: bend.x - LOOP / 2 + 30, y: bend.y + 4 }) : { x: (p1.x + p2.x) / 2, y: (p1.y + p2.y) / 2 - 4 };
          return (
            <g key={i} data-testid="v1-edge">
              {bend
                ? <path d={`M ${p1.x} ${p1.y} Q ${bend.x} ${bend.y} ${p2.x} ${p2.y}`} fill="none" stroke="currentColor" strokeWidth="1.5" markerEnd={`url(#${marker})`} strokeDasharray="4 3" />
                : <line x1={p1.x} y1={p1.y} x2={p2.x} y2={p2.y} stroke="currentColor" strokeWidth="1.5" markerEnd={`url(#${marker})`} strokeDasharray={e.style === "dashed" ? "4 3" : undefined} />}
              {e.label && <text x={tag.x} y={tag.y} textAnchor="middle" fontSize="11" fill="currentColor"><title>{e.label}</title>{wrapLabel(e.label, 22).lines[0]}</text>}
            </g>
          );
        })}
        {boxes.map((b) => {
          const w = wrapLabel(b.label, 24);
          return (
            <g key={b.id} data-testid="v1-node">
              <Shape b={b} />
              <text x={b.x + b.w / 2} y={b.y + b.h / 2 + 4} textAnchor="middle" fontSize="12" fill="currentColor"><title>{b.label}</title>
                {w.lines.map((ln, k) => <tspan key={k} x={b.x + b.w / 2} dy={k === 0 ? (w.lines.length > 1 ? -5 : 0) : 13}>{ln}</tspan>)}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
