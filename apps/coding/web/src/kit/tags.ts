// Tags say where a figure comes from and how real it is: Simulated, Live, a source with its date, Forecast · Simulated,
// Proposed, and Fixture data while the app runs on its built-in data.

import { h } from './dom';
import { fmtMonth, fmtTime, type TimeLike } from './format';

export type TagKind = 'sim' | 'live' | 'source' | 'forecast' | 'proposed' | 'fixture' | 'fill' | 'plain';

const DEFAULT: Partial<Record<TagKind, string>> = {
  sim: 'Simulated', live: 'Live', forecast: 'Forecast · Simulated', proposed: 'Proposed', fixture: 'Fixture data',
};
const TITLE: Partial<Record<TagKind, string>> = {
  sim: 'Synthetic data: patients, encounters and every figure about them are made up',
  forecast: 'A projection from synthetic data',
  proposed: 'A change that is drafted and not yet in effect',
  fixture: 'The app server is not reachable, so this view shows the built-in fixture data',
};

export function tag(kind: TagKind, text?: string, title?: string): HTMLElement {
  const cls = kind === 'source' || kind === 'plain' ? 'tag' : `tag ${kind}`;
  return h('span', { class: cls, title: title ?? TITLE[kind] }, text ?? DEFAULT[kind] ?? '');
}

/** "CMS Care Compare · Oct 2026" */
export function sourceTag(source: string, when?: TimeLike | null): HTMLElement {
  const date = when == null ? '' : typeof when === 'string' && !/^\d{4}-\d{2}/.test(when) ? when : fmtMonth(when);
  return tag('source', date ? `${source} · ${date}` : source);
}

/** "Live · 5:40 PM" */
export function liveTag(at?: TimeLike | null): HTMLElement {
  return tag('live', at == null ? 'Live' : `Live · ${fmtTime(at)}`);
}

/** A tag from a label the server sends ("Simulated", "Forecast · Simulated", "CMS Care Compare · Oct 2026"). */
export function tagFor(label: string): HTMLElement {
  const l = label.trim();
  if (l === 'Simulated') return tag('sim');
  if (/^forecast/i.test(l)) return tag('forecast', l);
  if (l === 'Proposed') return tag('proposed');
  if (/^live\b/i.test(l)) return tag('live', l);
  if (l === 'Fixture data') return tag('fixture');
  return tag('source', l);
}

export function tagRow(labels: (string | HTMLElement)[]): HTMLElement {
  return h('div', { class: 'tags' }, labels.map((l) => (typeof l === 'string' ? tagFor(l) : l)));
}
