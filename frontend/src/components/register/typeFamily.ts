/** WHICH FAMILY A TYPE OF PAPER BELONGS TO: one home for the order of the type buttons, the sign beside a paper and its colour in a chart.
 *  A type this page does not know yet is in the last family, never dropped. */
import type { RegisterRow } from "../../api/register";
import type { PaperFamily } from "../kit/PaperSign";

export const FAMILIES: ReadonlyArray<{ family: PaperFamily; name: string; ids: readonly string[] }> = [
  { family: "contract", name: "Contract and contractor", ids: ["contract", "submittal", "correspondence"] },
  { family: "drawing", name: "Drawings", ids: ["drawing", "pid"] },
  { family: "data", name: "Data and quantities", ids: ["datasheet", "calculation", "list", "requisition"] },
  { family: "written", name: "Written design papers", ids: ["specification", "procedure", "study"] },
  { family: "rules", name: "Standards and company rules", ids: ["standard", "company"] },
];

export const familyOf = (id: string): PaperFamily => FAMILIES.find((f) => f.ids.includes(id))?.family ?? "unclear";

/** The sign of one paper: a paper whose type nobody knows carries the unclear one, whatever button it stands under. */
export const signOf = (row: Pick<RegisterRow, "button" | "needs">): string => (row.needs?.includes("kind") ? "other" : row.button);
