/** Small team flags on a comment card that have their own words from the server (a label, never a hold): the quote supports only part
 *  of the comment, and the same clause as another issued row. Other flags stay in the team file. */
export const PARTLY_FLAG = "quote supports part of this comment";
export const SAME_CLAUSE_PREFIX = "same clause as row";

export function cardFlags(flags: string[] | undefined): string[] {
  return (flags ?? []).filter((f) => f === PARTLY_FLAG || f.startsWith(SAME_CLAUSE_PREFIX));
}

export function CardFlags({ flags }: { flags: string[] | undefined }) {
  return (
    <>
      {cardFlags(flags).map((f) => (
        <span key={f} data-testid="card-flag" className="rounded-[var(--radius-sm)] border border-ink-600 px-2 py-0.5">{f}</span>
      ))}
    </>
  );
}
