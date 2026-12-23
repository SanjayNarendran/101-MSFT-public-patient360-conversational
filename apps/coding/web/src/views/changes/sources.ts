// The source health column: every publisher the watch reads, newest check first, with its method, when it was last
// checked, how that went (ok, no change, failed) and when it runs next. Sources that forbid polling are followed by email
// and listed apart. A 'source' event moves its row to the top and rings it once. Colours stay on the palette: ink for
// a read that found something, grey for no change, orange for failed or due.

import { append, button, fmtTime, h, ringOnce, tip, wallOf } from '../../kit';
import type { SourceFamily } from '../../api';
import { instant, LANE_LABEL, LANES, METHOD_LABEL, plain, type Source } from './model';

const SHORT: Record<SourceFamily, string> = { federal: 'FED', code_sets: 'CODE', quality: 'QUAL', state: 'STATE', payers: 'PAY', clinical: 'CLIN', internal: 'OURS' };
const STATUS_WORD: Record<string, string> = { ok: 'ok', no_change: 'no change', failed: 'failed', skipped: 'by email' };

export function statusOf(s: Source): 'ok' | 'no_change' | 'failed' | 'email' | 'pending' {
  if (!s.polling_allowed || s.method === 'email') return 'email';
  if (s.last_status === 'ok' || s.last_status === 'no_change' || s.last_status === 'failed') return s.last_status;
  return 'pending';
}

/** "2 h ago" in a sentence; "2h" in a column. */
export function ago(ts: string | null | undefined, now = Date.now(), short = false): string {
  const t = instant(ts);
  if (t == null) return short ? '–' : 'not yet';
  const m = Math.round((now - t) / 60000);
  if (m < 1) return short ? 'now' : 'just now';
  if (m < 60) return short ? `${m}m` : `${m} min ago`;
  const hh = Math.round(m / 60);
  if (hh < 36) return short ? `${hh}h` : `${hh} h ago`;
  return short ? `${Math.round(hh / 24)}d` : `${Math.round(hh / 24)} d ago`;
}

/** "in 6 h" in a sentence; "6h" in a column; "due" either way. */
export function until(ts: string | null | undefined, now = Date.now(), short = false): string {
  const t = instant(ts);
  if (t == null) return '';
  const m = Math.round((t - now) / 60000);
  if (m <= 0) return 'due';
  if (m < 60) return short ? `${m}m` : `in ${m} min`;
  const hh = Math.round(m / 60);
  if (hh < 36) return short ? `${hh}h` : `in ${hh} h`;
  return short ? `${Math.round(hh / 24)}d` : `in ${Math.round(hh / 24)} d`;
}

export interface SourcesOptions { onCheck(): void; onCheckOne(s: Source): void }

export class SourcesColumn {
  readonly el: HTMLElement;
  private list: HTMLElement;
  private email: HTMLElement;
  private bar: HTMLElement;
  private sum: HTMLElement;
  private progress: HTMLElement;
  private result: HTMLElement;
  private shown: HTMLElement;
  private stampTimer = 0;
  readonly checkBtn: HTMLButtonElement;
  private rows = new Map<string, HTMLElement>();
  private sources = new Map<string, Source>();
  private timer = 0;

  constructor(host: HTMLElement, private o: SourcesOptions) {
    this.checkBtn = button('Check now', { key: 'C', title: 'Run every check that is due now; results arrive as they finish', onClick: () => o.onCheck() });
    this.checkBtn.classList.add('cw-check');
    this.sum = h('div', { class: 'cw-src-sum' });
    this.bar = h('div', { class: 'cw-src-bar', role: 'img', 'aria-label': 'Every source by status' });
    this.progress = h('div', { class: 'cw-src-prog', 'aria-live': 'polite' });
    this.result = h('div', { class: 'cw-src-res', 'aria-live': 'polite' });
    this.list = h('div', { class: 'cw-src-list' });
    this.shown = h('div', { class: 'cw-src-shown' });
    this.email = h('div', { class: 'cw-src-email' });
    this.el = h('aside', { class: 'cw-sources', 'aria-label': 'Sources' },
      h('div', { class: 'cw-src-head' }, h('div', null, h('div', { class: 'eyebrow' }, 'Source health'), h('h3', null, 'Sources')), this.checkBtn),
      this.sum, this.bar, this.progress, this.result,
      h('div', { class: 'cw-src-cols eyebrow' }, h('span', null, ''), h('span', null, 'Source · method'), h('span', { class: 'r' }, 'Checked'), h('span', { class: 'r' }, 'Next')),
      this.list,
      this.shown,
      h('div', { class: 'cw-src-sub eyebrow' }, 'Followed by email'),
      this.email);
    host.append(this.el);
    this.timer = window.setInterval(() => this.refreshTimes(), 30_000);
    this.ro = new ResizeObserver(() => this.fit());
    this.ro.observe(this.el);
  }

