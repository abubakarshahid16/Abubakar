/** A small picture of a cited page, to switch to it. It reads the same cached fetch as the main picture; a page the person may not
 *  open shows a plain "no picture" tile, never a broken image. */
import { api } from "../../../api/client";
import { usePageImage } from "../pageImageCache";

export function PageThumb({ documentId, page }: { documentId: string; page: number }) {
  const image = usePageImage(api.pageImageUrl(documentId, page));
  return (
    <span aria-hidden="true" data-testid="page-thumb" className="flex h-10 w-8 shrink-0 items-center justify-center overflow-hidden rounded-[var(--radius-xs)] bg-white text-[9px] text-[#4b5563]">
      {image.src ? <img src={image.src} alt="" className="h-full w-full object-cover object-top" /> : image.loading ? "…" : "no picture"}
    </span>
  );
}
