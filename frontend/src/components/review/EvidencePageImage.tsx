/**
 * R21 / #508: one side of a finding, as the page it cites, with the
 * finding's own stored text boxed on it by the server.
 *
 * THE BOX IS EITHER RIGHT OR ABSENT. The server only boxes the stored quote
 * (or a shorter piece of the same text); when it cannot place it - a value
 * too short to locate safely, or text not on that page - the page comes back
 * unboxed and this says so in words. An unboxed page is never presented as
 * "the evidence is here".
 */
import { reviews as reviewsApi } from "../../api/client";
import { useAuthedImage } from "../useAuthedImage";

/** #785: what the box on the page is, in words - a label box is never
 *  called "the value". */
const BOXED: Record<string, string> = {
  quote: "The cited text is boxed on the page.",
  clause_text: "The cited clause is boxed on the page.",
  clause_heading: "The clause heading is boxed on the page.",
  value_position: "The value read is boxed where the reader found it.",
  source_line: "The line the value was read from is boxed.",
  value_once: "The value read is boxed (it appears once on this page).",
  label: "The field's label is boxed; the value read sits beside it.",
  where_to_look: "No value was found. The field's label is boxed - the only place the datasheet prints it; look beside it.",
  ocr_line: "A scanned page: the line holding the cited text is boxed, as the OCR read it - check the words on the page.",
};

const UNPLACED = "The cited text could not be placed on this page, so no box is drawn - read the page itself.";

/** #508: the server's reason, as a sentence. */
function sentence(text: string): string {
  const t = text.trim();
  return t ? `${t[0].toUpperCase()}${t.slice(1)}${/[.!?]$/.test(t) ? "" : "."}` : t;
}

export function EvidencePageImage({ findingId, side, page, box, reason }: {
  findingId: string;
  side: "submittal" | "standard";
  page: number;
  /** #785: the kind of box the server draws, from the evidence route. */
  box?: string | null;
  /** #508: why the page has no box, when the server knows (a scanned page). */
  reason?: string | null;
}) {
  const image = useAuthedImage(reviewsApi.evidenceImageUrl(findingId, side));
  return <EvidenceFigure image={image} page={page} box={box} reason={reason} alt={`${side === "submittal" ? "Submittal" : "Standard"} page ${page}`} />;
}

/** The boxed page and the sentence saying what the box is, or that there is none - one home for every evidence page: a finding's
 *  side (above) and any other page reference (the side-by-side view's `SideBySideRefs`). */
export function EvidenceFigure({ image, page, box, reason, alt }: {
  image: { loading: boolean; failed: boolean; src: string | null; answerLocated: boolean | null };
  page: number;
  box?: string | null;
  reason?: string | null;
  alt: string;
}) {
  if (image.loading) {
    return <p className="text-xs text-slateish-400">Loading page {page}…</p>;
  }
  if (image.failed || !image.src) {
    return (
      <p role="alert" className="rounded-[var(--radius-sm)] border border-dashed border-ink-600 p-3 text-xs text-slateish-500">
        Page {page} could not be loaded from this screen.
      </p>
    );
  }
  return (
    <figure className="space-y-1">
      <p data-testid="evidence-located" className="text-xs text-slateish-400">
        {image.answerLocated === true
          ? (box && BOXED[box]) || BOXED.quote
          : reason ? sentence(reason) : UNPLACED}
      </p>
      <img
        src={image.src}
        alt={alt}
        className="max-h-[32rem] w-full rounded-[var(--radius-sm)] border border-ink-700 bg-white object-contain max-sm:max-h-[20rem]"
      />
    </figure>
  );
}
