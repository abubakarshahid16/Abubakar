/**
 * The ORIGINAL page of a drawing, shown when the person asked to see one (W18 e): the document's own page picture through the
 * existing access-checked page-image route, with the document and the page named beside it. Never an AI sketch. A page the person
 * may not open arrives as "unavailable" and is never drawn (`usePageImage`, the same cached fetch as the evidence panel).
 */
import { api } from "../../api/client";
import { DrawingViewer } from "./drawing/DrawingViewer";
import { usePageImage } from "./pageImageCache";

export interface OriginalPage { document_id: string; page: number; name: string; why?: string }

function One({ item }: { item: OriginalPage }) {
  const image = usePageImage(api.pageImageUrl(item.document_id, item.page));
  return (
    <figure className="kit-card" data-testid="original-page">
      <figcaption className="mb-2 text-xs text-slateish-400">
        <span className="font-semibold text-slateish-200">{item.name}, page {item.page}</span>
        <span> · the document's own page{item.why ? ` (${item.why})` : ""}, not a sketch</span>
      </figcaption>
      <DrawingViewer image={image} page={item.page} alt={`Page ${item.page} of ${item.name}`} />
    </figure>
  );
}

export function OriginalPages({ pages }: { pages: readonly OriginalPage[] | null | undefined }) {
  if (!pages?.length) return null;
  return (
    <div className="mt-3 space-y-3" data-testid="original-pages">
      {pages.map((p) => <One key={`${p.document_id}-${p.page}`} item={p} />)}
    </div>
  );
}
