// The right panel for a change: the publisher's own words, what changes, who it affects, what it would touch here (a
// projection, Simulated), the readiness steps (editable), its lifecycle and the source. And the panel for a date: every
// change that takes effect that day, by publisher family, with its readiness.

import { button, fmtDate, fmtDateLong, h, hatchFill, ringOnce, s, sourceTag, tag, toMs, wallNow, type Child } from '../../kit';
import { AFFECTS, AFFECTS_SHORT, chainOf, counts, DAY, impactOf, KIND_LABEL, LANE_LABEL, LANES, MODULE_LABEL, plain, READINESS, readinessOf, signedUsd, STATUS_LABEL, type Change } from './model';
import { dayWindow, type ReadinessWindow } from './readiness';

export interface DetailHooks {
  all(): Change[];
  open(c: Change): void;
  openDate(t: number): void;
  toggle(c: Change, key: string, value: boolean): Promise<void>;
  review(c: Change, action: 'confirm' | 'dismiss' | 'edit', dates?: Record<string, string>): Promise<string[]>;
  rules(ruleId: string): void;
  /** One date's readiness window: the change watch's when it counts that date, else counted here. */
  readiness?(t: number): ReadinessWindow;
  live: boolean;
}

export interface Extra {
  snapshot?: { excerpt?: string | null } | null;
  source?: { name?: string; url?: string; last_checked_ts?: string | null; note?: string | null } | null;
  lifecycle?: Change[];
  /** The impact as GET /api/changes/{id} gives it (computed now when the stored one is stale). */
  impact?: Record<string, unknown> | null;
}

const sec = (title: string, meta: Child, ...body: Child[]) =>
  h('section', { class: 'cw-sec' }, h('div', { class: 'cw-sec-h' }, h('span', null, title), meta ? h('span', { class: 'meta' }, meta) : null), ...body);

export function days(t: number | null, now = wallNow().getTime()): number | null {
  if (t == null) return null;
  const a = new Date(now); a.setHours(0, 0, 0, 0);
  return Math.round((t - a.getTime()) / DAY);
}

export function whenText(c: Change): string {
  const parts: string[] = [];
  if (c.published_on) parts.push(`Published ${fmtDate(c.published_on)}`);
  if (c.effective_on) parts.push(`takes effect ${fmtDate(c.effective_on)}`);
  if (c.comment_close_on) parts.push(`comments close ${fmtDate(c.comment_close_on)}`);
  const d = days(c.at);
  if (c.effective_on && d != null) parts.push(d > 0 ? `in ${d} days` : d === 0 ? 'today' : `${-d} days ago`);
  return parts.join(' · ') || 'No date yet';
}

