// Numbers, money, dates and codes, written the way the app prints them.

export type NumberFormat =
  | 'int' | 'dec1' | 'dec2' | 'weight' | 'pct' | 'pct1' | 'usd' | 'usd_cents' | 'usd_compact' | 'signed_usd' | 'hours' | 'days'
  // SPEC 5.2's headline formats: count (whole numbers), dollars (compact money), percent (a number of percent, 23.6 → "23.6%")
  // and days (with the word, as a sentence reads: "1 day", "3.5 days").
  | 'count' | 'dollars' | 'percent';

const en = 'en-US';
const nf = (o: Intl.NumberFormatOptions) => new Intl.NumberFormat(en, o);
const F = {
  int: nf({ maximumFractionDigits: 0 }),
  dec1: nf({ minimumFractionDigits: 1, maximumFractionDigits: 1 }),
  dec2: nf({ minimumFractionDigits: 2, maximumFractionDigits: 2 }),
  weight: nf({ minimumFractionDigits: 4, maximumFractionDigits: 4 }),
  usd: nf({ style: 'currency', currency: 'USD', maximumFractionDigits: 0 }),
  usdCents: nf({ style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 2 }),
};

/** "$3.2M", "$412K", "$9,850": compact money for headlines and labels. */
export function usdCompact(v: number): string {
  const a = Math.abs(v), sign = v < 0 ? '−' : '';
  if (a >= 1e9) return `${sign}$${trim(a / 1e9, a >= 1e10 ? 1 : 2)}B`;
  if (a >= 1e6) return `${sign}$${trim(a / 1e6, a >= 1e7 ? 1 : 2)}M`;
  if (a >= 1e4) return `${sign}$${trim(a / 1e3, 0)}K`;
  return `${sign}${F.usd.format(a)}`;
}
function trim(v: number, d: number): string {
  return v.toFixed(d).replace(/\.0+$|(\.\d*?)0+$/, '$1');
}

export function fmtNum(v: number | null | undefined, format: NumberFormat = 'int'): string {
  if (v == null || !Number.isFinite(v)) return '–';
  switch (format) {
    case 'int': return F.int.format(Math.round(v));
    case 'dec1': return F.dec1.format(v);
    case 'dec2': return F.dec2.format(v);
    case 'weight': return F.weight.format(v);
    case 'pct': return `${F.int.format(Math.round(v * 100))}%`;
    case 'pct1': return `${F.dec1.format(v * 100)}%`;
    case 'usd': return v < 0 ? `−${F.usd.format(-v)}` : F.usd.format(v);
    case 'usd_cents': return v < 0 ? `−${F.usdCents.format(-v)}` : F.usdCents.format(v);
    case 'usd_compact': return usdCompact(v);
    case 'signed_usd': return `${v > 0 ? '+' : v < 0 ? '−' : ''}${F.usd.format(Math.abs(v))}`;
    case 'hours': return `${F.dec1.format(v).replace(/\.0$/, '')} h`;
    case 'days': { const d = F.dec1.format(v).replace(/\.0$/, ''); return `${d} ${d === '1' ? 'day' : 'days'}`; }
    case 'count': return F.int.format(Math.round(v));
    case 'dollars': return usdCompact(v);
    case 'percent': return `${F.dec1.format(v).replace(/\.0$/, '')}%`;
    default: return F.int.format(Math.round(v));
  }
}

// Dates ---------------------------------------------------------------------------------------------------------------

export type TimeLike = Date | number | string;
const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const MONTHS_LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

/** Dates from the server are local wall-clock times ("2026-11-02T22:15:00"); a bare date is local midnight. */
export function toDate(t: TimeLike): Date {
  if (t instanceof Date) return t;
  if (typeof t === 'number') return new Date(t);
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(t);
  if (m) return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  return new Date(t);
}
export const toMs = (t: TimeLike): number => toDate(t).getTime();

// The health system's clock ------------------------------------------------------------------------------------------------
// toDate() reads a server time into a Date whose local fields are the system's wall clock. "Now" has to be in that frame
// too, whatever zone the presenting machine is in: wallNow() and wallOf() give Dates whose getHours() and the rest read
// the system zone's wall clock, so a laptop in Chicago shows New York's time beside New York's data.

const DEFAULT_ZONE = 'America/New_York';
const ZONE_LABEL: Record<string, string> = {
  'America/New_York': 'ET', 'America/Detroit': 'ET', 'America/Chicago': 'CT', 'America/Denver': 'MT', 'America/Phoenix': 'MT',
  'America/Los_Angeles': 'PT', 'America/Anchorage': 'AKT', 'Pacific/Honolulu': 'HT',
};
const zoneFormat = (tz: string) => new Intl.DateTimeFormat('en-US', {
  timeZone: tz, hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', second: 'numeric',
});
let zone = DEFAULT_ZONE;
let zoneFmt = zoneFormat(zone);

/** The health system's IANA zone: the profile's timezone when it has one, otherwise America/New_York. */
export const systemZone = (): string => zone;
/** "ET": the system zone's short name, for clocks. */
export const zoneLabel = (): string =>
  ZONE_LABEL[zone] ?? new Intl.DateTimeFormat('en-US', { timeZone: zone, timeZoneName: 'short' }).formatToParts(0).find((x) => x.type === 'timeZoneName')?.value ?? zone;

