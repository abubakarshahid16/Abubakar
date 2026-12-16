/** Rule 5: what a review leaves out because it rests on rule books this person cannot open (counted, never named). */
export function itemsNotShownWords(count: number | null | undefined, books?: number | null): string | null {
  const n = count ?? 0;
  if (n > 0) return `${n} item${n === 1 ? "" : "s"} not shown: they rest on rule books you cannot open`;
  const b = books ?? 0;
  return b > 0 ? `${b} rule book${b === 1 ? "" : "s"} of this review you cannot open` : null;
}

export function ItemsNotShown({ count, books }: { count?: number | null; books?: number | null }) {
  const words = itemsNotShownWords(count, books);
  if (!words) return null;
  return (
    <p role="note" className="text-xs text-slateish-400" data-testid="items-not-shown">
      {words}
    </p>
  );
}
