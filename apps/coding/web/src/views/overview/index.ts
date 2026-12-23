// The Overview (#/overview, the home page): where things stand, in plain words. How many encounters were checked and how
// many codes don't match the record, critical ones first, with the payment effect both ways; which patients need
// attention; what's due soon; and the changes that take effect in the next 90 days with how ready we are. Counts follow
// Patient 360's rule (open findings; open critical findings), so the two apps agree.

import './overview.css';
import { append, fmtDate, fmtNum, glossTerms, h, moneyEffect, moneyWords, plainSection, syn, termsNote, wallNow, type Child } from '../../kit';
import { isFixtureAnswer } from '../../api';
import { defineView } from '../types';
import {
  actionsOf, daysUntil, deadlineOf, inDays, keepLive, p360Link, readAction, readFinding, rowsOf, withSavedSteps, type DemoAction,
  type Finding,
} from '../worklist/model';

/** What the Overview draws from: the findings and their actions, without the answer's own time. */
function sigOf(fr: unknown, ar: unknown): string {
  return JSON.stringify([rowsOf(fr, 'findings'), rowsOf(ar, 'items', 'actions').map((a) => [a.action_id, a.state, a.status_label, a.verbs])]);
}

type R = Record<string, unknown>;
const obj = (v: unknown): R => (v && typeof v === 'object' && !Array.isArray(v) ? (v as R) : {});
const str = (v: unknown): string => (v == null || typeof v === 'object' ? '' : String(v));

interface PatientLine {
  id: string; name: string; mrn: string; episodes: string[]; open: number; critical: number; up: number; down: number;
  due: { date: string; label: string } | null; urgent: string[]; first: Finding;
}

interface Change {
  id: string; title: string; who: string; effective: string; status: string; here: string; figures: string; todo: string;
  patients: number; major: boolean; readiness: { percent: number | null; label: string };
}

/** "1 deliveries" → "1 delivery". */
const one = (label: string) => label.replace(/^(\S+?)ies\b/, '$1y').replace(/^(\S+?[^s])s\b/, '$1');

/** The change watch's figures for what a change touches here, as one short line: "317 encounters · 36 claims". A figure
 *  "of them" stays only right after the count it is part of, and never above it. */
function figuresLine(v: unknown): string {
  const seen = new Set<string>();
  const out: string[] = [];
  let last: number | null = null;
  for (const f of Array.isArray(v) ? (v as R[]) : []) {
    const n = Number(f.value);
    const label = str(f.label);
    if (!Number.isFinite(n) || n <= 0 || !label || seen.has(`${n}`)) continue;
    if (/^of them\b/.test(label) && (last == null || n > last || out.length !== 1)) continue;
    seen.add(`${n}`);
    out.push(`${str(f.unit) === 'usd' ? fmtNum(n, 'usd') : fmtNum(n)} ${n === 1 ? one(label) : label}`);
    last = n;
    if (out.length === 2) break;
  }
  return out.join(' · ');
}

function readChange(r: R): Change {
  const ready = obj(r.readiness);
  const pct = ready.percent != null ? Number(ready.percent) : ready.total ? (Number(ready.done) / Number(ready.total)) * 100 : null;
  return {
    id: str(r.id ?? r.item_id),
    title: str(r.plain_title ?? r.title),
    who: str(r.who_publishes ?? r.publisher),
    effective: str(r.effective_on).slice(0, 10),
    status: str(r.status_label ?? r.status),
    here: str(obj(r.here).text ?? r.here),
    figures: figuresLine(obj(r.here).figures),
    todo: str(r.what_we_do),
    patients: Array.isArray(r.demo_patients) ? new Set((r.demo_patients as R[]).map((p) => str(p.pat_id))).size : Number(r.patients_affected ?? 0) || 0,
    major: str(r.importance) !== 'minor',
    readiness: { percent: pct != null && Number.isFinite(pct) ? pct : null, label: str(ready.label) },
  };
}