export function changePanel(c: Change, hooks: DetailHooks, extra: Extra = {}): { title: Child; eyebrow: Child; sub: Child; tags: HTMLElement[]; body: Child; foot: Child } {
  if (c.rule) return rulePanel(c, hooks);
  const srcName = extra.source?.name ?? c.source_name ?? c.source_id;
  const tags: HTMLElement[] = [sourceTag(srcName, c.published_on ?? c.detected_ts?.slice(0, 10) ?? null)];
  if (c.certainty === 1) tags.push(tag('proposed', c.kind === 'meeting' ? 'Proposal' : 'Proposed'));
  if (c.kind === 'expected') tags.push(tag('plain', 'Expected'));
  tags.push(c.status === 'needs_review' ? tag('fill', STATUS_LABEL.needs_review) : tag('plain', STATUS_LABEL[c.status] ?? c.status));
  if (c.read_by === 'llm') tags.push(tag('plain', 'Read by Copilot, quote checked'));
  if (c.fresh) tags.push(tag('sim', 'New in this check'));

  // The publisher's words when there's a quote; "What changes" unless it only repeats the quote.
  const quote = c.quote?.trim();
  const words = quote ? sec('Source text', 'verbatim', h('blockquote', { class: 'cw-quote' }, quote)) : null;
  const flat = (x: string) => x.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  const summary = c.summary?.trim() ?? '';
  const repeats = !!quote && !!summary && (flat(summary) === flat(quote) || flat(quote).includes(flat(summary)));
  const what = repeats ? null : sec('What changes', KIND_LABEL[c.kind] ?? c.kind, h('p', { class: 'cw-sum' }, summary || 'The publisher gives no summary.'));

  const aff = sec('Who it affects', c.modules.length ? c.modules.map((m) => MODULE_LABEL[m] ?? m).join(' · ') : '',
    h('div', { class: 'cw-aff' }, AFFECTS.map(([k, label]) =>
      h('div', { class: `cw-aff-c${c.affects.includes(k) ? ' on' : ''}` }, h('b', null, k), h('span', null, label)))));

  const im = impactOf(extra.impact ? ({ ...c, impact: extra.impact } as Change) : c);
  // Billed dollars are counted, not forecast: the section's tag says forecast only when everything in it is
  const touch = sec('What it touches here', im.posted ? tag('sim', 'Billed and projected · Simulated') : tag('forecast'), impactBody(im));

  const ready = sec('Readiness', readyMeta(c), readinessTrack(c, hooks));
  const chain = extra.lifecycle?.length ? extra.lifecycle : chainOf(c, hooks.all());
  const life = chain.length > 1 ? sec('Lifecycle', `${chain.length} steps`, lifecycleTrack(c, chain, hooks)) : null;

  const review = c.status === 'needs_review' ? reviewForm(c, hooks) : null;

  // An excerpt from a feed or an index is markup, not prose: only prose around the quote is shown.
  const ex = extra.snapshot?.excerpt;
  const excerpt = ex && quote && ex.includes(quote.slice(0, 40)) && !/[{}<>]|":"|","/.test(ex) ? ex : null;
  const foot: Child[] = [];
  if (c.url) foot.push(h('a', { class: 'btn', href: c.url, target: '_blank', rel: 'noopener noreferrer' }, 'Open the source'));
  if (c.at != null) foot.push(button(`Every change on ${fmtDate(c.at).replace(/ \d{4}$/, '')}`, { onClick: () => hooks.openDate(c.at!) }));
  foot.push(h('span', { class: 'cw-foot-note' }, `Detected ${c.detected_ts ? fmtDate(c.detected_ts) : ''} by the ${c.read_by === 'llm' ? 'reader' : 'parser'}`));

  return {
    eyebrow: `${LANE_LABEL[c.family]} · ${srcName}`,
    title: c.title,
    sub: whenText(c),
    tags,
    body: review ? [review, words, excerpt ? h('p', { class: 'cw-ex' }, excerpt) : null, what, aff, touch, ready, life]
      : [words, excerpt ? h('p', { class: 'cw-ex' }, excerpt) : null, what, aff, touch, ready, life],
    foot,
  };
}

/** A person confirms the dates (the reader's proposal, if any), fixes them, or dismisses the change. */
function reviewForm(c: Change, hooks: DetailHooks): HTMLElement {
  const p = c.proposed ?? {};
  const field = (key: 'published_on' | 'effective_on' | 'comment_close_on', label: string) => {
    const value = (p[key] ?? c[key] ?? '') as string;
    const input = h('input', { type: 'date', class: 'cw-date', name: key, value: value.slice(0, 10), 'aria-label': label });
    if (p[key] && p[key] !== c[key]) input.classList.add('prop');
    return h('label', { class: 'cw-field' }, h('span', { class: 'eyebrow' }, label), input);
  };
  const form = h('div', { class: 'cw-form' }, field('published_on', 'Published'), field('effective_on', 'Takes effect'), field('comment_close_on', 'Comments close'));
  const out = h('p', { class: 'cw-warn', 'aria-live': 'polite' });
  const dates = () => {
    const o: Record<string, string> = {};
    for (const i of form.querySelectorAll<HTMLInputElement>('input')) if (i.value) o[i.name] = i.value;
    return o;
  };
  const run = async (e: MouseEvent, action: 'confirm' | 'dismiss' | 'edit') => {
    const b = e.currentTarget as HTMLButtonElement;
    b.disabled = true;
    try {
      const warnings = await hooks.review(c, action, action === 'edit' ? dates() : undefined);
      out.textContent = warnings.join(' ');
    } catch (err) {
      out.textContent = (err as Error).message;
    } finally { b.disabled = false; }
  };
  const said: Record<string, string> = { effective_on: 'an effective date of', published_on: 'a publication date of', comment_close_on: 'comments closing on' };
  const proposal = Object.entries(p).filter(([k, v]) => v && said[k]).map(([k, v]) => `${said[k]} ${fmtDate(String(v))}`);
  const box = sec('Confirm dates', 'needs review',
    c.note ? h('p', { class: 'cw-review-note' }, plain(c.note)) : h('p', null, 'Anything that would move a date on this horizon waits for review.'),
    proposal.length ? h('p', null, 'The reader proposes ', h('b', null, proposal.join(' and ')), '.') : null,
    form,
    h('div', { class: 'cw-row' },
      button(proposal.length ? 'Confirm the proposed date' : 'Confirm the dates', { kind: 'primary', onClick: (e) => void run(e, 'confirm') }),
      button('Save these dates', { onClick: (e) => void run(e, 'edit') }),
      button('Dismiss', { kind: 'ghost', onClick: (e) => void run(e, 'dismiss') })),
    out);
  box.classList.add('cw-review');
  return box;
}

