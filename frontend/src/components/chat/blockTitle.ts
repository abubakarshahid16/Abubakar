/** The words that name a visual block: its own title when it has one, else the plain word for its kind. */
export const KIND_WORDS: Record<string, string> = { chart: "Chart", diagram: "Diagram", gantt: "Programme chart", timeline: "Timeline", table: "Table", calc: "Calculation" };

export function blockTitle(kind: string, raw: string): string {
  const fallback = KIND_WORDS[kind] ?? "Chart";
  try {
    const t = (JSON.parse(raw) as { title?: unknown } | null)?.title;
    if (typeof t === "string" && t.trim() && t.trim().length <= 120) return t.trim();
  } catch { /* a markdown table or a spec that is not JSON: the kind's word */ }
  return fallback;
}
