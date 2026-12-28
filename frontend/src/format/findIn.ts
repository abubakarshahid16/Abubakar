/** Finding rows of a list by what a person types: every word must be in the row; only when no row has them all is one slip in a word
 *  forgiven ("acess" finds "access", "widht" finds "width"). A number is the whole number, however it is padded: CFC 7 is CFC-00007 and never
 *  CFC 17 or CFC 70. Give it the WHOLE list and filter afterwards, so a forgiven slip never hides the row that has the words as typed. */
export function findIn<T>(rows: T[], typed: string, wordsOf: (row: T) => string): T[] {
  const asked = typed.toLowerCase().replace(/(?<![\p{L}\d])(cfc|tq|l)[\s#-]*(?=\d)/gu, "$1-").split(/\s+/).filter(Boolean)
    .map((word) => ({ word, has: /\d/.test(word) ? wholeNumbers(word) : (hay: string) => hay.includes(word) }));
  if (asked.length === 0) return rows;
  const exact = rows.filter((row) => { const hay = wordsOf(row).toLowerCase(); return asked.every((w) => w.has(hay)); });
  if (exact.length > 0 || !asked.some((w) => PLAIN.test(w.word))) return exact;
  return rows.filter((row) => {
    const hay = wordsOf(row).toLowerCase(), own = hay.split(/[^\p{L}\d]+/u);
    return asked.every((w) => w.has(hay) || (PLAIN.test(w.word) && own.some((o) => PLAIN.test(o) && oneSlip(w.word, o))));
  });
}

function wholeNumbers(word: string): (hay: string) => boolean {
  const pattern = word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\d+/g, (n) => `(?<!\\d)0*${n.replace(/^0+(?=\d)/, "")}(?!\\d)`);
  const whole = new RegExp(pattern);
  return (hay) => whole.test(hay);
}

const PLAIN = /^\p{L}{4,}$/u;

/** One letter too many, too few or wrong, or two neighbours changed over. */
function oneSlip(a: string, b: string): boolean {
  if (Math.abs(a.length - b.length) > 1) return false;
  let i = 0;
  while (i < a.length && a[i] === b[i]) i++;
  const [x, y] = [a.slice(i), b.slice(i)];
  return x.slice(1) === y.slice(1) || x.slice(1) === y || x === y.slice(1)
    || (x.length > 1 && x[0] === y[1] && x[1] === y[0] && x.slice(2) === y.slice(2));
}
