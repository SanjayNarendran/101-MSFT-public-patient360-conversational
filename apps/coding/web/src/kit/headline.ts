// The headline: a sentence with numbers, set in Fira Sans Condensed. It takes structured parts so the numbers can carry
// the accent (pressure, errors) or the blue (corrections, capacity) and count up to their value.
//
//   headline([{ text: 'Coders missed ' }, { value: 412, format: 'count', tone: 'accent' }, { text: ' diagnoses worth ' },
//             { value: 3184600, format: 'dollars', tone: 'accent', receipts: [{ id: 'not_coded', amount: 3184600 }] },
//             { text: '.' }])
//
// That is SPEC 5.2's shape: {text} parts and {value, format: count|dollars|percent|days, tone, receipts} numbers, where
// receipts are {id, amount} or {id, count} rows (ids alone work too). Bare strings are text parts.

import { h } from './dom';
import { fmtNum, type NumberFormat } from './format';
import { countUp, wait } from './motion';

export type Tone = 'accent' | 'blue' | 'ink';

export interface NumPart {
  value: number;
  /** The sum of the receipts, which P0 sends beside the value; used when value is missing. */
  total?: number;
  format?: NumberFormat;
  tone?: Tone;
  prefix?: string;
  suffix?: string;
  /** The value before, drawn as "was → value". */
  was?: number;
  /** A stable name, so an update counts from this number's last value. */
  key?: string;
  /** The receipts this number adds up from: ids in the payload's receipts list, or SPEC 5.2's {id, amount} rows. */
  receipts?: (string | ReceiptRef)[];
}
/** A receipt as SPEC 5.2 puts it inside a headline part. */
export interface ReceiptRef { id: string; amount?: number; count?: number; label?: string; [k: string]: unknown }
export interface TextPart { text: string; tone?: Tone }
export type HeadlinePart = string | NumPart | TextPart;

export const isNum = (p: HeadlinePart): p is NumPart => typeof p === 'object' && p !== null && ('value' in p || 'total' in p);
/** The ids of a number's receipts, whichever form they come in. */
export const receiptIds = (p: NumPart): string[] => (p.receipts ?? []).map((r) => (typeof r === 'string' ? r : String(r.id)));
/** The number a part shows: its value, else its total; NaN (drawn as a dash, never counted) when it has neither. */
export const partValue = (p: NumPart): number =>
  (typeof p.value === 'number' && Number.isFinite(p.value) ? p.value : typeof p.total === 'number' && Number.isFinite(p.total) ? p.total : NaN);

export interface HeadlineOptions { tag?: 'h1' | 'h2' | 'div' | 'span'; className?: string; ms?: number }

export interface HeadlineHandle {
  el: HTMLElement;
  /** Replace the sentence. Numbers with the same key (or position) count from their last value when animate is set. */
  set(parts: HeadlinePart[], animate?: boolean): Promise<void>;
  /** Count every number up from zero (or from its `was`). */
  play(): Promise<void>;
  /** The sentence as plain text, for titles and tests. */
  text(): string;
}

export function plainText(parts: HeadlinePart[]): string {
  return parts.map((p) => (typeof p === 'string' ? p : isNum(p) ? `${p.prefix ?? ''}${p.was != null ? `${fmtNum(p.was, p.format)} → ` : ''}${fmtNum(partValue(p), p.format)}${p.suffix ?? ''}` : p.text ?? '')).join('');
}

export function headline(parts: HeadlinePart[], opts: HeadlineOptions = {}): HeadlineHandle {
  const el = h(opts.tag ?? 'h1', { class: `hl ${opts.className ?? ''}`.trim() });
  let nums: { el: HTMLElement; part: NumPart; key: string }[] = [];
  let current = parts;

  const build = (ps: HeadlinePart[]) => {
    const old = new Map(nums.map((n) => [n.key, n]));
    nums = [];
    el.replaceChildren();
    ps.forEach((p, i) => {
      if (typeof p === 'string') { el.append(p); return; }
      if (!isNum(p)) { el.append(h('span', { class: `hw${p.tone ? ` t-${p.tone}` : ''}` }, p.text)); return; }
      const key = p.key ?? `#${i}`;
      if (p.prefix) el.append(p.prefix);
      if (p.was != null) {
        el.append(h('span', { class: 'was' }, fmtNum(p.was, p.format)), h('span', { class: 'arrow', 'aria-hidden': 'true' }, '→'));
      }
      const v = partValue(p);
      const n = h('span', { class: `hn${p.tone && p.tone !== 'ink' ? ` t-${p.tone}` : ''}`, 'data-key': key }, fmtNum(v, p.format));
      if (p.receipts?.length) n.dataset.receipts = receiptIds(p).join(' ');
      el.append(n);
      if (p.suffix) el.append(p.suffix);
      nums.push({ el: n, part: p, key });
      const prev = old.get(key);
      if (prev) n.dataset.prev = prev.el.dataset.to ?? '';
      n.dataset.to = Number.isFinite(v) ? String(v) : '';
    });
    el.setAttribute('aria-label', plainText(ps));
  };

  build(parts);

  return {
    el,
    async set(ps, animate = true) {
      current = ps;
      build(ps);
      if (!animate) return;
      await Promise.all(nums.map((n) => {
        const v = partValue(n.part);
        if (!Number.isFinite(v)) return Promise.resolve();
        const from = n.el.dataset.prev ? Number(n.el.dataset.prev) : v;
        return countUp(n.el, v, { from, format: n.part.format, ms: opts.ms ?? 1100 });
      }));
    },
    async play() {
      const runs: Promise<void>[] = [];
      for (const [i, n] of nums.entries()) {
        const v = partValue(n.part);
        if (!Number.isFinite(v)) continue;
        n.el.textContent = fmtNum(n.part.was ?? 0, n.part.format);
        runs.push(wait(i * 120).then(() => countUp(n.el, v, { from: n.part.was ?? 0, format: n.part.format, ms: opts.ms ?? 1100 })));
      }
      await Promise.all(runs);
    },
    text: () => plainText(current),
  };
}
