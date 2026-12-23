/**
 * One fetch per page picture while the drawing viewer is open. The main picture and the thumbnails ask for the same URL, and a page
 * the server refused is remembered as refused: asking again would only repeat the refusal (and, for a page the person may not
 * open, repeat a request that must never have succeeded). The cache owns the object URLs; `clearPageImages` frees them when the
 * viewer closes.
 */
import { useEffect, useState } from "react";

import { fetchImageObjectUrl } from "../../api/client";

type Result = Awaited<ReturnType<typeof fetchImageObjectUrl>>;
const cache = new Map<string, Promise<Result>>();

export function loadPageImage(url: string): Promise<Result> {
  let p = cache.get(url);
  if (!p) {
    p = fetchImageObjectUrl(url);
    cache.set(url, p);
  }
  return p;
}

export function clearPageImages(): void {
  for (const p of cache.values()) void p.then((r) => { if (r.url) URL.revokeObjectURL(r.url); });
  cache.clear();
}

export interface PageImage { src: string | null; loading: boolean; failed: boolean; answerLocated: boolean | null; why?: string }

export function usePageImage(url: string | null): PageImage {
  const [state, setState] = useState<PageImage & { for: string | null }>({ src: null, loading: url !== null, failed: false, answerLocated: null, for: url });
  useEffect(() => {
    if (url === null) {
      setState({ src: null, loading: false, failed: false, answerLocated: null, for: null });
      return;
    }
    let live = true;
    setState({ src: null, loading: true, failed: false, answerLocated: null, for: url });
    void loadPageImage(url).then((r) => {
      if (live) setState({ src: r.url, loading: false, failed: r.url === null, answerLocated: r.answerLocated, why: r.why, for: url });
    });
    return () => { live = false; };
  }, [url]);
  // never hand the previous page's picture to the next page's frame
  return state.for === url ? state : { src: null, loading: url !== null, failed: false, answerLocated: null };
}