  private ro: ResizeObserver;

  /** Whole rows only: a list taller than its room shows the rows that fit, says how many, and scrolls for the rest. */
  private fit(): void {
    const list = this.list;
    list.style.maxHeight = '';
    const first = list.querySelector<HTMLElement>('.cw-src');
    const total = list.childElementCount;
    const avail = list.clientHeight;
    let n = total;
    if (first && avail && list.scrollHeight > avail + 1) {
      const rowH = first.getBoundingClientRect().height;
      if (rowH > 0) {
        n = Math.max(1, Math.floor(avail / rowH));
        list.style.maxHeight = `${n * rowH}px`;
      }
    }
    this.shown.textContent = total && n < total ? `Showing ${n} of ${total} · scroll for the rest` : '';
  }

  get all(): Source[] { return [...this.sources.values()]; }

  setData(list: Source[]): void {
    this.sources = new Map(list.map((s) => [s.source_id, s]));
    this.render(false);
  }

  /** A check result: update the row, move it to the top and ring it. */
  update(s: Source): void {
    this.sources.set(s.source_id, s);
    this.render(true, s.source_id);
  }

  setProgress(text: string, done = 0, total = 0): void {
    this.progress.replaceChildren();
    if (!text) { this.progress.classList.remove('on'); return; }
    this.progress.classList.add('on');
    const pct = total ? Math.min(100, (done / total) * 100) : 0;
    this.progress.append(h('span', null, text), h('i', { style: `--p:${pct.toFixed(1)}%` }));
  }

  setResult(text: string, tone: '' | 'ok' | 'fail' | 'accent' = ''): void {
    clearTimeout(this.stampTimer);
    this.result.textContent = text;
    this.result.className = `cw-src-res${tone ? ` t-${tone}` : ''}`;
    if (text) void ringOnce(this.result, { color: tone === 'fail' ? 'accent' : tone === 'accent' ? 'accent' : 'text', spread: 8 });
  }

  /** A quiet line for a check the watch ran on its own: it stays five seconds, unless a check from this screen reports. */
  stamp(text: string): void {
    this.setResult(text, 'ok');
    this.result.classList.add('stamp');
    this.stampTimer = window.setTimeout(() => {
      if (!this.result.classList.contains('stamp')) return;
      this.result.textContent = '';
      this.result.className = 'cw-src-res';
    }, 5000);
  }

  rowEl(id: string): HTMLElement | null { return this.rows.get(id) ?? null; }

  destroy(): void { clearInterval(this.timer); clearTimeout(this.stampTimer); this.ro.disconnect(); this.el.remove(); }

  private render(animate: boolean, moved?: string): void {
    const before = new Map<string, number>();
    if (animate) for (const [id, el] of this.rows) before.set(id, el.getBoundingClientRect().top);
    const all = this.all;
    const polled = all.filter((s) => statusOf(s) !== 'email')
      .sort((a, b) => (instant(b.last_checked_ts) ?? 0) - (instant(a.last_checked_ts) ?? 0)
        || LANES.findIndex((l) => l.id === a.family) - LANES.findIndex((l) => l.id === b.family) || a.name.localeCompare(b.name));
    const email = all.filter((s) => statusOf(s) === 'email');
    const counts = { ok: 0, no_change: 0, failed: 0, email: 0, pending: 0 };
    for (const s of all) counts[statusOf(s)]++;
    const due = polled.filter((s) => (instant(s.next_check_ts) ?? Infinity) <= Date.now()).length;
    const sq = (k: string) => h('i', { class: `cw-sq ${k}` });
    this.sum.replaceChildren();
    append(this.sum,
      h('span', { class: 'big' }, String(all.length)), h('span', null, ' watched · '),
      h('span', { class: 'kv' }, sq('ok'), `${counts.ok} ok`), h('span', { class: 'kv' }, sq('no_change'), `${counts.no_change} no change`),
      h('span', { class: `kv${counts.failed ? ' t-accent' : ''}` }, sq('failed'), `${counts.failed} failed`),
      h('span', { class: 'kv' }, sq('email'), `${counts.email} by email`),
      counts.pending ? h('span', { class: 'kv' }, sq('pending'), `${counts.pending} not checked yet`) : null,
      due ? h('span', { class: 'kv t-accent' }, sq('due'), `${due} due now`) : null);
    // One tile per source, grouped by family in lane order, each group named under its tiles. A due source is outlined.
    const isDue = (s: Source) => statusOf(s) !== 'email' && (instant(s.next_check_ts) ?? Infinity) <= Date.now();
    this.bar.replaceChildren(...LANES.filter((l) => all.some((s) => s.family === l.id)).map((l) =>
      h('span', { class: 'grp', title: LANE_LABEL[l.id] },
        h('span', { class: 'tiles' }, ...all.filter((s) => s.family === l.id).map((s) => {
          const t = h('i', { class: `cw-sq ${statusOf(s)}${isDue(s) ? ' due' : ''}`, 'data-src': s.source_id });
          t.addEventListener('pointerenter', () => tip.show(srcTip(s), t));
          t.addEventListener('pointerleave', () => tip.hide(60));
          return t;
        })),
        h('span', { class: 'gl' }, SHORT[l.id] ?? l.id))));
    this.rows.clear();
    this.list.replaceChildren(...polled.map((s) => this.row(s)));
    this.email.replaceChildren(...email.map((s) => this.row(s)));
    this.fit();
    if (!animate) return;
    for (const [id, el] of this.rows) {
      const was = before.get(id);
      if (was == null) continue;
      const dy = was - el.getBoundingClientRect().top;
      if (Math.abs(dy) > 1) el.animate([{ transform: `translateY(${dy}px)` }, { transform: 'none' }], { duration: 520, easing: 'cubic-bezier(.32,.72,0,1)' });
    }
    if (moved) {
      const el = this.rows.get(moved);
      if (el) {
        el.classList.add('flash');
        setTimeout(() => el.classList.remove('flash'), 1600);
        setTimeout(() => void ringOnce(el, { color: statusOf(this.sources.get(moved)!) === 'failed' ? 'accent' : 'blue', spread: 6, ms: 900 }), 380);
      }
    }
  }