function readyMeta(c: Change): string {
  const r = readinessOf(c);
  const n = Object.values(r).filter(Boolean).length;
  const d = days(c.at);
  return `${n} of 4 done${d != null && d > 0 ? ` · ${d} days left` : ''}`;
}

/** A bar on one scale: solid for what is billed, hatched for a projection; zero is a hairline, not a sliver. */
function projBar(v: number, max: number, kind: 'billed' | 'forecast'): SVGSVGElement {
  const svg = s('svg', { viewBox: '0 0 100 14', preserveAspectRatio: 'none', 'aria-hidden': 'true' },
    s('line', { x1: 0, x2: 100, y1: 13.5, y2: 13.5, style: 'stroke: var(--border); stroke-width: 1', 'vector-effect': 'non-scaling-stroke' }));
  if (!v) {
    svg.append(s('line', { x1: 0.4, x2: 0.4, y1: 1, y2: 14, style: 'stroke: var(--faint); stroke-width: 1', 'vector-effect': 'non-scaling-stroke' }));
    return svg;
  }
  const w = Math.max(2.5, (Math.abs(v) / max) * 100);
  svg.append(kind === 'billed'
    ? s('rect', { x: 0, y: 1, width: w, height: 12, style: 'fill: var(--text-2)' })
    : s('rect', { x: 0.4, y: 1.4, width: w - 0.8, height: 11.2, fill: hatchFill('forecast'), style: 'stroke: var(--text-2); stroke-width: 1', 'vector-effect': 'non-scaling-stroke' }));
  return svg;
}

const usd0 = (x: number) => `${x < 0 ? '−' : ''}$${Math.round(Math.abs(x)).toLocaleString('en-US')}`;

