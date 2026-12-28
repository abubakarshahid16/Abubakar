/**
 * LETTERS OF STEEL, drawn by the page itself (owner, 28 Dec 2026: "advanced 3D font" for the project's name). A name is text that the server
 * holds, so it cannot be a ready picture. It is drawn once, not every frame, in three layers: the walls (the letter pushed back to the lower right, lit by the way
 * each wall faces), the slanted edge, whose slope comes from the distance to the letter's outline, and the brushed face, which mirrors a light
 * sky over a darker sea. No library, nothing from outside.
 */

/** The letters' own size, in parts of the letter size. */
export const DEPTH = 0.1, PAD = 0.3;
const EDGE = 0.032, RISE = 0.934, LINE = 1.2, CAP = 0.7, RIGHT = 0.6, DOWN = 0.8;

const between = (a: number, b: number, t: number) => a + (b - a) * t;
const ease = (a: number, b: number, v: number) => { const t = Math.max(0, Math.min(1, (v - a) / (b - a))); return t * t * (3 - 2 * t); };
/** The same grain each time: a name must not look different at every opening. */
const grain = (n: number) => { const s = Math.sin(n * 127.1 + 311.7) * 43758.5453; return s - Math.floor(s) - 0.5; };

/** For every point inside the letters, how far the nearest point outside is (exact, in two passes: columns, then rows). */
export function toOutline(inside: Uint8Array, w: number, h: number): Float32Array {
  const FAR = 1e6, down = new Float32Array(w * h), out = new Float32Array(w * h);
  for (let x = 0; x < w; x++) {
    let d = FAR;
    for (let y = 0; y < h; y++) { d = inside[y * w + x] ? d + 1 : 0; down[y * w + x] = d; }
    d = FAR;
    for (let y = h - 1; y >= 0; y--) { d = inside[y * w + x] ? d + 1 : 0; if (d < down[y * w + x]!) down[y * w + x] = d; }
  }
  const at = new Int32Array(w), from = new Float64Array(w + 1);
  for (let y = 0; y < h; y++) {
    const row = y * w, sq = (q: number) => down[row + q]! * down[row + q]!;
    let k = 0;
    at[0] = 0; from[0] = -Infinity; from[1] = Infinity;
    for (let q = 1; q < w; q++) {
      let s = 0;
      for (;;) { const p = at[k]!; s = (sq(q) + q * q - sq(p) - p * p) / (2 * q - 2 * p); if (s > from[k]! || k === 0) break; k--; }
      if (s > from[k]!) k++;
      at[k] = q; from[k] = k === 0 ? -Infinity : s; from[k + 1] = Infinity;
    }
    k = 0;
    for (let q = 0; q < w; q++) { while (from[k + 1]! < q) k++; const d = q - at[k]!; out[row + q] = Math.sqrt(d * d + sq(at[k]!)); }
  }
  return out;
}

/** Softened twice with a square of `r` points to each side. */
function soften(a: Float32Array, w: number, h: number, r: number): Float32Array {
  const t = new Float32Array(a.length), size = 2 * r + 1;
  for (let turn = 0; turn < 2; turn++) {
    for (let y = 0; y < h; y++) { let s = 0; for (let x = -r; x < w; x++) { if (x + r < w) s += a[y * w + x + r]!; if (x - r > 0) s -= a[y * w + x - r - 1]!; if (x >= 0) t[y * w + x] = s / size; } }
    for (let x = 0; x < w; x++) { let s = 0; for (let y = -r; y < h; y++) { if (y + r < h) s += t[(y + r) * w + x]!; if (y - r > 0) s -= t[(y - r - 1) * w + x]!; if (y >= 0) a[y * w + x] = s / size; } }
  }
  return a;
}

