/** Opens a paper at its page, the quoted words marked, from a button: it presses one of the app's own links, which `AppFileLinks` opens with
 *  the person's sign-in, so there is one page viewer whoever asks for it. */
import { pageHref } from "../views/TechnicalQuerySourceLinks";

export function openPage({ documentId, page, name, quote }: { documentId: string; page: number | null; name: string; quote?: string | null }): void {
  const link = document.createElement("a");
  link.href = pageHref(documentId, page);
  link.title = `Open ${name}`;
  if (quote) link.dataset.quote = quote;
  link.hidden = true;
  document.body.append(link);
  link.click();
  link.remove();
}