function impactBody(im: ReturnType<typeof impactOf>): HTMLElement {
  if (im.status === 'computed' && im.rows.every((r) => r.value === 0) && !im.dollars && !im.posted && !im.forecast) {
    return h('div', { class: 'cw-proj empty' },
      s('svg', { class: 'cw-proj-empty', viewBox: '0 0 300 34', preserveAspectRatio: 'none', 'aria-hidden': 'true' },
        s('rect', { x: 0.5, y: 0.5, width: 299, height: 33, rx: 3, fill: hatchFill('missing'), style: 'stroke: var(--border-strong)' })),
      h('p', null, im.note ?? `None of the encounters built so far fall in its scope. ${im.basis ?? ''}`.trim()),
      im.note && im.basis ? h('p', { class: 'faint cw-basis' }, im.basis) : null);
  }
  if (im.status !== 'computed') {
    return h('div', { class: 'cw-proj empty' },
      s('svg', { class: 'cw-proj-empty', viewBox: '0 0 300 34', preserveAspectRatio: 'none', 'aria-hidden': 'true' },
        s('rect', { x: 0.5, y: 0.5, width: 299, height: 33, rx: 3, fill: hatchFill('missing'), style: 'stroke: var(--border-strong)' })),
      h('p', { class: 'faint' }, im.note ?? 'Counts appear once the engines build the encounters.'));
  }
  const row = (label: string, bar: SVGSVGElement | null, value: string, cls = '') =>
    h('div', { class: `cw-proj-r${cls}` }, h('span', { class: 'l' }, label), h('span', { class: 'bar' }, bar), h('span', { class: 'v' }, value));
  // Money first: what is already billed, apart from what is projected, on one scale.
  const money: HTMLElement[] = [];
  if (im.posted != null || im.forecast != null) {
    const max = Math.max(Math.abs(im.posted ?? 0), Math.abs(im.forecast ?? 0), 1);
    money.push(h('div', { class: 'cw-proj-g' }, 'Dollars'));
    money.push(row('Billed so far', projBar(im.posted ?? 0, max, 'billed'), usd0(im.posted ?? 0), ' cw-proj-d'));
    money.push(row('Projected', projBar(im.forecast ?? 0, max, 'forecast'), usd0(im.forecast ?? 0), ' cw-proj-d f'));
  } else if (im.dollars != null) {
    money.push(row('Repricing moves', null, signedUsd(im.dollars), ' cw-proj-d'));
  }
  // The counts on one scale, in the engines' groups: billed so far (solid), projected (hatched), and the rest in scope
  const max = Math.max(...im.rows.map((r) => r.value), 1);
  const counts = (group: 'billed' | 'projected' | null, title: string) => {
    const list = im.rows.filter((r) => r.group === group);
    return list.length ? [h('div', { class: 'cw-proj-g' }, title),
      ...list.map((r) => row(r.label, projBar(r.value, max, group === 'billed' ? 'billed' : 'forecast'), r.value.toLocaleString('en-US'), r.value ? '' : ' zero'))] : [];
  };
  const grouped = im.rows.some((r) => r.group);
  return h('div', { class: 'cw-proj' },
    money,
    grouped ? counts('billed', 'Billed so far') : null,
    grouped ? counts('projected', 'Projected') : null,
    counts(null, grouped ? 'Also in scope' : 'Volume in scope'),
    im.basis ? h('p', { class: 'faint cw-basis' }, im.basis) : null);
}

/** Four steps on a line, like a mission timeline: filled when done. Pressing one flips it. */
function readinessTrack(c: Change, hooks: DetailHooks): HTMLElement {
  const r = readinessOf(c);
  // Who says each step is done (the registry, a person, or both) and on what basis, from the change watch
  const receipts = new Map(((c as { readiness_receipts?: { step: string; done: boolean; by: string | null; basis?: string }[] }).readiness_receipts ?? [])
    .map((x) => [x.step, x]));
  const wrap = h('div', { class: 'cw-ready', role: 'group', 'aria-label': 'Readiness' });
  READINESS.forEach(([k, label], i) => {
    const done = r[k];
    const rc = receipts.get(k);
    const by = done && rc?.by ? (rc.by === 'registry and person' ? 'registry, person' : rc.by) : null;
    const b = h('button', { type: 'button', class: `cw-step${done ? ' done' : ''}`, 'aria-pressed': String(done), 'data-step': k,
      title: `${rc?.basis ? `${plain(rc.basis)}\n` : ''}${done ? `Mark "${label}" as not done` : `Mark "${label}" as done`}` },
      h('i', { class: 'sq' }), h('span', { class: 'n' }, String(i + 1)), h('span', { class: 'l' }, label), by ? h('span', { class: 'by' }, by) : null);
    b.addEventListener('click', async () => {
      b.disabled = true;
      try {
        await hooks.toggle(c, k, !done);
        void ringOnce(b.querySelector('.sq')!, { color: !done ? 'blue' : 'text', spread: 10 });
      } finally { b.disabled = false; }
    });
    wrap.append(b);
  });
  if (!hooks.live) wrap.append(h('p', { class: 'faint cw-note' }, 'Fixture data: the steps you press are kept on this screen only.'));
  return wrap;
}

