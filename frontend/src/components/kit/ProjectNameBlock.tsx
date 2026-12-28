/** THE PROJECT'S NAME AS ONE BLOCK (owner, 28 Dec 2026: the hero of the sign-in page): its words on two lines of the same width, in the steel letters
 *  of ProjectName. The place that uses it says how wide the block is (`--block`, a length). A line of few letters gets larger letters than the
 *  other one, but never more than `MOST` times as large. */
import { Fragment, useEffect, useState, type CSSProperties } from "react";

import { ProjectName, widthOf } from "./ProjectName";

const MOST = 1.45;
/** A very short name does not fill the block: a single word counts as at least this many letter sizes wide, and so does the longer of two lines. */
const LEAST = 5;

/** One line for a single word, else the two lines that are nearest in width. */
export function twoLines(name: string): string[] {
  const words = name.trim().split(/\s+/);
  if (words.length < 2) return words;
  const cuts = words.slice(1).map((_, i) => [words.slice(0, i + 1).join(" "), words.slice(i + 1).join(" ")]);
  const apart = (c: string[]) => Math.abs(widthOf(c[0]!) - widthOf(c[1]!));
  return cuts.reduce((best, c) => (apart(c) < apart(best) ? c : best));
}

/** How wide a line really is, in letter sizes: known once the letters are loaded (0.02 is the space ProjectName sets between them). */
function measured(line: string): number | null {
  const pen = document.createElement("canvas").getContext("2d");
  if (!pen) return null;
  pen.font = '100px "Sanad Steel"';
  return pen.measureText(line.toUpperCase()).width / 100 + line.length * 0.02;
}

export function ProjectNameBlock({ name }: { name: string }) {
  const lines = twoLines(name);
  const [wide, setWide] = useState<{ name: string; ems: number[] } | null>(null);
  useEffect(() => {
    if (!document.fonts) return undefined;
    let here = true;
    void document.fonts.load('100px "Sanad Steel"', name).then((faces) => {
      const ems = faces.length ? twoLines(name).map(measured) : [];
      if (here && ems.length && ems.every((e): e is number => !!e)) setWide({ name, ems });
    }, () => undefined); // without the letters the generous guess stays
    return () => { here = false; };
  }, [name]);
  const ems = (wide?.name === name ? wide.ems : lines.map(widthOf)).map((e) => (lines.length > 1 ? e : Math.max(e, LEAST)));
  const longest = Math.max(LEAST, ...ems);
  return (
    <>
      {lines.map((line, i) => (
        <Fragment key={i}>
          {i ? " " : null}
          <span className="project-name-line" style={{ "--ems": Math.max(ems[i]!, longest / MOST) } as CSSProperties}><ProjectName name={line} /></span>
        </Fragment>
      ))}
    </>
  );
}