/** A calendar date `n` days on from another ("2026-12-16" → "2027-03-16"). */
function addDays(iso: string, n: number): string {
  const d = new Date(`${iso}T00:00:00`);
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** The next 90 days from today on the system's clock, by the change watch's rule: effective from today through 90 days
 *  on. Its own list (summary.next_90_days.item_ids) serves when it was made for today; an answer saved on an earlier
 *  day (the fixtures, the published snapshot) is counted again for today from its items, so the page never shows a
 *  window that started on another day. */
function nextChanges(v: unknown, todayIso: string): { list: Change[]; to: string } {
  const o = obj(v);
  const items = rowsOf(v, 'items').map(readChange);
  const n90 = obj(obj(o.summary).next_90_days);
  const to = addDays(todayIso, 90);
  if (Array.isArray(n90.item_ids) && str(n90.from).slice(0, 10) === todayIso) {
    const by = new Map(items.map((c) => [c.id, c]));
    return { list: n90.item_ids.map((id) => by.get(String(id))).filter((c): c is Change => !!c), to: str(n90.to).slice(0, 10) || to };
  }
  return { list: items.filter((c) => c.effective && c.effective >= todayIso && c.effective <= to), to };
}

/** The engines' kinds of finding, grouped for the chart; the Worklist shows each finding's own, finer label. */
const KIND_GROUP: Record<string, string> = {
  documented_not_coded: 'Documented, not coded',
  missing_documentation: 'Question for the physician',
  invalid_for_setting: 'Wrong code for the setting',
  record_mismatch: 'Records disagree with the chart',
  level: 'Visit level',
  level_review: 'Visit level for coder review',
  edit_failure: 'Claim edit',
  poa: 'Present-on-admission flag',
  sequencing: 'Principal diagnosis order',
  vague: 'Code too vague',
  unsupported: 'Coded without support',
};

function plural(n: number, one: string, many = `${one}s`): string {
  return `${fmtNum(n)} ${n === 1 ? one : many}`;
}

export default defineView({
  id: 'overview',
  title: 'Overview',
  plain: true,
  async mount(ctx) {
    const page = ctx.page;
    const today = wallNow();
    // Today's date on the system's wall clock (wallNow's local fields); toISOString would move it to UTC, a day ahead
    // in the evening.
    const todayIso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;
    page.append(
      h('div', { class: 'pl-eyebrow ov-eyebrow' }, `Coding command center · ${fmtDate(todayIso)} `, syn()),
      h('h1', { class: 'pl-h1' }, 'Overview'));
    const lede = h('p', { class: 'pl-lede' }, 'Reading the demo patients’ findings…');
    const content = h('div', { class: 'ov-content' });
    page.append(lede, content);

    const [fr, ar, cr] = await Promise.all([
      ctx.api.demoFindings().catch((e: Error) => e),
      ctx.api.demoActions().catch(() => null),
      ctx.api.changesPlain().catch(() => null),
    ]);
    if (ctx.signal.aborted) return {};
    if (fr instanceof Error) {
      lede.textContent = `The findings didn’t load: ${fr.message}`;
      return {};
    }
    draw(fr, ar, cr);
    // Live, the Overview reads the data again (every few seconds, and soon after a stream event for these patients) and
    // draws again only when it changed, so its counts follow the server's; a busy server's saved copy never replaces it.
    let last = sigOf(fr, ar);
    let saved = ctx.api.state.mode === 'live' && isFixtureAnswer(fr);
    const known = new Set([...rowsOf(fr, 'findings').map((r) => String(r.finding_id)), ...rowsOf(ar, 'items', 'actions').map((r) => String(r.action_id))]);
    keepLive(ctx, async () => {
      const [f2, a2, c2] = await Promise.all([ctx.api.demoFindings().catch(() => null), ctx.api.demoActions().catch(() => null),
        ctx.api.changesPlain().catch(() => null)]);
      if (!f2 || ctx.signal.aborted || (isFixtureAnswer(f2) && !saved)) return;
      saved = isFixtureAnswer(f2);
      const next = sigOf(f2, a2);
      if (next === last) return;
      last = next;
      draw(f2, a2 ?? ar, c2 ?? cr);
    }, (name, msg) => known.has(String((name === 'action' ? msg.action_id : msg.finding_id) ?? '')));
    return {};

    /** The sections under the title, from the findings, their actions and the changes; drawn again when they change. */
    function draw(fr: unknown, ar: unknown, cr: unknown): void {
      content.replaceChildren();
      const findings = rowsOf(fr, 'findings').map(readFinding).filter((f) => f.id);
      const actions = withSavedSteps(rowsOf(ar, 'items', 'actions').map(readAction).filter((a) => a.id));
      const open = findings.filter((f) => f.isOpen);
      const critical = open.filter((f) => f.critical);
      const up = open.reduce((s, f) => s + Math.max(0, f.dollars ?? 0), 0);
      const down = open.reduce((s, f) => s + Math.min(0, f.dollars ?? 0), 0);
      const atRisk = open.reduce((s, f) => s + Math.max(0, f.atRisk ?? 0), 0);
      const urgent = open.filter((f) => f.urgency);
      // Urgent is the engine's word, apart from critical: when every one is a claim set to go out tonight, say so.
      const urgentClaims = new Set(urgent.map((f) => f.urgency?.claim).filter(Boolean)).size;
      const tonight = urgent.length > 0 && urgent.every((f) => /tonight/i.test(`${f.urgency?.label} ${f.urgency?.text}`));
      const fo = obj(fr);
      const checked = obj(fo.checked ?? fo.scope ?? obj(fo.summary).checked);
      const encounters = Number(checked.encounters ?? fo.encounters_checked) || new Set(findings.map((f) => f.csn)).size;
      const patientCount = Number(checked.patients ?? fo.patients_checked) || new Set(findings.map((f) => f.patId)).size;

      // The lede: what was checked, what doesn't match (Patient 360's "code mismatches"), what it's worth both ways.
      lede.replaceChildren();
      append(lede,
        `We checked ${plural(encounters, 'encounter')} for ${plural(patientCount, 'patient')} against their charts. `,
        h('b', null, `${plural(open.length, 'code mismatch', 'code mismatches')} ${open.length === 1 ? 'is' : 'are'} open`), ' and ',
        h('b', { class: critical.length ? 'ov-crit' : '' }, `${fmtNum(critical.length)} ${critical.length === 1 ? 'is' : 'are'} critical`), '. ',
        urgent.length
          ? [h('b', { class: 'ov-urgent' }, `${fmtNum(urgent.length)} ${urgent.length === 1 ? 'is' : 'are'} urgent`),
            tonight ? (urgentClaims > 1 ? `: they are on ${fmtNum(urgentClaims)} claims set to go out tonight` : `: ${urgent.length === 1 ? 'its' : 'their'} claim is set to go out tonight`) : '', '. ']
          : null,
        up && down
          ? ['Fixing them would raise the bills by ', moneyWords(up), ' the records support but the bills leave out, and lower them by ', moneyWords(down), ' the records don’t support.']
          : down
            ? ['Fixing them would lower the bills by ', moneyWords(down), ' the records don’t support; none would raise a bill.']
            : up
              ? ['Fixing them would raise the bills by ', moneyWords(up), ' the records support but the bills leave out; none would lower a bill.']
              : 'None of them changes what a bill is paid.',
        atRisk ? [' Another ', moneyWords(atRisk), ' depends on them if a payer reviews the claims.'] : null);

      // Patients who need attention ----------------------------------------------------------------------------------
      const lines = new Map<string, PatientLine>();
      for (const f of findings) {
        const l = lines.get(f.patId) ?? { id: f.patId, name: f.patient || f.patId, mrn: f.mrn, episodes: [], open: 0, critical: 0, up: 0, down: 0, due: null, urgent: [], first: f };
        if (f.episode && !l.episodes.includes(f.episode)) l.episodes.push(f.episode);
        if (f.isOpen) {
          l.open++;
          if (f.critical) l.critical++;
          l.up += Math.max(0, f.dollars ?? 0);
          l.down += Math.min(0, f.dollars ?? 0);
          if (f.urgency && !l.urgent.includes(f.urgency.label)) l.urgent.push(f.urgency.label);
          const d = deadlineOf(f, actionsOf(f, actions));
          if (d && daysUntil(d.date, today) >= 0 && (!l.due || d.date < l.due.date || (d.date === l.due.date && l.due.label === 'Due'))) l.due = d;
        }
        lines.set(f.patId, l);
      }
      const patients = [...lines.values()].sort((a, b) => b.critical - a.critical || b.open - a.open || a.name.localeCompare(b.name));
      const attention = patients.filter((p) => p.open > 0);
      content.append(plainSection('Patients who need attention',
        `${plural(attention.length, 'patient')} with open code mismatches, critical first. The counts are Patient 360’s.`,
        h('table', { class: 'pl-tbl ov-patients' },
          h('thead', null, h('tr', null,
            h('th', null, 'Patient'), h('th', null, 'Episode'), h('th', { class: 'r' }, 'Code mismatches'), h('th', { class: 'r' }, 'Critical'),
            h('th', { class: 'r' }, 'Payment effect if fixed'), h('th', null, 'Urgent or due'), h('th', null, ''))),
          h('tbody', null, patients.map((p) => h('tr', { 'data-patient': p.id },
            h('td', null, h('b', { class: 'ov-name' }, p.name), h('span', { class: 'sub pl-mono' }, [p.mrn ? `MRN ${p.mrn}` : '', p.id].filter(Boolean).join(' · '))),
            h('td', null, p.episodes.join('; ') || '–'),
            h('td', { class: 'r pl-num', 'data-open': String(p.open) }, fmtNum(p.open)),
            h('td', { class: 'r pl-num', 'data-critical': String(p.critical) }, p.critical ? h('span', { class: 'ov-crit' }, fmtNum(p.critical)) : h('span', { class: 'pl-faint' }, '0')),
            h('td', { class: 'r' }, p.up || p.down ? [p.up ? moneyEffect(p.up) : null, p.up && p.down ? h('br') : null, p.down ? moneyEffect(p.down) : null] : h('span', { class: 'pl-muted' }, 'No change')),
            h('td', null,
              p.urgent.map((t) => h('span', { class: 'ov-urgent-line' }, h('b', null, 'Urgent. '), t)),
              p.due ? [p.due.label, h('span', { class: `sub${daysUntil(p.due.date, today) <= 7 ? ' ov-soon' : ''}` }, `${fmtDate(p.due.date)}, ${inDays(daysUntil(p.due.date, today))}`)]
                : p.urgent.length ? null : h('span', { class: 'pl-faint' }, 'None')),
            h('td', { class: 'r ov-links' },
              h('a', { class: 'pl-link', href: `#/worklist?patient=${encodeURIComponent(p.id)}` }, 'Worklist'),
              h('a', { class: 'pl-link', href: p360Link(p.id, ''), target: '_blank', rel: 'noreferrer' }, 'Patient 360 ↗'))))))));

      // What kind of mismatches: one plain chart -------------------------------------------------------------------------
      const kinds = new Map<string, { n: number; crit: number }>();
      for (const f of open) {
        const name = KIND_GROUP[f.kindCode] ?? (f.kind || 'Other');
        const k = kinds.get(name) ?? { n: 0, crit: 0 };
        k.n++;
        if (f.critical) k.crit++;
        kinds.set(name, k);
      }
      const kindRows = [...kinds].sort((a, b) => b[1].n - a[1].n || b[1].crit - a[1].crit);
      const maxKind = Math.max(1, ...kindRows.map(([, k]) => k.n));
      content.append(plainSection('What doesn’t match',
        'Open code mismatches by kind. The red part is critical; the Worklist names each one.',
        kindRows.length
          ? h('div', { class: 'ov-kinds', role: 'list' }, kindRows.map(([name, k]) => h('div', { class: 'ov-kind', role: 'listitem' },
            h('span', { class: 'ov-kind-name' }, name),
            h('span', { class: 'ov-kind-bar' },
              h('span', { class: 'ov-bar-crit', style: `width:${(k.crit / maxKind) * 100}%` }),
              h('span', { class: 'ov-bar-rest', style: `width:${((k.n - k.crit) / maxKind) * 100}%` })),
            h('span', { class: 'ov-kind-n pl-num' }, fmtNum(k.n), k.crit ? h('span', { class: 'ov-crit' }, ` · ${fmtNum(k.crit)} critical`) : null))))
          : h('p', { class: 'pl-empty' }, 'Nothing open.')));

      // Due soon -------------------------------------------------------------------------------------------------------
      // Deadlines on open findings, one line per patient, date and deadline: an action's due date names what is due, else
      // the engine's own sentence says it; the line counts the findings that must be fixed before then.
      interface DueLine { date: string; what: string; urgent?: boolean; patient: string; patId: string; findings: Finding[]; who: Set<string> }
      const dueLines = new Map<string, DueLine>();
      for (const f of open) {
        const acts = actionsOf(f, actions);
        const byDate = new Map<string, string>();
        for (const d of [f.deadline, ...acts.map((a: DemoAction) => a.due)]) {
          if (d?.date && !byDate.get(d.date)) byDate.set(d.date, d.label);
        }
        // Urgent without a deadline (the claim goes out tonight): a line for today, marked urgent.
        if (f.urgency) {
          const date = f.urgency.date || todayIso;
          const key = `${f.patId}|${date}|urgent|${f.urgency.text}`;
          const l = dueLines.get(key) ?? { date, what: f.urgency.text, urgent: true, patient: f.patient, patId: f.patId, findings: [], who: new Set<string>() };
          l.findings.push(f);
          const who = acts[0]?.whoActs || f.owner;
          if (who) l.who.add(who);
          dueLines.set(key, l);
        }
        for (const [date, label] of byDate) {
          const what = label || f.deadlineText || 'Due';
          const key = `${f.patId}|${date}|${what}`;
          const l = dueLines.get(key) ?? { date, what, patient: f.patient, patId: f.patId, findings: [], who: new Set<string>() };
          l.findings.push(f);
          const who = acts[0]?.whoActs || f.owner;
          if (who) l.who.add(who);
          dueLines.set(key, l);
        }
      }
      const soon = [...dueLines.values()].filter((d) => daysUntil(d.date, today) <= 30).sort((a, b) => a.date.localeCompare(b.date) || a.patient.localeCompare(b.patient));
      content.append(plainSection('Urgent and due soon', 'Urgent ones first, to fix or hold today; then the deadlines in the next 30 days on open code mismatches. A deadline within 7 days makes them critical.',
        soon.length
          ? h('table', { class: 'pl-tbl ov-due' },
            h('thead', null, h('tr', null, h('th', null, 'Due'), h('th', null, 'What'), h('th', null, 'Patient'), h('th', null, 'To fix before then'), h('th', null, 'Who acts'))),
            h('tbody', null, soon.map((d) => {
              const n = daysUntil(d.date, today);
              const one = d.findings.length === 1 ? d.findings[0]! : null;
              return h('tr', { 'data-due': d.date, 'data-patient': d.patId },
                h('td', { class: 'pl-num' }, d.urgent ? [h('span', { class: 'ov-urgent' }, 'Urgent'), h('span', { class: 'sub' }, inDays(n))]
                  : [fmtDate(d.date), h('span', { class: `sub${n <= 7 ? ' ov-soon' : ''}` }, inDays(n))]),
                h('td', { class: 'ov-what' }, d.what),
                h('td', null, d.patient),
                h('td', null, one
                  ? h('a', { class: 'pl-link', href: `#/worklist?f=${encodeURIComponent(one.id)}` }, one.summary)
                  : h('a', { class: 'pl-link', href: `#/worklist?patient=${encodeURIComponent(d.patId)}${d.urgent ? '&urgent=1' : ''}` }, `${fmtNum(d.findings.length)} code mismatches`)),
                h('td', null, [...d.who].join(', ') || '–'));
            })))
          : h('p', { class: 'pl-empty' }, 'No code mismatch is urgent today, and no deadline falls in the next 30 days.')));

      // The next changes: a sentence for all of them, then the ones to watch (those touching the demo patients, then the
      // soonest major ones). The Changes page has every one.
      const next = cr ? nextChanges(cr, todayIso) : { list: [], to: '' };
      const changes = next.list;
      const until = next.to;
      const checkedAt = str(obj(obj(cr).last_checked).at);
      const major = changes.filter((c) => c.major);
      const ours = changes.filter((c) => c.patients > 0);
      const ready = major.filter((c) => (c.readiness.percent ?? 0) >= 100).length;
      const watch = [...ours, ...major.filter((c) => c.patients === 0)].slice(0, 10).sort((a, b) => a.effective.localeCompare(b.effective));
      const changesLede = changes.length
        ? h('p', { class: 'ov-sentence' },
          `${plural(changes.length, 'change')} take${changes.length === 1 ? 's' : ''} effect${until ? ` by ${fmtDate(until)}` : ' in the next 90 days'}, `,
          `${fmtNum(major.length)} of them major. `,
          h('b', null, `${plural(ours.length, 'change')} touch${ours.length === 1 ? 'es' : ''} the demo patients`), '. ',
          !major.length ? ''
            : ready
              ? `${fmtNum(ready)} of the ${fmtNum(major.length)} major ones ${ready === 1 ? 'is' : 'are'} ready: rules updated, checked on test cases, signed off and live.`
              : `Ready means rules updated, checked on test cases, signed off and live; none of the ${fmtNum(major.length)} major ones is ready yet.`)
        : null;
      content.append(plainSection('Changes in the next 90 days',
        [checkedAt ? `Sources last checked ${fmtDate(checkedAt.slice(0, 10))}. ` : '', 'The ones to watch: those that touch the demo patients, then the soonest major ones.'],
        changesLede,
        watch.length
          ? h('table', { class: 'pl-tbl ov-changes' },
            h('thead', null, h('tr', null, h('th', null, 'Takes effect'), h('th', null, 'Change'), h('th', null, 'Published by'),
              h('th', null, 'What we must do'), h('th', null, 'What it touches here'), h('th', { class: 'r' }, 'Demo patients'), h('th', null, 'Readiness'))),
            h('tbody', null, watch.map((c) => h('tr', { 'data-change': c.id },
              h('td', { class: 'pl-num' }, fmtDate(c.effective), h('span', { class: 'sub' }, inDays(daysUntil(c.effective, today)))),
              h('td', null, h('a', { class: 'pl-link', href: `#/changes?id=${encodeURIComponent(c.id)}` }, c.title), c.status ? h('span', { class: 'sub' }, c.status) : null),
              h('td', null, c.who || '–'),
              h('td', { class: 'ov-todo' }, c.todo || '–'),
              h('td', { class: 'ov-here', title: c.here || null }, c.figures || h('span', { class: 'pl-faint' }, c.here ? 'See the change' : '–')),
              h('td', { class: 'r pl-num' }, c.patients ? fmtNum(c.patients) : h('span', { class: 'pl-faint' }, '0')),
              h('td', null, readinessCell(c))))))
          : h('p', { class: 'pl-empty' }, !cr ? 'The change watch didn’t answer.'
          : changes.length ? 'None of them is major or touches the demo patients; the Changes page lists every one.'
            : 'No change takes effect in the next 90 days.'),
        h('p', { class: 'ov-more' }, h('a', { class: 'pl-link', href: '#/changes' },
          changes.length > watch.length ? `All ${fmtNum(changes.length)} on the Changes page, with every change from 2025 to 2028` : 'Every change from 2025 to 2028, on the Changes page'))));

      content.append(h('p', { class: 'ov-foot pl-faint' },
        'Simulated: the patients, their records, claims and payments are made up for the demo. The code sets, coding guidelines, ',
        'payment rules and prices are the published ones; each finding cites the rule it rests on.'));
      content.append(termsNote(glossTerms(page)));
    }
  },
});

function readinessCell(c: Change): Child {
  const pct = c.readiness.percent;
  return h('div', { class: 'ov-ready' },
    pct != null ? h('span', { class: 'pl-hbar ov-ready-bar', title: `${Math.round(pct)}% ready` }, h('span', { style: `width:${Math.max(0, Math.min(100, pct))}%` })) : null,
    h('span', { class: 'ov-ready-label' }, c.readiness.label || (pct != null ? `${Math.round(pct)}% ready` : '–')));
}
