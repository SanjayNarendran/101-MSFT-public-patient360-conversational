// The records built from the stay, below the strip, as slips: facility claim, professional claims, quality measures,
// certificates, the state file, the problem list, HCC, and the newborn's claim beside the mother's. Each slip says what
// kind of record it is, whether it agrees with the evidence and, where it differs, the field and how in a line or two:
// codes added read "+ R65.20, N17.9", a code replaced reads "O14.13 → O14.14", and only a code that comes off is struck.
// A slip turns "Corrected" once the actions on its findings have landed. The slips sit in one row and scroll sideways
// when the stage is narrow, so none is ever cut.

import { h, popover, type Child } from '../../kit';
import type { EncounterDetail, RecordCompare } from '../../api';
import { codeText, money, recordGroups, recordValue, sentence, X, type ActionX } from './model';
import type { ActionStore } from './panel';

const FIELD: Record<string, string> = { dx: 'Diagnosis', 'principal dx': 'Principal', 'first-listed dx': 'First listed', anemia: 'Anemia', level: 'Level', codes: 'Codes' };

const field = (f: string): string => FIELD[f] ?? sentence(f.replace(/\bdx\b/, 'diagnosis').replace(/^POA (\w+)/, (_, c: string) => `POA ${recordValue(c)}`));

// The slip's kind, in a word or two (the group's full name is in its tooltip)
const KIND: Record<string, string> = {
  facility: 'Facility claim', pro: 'Professional claim', quality: 'Quality measure', certs: 'Certificate', state: 'State file',
  problems: 'Problem list', hcc: 'HCC', newborn: 'Newborn claim',
};

/** A group's name inside a sentence: lower case, acronyms as they are ("HCC"). */
const inSentence = (label: string): string => (/^[A-Z]{2}/.test(label) ? label : label.charAt(0).toLowerCase() + label.slice(1));

const CODE = /^[A-Z0-9]{3,7}$/;
/** A value that is a list of codes, as codes; null when it is words. */
function codesOf(v: string): string[] | null {
  const parts = v.split(',').map((x) => x.trim()).filter(Boolean);
  return parts.length && parts.every((x) => CODE.test(x) && /\d/.test(x)) ? parts : null;
}
const dot = (c: string) => codeText(c);

/** How a field differs, read the way a coder says it: additions with "+", a replacement as an arrow, removals struck. */
export function diffView(rec: string, ev: string): Child {
  if (rec === ev) return h('span', { class: 'same' }, recordValue(ev));
  const absent = !rec || rec === 'absent';
  const rc = absent ? [] : codesOf(rec), ec = codesOf(ev);
  if (rc && ec) {
    const added = ec.filter((c) => !rc.includes(c)), removed = rc.filter((c) => !ec.includes(c));
    // One code for another in a one-code field (first listed, principal) is a replacement
    if (rc.length === 1 && ec.length === 1) return h('span', { class: 'diff' }, h('s', { class: 'from' }, dot(rc[0]!)), h('span', { class: 'arr' }, ' → '), h('span', { class: 'to' }, dot(ec[0]!)));
    const out: Child[] = [];
    // A removed code and an added one in the same category are a replacement
    for (const r of removed) {
      const k = added.findIndex((a) => a.slice(0, 3) === r.slice(0, 3));
      if (k >= 0) { out.push(h('span', { class: 'pair' }, h('s', { class: 'from' }, dot(r)), h('span', { class: 'arr' }, ' → '), h('span', { class: 'to' }, dot(added[k]!)))); added.splice(k, 1); }
      else out.push(h('s', { class: 'from' }, dot(r)));
    }
    if (added.length) out.push(h('span', { class: 'to' }, `+ ${added.map(dot).join(', ')}`));
    return h('span', { class: 'diff' }, out.flatMap((x, i) => (i ? [h('span', { class: 'sep' }, ' · '), x] : [x])));
  }
  // "N1831 documented by a provider": the codes it adds, then its words
  const lead = /^((?:[A-Z0-9]{3,7}(?:,\s*)?)+)\s+(.+)$/.exec(ev);
  const leadCodes = lead ? codesOf(lead[1]!.replace(/,\s*$/, '')) : null;
  if (leadCodes && (absent || !rc || !leadCodes.some((c) => rc.includes(c)))) {
    return h('span', { class: 'diff' }, h('span', { class: 'to' }, `+ ${leadCodes.map(dot).join(', ')}`), h('span', { class: 'note' }, ` · ${lead![2]}`));
  }
  if (absent) return h('span', { class: 'diff' }, h('span', { class: 'to' }, ec ? `+ ${ec.map(dot).join(', ')}` : recordValue(ev)));
  return h('span', { class: 'diff' }, h('s', { class: 'from' }, recordValue(rec)), h('span', { class: 'arr' }, ' → '), h('span', { class: 'to' }, recordValue(ev)));
}