/** Use the profile's zone (system.timezone, or timezone at its top); without one, or with one the browser doesn't know,
 *  the system zone stays America/New_York. Returns the zone in use. */
export function setSystemZone(tz: string | null | undefined): string {
  const next = tz || DEFAULT_ZONE;
  if (next === zone) return zone;
  try {
    zoneFmt = zoneFormat(next);
    zone = next;
  } catch {
    console.warn(`Unknown time zone ${next}; clocks stay on ${zone}`);
  }
  return zone;
}

/** The system zone's wall clock at an instant, as numbers (month 1-12). */
export function zoneParts(instant: number | Date): { year: number; month: number; day: number; hour: number; minute: number; second: number } {
  const p: Record<string, number> = {};
  for (const x of zoneFmt.formatToParts(instant)) if (x.type !== 'literal') p[x.type] = Number(x.value);
  return { year: p.year!, month: p.month!, day: p.day!, hour: p.hour! % 24, minute: p.minute!, second: p.second! };
}
/** A Date whose local fields are the system zone's wall clock at an instant (epoch ms, as Date.now() gives). */
export function wallOf(instant: number | Date): Date {
  const ms = typeof instant === 'number' ? instant : instant.getTime();
  const p = zoneParts(ms);
  return new Date(p.year, p.month - 1, p.day, p.hour, p.minute, p.second, ((ms % 1000) + 1000) % 1000);
}
/** The system zone's wall clock now, in the same frame as toDate() of a server time. */
export const wallNow = (): Date => wallOf(Date.now());
/** A time as ms in that frame: a naive server time is the wall clock already (as toMs() reads it); a time with a zone
 *  ("…Z", "…-05:00") is an instant, moved onto the system's wall clock. */
export function wallMs(t: TimeLike): number {
  return typeof t === 'string' && /[zZ]|[+-]\d{2}:?\d{2}$/.test(t) ? wallOf(Date.parse(t)).getTime() : toMs(t);
}

/** "5:40 PM" */
export function fmtTime(t: TimeLike): string {
  const d = toDate(t);
  const h = d.getHours(), m = d.getMinutes();
  return `${h % 12 || 12}:${String(m).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`;
}
/** "5 PM", "noon", "midnight": axis hours */
export function fmtHour(t: TimeLike): string {
  const h = toDate(t).getHours();
  if (h === 0) return 'midnight';
  if (h === 12) return 'noon';
  return `${h % 12} ${h < 12 ? 'AM' : 'PM'}`;
}
/** "Mon 14 Dec" */
export function fmtDay(t: TimeLike): string {
  const d = toDate(t);
  return `${DAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]}`;
}
/** "14 Dec 2026" */
export function fmtDate(t: TimeLike): string {
  const d = toDate(t);
  return `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
}
/** "14 December 2026" */
export function fmtDateLong(t: TimeLike): string {
  const d = toDate(t);
  return `${d.getDate()} ${MONTHS_LONG[d.getMonth()]} ${d.getFullYear()}`;
}
/** "Dec 2026" */
export function fmtMonth(t: TimeLike): string {
  const d = toDate(t);
  return `${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
}
export const monthShort = (t: TimeLike): string => MONTHS[toDate(t).getMonth()] as string;
export const weekday = (t: TimeLike): string => DAYS[toDate(t).getDay()] as string;
/** The top bar's clock: "Mon 14 Dec · 5:40 PM" */
export function fmtClock(t: TimeLike): string {
  return `${fmtDay(t)} · ${fmtTime(t)}`;
}
/** "Mon 14 Dec · 5:40 PM" or, in another year, "Mon 2 Nov 2026 · 10:15 PM" */
export function fmtStamp(t: TimeLike, now: TimeLike = wallNow()): string {
  const d = toDate(t);
  return d.getFullYear() === toDate(now).getFullYear() ? fmtClock(d) : `${fmtDay(d)} ${d.getFullYear()} · ${fmtTime(d)}`;
}
/** "3 days", "5 hours", "40 min" */
export function fmtSpan(ms: number): string {
  const m = Math.abs(ms) / 60000;
  if (m < 90) return `${Math.round(m)} min`;
  const h = m / 60;
  if (h < 36) return `${Math.round(h)} hours`;
  const d = h / 24;
  if (d < 61) return `${Math.round(d)} days`;
  const mo = d / 30.44;
  if (mo < 24) return `${Math.round(mo)} months`;
  return `${Math.round((d / 365.25) * 2) / 2} years`;
}

// Codes ---------------------------------------------------------------------------------------------------------------

export type CodeFamily = 'icd10cm' | 'icd10pcs' | 'cpt' | 'hcpcs' | 'msdrg' | string;

/** Codes are stored without dots; ICD-10-CM shows a dot after the third character. PCS, CPT, HCPCS and DRGs have none. */
export function dotted(code: string | null | undefined, family: CodeFamily = 'icd10cm'): string {
  if (!code) return '';
  if (family !== 'icd10cm' || code.includes('.') || code.length <= 3) return code;
  return `${code.slice(0, 3)}.${code.slice(3)}`;
}
