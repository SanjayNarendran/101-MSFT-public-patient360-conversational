// #/kit: every component in Dark and Light, side by side. The rail lists the rows; the strip carries a live time axis.
// The figures in the specimens are illustrative and marked Simulated, except CMS's DRG weights, which carry their source.

import './gallery.css';
import { timeMonday } from 'd3';
import {
  button, canvasHatch, closePopovers, countUp, fitCanvas, h, hatchFill, headline, keyHint, legend, liveTag, palette, popover, ringOnce,
  s, seg, sourceTag, step, table, tag, tween, wait, wallNow, TimeAxis, type AxisLayer, type HeadlineHandle, type Step,
} from '../../kit';
import type { Shell } from '../../shell/shell';
import { defineView } from '../types';

type Theme = 'dark' | 'light';
const THEMES: Theme[] = ['dark', 'light'];

interface Reg {
  headlines: HeadlineHandle[];
  figures: HTMLElement[];
  dots: Element[];
  axes: TimeAxis[];
}

interface Sec { id: string; title: string; api: string; build(cell: HTMLElement, theme: Theme, reg: Reg, shell: Shell): void }

// Illustrative weekly counts, the same on every load ----------------------------------------------------------------------

function rng(seed: number) {
  return () => {
    seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const START = new Date(2025, 9, 1), END = new Date(2027, 3, 1);
const WEEKS = (() => {
  const r = rng(14122026);
  return timeMonday.range(START, END).map((d, i) => {
    const season = 1 + 0.18 * Math.sin((i / 52) * Math.PI * 2 + 1.1);
    return { t: d.getTime(), v: Math.round((96 + 22 * r()) * season + (i % 13 === 7 ? 34 : 0)) };
  });
})();

function weeklyLayer(limit = 140): AxisLayer {
  return (f) => {
    const { g, colors: C } = f;
    const max = 170, base = f.y1 - 1, top = f.y0 + 6;
    const y = (v: number) => base - (v / max) * (base - top);
    const wk = 7 * 864e5;
    const bw = Math.max(1.5, Math.min(18, (f.x(START.getTime() + wk) - f.x(START.getTime())) * 0.62));
    for (const p of WEEKS) {
      const x = f.x(p.t + wk / 2);
      if (x < f.x0 - bw || x > f.x1 + bw) continue;
      const future = f.now != null && p.t > f.now;
      g.fillStyle = future ? f.hatch.ink : p.v > limit ? C.accent : C.text2;
      g.fillRect(x - bw / 2, y(p.v), bw, base - y(p.v));
    }
    g.strokeStyle = C.border;
    g.setLineDash([3, 3]);
    g.beginPath();
    g.moveTo(f.x0, Math.round(y(limit)) + 0.5);
    g.lineTo(f.x1, Math.round(y(limit)) + 0.5);
    g.stroke();
    g.setLineDash([]);
    g.font = f.font.label;
    g.fillStyle = C.faint;
    g.fillText(`${limit} a week`, f.x1 - 64, y(limit) - 4);
  };
}

// The rows ------------------------------------------------------------------------------------------------------------------

const head = (n: number, title: string, api: string, theme: Theme) =>
  h('div', { class: 'kit-h' }, h('span', { class: 'n' }, String(n).padStart(2, '0')), h('span', { class: 't' }, title), h('span', { class: 'th' }, theme), h('span', { class: 'api' }, api));

const SWATCHES: [string, string][] = [
  ['Paper', '--bg'], ['Surface', '--surface-2'], ['Raised', '--surface-3'], ['Ink', '--text'], ['Ink 2', '--text-2'], ['Faint', '--faint'], ['Rule', '--border-strong'],
  ['Accent', '--accent'], ['Blue', '--blue'], ['Ok', '--st-ok'], ['Warn', '--st-warn'], ['Fail', '--st-fail'], ['In flight', '--st-info'], ['Idle', '--st-idle'],
];

const FINDINGS = [
  { csn: '9100009001', hosp: 'Pinecrest', type: 'Documented, not coded', change: 'add G93.41', dollars: 6243, status: 'Open', st: 'idle' },
  { csn: '9100004417', hosp: 'Lakeshore', type: 'Coded without support', change: 'remove J18.9', dollars: -1980, status: 'Approved', st: 'info' },
  { csn: '9100006120', hosp: 'Oakfield', type: 'Sequencing', change: 'A41.9 first', dollars: 0, status: 'Rejected once', st: 'fail' },
  { csn: '9100002291', hosp: 'Huntersville', type: 'Wrong POA', change: 'E87.1 POA N to Y', dollars: 0, status: 'Done', st: 'ok' },
  { csn: '9100007734', hosp: 'Rowan', type: 'Too vague', change: 'I50.9 to I50.33', dollars: 1105, status: 'Waiting', st: 'warn' },
];

const HOSPITALS = [
  ['Pinecrest Medical Center', 'Winston-Salem, NC · CCN 340014'],
  ['Lakeshore Medical Center', 'Charlotte, NC · CCN 340053'],
  ['Oakfield Medical Center', 'Oakfield, NC · CCN 340171'],
];

const SECS: Sec[] = [
  {
    id: 'colour', title: 'Colour', api: 'tokens.css',
    build(cell) {
      const grid = h('div', { class: 'kit-swatches' });
      for (const [name, v] of SWATCHES) {
        grid.append(h('div', { class: 'kit-sw' }, h('div', { class: 'chip', style: `background: var(${v})` }), h('div', { class: 'nm' }, name), h('div', { class: 'hx', 'data-var': v }, '')));
      }
      cell.append(grid);
    },
  },
  {
    id: 'type', title: 'Type', api: '--fs-label … --fs-figure',
    build(cell) {
      const rows: [string, string, string][] = [
        ['45 · figure', 's7', '$13,034'],
        ['31 · headline', 's6', 'The claim groups to DRG 871 after 2 corrections.'],
        ['24 · panel', 's5', 'Receipt for a coding change'],
        ['18 · section', 's4', 'Why the claim differs'],
        ['15 · body', 's3', 'Body text, Fira Sans with tabular figures 0123456789.'],
        ['13 · label', 's2', 'Labels, legends, buttons and table heads'],
        ['11 · mono', 's1', 'Eyebrows · tags · axis ticks'],
      ];
      cell.append(h('div', { class: 'kit-type' }, rows.flatMap(([sz, cls, txt]) => [h('span', { class: 'sz' }, sz), h('span', { class: cls }, txt)])));
    },
  },
  {
    id: 'headline', title: 'Headline and tags', api: 'headline(parts) · tag(kind)',
    build(cell, _t, reg) {
      // SPEC 5.2's parts: {text} and {value, format, tone, receipts}, the receipts as {id, amount} or {id, count} rows.
      const hl = headline([
        { text: 'Coders missed ' }, { value: 412, format: 'count', tone: 'accent', key: 'a', receipts: [{ id: 'not_coded', count: 300 }, { id: 'vague', count: 112 }] },
        { text: ' diagnoses worth ' },
        { value: 3184600, format: 'dollars', tone: 'accent', key: 'b', receipts: [{ id: 'no_doc', amount: 1402800 }, { id: 'not_coded', amount: 1536400 }, { id: 'vague', amount: 245400 }] },
        { text: '; ' }, { value: 1204, format: 'count', tone: 'blue', key: 'c' }, { text: ' corrections are ready to approve.' },
      ], { tag: 'div' });
      hl.el.dataset.demo = 'spec-headline';
      reg.headlines.push(hl);
      const rate = headline([
        { text: 'Queries were answered in ' }, { value: 3.5, format: 'days', tone: 'blue', key: 'd' }, { text: ' on average, ' },
        { value: 87.5, format: 'percent', tone: 'blue', key: 'p' }, { text: ' of them by the attending.' },
      ], { tag: 'div' });
      rate.el.style.fontSize = 'var(--fs-panel)';
      rate.el.dataset.demo = 'spec-rate';
      reg.headlines.push(rate);
      const was = headline(['DRG 807 weight ', { was: 0.6802, value: 0.6805, format: 'weight', tone: 'blue', key: 'w' }], { tag: 'div' });
      was.el.style.fontSize = 'var(--fs-panel)';
      reg.headlines.push(was);
      cell.append(h('div', { class: 'kit-stack' },
        hl.el,
        rate.el,
        h('div', { class: 'kit-line' }, tag('sim'), h('span', { class: 'kit-cap' }, 'synthetic figures · formats count, dollars, percent and days')),
        h('div', { class: 'kit-line' }, was.el, sourceTag('CMS-1849-CN Table 5', '2026-09-29')),
        h('div', { class: 'kit-line' }, tag('sim'), liveTag(wallNow()), sourceTag('CMS Care Compare', '2026-10-01'), tag('forecast'), tag('proposed'), tag('fixture'), tag('fill', 'Needs you'))));
    },
  },
  {
    id: 'controls', title: 'Controls', api: 'seg() · button() · keyHint()',
    build(cell) {
      const measure = seg([{ value: 'count', label: 'Count' }, { value: 'dollars', label: 'Dollars' }, { value: 'quality', label: 'Quality' }], 'count', undefined, { label: 'Measure' });
      measure.el.dataset.demo = 'measure';
      const mode = seg([{ value: 'approval', label: 'Approval' }, { value: 'auto', label: 'Auto', tone: 'blue' }], 'auto', undefined, { label: 'Mode' });
      cell.append(h('div', { class: 'kit-stack' },
        h('div', { class: 'kit-line' }, measure.el, mode.el, seg([{ value: '1', label: '1×' }, { value: '10', label: '10×' }, { value: '60', label: '60×' }], '60', undefined, { small: true, label: 'Speed' }).el),
        h('div', { class: 'kit-line' },
          button('Approve 3 corrections', { kind: 'primary' }), button('Submit the replacement claim', { kind: 'hot' }), button('Withdraw the query'),
          button('Close', { kind: 'ghost', key: 'Esc' }), button('Retry', { disabled: true })),
        h('div', { class: 'kit-line kit-cap' }, keyHint('D'), 'theme', keyHint('Space'), 'demo', keyHint('?'), 'help', keyHint('Esc'), 'close')));
    },
  },
  {
    id: 'table', title: 'Table', api: 'table({ columns, rows, sort })',
    build(cell) {
      const t = table<(typeof FINDINGS)[number]>({
        columns: [
          { key: 'csn', label: 'Encounter', render: (r) => [h('span', { class: 'mono' }, r.csn), h('small', null, r.hosp)] },
          { key: 'type', label: 'Finding', render: (r) => [r.type, h('small', null, r.change)] },
          { key: 'dollars', label: 'Dollars', format: 'signed_usd', figure: true },
          { key: 'status', label: 'Status', render: (r) => h('span', { class: 'kit-line', style: 'gap:.45rem' }, h('i', { class: `dot ${r.st}` }), r.status) },
        ],
        rows: FINDINGS,
        sort: { key: 'dollars', dir: 'desc' },
        rowKey: (r) => r.csn,
        onRow: (r) => t.select(r.csn),
        caption: h('span', { class: 'kit-line' }, tag('sim'), h('span', { class: 'kit-cap' }, 'press a head to sort, a row to select')),
        dense: true,
      });
      t.select('9100009001');
      cell.append(t.el);
    },
  },
  {
    id: 'float', title: 'Tooltip and popover', api: 'tip.show() · popover() · var(--float)',
    build(cell) {
      const spec = h('div', { class: 'tip' }, h('span', { class: 'h' }, 'DRG 871'), 'Septicemia or severe sepsis without MV over 96 hours, with MCC. Weight 1.9320.', h('div', { class: 'tags' }, sourceTag('CMS-1849-CN Table 5', '2026-09-29')));
      const pop = h('div', { class: 'pop' }, h('div', { class: 'pop-h eyebrow' }, 'Hospitals'),
        HOSPITALS.map(([n, d], i) => h('div', { class: 'row', 'aria-selected': String(i === 0) }, n, h('span', null, d))));
      const live = button('Choose a hospital', { title: 'Opens a popover' });
      live.dataset.demo = 'pop';
      popover(live, (close) => h('div', null, h('div', { class: 'pop-h eyebrow' }, 'Hospitals'), HOSPITALS.map(([n, d]) => {
        const b = h('button', { type: 'button', class: 'row' }, n, h('span', null, d));
        b.addEventListener('click', close);
        return b;
      })), { width: '28rem' });
      const hover = h('span', { class: 'tag', tabindex: '0', 'data-tip': 'A tooltip floats over the stage with var(--float), the only shadow in the app.', 'data-tip-title': 'Tooltip' }, 'Point here');
      cell.append(h('div', { class: 'kit-float' }, spec, pop), h('div', { class: 'kit-line', style: 'margin-top:var(--sp-3)' }, live, hover));
    },
  },
  {
    id: 'legend', title: 'Legend and hatching', api: 'legend(items) · hatchFill() · canvasHatch()',
    build(cell, _t) {
      const lg = legend([
        { label: 'Missed', swatch: 'solid', color: 'accent' }, { label: 'Corrected', swatch: 'solid', color: 'blue' }, { label: 'Billed', swatch: 'line', color: 'text' },
        { label: 'Expected', swatch: 'dash', color: 'ink' }, { label: 'Antibiotic', swatch: 'dot', color: 'blue' }, { label: 'Signal', swatch: 'ring', color: 'accent' },
        { label: 'Note signed', swatch: 'tick', color: 'text' },
      ]);
      const kinds: [string, 'forecast' | 'proposed' | 'failed' | 'missing', string, keyof ReturnType<typeof palette>][] = [
        ['Forecast · Simulated', 'forecast', 'ink', 'text2'], ['Proposed', 'proposed', 'blue', 'blue'], ['Failed', 'failed', 'accent', 'accent'], ['Missing data', 'missing', 'faint', 'faint'],
      ];
      const grid = h('div', { class: 'kit-hatch' });
      for (const [label, kind, cname] of kinds) {
        const svg = s('svg', { viewBox: '0 0 100 46', preserveAspectRatio: 'none' }, s('rect', { x: 0.5, y: 0.5, width: 99, height: 45, rx: 3, fill: hatchFill(kind), style: `stroke: var(--${cname === 'ink' ? 'text-2' : cname}); stroke-width: 1` }));
        const cv = h('canvas', { 'data-hatch': kind });
        grid.append(h('figure', null, h('div', { class: 'pair' }, svg, cv), h('figcaption', null, label, h('span', null, 'SVG · Canvas'))));
      }
      cell.append(h('div', { class: 'kit-stack' }, lg, grid));
    },
  },
  {
    id: 'axis', title: 'Time axis', api: 'new TimeAxis(el, { domain, layers })',
    build(cell, _t, reg) {
      const box = h('div', { class: 'kit-axis' });
      cell.append(h('div', { class: 'kit-line kit-cap' }, 'Wheel or pinch to zoom · shift and wheel to move · drag along the dates to brush · double-click for the whole range'), box);
      requestAnimationFrame(() => {
        reg.axes.push(new TimeAxis(box, { domain: [START, END], future: 'forecast', layers: [weeklyLayer()], minimap: true, label: 'Findings a week, Simulated' }));
      });
    },
  },
  {
    id: 'motion', title: 'Motion', api: 'countUp() · ringOnce() · ease.app',
    build(cell, _t, reg) {
      const fig = h('span', { class: 'fig' }, '$13,034');
      reg.figures.push(fig);
      const again = button('Count again', { onClick: () => void countUp(fig, 13034.29, { from: 6791.05, format: 'usd' }) });
      again.dataset.demo = 'count';
      const W = 160, H = 90;
      const curve = s('svg', { class: 'ease', viewBox: `-8 -8 ${W + 16} ${H + 16}` },
        s('line', { x1: 0, y1: H, x2: W, y2: H, style: 'stroke: var(--border-strong)' }),
        s('line', { x1: 0, y1: 0, x2: 0, y2: H, style: 'stroke: var(--border-strong)' }),
        s('path', { d: `M0,${H} C${0.32 * W},${H - 0.72 * H} 0,0 ${W},0`, style: 'fill: none; stroke: var(--accent); stroke-width: 2' }));
      const dot = s('svg', { width: 18, height: 18, viewBox: '0 0 18 18' }, s('circle', { cx: 9, cy: 9, r: 5, style: 'fill: var(--accent)' }));
      reg.dots.push(dot);
      const ring = button('Ring once', { onClick: () => void ringOnce(dot, { color: 'accent' }) });
      ring.dataset.demo = 'ring';
      cell.append(h('div', { class: 'kit-motion' },
        h('div', { class: 'kit-stack' }, fig, h('div', { class: 'kit-line' }, again, tag('sim'))),
        h('div', { class: 'kit-stack' }, curve, h('span', { class: 'kit-cap' }, 'cubic-bezier(.32, .72, 0, 1) · 450 to 600 ms')),
        h('div', { class: 'kit-stack' }, h('div', { class: 'dotbox' }, dot), h('div', { class: 'kit-line' }, ring, h('span', { class: 'kit-cap' }, 'once, never looping')))));
    },
  },
  {
    id: 'panel', title: 'Right panel', api: 'shell.panel.open({ title, body })',
    build(cell, _t, _reg, shell) {
      const open = button('Open the right panel', { kind: 'primary', onClick: () => openReceipt(shell) });
      open.dataset.demo = 'panel';
      cell.append(h('div', { class: 'kit-line' }, open, h('span', { class: 'kit-cap' }, 'slides in with cubic-bezier(.32, .72, 0, 1); Esc closes it')));
    },
  },
];

function openReceipt(shell: Shell): void {
  const row = (k: string, v: HTMLElement | string) => [h('dt', { class: 'eyebrow', style: 'padding-top:.2rem' }, k), h('dd', { style: 'margin:0' }, v)];
  const check = (label: string) => h('div', { class: 'kit-line', style: 'justify-content:space-between;border-bottom:1px solid var(--border);padding:.35rem 0' }, label, h('span', { class: 'mono st-ok', style: 'font-size:var(--fs-label)' }, 'passed'));
  shell.panel.open({
    eyebrow: 'Receipt · coding change · tier 2',
    title: 'Add G93.41 and N17.9, remove E87.1',
    sub: 'Encounter 9100009001 · Pinecrest Medical Center · regroups DRG 872 to 871',
    tags: [tag('sim'), sourceTag('MS-DRG v44 · CMS-1849-CN', '2026-09-29')],
    body: h('dl', { style: 'display:grid;grid-template-columns:7rem 1fr;gap:.9rem 1rem;margin:0' },
      row('Inputs', 'Progress note signed 3 Nov 11:45 AM, spans on encephalopathy and kidney injury; final codes as billed.'),
      row('Checks', h('div', null, check('Signed provider documentation'), check('Valid on the discharge date'), check('POA reported for each code'), check('Repriced once with every change'))),
      row('Rules', 'ICD-10-CM FY2027 · MS-DRG v44 · weights CMS-1849-CN, deployed here 9 Oct 2026'),
      row('Model', 'The rules engine drafted it; no model was called'),
      row('Undo', 'Withdraw before submission; after it, a reversing action')),
    foot: [button('Approve 3 corrections', { kind: 'primary' }), button('Withdraw')],
  });
}

// The view ------------------------------------------------------------------------------------------------------------------

export default defineView({
  id: 'kit',
  title: 'Kit',
  async mount(ctx) {
    const { shell } = ctx;
    const reg: Reg = { headlines: [], figures: [], dots: [], axes: [] };
    const sheet = h('div', { class: 'kit-sheet' });
    shell.body.append(sheet);
    const rows = new Map<string, HTMLElement>();
    SECS.forEach((sec, i) => {
      const row = h('div', { class: 'kit-row', 'data-row': sec.id });
      rows.set(sec.id, row);
      sheet.append(row);
      for (const theme of THEMES) {
        const cell = h('div', { class: 'kit-cell', 'data-theme': theme });
        row.append(cell);
        cell.append(head(i + 1, sec.title, sec.api, theme));
        sec.build(cell, theme, reg, shell);
      }
    });
    // Values that need the cells in the page: the swatches' hex codes and the canvas half of each hatch pair.
    for (const el of sheet.querySelectorAll<HTMLElement>('.hx[data-var]')) el.textContent = getComputedStyle(el).getPropertyValue(el.dataset.var!).trim();
    const paintHatches = () => {
      for (const cv of sheet.querySelectorAll<HTMLCanvasElement>('canvas[data-hatch]')) {
        const P = palette(cv);
        const color = { forecast: P.text2, proposed: P.blue, failed: P.accent, missing: P.faint }[cv.dataset.hatch as 'forecast'];
        const spec = cv.dataset.hatch === 'missing' ? { gap: 7, width: 0.9 } : cv.dataset.hatch === 'forecast' ? { gap: 5, width: 1 } : { gap: 5, width: 1.3 };
        const { g, w, h: hh } = fitCanvas(cv);
        g.clearRect(0, 0, w, hh);
        g.fillStyle = canvasHatch(g, color, spec);
        g.beginPath(); g.roundRect(0.5, 0.5, w - 1, hh - 1, 3); g.fill();
        g.strokeStyle = color; g.lineWidth = 1; g.stroke();
      }
    };
    requestAnimationFrame(paintHatches);
    ctx.cleanup(() => reg.axes.forEach((a) => a.destroy()));

    const n = SECS.length;
    const autoplay = new URLSearchParams(location.search).has('autoplay');
    void shell.rail.set({
      eyebrow: 'Kit · tokens and components',
      headline: ['The kit draws ', { value: n }, ' kinds of component in both themes, on a type scale of ', { value: 7 }, ' steps and a ', { value: 4 }, '-pixel grid.'],
      lede: 'Dark is the default for the big screen and D switches. Orange marks pressure and errors, blue marks corrections and room, and the status colours stay apart from both.',
      kpis: [
        { label: 'Type steps', value: 7, note: '11 to 45 px' },
        { label: 'Spacing steps', value: 8, note: '4 to 64 px' },
        { label: 'Corner radius', value: 4, unit: 'px', note: '3 on small parts' },
      ],
      sections: SECS.map((sec, i) => ({ id: sec.id, title: sec.title, meta: String(i + 1).padStart(2, '0'), body: h('span', { class: 'mono', style: 'font-size:var(--fs-label)' }, sec.api), open: i === 0 })),
      foot: 'Fira Sans, Fira Sans Condensed and Fira Mono under the SIL Open Font Licence, bundled with the app.',
    }, { animate: !autoplay });

    // Rail sections scroll the sheet to their row.
    const scrollTo = (id: string, ms = 700) => {
      const row = rows.get(id);
      if (!row) return Promise.resolve();
      const from = sheet.scrollTop, to = Math.min(row.offsetTop, sheet.scrollHeight - sheet.clientHeight);
      shell.rail.open(id);
      return tween(ms, (t) => { sheet.scrollTop = from + (to - from) * t; }).done;
    };
    shell.rail.el.addEventListener('click', (e) => {
      const sx = (e.target as Element).closest('.sx');
      if (sx instanceof HTMLElement && sx.dataset.id) void scrollTo(sx.dataset.id);
    });

    shell.strip.set({
      tags: [tag('sim')],
      legend: [
        { label: 'Findings a week', swatch: 'solid', color: 'ink' },
        { label: 'Above 140', swatch: 'solid', color: 'accent' },
        { label: 'Forecast · Simulated', swatch: 'hatch', color: 'ink', hatch: 'forecast' },
      ],
      axis: { domain: [START, END], future: 'forecast', layers: [weeklyLayer()], label: 'Findings a week, Simulated' },
    });

    const dark = (sel: string) => `.kit-cell[data-theme="dark"] [data-demo="${sel}"]`;
    const steps: Step[] = [
      step.wait(300, 'headline'),
      step.act(() => shell.rail.play()),
      step.wait(1200),
      step.camera('headline', 800, 'tags'),
      step.act(() => Promise.all(reg.headlines.map((x) => x.play()))),
      step.wait(1400),
      step.camera('controls', 700, 'controls'),
      step.highlight(`${dark('measure')} button:nth-child(2)`, { click: true, hold: 500 }),
      step.camera('table', 700, 'table'),
      step.highlight('.kit-cell[data-theme="dark"] .tbl th:nth-child(1) .th-sort', { click: true, hold: 900 }),
      step.camera('float', 700, 'float'),
      step.highlight(dark('pop'), { click: true, hold: 1600 }),
      step.act(() => { closePopovers(); }),
      step.camera('legend', 700, 'hatching'),
      step.wait(1500),
      step.camera('axis', 700, 'axis'),
      step.act(() => reg.axes[0]?.zoomRange(new Date(2026, 6, 1), new Date(2026, 11, 31), 450)),
      step.wait(1600),
      step.act(() => reg.axes[0]?.reset(450)),
      step.wait(800),
      step.camera('motion', 700, 'motion'),
      step.highlight(dark('ring'), { click: true, hold: 900 }),
      step.highlight(dark('count'), { click: true, hold: 1300 }),
      step.highlight(dark('panel'), { click: true, hold: 2600, mark: 'panel' }),
      step.act(() => shell.panel.close()),
      step.wait(700),
      step.camera('colour', 900, 'end'),
      step.wait(500),
    ];
    ctx.demo(steps, (to, ms) => scrollTo(String(to), ms));
    await wait(0);
    return {};
  },
});