export interface RecordsOptions {
  onFinding(id: string): void;
  onCompliance(): void;
  /** The actions, to turn a slip "Corrected" once its findings' actions have landed. */
  store?: ActionStore;
  /** Records of a linked stay (the newborn's claim), with where they open. */
  linked?: { records: RecordCompare[]; label: string; open(): void } | null;
}

type Slip = { group: string; groupLabel: string; r: RecordCompare; open?: () => void };

/** The professional claim the version control reprices: under next year's codes it is no longer the global code. */
function repricedPro(e: EncounterDetail): RecordCompare[] {
  const x = X(e), pc = x.pro_claim;
  if (e.versions.mode !== 'reprice' || !pc?.compare || pc.year <= pc.compare.year) return e.records;
  const was = pc.compare.lines.map((l) => l.code);
  return e.records.map((r) => {
    if (r.record !== 'pro_claim' || !r.items.some((it) => it.field === 'codes' && was.some((c) => it.value_record.includes(c)))) return r;
    return { ...r, label: `${pc.label}, CPT ${pc.year.replace(/^CY/, '')}`, status: 'differ', items: [{
      field: 'codes', value_record: was.join(', '),
      value_evidence: `${pc.lines.length} lines under CPT ${pc.year.replace(/^CY/, '')}, ${money(pc.total, true)}`, finding_id: '',
    }] };
  });
}

export function recordsView(e: EncounterDetail, o: RecordsOptions): HTMLElement {
  const x = X(e);
  const records = repricedPro(e);
  const groups = recordGroups({ ...e, records });
  const slips: Slip[] = [];
  for (const g of groups) for (const r of g.records) slips.push({ group: g.id, groupLabel: g.label, r });
  for (const r of o.linked?.records ?? []) slips.push({ group: 'newborn', groupLabel: o.linked!.label, r, open: o.linked!.open });
  const hasHcc = groups.some((g) => g.id === 'hcc' && g.records.length);
  const empty = groups.filter((g) => !g.records.length && !(g.id === 'hcc' && x.compliance));
  const els = slips.map((s) => slipEl(s, o));
  if (!hasHcc && x.compliance) els.push(hccSlip(x.compliance as { statement?: string; as_drafted?: { model?: string } }, o));
  const counts = h('span', { class: 'rec-sum' });
  const paint = () => {
    const differ = els.filter((el) => el.classList.contains('st-differ')).length, fixed = els.filter((el) => el.classList.contains('st-fixed')).length;
    const agree = els.filter((el) => el.classList.contains('st-agree')).length;
    const n = (v: number, w: string) => [h('b', null, String(v)), ` ${w}`];
    counts.replaceChildren(...[
      [h('b', { class: 't-accent' }, String(differ)), ` record${differ === 1 ? '' : 's'} differ${differ === 1 ? 's' : ''}`],
      fixed ? n(fixed, 'corrected') : null, n(agree, `agree${agree === 1 ? 's' : ''}`),
    ].filter((x): x is HTMLElement[] | (string | HTMLElement)[] => !!x).flatMap((x, i) => (i ? [' · ', ...x] : x)));
  };
  paint();
  // Slips follow their actions: a finding whose action has landed no longer differs
  if (o.store) {
    const off = o.store.on(() => {
      if (!row.isConnected) { off(); return; }
      els.forEach((el, i) => { const s = slips[i]; if (s) setStatus(el, s, o.store!); });
      paint();
    });
  }
  const row = h('div', { class: 'rec-slips' }, els);
  const more = h('button', { type: 'button', class: 'rec-cue' }, 'More →');
  more.addEventListener('click', () => row.scrollBy({ left: row.clientWidth * 0.8, behavior: 'smooth' }));
  const cue = () => more.classList.toggle('on', row.scrollWidth - row.scrollLeft - row.clientWidth > 6);
  row.addEventListener('scroll', cue, { passive: true });
  new ResizeObserver(cue).observe(row);
  return h('section', { class: 'enc-records', 'aria-label': 'Records built from the stay' },
    h('div', { class: 'rec-head' },
      h('span', { class: 'rec-t' }, 'Records built from the stay'), counts,
      empty.length ? h('span', { class: 'rec-none' }, `None for this stay: ${empty.map((g) => inSentence(g.label)).join(', ')}`) : null,
      more),
    row);
}

