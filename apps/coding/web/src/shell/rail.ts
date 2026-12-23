// The rail: the left panel that tells the view's story. An eyebrow, a headline sentence with numbers, tags, a lede, a KPI
// row with hairline dividers, numbered sections, and a foot line for sources.

import { countUp, fmtNum, h, headline, tagRow, type Child, type HeadlineHandle, type HeadlinePart, type NumberFormat, type ReceiptRef, type Tone } from '../kit';

/** A KPI: format is any of the kit's, SPEC 5.2's count, dollars, percent and days among them; receipts as in a headline. */
export interface RailKpi {
  key?: string; label: string; value: number | null; format?: NumberFormat; tone?: Tone; unit?: string; note?: Child;
  receipts?: (string | ReceiptRef)[];
}
export interface RailSection { id?: string; title: Child; meta?: Child; body: Child; open?: boolean }
export interface RailContent {
  eyebrow?: Child;
  headline?: HeadlinePart[];
  tags?: (string | HTMLElement)[];
  lede?: Child;
  kpis?: RailKpi[];
  sections?: RailSection[];
  foot?: Child;
}

export class Rail {
  readonly el: HTMLElement;
  private inner: HTMLElement;
  private hl: HeadlineHandle | null = null;
  private kpiEls = new Map<string, HTMLElement>();
  private sectionEls: HTMLElement[] = [];
  private seq = 0;
  private stale = false;

  constructor() {
    this.inner = h('div', { class: 'rail-in' });
    this.el = h('aside', { class: 'rail', 'aria-label': 'Story' }, this.inner);
  }

  get headline(): HeadlineHandle | null { return this.hl; }

  /** Replace the rail's content, fading across. Numbers count up unless animate is false. */
  async set(c: RailContent, opts: { animate?: boolean; fade?: boolean } = {}): Promise<void> {
    const my = ++this.seq;
    const stale = this.stale;
    this.stale = false;
    if (opts.fade !== false && !stale && this.inner.childElementCount) {
      this.el.classList.add('fading');
      await new Promise((r) => setTimeout(r, 220));
      if (my !== this.seq) return;
    }
    this.build(c);
    this.el.scrollTop = 0;
    requestAnimationFrame(() => this.el.classList.remove('fading'));
    if (opts.animate !== false) await this.play();
  }

  /** Count the headline and the KPIs up from zero. */
  async play(): Promise<void> {
    const runs: Promise<void>[] = [];
    if (this.hl) runs.push(this.hl.play());
    let i = 0;
    for (const [, el] of this.kpiEls) {
      const to = el.dataset.to ? Number(el.dataset.to) : NaN;
      if (!Number.isFinite(to)) continue;
      const fmt = el.dataset.format as NumberFormat;
      el.textContent = fmtNum(0, fmt);
      runs.push(new Promise((r) => setTimeout(r, 200 + i++ * 110)).then(() => countUp(el, to, { from: 0, format: fmt, ms: 1100 })));
    }
    await Promise.all(runs);
  }

  /** Move KPIs to new values; each counts from where it stands. */
  setKpis(kpis: RailKpi[]): void {
    for (const k of kpis) {
      const el = this.kpiEls.get(k.key ?? k.label);
      if (!el || k.value == null || !Number.isFinite(k.value)) continue;
      el.dataset.to = String(k.value);
      void countUp(el, k.value, { format: k.format ?? 'int' });
    }
  }

  /** Open a section (by index or id); with only, close the others. */
  open(which: number | string, only = true): void {
    this.sectionEls.forEach((el, i) => {
      const hit = typeof which === 'number' ? i === which : el.dataset.id === which;
      if (hit) el.classList.add('open'); else if (only) el.classList.remove('open');
      el.querySelector('.sx-head')?.setAttribute('aria-expanded', String(el.classList.contains('open')));
    });
  }

  section(which: number | string): HTMLElement | null {
    return (typeof which === 'number' ? this.sectionEls[which] : this.sectionEls.find((el) => el.dataset.id === which)) ?? null;
  }

  /** Fade the content out; the next set() fades the new content in. */
  clear(): void {
    this.seq++;
    this.stale = true;
    this.el.classList.add('fading');
  }

  private build(c: RailContent): void {
    this.inner.replaceChildren();
    this.kpiEls.clear();
    this.sectionEls = [];
    this.hl = null;
    if (c.eyebrow) this.inner.append(h('div', { class: 'eyebrow' }, c.eyebrow));
    if (c.headline?.length) {
      this.hl = headline(c.headline, { tag: 'h1' });
      this.inner.append(this.hl.el);
    }
    if (c.tags?.length) this.inner.append(tagRow(c.tags));
    if (c.lede) this.inner.append(h('p', { class: 'lede' }, c.lede));
    if (c.kpis?.length) {
      const row = h('div', { class: 'kpis', style: `--k:${c.kpis.length}` });
      for (const k of c.kpis) {
        const v = h('span', { 'data-to': k.value == null || !Number.isFinite(k.value) ? '' : String(k.value), 'data-format': k.format ?? 'int' }, fmtNum(k.value, k.format ?? 'int'));
        if (k.receipts?.length) v.dataset.receipts = k.receipts.map((r) => (typeof r === 'string' ? r : String(r.id))).join(' ');
        this.kpiEls.set(k.key ?? k.label, v);
        row.append(h('div', { class: 'kpi' },
          h('div', { class: 'l' }, k.label),
          h('div', { class: `v${k.tone && k.tone !== 'ink' ? ` t-${k.tone}` : ''}` }, v, k.unit ? h('small', null, k.unit) : null),
          k.note ? h('div', { class: 'd' }, k.note) : null));
      }
      this.inner.append(row);
    }
    (c.sections ?? []).forEach((s, i) => {
      const head = h('button', { type: 'button', class: 'sx-head', 'aria-expanded': String(!!s.open) },
        h('span', { class: 'n' }, String(i + 1)), h('span', null, s.title), s.meta ? h('span', { class: 'meta' }, s.meta) : null);
      const el = h('section', { class: `sx${s.open ? ' open' : ''}`, 'data-id': s.id ?? String(i) },
        head, h('div', { class: 'sx-body' }, h('div', null, s.body)));
      head.addEventListener('click', () => {
        el.classList.toggle('open');
        head.setAttribute('aria-expanded', String(el.classList.contains('open')));
      });
      this.sectionEls.push(el);
      this.inner.append(el);
    });
    if (c.foot) this.inner.append(h('div', { class: 'foot' }, c.foot));
  }
}
