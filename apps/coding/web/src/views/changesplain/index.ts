// #/changes: every published change to codes, coding rules and billing policy from January 2025 to December 2028, in
// plain words. A timeline a month to a column, with today marked and what is past, in force and upcoming told apart;
// then the changes a month at a time, each with what changes, who publishes it, when it takes effect, what it touches
// here, which demo patients, what we do and how ready we are. Filters by area and status. The last source check updates
// on its own. The data is the change watch's (GET /api/changes/plain); the old change watch view stays at #/watch.
// #/changes?id=<change> opens one change in full and scrolls to it; the id may also be a change watch item or a registry
// version behind it.

import './changesplain.css';
import { append, fmtDate, fmtDateLong, fmtNum, fmtTime, h, plainSeg, s, syn, wallOf, type Child } from '../../kit';
import { instant } from '../changes/model';
import { defineView, type ViewContext } from '../types';
import { mergeGlossary, termPattern, termsIn } from './glossary';
import {
  AREAS, day, DAY, emptyFilters, FROM, loadChecked, loadPlain, monthKey, monthName, MONTHS, passes, relative, STATUS_LABEL, STATUS_MEANS, TO,
  type Area, type Filters, type PlainItem, type PlainPayload, type Status,
} from './model';

const P360 = (): string => new URLSearchParams(location.search).get('p360') ?? (String(import.meta.env.VITE_P360_BASE ?? '') || 'http://127.0.0.1:5178');
const patientLink = (link: string | null | undefined, patId: string): string => {
  const path = link ?? `/p/${encodeURIComponent(patId)}?tab=coding`;
  return /^https?:\/\//.test(path) ? path : `${P360()}${path.startsWith('/') ? '' : '/'}${path}`;
};
const money = (x: number): string => (Math.abs(x) >= 1e6 ? `$${(x / 1e6).toFixed(2)} million` : `$${fmtNum(Math.round(x))}`);
const STATUS_ORDER: Status[] = ['in_force', 'upcoming', 'proposed', 'expected', 'past'];

/** Changes whose figures come from the same count: a payer's bulletin on the 2027 maternity codes shows that payer's part
 *  of the CPT 2027 figures, and a notice about the same codes shows the same figures again. Each points to the change
 *  that holds the total (a final rule first, then the first published), so the dollars aren't added up twice. */
function sharedFigures(items: PlainItem[]): Map<string, { of: PlainItem; part: boolean }> {
  const groups = new Map<string, PlainItem[]>();
  for (const it of items) {
    const calc = it.here?.impact?.calc;
    if (!calc || !(it.here?.billed || it.here?.projected)) continue;
    groups.set(calc, [...(groups.get(calc) ?? []), it]);
  }
  const out = new Map<string, { of: PlainItem; part: boolean }>();
  for (const g of groups.values()) {
    if (g.length < 2) continue;
    const total = g.filter((it) => !it.here?.impact?.payers).sort((a, b) => Number(b.kind === 'final') - Number(a.kind === 'final')
      || (a.published_on ?? '9').localeCompare(b.published_on ?? '9'))[0];
    if (!total) continue;
    for (const it of g) if (it !== total) out.set(it.id, { of: total, part: !!it.here?.impact?.payers });
  }
  return out;
}

