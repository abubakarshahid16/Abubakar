/**
 * The upload roles with their everyday words: ONE list, read by the metadata editor, the Documents filters and card, the technical
 * details and the review start. Its own small file so a screen that needs only the words (the review start, in the first load) does
 * not pull the whole metadata editor into the first download (bundle budget, #2094).
 */
import type { DocumentRole } from "../../types/api";

export const ROLE_OPTIONS: ReadonlyArray<{ value: DocumentRole; label: string }> = [
  { value: "CONTRACTOR_SUBMITTAL", label: "Contractor submittal" },
  { value: "COMPANY_STANDARD", label: "Company standard" },
  { value: "CONTRACT_DOCUMENT", label: "Contract document" },
  { value: "SPECIFICATION", label: "Specification" },
  { value: "SUPPORTING_DOCUMENT", label: "Supporting document" },
  { value: "CRS_TEMPLATE", label: "CRS template" },
];
