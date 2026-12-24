/** THE SIGN OF A TYPE OF PAPER: a small sheet with what such a paper looks like, in its family's colour (owner, 24 Dec 2026: "visually
 *  appealing, world class"). Always beside the type's word, never instead of it, so it is hidden from a screen reader. */
export type PaperFamily = "contract" | "drawing" | "data" | "written" | "rules" | "unclear";

/** What stands on the sheet, drawn in a 24 by 28 box under the folded corner. */
const MARK: Record<string, string> = {
  contract: "M7 12h10M7 15.5h6M7 21.5c1.6-2.6 2.8-2.6 3.2-.6.3 1.6 1.4 1.4 2.4-.2.8 1.3 2 1.2 4.4.4",
  submittal: "M12 21.5v-9M8.5 15.5 12 12l3.5 3.5",
  correspondence: "M6.5 13h11v8h-11zM6.5 13.5l5.500 4.200 5.500-4.200",
  specification: "M7 12.500h1M10.500 12.500H17M7 16.800h1M10.500 16.800H17M7 21h1M10.500 21H17",
  datasheet: "M6.500 12h11v9.500h-11zM6.500 15.200h11M6.500 18.400h11M11 12v9.500",
  drawing: "M7 21.500V12l10 9.500zM9.800 18.800v-1.800l1.900 1.800z",
  pid: "M6 17h3M15 17h3M9 14l6 6v-6l-6 6zM12 17v-4.500M10.200 12.500h3.600",
  calculation: "M7 13.500h4M9 11.500v4M13.500 13.500h3.500M7.500 18.300l3 3M10.500 18.300l-3 3M13.500 18.700h3.500M13.500 21h3.500",
  study: "M7 12v9.500h10.500M9.500 19l2.300-3 2 1.500 3.200-4.500",
  list: "M7 12.300l1 1 1.500-1.800M12 12.500h5M7 16.500l1 1 1.500-1.800M12 16.700h5M7 20.700l1 1 1.500-1.800M12 21h5",
  procedure: "M9 12.800a1.500 1.500 0 1 0 0-.1M9 21a1.500 1.500 0 1 0 0-.1M10.500 14.300v5M14 12.800h3.500M14 21h3.500",
  requisition: "M6.500 12h1.800l1.500 6.500h6l1.300-4.800H8.800M10.500 21.300h.1M15 21.300h.1",
  standard: "M8.500 14.700a3.500 3.500 0 1 0 7 0 3.500 3.500 0 1 0-7 0M10 17.800l-1 4 3-1.500 3 1.500-1-4",
  company: "M7 21.500v-7.500l5-2.500 5 2.500v7.500zM10.500 21.500v-3.500h3v3.500",
  other: "M9.700 14.200c0-3 4.800-3 4.800-.2 0 1.900-2.400 1.900-2.400 3.900M12.100 21h.1",
};

export function PaperSign({ type, family, size = "row" }: { type: string; family: PaperFamily; size?: "small" | "row" | "large" }) {
  return (
    <span className={`kit-sign kit-sign--${family} kit-sign--${size}`} aria-hidden="true">
      <svg viewBox="0 0 24 28" fill="none">
        <path className="kit-sign__sheet" d="M4.500 1.500h10.800L21.500 7.700v16.800a2 2 0 0 1-2 2h-15a2 2 0 0 1-2-2v-21a2 2 0 0 1 2-2z" />
        <path className="kit-sign__fold" d="M15.300 1.500v4.200a2 2 0 0 0 2 2h4.200z" />
        <path className="kit-sign__mark" d={MARK[type] ?? MARK.other} />
      </svg>
    </span>
  );
}
