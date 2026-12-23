// A table with tabular numbers, hairline rows and sortable heads.

import { h, type Child } from './dom';
import { fmtNum, type NumberFormat } from './format';

export type SortDir = 'asc' | 'desc';

export interface Column<R> {
  key: string;
  label: string;
  /** The value sorted on (and shown, when there is no render). */
  value?: (r: R) => number | string | null | undefined;
  render?: (r: R) => Child;
  format?: NumberFormat;
  align?: 'left' | 'right';
  /** Numbers in the display face, a little larger. */
  figure?: boolean;
  sortable?: boolean;
  width?: string;
  title?: string;
}

export interface TableOptions<R> {
  columns: Column<R>[];
  rows: R[];
  sort?: { key: string; dir: SortDir };
  onRow?: (r: R, e: MouseEvent) => void;
  rowKey?: (r: R) => string;
  caption?: Child;
  dense?: boolean;
  label?: string;
}

export interface TableHandle<R> {
  el: HTMLTableElement;
  setRows(rows: R[]): void;
  sortBy(key: string, dir?: SortDir): void;
  select(key: string | null): void;
  rowEl(key: string): HTMLTableRowElement | null;
}

const cmp = (a: unknown, b: unknown): number => {
  const na = a == null || a === '', nb = b == null || b === '';
  if (na || nb) return na === nb ? 0 : na ? 1 : -1;
  if (typeof a === 'number' && typeof b === 'number') return a - b;
  return String(a).localeCompare(String(b), 'en', { numeric: true });
};

export function table<R>(o: TableOptions<R>): TableHandle<R> {
  let rows = o.rows.slice();
  let sort = o.sort ?? null;
  let selected: string | null = null;
  const el = h('table', { class: `tbl${o.dense ? ' dense' : ''}`, 'aria-label': o.label });
  if (o.caption) el.append(h('caption', null, o.caption));
  const headRow = h('tr');
  el.append(h('thead', null, headRow));
  const body = h('tbody');
  el.append(body);
  const valueOf = (c: Column<R>, r: R) => (c.value ? c.value(r) : (r as Record<string, unknown>)[c.key] as number | string | null | undefined);
  const keyOf = (r: R, i: number) => (o.rowKey ? o.rowKey(r) : String(i));
  const rowEls = new Map<string, HTMLTableRowElement>();

  const head = () => {
    headRow.replaceChildren();
    for (const c of o.columns) {
      const right = c.align === 'right' || (c.align == null && !!c.format);
      const th = h('th', { class: right ? 'r' : '', scope: 'col', style: c.width ? `width:${c.width}` : undefined, title: c.title });
      if (c.sortable !== false) {
        const on = sort?.key === c.key;
        th.setAttribute('aria-sort', on ? (sort!.dir === 'asc' ? 'ascending' : 'descending') : 'none');
        const b = h('button', { type: 'button', class: 'th-sort' }, c.label, h('span', { class: 'dir', 'aria-hidden': 'true' }, on ? (sort!.dir === 'asc' ? '↑' : '↓') : ''));
        b.addEventListener('click', () => api.sortBy(c.key));
        th.append(b);
      } else th.append(c.label);
      headRow.append(th);
    }
  };

  const draw = () => {
    const list = rows.slice();
    if (sort) {
      const c = o.columns.find((x) => x.key === sort!.key);
      if (c) list.sort((a, b) => cmp(valueOf(c, a), valueOf(c, b)) * (sort!.dir === 'asc' ? 1 : -1));
    }
    body.replaceChildren();
    rowEls.clear();
    list.forEach((r, i) => {
      const k = keyOf(r, rows.indexOf(r) >= 0 ? rows.indexOf(r) : i);
      const tr = h('tr', { class: `${o.onRow ? 'click' : ''}${k === selected ? ' on' : ''}`.trim(), 'data-key': k });
      for (const c of o.columns) {
        const right = c.align === 'right' || (c.align == null && !!c.format);
        const v = valueOf(c, r);
        const content: Child = c.render ? c.render(r) : c.format ? fmtNum(typeof v === 'number' ? v : null, c.format) : (v as Child);
        tr.append(h('td', { class: `${right ? 'r' : ''}${c.figure ? ' num' : ''}`.trim() }, content));
      }
      if (o.onRow) tr.addEventListener('click', (e) => o.onRow!(r, e));
      rowEls.set(k, tr);
      body.append(tr);
    });
  };

  const api: TableHandle<R> = {
    el,
    setRows(next) { rows = next.slice(); draw(); },
    sortBy(key, dir) {
      const c = o.columns.find((x) => x.key === key);
      if (!c) return;
      const numeric = !!c.format || typeof (rows[0] ? valueOf(c, rows[0]) : '') === 'number';
      const d: SortDir = dir ?? (sort?.key === key ? (sort.dir === 'asc' ? 'desc' : 'asc') : numeric ? 'desc' : 'asc');
      sort = { key, dir: d };
      head();
      draw();
    },
    select(key) {
      selected = key;
      for (const [k, tr] of rowEls) tr.classList.toggle('on', k === key);
    },
    rowEl: (key) => rowEls.get(key) ?? null,
  };
  head();
  draw();
  return api;
}