function landed(s: Slip, store: ActionStore): boolean {
  const fids = new Set(s.r.items.filter((it) => it.value_record !== it.value_evidence && it.finding_id).map((it) => it.finding_id));
  if (!fids.size || s.r.status === 'agree') return false;
  const acts = store.all().filter((a: ActionX) => (a.finding_ids ?? []).some((f) => fids.has(f)) && a.kind !== 'cdi_query' && a.kind !== 'claim_hold');
  // Every differing finding has an action that the target system took (acknowledged or done)
  return [...fids].every((f) => acts.some((a) => (a.finding_ids ?? []).includes(f) && (a.state === 'acknowledged' || a.state === 'done')));
}

function setStatus(el: HTMLElement, s: Slip, store: ActionStore | undefined): void {
  const ok = s.r.status === 'agree', fixed = !ok && !!store && landed(s, store);
  el.classList.toggle('st-agree', ok);
  el.classList.toggle('st-differ', !ok && !fixed);
  el.classList.toggle('st-fixed', fixed);
  const st = el.querySelector('.sl-st');
  if (st) st.textContent = ok ? 'Agrees' : fixed ? 'Corrected' : 'Differs';
}

/** Codes the evidence adds to one field ("dx": R65.20, N17.9, …) read as one item: "+ R65.20, N17.9, G93.41, R09.02". */
function mergeAdds(items: RecordCompare['items']): RecordCompare['items'] {
  const out: RecordCompare['items'] = [];
  for (const it of items) {
    const add = (!it.value_record || it.value_record === 'absent') && !!codesOf(it.value_evidence);
    const prev = out.find((x) => x.field === it.field && (!x.value_record || x.value_record === 'absent') && !!codesOf(x.value_evidence));
    if (add && prev) prev.value_evidence = `${prev.value_evidence}, ${it.value_evidence}`;
    else out.push({ ...it });
  }
  return out;
}

function slipEl(s: Slip, o: RecordsOptions): HTMLElement {
  const r = s.r, ok = r.status === 'agree';
  // The fields that differ first; the slip shows the first, the rest open from "+N"
  const sorted = mergeAdds(r.items).sort((a, b) => Number(a.value_record === a.value_evidence) - Number(b.value_record === b.value_evidence));
  const first = sorted[0];
  const line = (it: (typeof sorted)[number]) => h('span', { class: 'sl-f' }, h('span', { class: 'f' }, field(it.field)), ' ', ok || it.value_record === it.value_evidence ? h('span', { class: 'same' }, recordValue(it.value_evidence)) : diffView(it.value_record, it.value_evidence));
  const body = first ? line(first) : null;
  const el = h('div', { class: 'slip', 'data-record': r.record, 'data-group': s.group, title: `${s.groupLabel}: ${r.label}` },
    h('div', { class: 'sl-h' }, h('span', { class: 'sl-k' }, KIND[s.group] ?? s.groupLabel), h('span', { class: 'sl-st' }, ok ? 'Agrees' : 'Differs')),
    h('div', { class: 'sl-n' }, r.label),
    h('div', { class: 'sl-d' }, body));
  if (sorted.length > 1) {
    const btn = h('button', { type: 'button', class: 'sl-more', title: 'Every field' }, `+${sorted.length - 1}`);
    popover(btn, () => h('div', { class: 'sl-pop' }, h('div', { class: 'pop-h eyebrow' }, r.label), sorted.map((it) => h('div', { class: 'sl-pi' }, line(it)))), { label: r.label, width: '30rem', align: 'end' });
    el.querySelector('.sl-h')!.append(btn);
  }
  // A slip opens its finding (or, for a linked stay, that stay)
  const fid = first && first.value_record !== first.value_evidence ? first.finding_id : '';
  if (s.open || fid) {
    el.classList.add('click');
    el.tabIndex = 0;
    const go = () => (s.open ? s.open() : o.onFinding(fid));
    el.addEventListener('click', (ev) => { if (!(ev.target as HTMLElement).closest('.sl-more')) go(); });
    el.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') go(); });
  }
  setStatus(el, s, o.store);
  return el;
}

function hccSlip(c: { statement?: string; as_drafted?: { model?: string } }, o: RecordsOptions): HTMLElement {
  const el = h('div', { class: 'slip st-info click', 'data-group': 'hcc', tabIndex: 0, title: c.statement ?? '' },
    h('div', { class: 'sl-h' }, h('span', { class: 'sl-k' }, 'HCC'), h('span', { class: 'sl-st' }, 'Compliance view')),
    h('div', { class: 'sl-n' }, `Risk adjustment${c.as_drafted?.model ? `, CMS-HCC ${c.as_drafted.model}` : ''}`),
    h('div', { class: 'sl-d' }, h('span', { class: 'sl-f' }, h('button', { type: 'button', class: 'rec-item hcc' }, 'Open the compliance note'))));
  el.addEventListener('click', () => o.onCompliance());
  return el;
}
