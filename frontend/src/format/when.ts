/**
 * ONE date format for everything the reader sees: "12 Nov 2026, 14:35", in the reader's own time zone. The zone is not written
 * (owner, 7 Dec 2026: one local format, "7 Dec 2026, 07:09"); the clock is always the reader's own.
 *
 * The server writes times in several shapes ("2026-09-30T18:48:03Z", "2026-09-30 18:48:03+00:00", "2026-09-30T18:48:03"
 * with no zone). All of them are UTC. A value with no zone is read as UTC, never as local time. A value that is not a
 * date is shown as it came (never invented, never "Invalid Date"); nothing gives "".
 */
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const HAS_ZONE = /(Z|[+-]\d{2}(:?\d{2})?)$/i;
const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;

export function parseWhen(value: string): Date | null {
  const text = value.trim();
  if (!/^\d{4}-\d{2}-\d{2}/.test(text)) return null;
  if (DATE_ONLY.test(text)) {
    // A calendar day has no clock time: read it as that day, wherever the reader is.
    const [y, m, d] = text.split("-").map(Number);
    return new Date(y, m - 1, d);
  }
  const iso = text.replace(" ", "T");
  const date = new Date(HAS_ZONE.test(iso.slice(10)) ? iso : `${iso}Z`);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** The short name of the reader's zone at that instant ("GMT+3", "UTC", "PKT" where the browser knows the abbreviation). */
export function zoneLabel(date: Date): string {
  try {
    const part = new Intl.DateTimeFormat("en-GB", { timeZoneName: "short" }).formatToParts(date).find((p) => p.type === "timeZoneName");
    return part?.value ?? "";
  } catch {
    return "";
  }
}

/** "12 Nov 2026, 14:35" (or "12 Nov 2026" for a bare calendar day). */
export function formatWhen(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "";
  const date = parseWhen(value);
  if (!date) return value;
  const day = `${date.getDate()} ${MONTHS[date.getMonth()]} ${date.getFullYear()}`;
  if (DATE_ONLY.test(value.trim())) return day;
  const hh = String(date.getHours()).padStart(2, "0");
  const mm = String(date.getMinutes()).padStart(2, "0");
  return `${day}, ${hh}:${mm}`;
}

/** Saudi time is UTC+3 all year. The TQ and CFC inbox says every time in it, wherever the reader is (owner, 23 Dec 2026). */
const inSaudi = (date: Date) => new Date(date.getTime() + 3 * 60 * 60 * 1000).toISOString();

/** A stored time as "23 Dec 2026, 11:57" in Saudi time; "" for nothing, the value itself when it is not a time. */
export function formatSaudi(value: string | null | undefined): string {
  const date = value ? parseWhen(value) : null;
  if (!date) return value ?? "";
  const at = inSaudi(date);
  return `${Number(at.slice(8, 10))} ${MONTHS[Number(at.slice(5, 7)) - 1]} ${at.slice(0, 4)}, ${at.slice(11, 16)}`;
}

/** The Saudi day of a stored time ("2026-12-23"); null when there is none. */
export function saudiDay(value: string | null | undefined): string | null {
  const date = value ? parseWhen(value) : null;
  return date ? inSaudi(date).slice(0, 10) : null;
}

/** The same for a Date or epoch milliseconds (the page's own "refreshed" stamp). */
export function formatWhenDate(value: Date | number): string {
  return formatWhen(new Date(value).toISOString());
}

/** "12 Nov 2026" (the day in the reader's zone); "" when there is no readable date. */
export function formatDay(value: string | null | undefined): string {
  if (!value) return "";
  const month = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(value); // a paper that prints only its month: never a day it does not say
  if (month) return `${MONTHS[Number(month[2]) - 1]} ${month[1]}`;
  const date = parseWhen(value);
  return date ? `${date.getDate()} ${MONTHS[date.getMonth()]} ${date.getFullYear()}` : "";
}
