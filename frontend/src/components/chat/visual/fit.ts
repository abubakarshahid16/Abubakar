/**
 * The room a visual block may fill, offered by a host that has more of it than the thread (the full-screen dialog). A block that
 * lays itself out at a fixed width (Gantt, timeline) reads it to pick a wider day scale and taller rows. null = no host: the
 * block keeps its ordinary size.
 */
import { createContext, useContext } from "react";

export type VisualFit = { width: number; height: number } | null;
export const VisualFitContext = createContext<VisualFit>(null);
export const useVisualFit = (): VisualFit => useContext(VisualFitContext);