export default defineView({
  id: 'changes',
  title: 'Changes',
  plain: true,
  async mount(ctx: ViewContext) {
    const page = ctx.page;
    let data: PlainPayload = await loadPlain();
    let gloss = mergeGlossary(data.glossary);
    let filters: Filters = emptyFilters();
    /** Changes opened in full by a link (#/changes?id=…). */
    const opened = new Set<string>();

    // Head -----------------------------------------------------------------------------------------------------------------
    const lede = h('p', { class: 'pl-lede cp-lede' });
    const checked = h('div', { class: 'cp-checked', 'aria-live': 'polite' });
    const head = h('header', { class: 'cp-head' },
      h('div', null, h('div', { class: 'pl-eyebrow' }, 'Codes, coding rules and billing policy · January 2025 to December 2028'),
        h('h1', { class: 'pl-h1' }, 'What changes, and when'), lede),
      checked);

    // The timeline and the filters stay at the top while the list scrolls
    const ruler = h('div', { class: 'cp-ruler', role: 'img' });
    const key = h('div', { class: 'cp-key' },
      h('span', null, h('i', { style: 'background: var(--ink-3); opacity: .45' }), 'Past'),
      h('span', null, h('i', { style: 'background: var(--ink)' }), 'In force'),
      h('span', null, h('i', { style: 'background: var(--accent)' }), 'Upcoming'),
      h('span', null, h('i', { style: 'background: var(--accent-wash); outline: 1px dashed var(--accent); outline-offset: -1px' }), 'Proposed or expected'),
      h('span', null, h('i', { style: 'background: var(--accent); width: 2px' }), 'Today'));
    const areaSeg = plainSeg<Area | 'all'>([{ value: 'all', label: 'All areas' }, ...AREAS.map((a) => ({ value: a, label: a }))],
      'all', (v) => { filters.area = v; render(); }, 'Area');
    const statusSeg = plainSeg<Filters['status']>([
      { value: 'all', label: 'Any status' }, { value: 'in_force', label: 'In force' }, { value: 'upcoming', label: 'Upcoming' },
      { value: 'not_final', label: 'Proposed or expected' }, { value: 'past', label: 'Past' },
    ], 'all', (v) => { filters.status = v; render(); }, 'Status');
    const minorBtn = h('button', { type: 'button', class: 'pl-btn small', 'aria-pressed': 'false', title: 'Routine payer bulletins and notices' });
    minorBtn.addEventListener('click', () => { filters.all = !filters.all; render(); });
    const count = h('span', { class: 'cp-count' });
    const bar = h('div', { class: 'cp-bar' }, ruler, key,
      h('div', { class: 'cp-filters' }, h('span', { class: 'lab' }, 'Area'), areaSeg.el, h('span', { class: 'lab' }, 'Status'), statusSeg.el, minorBtn, count));

    const list = h('div', { class: 'cp-list' });
    const side = h('aside', { class: 'cp-side' });
    page.append(head, bar, h('div', { class: 'cp-body' }, list, side),
      h('p', { class: 'cp-note' }, 'Dates and wording as each publisher gives them. Counts of encounters, accounts and dollars here are Simulated.'));

    // The last check, kept fresh -----------------------------------------------------------------------------------------
    let lastAt: string | null = data.last_checked?.at ?? null;
    function showChecked(flash = false): void {
      const lc = data.last_checked;
      const t = lastAt ? instant(lastAt) : null;
      const mins = t != null ? Math.max(0, Math.round((Date.now() - t) / 60000)) : null;
      const ago = mins == null ? '' : mins < 1 ? 'just now' : mins === 1 ? '1 minute ago' : mins < 120 ? `${mins} minutes ago` : `${Math.round(mins / 60)} hours ago`;
      checked.replaceChildren(
        h('span', null, h('i', { class: 'dot' }), 'Sources last checked ', h('span', { class: 'at' }, t != null ? `${fmtTime(wallOf(t))} ET` : 'not yet'), ago ? `, ${ago}` : ''),
        h('span', null, `${lc?.sources_checked ?? '–'} sources watched${lc?.sources_failed ? ` · ${lc.sources_failed} not answering` : ''} · checks run on their own`));
      checked.classList.toggle('stale', mins != null && mins > 60);
      if (flash) { checked.classList.add('flash'); setTimeout(() => checked.classList.remove('flash'), 1500); }
    }
    ctx.on('source', (ev) => {
      const ts = (ev as unknown as { last_checked_ts?: string | null }).last_checked_ts;
      if (ts && (!lastAt || ts > lastAt)) { lastAt = ts; showChecked(true); }
    });
    let reloadTimer = 0;
    ctx.on('change', () => {
      clearTimeout(reloadTimer);
      reloadTimer = window.setTimeout(() => void reload(), 1500);
    });
    const tick = window.setInterval(() => showChecked(), 30_000);
    const poll = window.setInterval(() => void loadChecked().then((lc) => {
      if (!lc || ctx.signal.aborted) return;
      data = { ...data, last_checked: { ...data.last_checked, ...lc } };
      if (lc.at && (!lastAt || lc.at > lastAt)) { lastAt = lc.at; showChecked(true); }
    }).catch(() => undefined), 120_000);
    ctx.cleanup(() => { clearInterval(tick); clearInterval(poll); clearTimeout(reloadTimer); });

    async function reload(): Promise<void> {
      const scroller = page.parentElement;
      const top = scroller?.scrollTop ?? 0;
      try { data = await loadPlain(); } catch { return; }
      if (ctx.signal.aborted) return;
      gloss = mergeGlossary(data.glossary);
      if (data.last_checked?.at && (!lastAt || data.last_checked.at > lastAt)) lastAt = data.last_checked.at;
      render();
      if (scroller) scroller.scrollTop = top;
    }

    // The page ---------------------------------------------------------------------------------------------------------------
    let shared = sharedFigures(data.items);
    function render(): void {
      shared = sharedFigures(data.items);
      const shown = data.items.filter((it) => passes(it, filters));
      const minor = data.items.filter((it) => it.importance === 'minor').length;
      minorBtn.textContent = filters.all ? `Hide routine notices (${minor})` : `Show routine notices (${minor})`;
      minorBtn.setAttribute('aria-pressed', String(filters.all));
      count.textContent = `${shown.length} of ${data.items.length} changes`;
      lede.replaceChildren();
      append(lede, ...ledeParts(data));
      showChecked();
      drawRuler(shown);
      drawList(shown);
      drawSide(shown);
    }

    /** The page's summary, over the changes the list shows by default (routine notices counted apart). */
    function ledeParts(d: PlainPayload): Child[] {
      // The change watch's own 90 days (today included), so the Overview and this page count the same changes
      const w = d.summary?.next_90_days;
      const t0 = day(d.today), t90 = t0 + 90 * DAY;
      const ids = w?.item_ids ? new Set(w.item_ids) : null;
      const soonAll = d.items.filter((it) => (ids ? ids.has(it.id)
        : !!it.effective_on && day(it.effective_on) >= t0 && day(it.effective_on) <= t90));
      const end = new Date(t90);
      const until = w?.to ?? `${end.getFullYear()}-${String(end.getMonth() + 1).padStart(2, '0')}-${String(end.getDate()).padStart(2, '0')}`;
      const soon = soonAll.filter((it) => filters.all || it.importance !== 'minor');
      const routine = soonAll.length - soon.length;
      const byDay = new Map<string, number>();
      for (const it of soon) byDay.set(it.effective_on!, (byDay.get(it.effective_on!) ?? 0) + 1);
      const top = [...byDay.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0];
      const open = soon.filter((it) => it.readiness && it.readiness.done < it.readiness.total).length;
      const n = soon.length;
      return [
        'Each change to the codes, the coding rules or a payer\'s billing policy: who publishes it, when it takes effect, what it means here and what we do about it. ',
        `Today is ${fmtDateLong(d.today)}. `,
        h('b', null, `${n} ${n === 1 ? 'change takes' : 'changes take'} effect between today and ${fmtDateLong(until)}`),
        top && top[1] > 1 ? [', ', h('b', null, `${top[1]} of them on ${fmtDateLong(top[0])}`)] : null,
        open ? `; ${open} still ${open === 1 ? 'has' : 'have'} steps open before we're ready` : '',
        routine ? `, and ${routine} routine ${routine === 1 ? 'notice' : 'notices'} come with them.` : '.',
      ];
    }

    // The timeline: a column a month, stacked by status
    function drawRuler(shown: PlainItem[]): void {
      const W = Math.max(600, ruler.clientWidth || 1200), H = 118, base = 80, top = 22;
      const y0 = Number(FROM.slice(0, 4)), months = (Number(TO.slice(0, 4)) - y0 + 1) * 12;
      const slot = W / months;
      const counts: Record<string, Record<Status, number>> = {};
      for (const it of shown) {
        if (!it.effective_on) continue;
        const k = monthKey(it.effective_on);
        (counts[k] ??= { past: 0, in_force: 0, upcoming: 0, proposed: 0, expected: 0 })[it.status]++;
      }
      const max = Math.max(1, ...Object.values(counts).map((c) => Object.values(c).reduce((a, b) => a + b, 0)));
      const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, width: W, height: H, 'aria-label': 'Changes by month, January 2025 to December 2028' });
      const today = data.today;
      const ty = Number(today.slice(0, 4)), tm = Number(today.slice(5, 7)) - 1, td = Number(today.slice(8, 10));
      const xToday = ((ty - y0) * 12 + tm + (td - 1) / 31) * slot;
      // Before today, a quiet band
      svg.append(s('rect', { x: 0, y: top - 6, width: xToday, height: base - top + 6, style: 'fill: var(--surface)' }));
      // Today, under the bars and their counts
      svg.append(s('line', { x1: xToday, x2: xToday, y1: 4, y2: base + 10, style: 'stroke: var(--accent); stroke-width: 2' }));
      for (let m = 0; m < months; m++) {
        const y = y0 + Math.floor(m / 12), mo = m % 12;
        const k = `${y}-${String(mo + 1).padStart(2, '0')}`;
        const x = m * slot;
        const g = s('g', { class: 'slot', 'data-month': k });
        g.append(s('rect', { class: 'hov', x, y: 0, width: slot, height: H, style: 'fill: transparent' }));
        const c = counts[k];
        const total = c ? Object.values(c).reduce((a, b) => a + b, 0) : 0;
        if (c && total) {
          let yy = base;
          const bw = Math.max(4, slot * 0.6), bx = x + (slot - bw) / 2;
          for (const st of ['past', 'in_force', 'upcoming', 'proposed', 'expected'] as Status[]) {
            if (!c[st]) continue;
            const hh = Math.max(3, ((base - top - 14) * c[st]) / max);
            yy -= hh;
            const style = st === 'past' ? 'fill: var(--ink-3); opacity: .45' : st === 'in_force' ? 'fill: var(--ink)'
              : st === 'upcoming' ? 'fill: var(--accent)' : 'fill: var(--accent-wash); stroke: var(--accent); stroke-dasharray: 2 2';
            g.append(s('rect', { x: bx, y: yy, width: bw, height: hh, style }));
          }
          // A halo in the colour behind the count keeps it legible where the today line crosses it
          const halo = x + slot / 2 < xToday ? 'var(--surface)' : 'var(--bg)';
          g.append(s('text', { class: 'n', x: x + slot / 2, y: yy - 4, 'text-anchor': 'middle', style: `stroke: ${halo}` }, String(total)));
          g.append(s('title', null, `${monthName(k)}: ${total} ${total === 1 ? 'change' : 'changes'}${STATUS_ORDER.filter((st) => c[st]).map((st) => `, ${c[st]} ${STATUS_LABEL[st].toLowerCase()}`).join('')}`));
          g.addEventListener('click', () => goMonth(k));
        }
        // Month ticks; quarter names; the year at each January
        svg.append(s('line', { x1: x, x2: x, y1: base, y2: base + (mo === 0 ? 34 : mo % 3 === 0 ? 8 : 4), style: `stroke: var(--${mo === 0 ? 'line-strong' : 'line'})` }));
        if (mo % 3 === 0 && mo !== 0 && slot * 3 > 40) svg.append(s('text', { x: x + 3, y: base + 17 }, MONTHS[mo]!.slice(0, 3)));
        if (mo === 0) svg.append(s('text', { class: 'yr', x: x + 4, y: base + 34 }, String(y)));
        svg.append(g);
      }
      svg.append(s('line', { x1: 0, x2: W, y1: base + 0.5, y2: base + 0.5, style: 'stroke: var(--line-strong)' }));
      const label = `Today, ${fmtDate(today)}`;
      const right = xToday + 140 < W;
      svg.append(s('text', { class: 'today-l', x: right ? xToday + 6 : xToday - 6, y: 13, 'text-anchor': right ? 'start' : 'end' }, label));
      ruler.replaceChildren(svg);
    }

    function goMonth(k: string): void {
      const el = list.querySelector<HTMLElement>(`.cp-month[data-month="${k}"]`)
        ?? [...list.querySelectorAll<HTMLElement>('.cp-month')].find((m) => (m.dataset.month ?? '') >= k) ?? null;
      el?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    function goToday(smooth = false): void {
      list.querySelector<HTMLElement>('.cp-today')?.scrollIntoView({ behavior: smooth ? 'smooth' : 'auto', block: 'start' });
    }

    // The list in two parts from today: what is coming, a month at a time from the nearest; then what has taken effect,
    // from the most recent back to January 2025. The timeline above keeps the calendar order.
    function drawList(shown: PlainItem[]): void {
      const today = data.today;
      const ahead = shown.filter((it) => it.effective_on && it.effective_on > today);
      const before = shown.filter((it) => it.effective_on && it.effective_on <= today);
      const undated = shown.filter((it) => !it.effective_on);
      // Within a month: by date, then the larger effect here first (dollars, then our patients), then by title
      const weight = (it: PlainItem) => Math.abs(it.here?.billed ?? 0) + Math.abs(it.here?.projected ?? 0);
      const order = (a: PlainItem, b: PlainItem, newest: boolean) =>
        (newest ? b.effective_on!.localeCompare(a.effective_on!) : a.effective_on!.localeCompare(b.effective_on!))
        || Number(b.importance === 'major') - Number(a.importance === 'major') || weight(b) - weight(a)
        || (b.demo_patients?.length ?? 0) - (a.demo_patients?.length ?? 0) || a.plain_title.localeCompare(b.plain_title);
      ahead.sort((a, b) => order(a, b, false));
      before.sort((a, b) => order(a, b, true));
      const months = (items: PlainItem[]) => {
        const m = new Map<string, PlainItem[]>();
        for (const it of items) { const k = monthKey(it.effective_on!); m.set(k, [...(m.get(k) ?? []), it]); }
        return m;
      };
      const group = (items: PlainItem[], pastSide: boolean): HTMLElement[] => [...months(items)].flatMap(([k, list2]) => [
        h('div', { class: `cp-month${pastSide ? ' past' : ''}`, 'data-month': k },
          h('h2', null, monthName(k)), h('span', { class: 'n' }, `${list2.length} ${list2.length === 1 ? 'change' : 'changes'}`)),
        ...list2.map((it) => card(it)),
      ]);
      const out: HTMLElement[] = [
        h('div', { class: 'cp-part' }, h('h2', null, 'Coming up'),
          h('span', { class: 'n' }, ahead.length ? `${ahead.length} ${ahead.length === 1 ? 'change takes' : 'changes take'} effect after today` : 'No change takes effect after today under these filters')),
        ...group(ahead, false),
        h('div', { class: 'cp-today', id: 'cp-today' }, `Today, ${fmtDateLong(today)}`),
        h('div', { class: 'cp-part' }, h('h2', null, 'Already in effect'),
          h('span', { class: 'n' }, `${before.length} ${before.length === 1 ? 'change' : 'changes'}, newest first: what applies today, and what a later version has replaced`)),
        ...group(before, true),
      ];
      if (undated.length) {
        out.push(h('div', { class: 'cp-month', 'data-month': 'undated' }, h('h2', null, 'No date yet'), h('span', { class: 'n' }, `${undated.length} waiting for a confirmed date`)));
        for (const it of undated) out.push(card(it));
      }
      list.replaceChildren(...(shown.length ? out : [h('p', { class: 'cp-empty' }, 'No change matches these filters.')]));
    }

    /** Text with its coding terms underlined and explained on hover, the first time each appears in the card. */
    function glossed(text: string, seen: Set<string>): Child[] {
      const hits: { at: number; len: number; t: string }[] = [];
      for (const t of Object.keys(gloss)) {
        if (seen.has(t)) continue;
        const m = termPattern(t).exec(text);
        if (m && !hits.some((x) => m.index < x.at + x.len && x.at < m.index + t.length)) hits.push({ at: m.index, len: t.length, t });
      }
      hits.sort((a, b) => a.at - b.at);
      const out: Child[] = [];
      let i = 0;
      for (const x of hits) {
        out.push(text.slice(i, x.at), h('abbr', { class: 'pl-term', title: gloss[x.t] }, text.slice(x.at, x.at + x.len)));
        seen.add(x.t);
        i = x.at + x.len;
      }
      out.push(text.slice(i));
      return out;
    }

    /** The change a link names: its own id, else the change watch item or registry version behind it. */
    function findItem(id: string): PlainItem | undefined {
      return data.items.find((x) => x.id === id) ?? data.items.find((x) => x.watch_ids?.includes(id) || x.version_ids?.includes(id));
    }

    /** Scrolls so a card's top sits just under the timeline and filters, which stay at the top. */
    function scrollToCard(el: HTMLElement, smooth: boolean): void {
      const scroller = page.parentElement;
      if (!scroller) { el.scrollIntoView({ block: 'start' }); return; }
      const top = scroller.scrollTop + el.getBoundingClientRect().top - scroller.getBoundingClientRect().top - (bar.offsetHeight - 32) - 16;
      scroller.scrollTo({ top: Math.max(0, top), behavior: smooth ? 'smooth' : 'auto' });
    }

    /** Brings a change's card into view, clearing the filters if they hide it. With open, the card shows in full: its
     *  whole text, and the rows a past change keeps folded. */
    function reveal(id: string, opts: { open?: boolean; smooth?: boolean } = {}): boolean {
      const it = findItem(id);
      if (!it) return false;
      let redraw = false;
      if (opts.open && !opened.has(it.id)) { opened.add(it.id); redraw = true; }
      if (!passes(it, filters)) {
        filters = emptyFilters();
        filters.all = it.importance === 'minor';
        areaSeg.set('all');
        statusSeg.set('all');
        redraw = true;
      }
      if (redraw) render();
      const el = list.querySelector<HTMLElement>(`.cp-card[data-id="${CSS.escape(it.id)}"]`);
      if (!el) return false;
      if (opts.open) {
        const text = el.querySelector<HTMLElement>('.cp-here.clamp');
        if (text && !text.classList.contains('open')) {
          text.classList.add('open');
          const more = el.querySelector<HTMLElement>('.cp-more');
          if (more) more.textContent = 'Show less';
        }
      }
      scrollToCard(el, opts.smooth ?? true);
      el.classList.remove('cp-flash');
      void el.offsetWidth;
      el.classList.add('cp-flash');
      return true;
    }

    function card(it: PlainItem): HTMLElement {
      const seen = new Set<string>();
      const past = it.status === 'past' && !opened.has(it.id);
      const eff = it.effective_on;
      const when = eff ? (it.status === 'past' && it.ends_on ? `until ${fmtDate(it.ends_on)}` : relative(eff, data.today)) : 'date to be confirmed';
      const date = h('div', { class: 'cp-date' },
        h('span', { class: 'd' }, eff ? fmtDate(eff) : 'No date'), h('span', { class: 'r' }, when),
        h('span', { class: `cp-st ${it.status}` }, it.status_label ?? STATUS_LABEL[it.status]));
      const pub = h('div', { class: 'cp-pub' }, it.publisher_name || it.who_publishes,
        it.published_on ? ` · published ${fmtDate(it.published_on)}` : '',
        it.source_url ? [' · ', h('a', { href: it.source_url, target: '_blank', rel: 'noopener noreferrer' }, 'the source')] : null);
      const main = h('div', { class: 'cp-main' },
        h('h3', { class: 'cp-ttl' }, glossed(it.plain_title, seen)), pub,
        it.what_changes ? h('p', { class: 'cp-what' }, glossed(it.what_changes, seen)) : null);
      if (!past) {
        const rows: Child[] = [];
        const here = it.here;
        if (here?.text || here?.figures?.length) {
          const figs = (here.figures ?? []).filter((f) => Number.isFinite(f.value) && f.value !== 0);
          const text = here.text ? h('span', { class: 'cp-here' }, glossed(here.text, seen)) : null;
          const more = here.text && here.text.length > 240 ? h('button', { type: 'button', class: 'cp-more' }, 'Show all') : null;
          more?.addEventListener('click', () => { const on = text!.classList.toggle('open'); more.textContent = on ? 'Show less' : 'Show all'; });
          if (text && more) text.classList.add('clamp');
          const sh = shared.get(it.id);
          const of = sh ? h('button', { type: 'button', class: 'cp-of', title: 'Go to that change' }, `“${sh.of.plain_title}”`) : null;
          of?.addEventListener('click', () => reveal(sh!.of.id));
          rows.push(h('dt', null, 'What it means here'), h('dd', null, text, more, here.label ? syn(here.label) : null,
            figs.length ? h('div', { class: 'cp-figs' }, figs.slice(0, 4).map((f) =>
              h('span', null, `${f.label[0]!.toUpperCase()}${f.label.slice(1)} `, h('b', null, f.unit === 'dollars' ? money(f.value) : fmtNum(f.value))))) : null,
            sh ? h('p', { class: 'cp-shared' }, sh.part ? ['Part of the figures for ', of, ', not extra to them.'] : ['The same figures as ', of, ', counted once.']) : null));
        }
        if (it.demo_patients?.length) {
          rows.push(h('dt', null, 'Our patients'), h('dd', null, h('div', { class: 'cp-pts' }, it.demo_patients.map((p) =>
            h('a', { class: 'cp-pt', href: patientLink(p.link, p.pat_id), target: '_blank', rel: 'noopener', title: p.line ?? `Open ${p.name} in Patient 360` },
              p.name, p.encounter ? h('small', null, p.encounter) : null)))));
        }
        if (it.what_we_do) rows.push(h('dt', null, 'What we do'), h('dd', null, glossed(it.what_we_do, seen)));
        if (rows.length) main.append(h('dl', { class: 'cp-rows' }, rows));
      }
      const facts = h('div', { class: 'cp-facts' },
        it.areas.length ? h('div', null, h('span', { class: 'lab' }, 'Area'), h('div', { class: 'cp-areas' }, it.areas.map((a) => h('span', { class: 'cp-area' }, a)))) : null,
        !past && it.affects?.length ? h('div', null, h('span', { class: 'lab' }, 'Who it affects'), h('div', { class: 'cp-who' }, it.affects.join(', '))) : null,
        !past && it.readiness?.steps?.length ? h('div', null,
          h('span', { class: 'lab' }, `How ready we are · ${it.readiness.done} of ${it.readiness.total} steps`),
          h('div', { class: 'cp-ready' }, it.readiness.steps.map((st) =>
            h('span', { class: `s${st.done ? ' on' : ''}`, title: [st.basis, st.done && st.by ? `Marked done by the ${st.by}` : null].filter(Boolean).join('\n') },
              h('i', { class: st.done ? 'on' : '' }), st.label)))) : null,
        it.deployed_on ? h('div', null, h('span', { class: 'lab' }, 'In our systems'), `Since ${fmtDate(it.deployed_on)} `, syn()) : null);
      return h('article', { class: `cp-card${past ? ' past' : ''}`, 'data-id': it.id, 'data-status': it.status }, date, main, facts);
    }

    // Beside the list: what the statuses mean, and the terms the shown changes use
    function drawSide(shown: PlainItem[]): void {
      const used = new Set<string>();
      for (const it of shown) {
        for (const t of it.terms ?? []) if (gloss[t]) used.add(t);
        for (const t of termsIn(`${it.plain_title} ${it.what_changes} ${it.here?.text ?? ''} ${it.what_we_do ?? ''}`, gloss)) used.add(t);
      }
      const terms = [...used].sort((a, b) => a.localeCompare(b, 'en', { sensitivity: 'base' }));
      side.replaceChildren(
        h('div', { class: 'cp-status-key' }, h('h3', null, 'Reading the dates'),
          STATUS_ORDER.map((st) => h('div', null, h('span', null, h('span', { class: `cp-st ${st}` }, STATUS_LABEL[st])), h('span', null, STATUS_MEANS[st])))),
        h('h3', null, 'Terms on this page'),
        terms.length ? h('dl', null, terms.map((t) => [h('dt', null, t), h('dd', null, gloss[t]!)])) : h('p', { class: 'pl-faint' }, 'The changes shown use no coding terms.'));
    }

    // Keys and first paint ---------------------------------------------------------------------------------------------------
    ctx.keys([{ key: 't', label: 'Go to today', run: () => goToday(true) }]);
    render();
    const ro = new ResizeObserver(() => drawRuler(data.items.filter((it) => passes(it, filters))));
    ro.observe(ruler);
    ctx.cleanup(() => ro.disconnect());
    const openFrom = (q: URLSearchParams, smooth: boolean) => {
      const id = q.get('id');
      if (!id || !reveal(id, { open: true, smooth }) || smooth) return;
      // On arrival: once the fonts have settled the card may have moved, so put it back under the bar
      void document.fonts?.ready.then(() => {
        const el = list.querySelector<HTMLElement>(`.cp-card[data-id="${CSS.escape(findItem(id)?.id ?? id)}"]`);
        if (el && !ctx.signal.aborted) scrollToCard(el, false);
      });
    };
    openFrom(ctx.route.query, false);
    return {
      update(route) { openFrom(route.query, true); },
      unmount() { /* the shell empties the page */ },
    };
  },
});