/** Draws `text` into `into`; `size` is the letter size on the page, `sharp` how many points a pixel of the page has. False: this browser cannot. */
export function drawSteel(into: HTMLCanvasElement, text: string, face: string, size: number, spacing: number, sharp: number): boolean {
  const E = size * sharp, pad = Math.ceil(E * PAD), sheet = document.createElement("canvas"), pen = sheet.getContext("2d", { willReadFrequently: true }), last = into.getContext("2d");
  if (!pen || !last) return false;
  const write = () => { pen.font = `${E}px ${face}`; if ("letterSpacing" in pen) pen.letterSpacing = `${spacing * E}px`; };
  write();
  const wide = pen.measureText(text).width, w = Math.ceil(wide) + 2 * pad, h = Math.ceil(E * LINE) + 2 * pad, foot = pad + E * RISE;
  sheet.width = w; sheet.height = h;
  write(); // a new size forgets the pen
  pen.fillText(text, pad, foot);
  const ink = pen.getImageData(0, 0, w, h).data, cover = new Float32Array(w * h), inside = new Uint8Array(w * h);
  for (let i = 0; i < w * h; i++) { cover[i] = ink[i * 4 + 3]! / 255; inside[i] = cover[i]! > 0.5 ? 1 : 0; }
  const far = toOutline(inside, w, h), slope = E * EDGE, height = new Float32Array(w * h);
  for (let i = 0; i < w * h; i++) height[i] = Math.min(far[i]! / slope, 1) * slope * 0.75;
  soften(height, w, h, Math.max(1, Math.round(E * 0.004)));
  const shape = soften(Float32Array.from(cover), w, h, Math.max(1, Math.round(E * 0.012)));

  const picture = pen.createImageData(w, h), P = picture.data;
  const put = (i: number, r: number, g: number, b: number, a: number) => { const j = i * 4, k = 1 - a; P[j] = P[j]! * k + r * a; P[j + 1] = P[j + 1]! * k + g * a; P[j + 2] = P[j + 2]! * k + b * a; P[j + 3] = 255 * (a + (P[j + 3]! / 255) * k); };

  // the walls: only the outline is pushed back, its inside is hidden by the face anyway
  const depth = Math.round(E * DEPTH), rim: number[] = [], light: number[] = [];
  for (let y = 1; y < h - depth - 1; y++) for (let x = 1; x < w - depth - 1; x++) {
    const i = y * w + x;
    if (cover[i]! < 0.02 || far[i]! > 3) continue;
    const gx = shape[i - 1]! - shape[i + 1]!, gy = shape[i - w]! - shape[i + w]!, l = Math.hypot(gx, gy) || 1;
    rim.push(i); light.push(0.2 + 0.36 * Math.max(0, gx / l) + 0.04 * Math.max(0, gy / l));
  }
  for (let s = depth; s > 0; s--) {
    const by = Math.round(s * DOWN) * w + Math.round(s * RIGHT), dim = between(1.2, 0.5, s / depth);
    for (let n = 0; n < rim.length; n++) { const i = rim[n]!, b = light[n]! * dim; put(i + by, b * 188, b * 226, b * 262, cover[i]!); }
  }

  // the slanted edge and the face
  const top = foot - E * CAP;
  for (let y = 1; y < h - 1; y++) {
    const v = (y - top) / (E * CAP), brushed = grain(Math.floor(y / sharp)) * 0.02 + grain(y + 977) * 0.028;
    for (let x = 1; x < w - 1; x++) {
      const i = y * w + x;
      if (cover[i]! < 0.01) continue;
      const hx = (height[i - 1]! - height[i + 1]!) / 2, hy = (height[i - w]! - height[i + w]!) / 2, l = Math.hypot(hx, hy, 1), along = (x - pad) / wide;
      const u = v + along * 0.22 - 0.11; // the sky's edge runs a little aslant, as in a real mirror
      const sky = between(1, 0.84, ease(-0.1, 0.52, u)), sea = between(0.6, 0.92, ease(0.52, 1.1, u));
      const mirror = between(sky, sea, ease(0.5, 0.56, u)) + brushed + 0.08 * Math.exp(-(((along - 0.3 - (0.5 - v) * 0.1) / 0.08) ** 2));
      const lit = (-0.55 * hx - 0.8 * hy) / l, edge = lit > 0 ? between(0.76, 1.2, Math.min(1, lit * 1.5)) : between(0.7, 0.2, Math.min(1, -lit * 1.7));
      const b = Math.min(1.08, between(edge, mirror, ease(0.985, 0.9995, 1 / l))), dark = Math.max(0, 1 - b);
      put(i, 255 * b * (1 - 0.24 * dark), 255 * b * (1 - 0.06 * dark), 255 * b * (1 + 0.1 * dark), cover[i]!);
    }
  }
  pen.putImageData(picture, 0, 0);
  into.width = w; into.height = h;
  last.shadowColor = "rgb(3 8 16 / 0.6)"; last.shadowBlur = E * 0.12; last.shadowOffsetX = E * 0.05; last.shadowOffsetY = E * 0.09;
  last.drawImage(sheet, 0, 0);
  return true;
}
