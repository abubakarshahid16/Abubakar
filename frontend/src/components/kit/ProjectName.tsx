/** THE PROJECT'S NAME IN STEEL LETTERS (owner, 28 Dec 2026), one part for the Dashboard and the sign-in page. It stands in one line and takes its size
 *  from the place that uses it (`font-size`); a place with little room says how much there is (`--name-room`, a length) and a long name gets
 *  smaller. It needs a dark ground. The name is real text and keeps its place; the drawing lies on it, so nothing moves when it comes, and a
 *  browser that cannot draw it shows the same letters in white. */
import { useLayoutEffect, useRef, useState, type CSSProperties } from "react";

import "./projectName.css";
import { drawSteel, PAD } from "./steelLetters";

const FACE = '"Sanad Steel"', SPACING = 0.02;

export function ProjectName({ name }: { name: string }) {
  const text = useRef<HTMLSpanElement>(null), sheet = useRef<HTMLCanvasElement>(null);
  const [drawn, setDrawn] = useState(false);
  useLayoutEffect(() => {
    const at = text.current, on = sheet.current;
    if (!at || !on || !document.fonts || typeof ResizeObserver === "undefined") return undefined;
    let here = true, last = 0;
    const draw = () => {
      const size = parseFloat(getComputedStyle(at).fontSize);
      if (!here || !size || size === last || !document.fonts.check(`20px ${FACE}`, name)) return;
      last = size;
      on.style.inset = `${-PAD}em auto auto ${-PAD}em`;
      const sharp = Math.max(2, window.devicePixelRatio || 1);
      if (!drawSteel(on, name.toUpperCase(), FACE, size, SPACING, sharp)) return;
      on.style.width = `${on.width / sharp}px`;
      setDrawn(true);
    };
    const watch = new ResizeObserver(draw);
    watch.observe(at);
    void document.fonts.load(`20px ${FACE}`, name).then(draw, () => undefined); // without the letters the white text stays
    return () => { here = false; watch.disconnect(); };
  }, [name]);
  return (
    <span ref={text} className="project-name" data-drawn={drawn || undefined} style={{ "--letters": Math.max(8, name.length) } as CSSProperties}>
      <span className="project-name__text">{name}</span>
      <canvas ref={sheet} aria-hidden="true" />
    </span>
  );
}