  private row(s: Source): HTMLElement {
    const st = statusOf(s);
    const el = h('button', { type: 'button', class: `cw-src ${st}`, 'data-src': s.source_id },
      h('i', { class: `cw-sq ${st}` }),
      h('span', { class: 'nm' }, h('b', null, s.name),
        h('small', null, `${SHORT[s.family] ?? ''} · ${METHOD_LABEL[s.method] ?? s.method} · `, h('em', { class: `st ${st}` }, STATUS_WORD[s.last_status ?? ''] ?? (st === 'email' ? 'by email' : 'not checked yet')))),
      h('span', { class: 'r ago' }, st === 'email' ? '' : ago(s.last_checked_ts, Date.now(), true)),
      h('span', { class: `r nx${st !== 'email' && until(s.next_check_ts) === 'due' ? ' due' : ''}` }, st === 'email' ? 'email' : until(s.next_check_ts, Date.now(), true)));
    el.addEventListener('pointerenter', () => tip.show(srcTip(s), el));
    el.addEventListener('pointerleave', () => tip.hide(60));
    el.addEventListener('click', () => { tip.hide(); if (st !== 'email') this.o.onCheckOne(s); });
    this.rows.set(s.source_id, el);
    return el;
  }

  private refreshTimes(): void {
    for (const [id, el] of this.rows) {
      const s = this.sources.get(id);
      if (!s || statusOf(s) === 'email') continue;
      const a = el.querySelector('.ago'), n = el.querySelector('.nx');
      if (a) a.textContent = ago(s.last_checked_ts, Date.now(), true);
      if (n) { n.textContent = until(s.next_check_ts, Date.now(), true); n.classList.toggle('due', n.textContent === 'due'); }
    }
  }
}

function srcTip(s: Source): HTMLElement {
  const st = statusOf(s);
  const every = s.cadence_minutes >= 1440 ? `every ${Math.round(s.cadence_minutes / 1440)} d` : `every ${Math.round(s.cadence_minutes / 60)} h`;
  return h('div', null,
    h('span', { class: 'h' }, s.name),
    h('div', null, `${LANE_LABEL[s.family] ?? s.family} · ${METHOD_LABEL[s.method] ?? s.method} · ${st === 'email' ? 'followed by email' : every}`),
    st === 'email' ? h('div', null, plain(s.last_error || s.note) || 'Polling is not allowed here, so the watch reads the newsletter instead.')
      : h('div', null, s.last_checked_ts ? `Checked ${ago(s.last_checked_ts)} (${fmtTime(wallOf(instant(s.last_checked_ts)!))}), ${STATUS_WORD[s.last_status ?? ''] ?? 'not yet'}` : 'Not checked yet',
        s.next_check_ts ? `; next ${until(s.next_check_ts)}` : ''),
    s.last_error && st === 'failed' ? h('div', { class: 't-accent' }, s.last_error) : null,
    st !== 'email' ? h('div', { class: 'faint' }, 'Press to check this source now') : null);
}