function lifecycleTrack(c: Change, chain: Change[], hooks: DetailHooks): HTMLElement {
  const all = new Map(hooks.all().map((x) => [x.item_id, x]));
  return h('ol', { class: 'cw-life' }, chain.map((x) => {
    const here = x.item_id === c.item_id;
    const d = x.published_on ?? x.effective_on;
    const li = h('li', { class: `${here ? 'here ' : ''}k-${x.certainty}` },
      h('i', { class: 'sq' }),
      h('span', { class: 'd' }, d ? fmtDate(d) : 'no date'),
      h('span', { class: 't' }, `${KIND_LABEL[x.kind] ?? x.kind} · ${x.title}`,
        h('small', null, x.effective_on ? `takes effect ${fmtDate(x.effective_on)}` : 'no effective date')));
    if (!here) {
      li.tabIndex = 0;
      li.addEventListener('click', () => hooks.open(all.get(x.item_id) ?? x));
    }
    return li;
  }));
}

function rulePanel(c: Change, hooks: DetailHooks) {
  const r = c.rule!;
  return {
    eyebrow: `${LANE_LABEL.internal} · rules registry`,
    title: c.title,
    sub: `Recorded ${c.published_on ? fmtDate(c.published_on) : 'no date'} · in force here from ${c.effective_on ? fmtDate(c.effective_on) : 'no date'}`,
    tags: [tag('plain', r.status === 'live' ? 'Live' : r.status), tag('plain', r.version_id)],
    body: [
      sec('What changed', r.version, h('p', { class: 'cw-sum' }, plain(c.summary) || 'No change note.')),
      sec('Both clocks', '', h('p', null, 'The registry keeps when this version applies and when it was recorded, approved and deployed here. The rules view draws both.')),
    ],
    foot: [button('Open its history in Rules', { kind: 'primary', onClick: () => hooks.rules(r.rule_id) })],
  };
}

/** Every change on one day, by family, with readiness pips. */
export function datePanel(t: number, hooks: DetailHooks) {
  const list = hooks.all().filter((c) => c.at === t && (counts(c) || c.family === 'internal'));
  const d = days(t);
  const pips = (c: Change) => {
    const r = readinessOf(c);
    return h('span', { class: 'cw-pips', title: READINESS.map(([k, l]) => `${l}: ${r[k] ? 'done' : 'not yet'}`).join(' · ') },
      READINESS.map(([k]) => h('i', { class: r[k] ? 'on' : '' })));
  };
  const groups = LANES.map((l) => ({ l, items: list.filter((c) => c.family === l.id) })).filter((g) => g.items.length);
  // What takes effect that day (the same window the rail counts), apart from a proposal placed there because its
  // comments close then
  const w = hooks.readiness?.(t) ?? dayWindow(hooks.all(), t);
  const closing = list.filter((c) => c.family !== 'internal' && !c.effective_on);
  return {
    eyebrow: 'Changes on one date',
    title: fmtDateLong(t),
    sub: `${w.n} ${w.n === 1 ? 'change takes' : 'changes take'} effect${d != null ? (d > 0 ? `, ${d} days from now` : d === 0 ? ' today' : `, ${-d} days ago`) : ''} · ${w.done} of ${w.total} readiness steps done${closing.length ? ` · comments close on ${closing.length} ${closing.length === 1 ? 'proposal' : 'proposals'}` : ''}`,
    tags: [tag('source', 'Dates as published')],
    body: groups.map((g) => sec(LANE_LABEL[g.l.id], `${g.items.length}`,
      h('div', { class: 'cw-day' }, g.items.map((c) => {
        const b = h('button', { type: 'button', class: `cw-day-r k-${c.certainty}${c.status === 'needs_review' ? ' review' : ''}`, 'data-item': c.item_id },
          h('i', { class: 'sq' }),
          h('span', { class: 't' }, c.title, h('small', null, [KIND_LABEL[c.kind] ?? c.kind, c.affects.map((k) => AFFECTS_SHORT[k]?.toLowerCase() ?? k).join(', '),
            c.published_on ? `published ${fmtDate(c.published_on)}` : ''].filter(Boolean).join(' · '))),
          c.family === 'internal' ? null : pips(c));
        b.addEventListener('click', () => hooks.open(c));
        return b;
      })))),
    foot: [],
  };
}

export const isPast = (c: Change, now = wallNow().getTime()) => c.at != null && c.at < now - DAY;
export const toDay = (iso: string) => toMs(iso.slice(0, 10));
