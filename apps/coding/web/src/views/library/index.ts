// #/library: the rules and what they rest on. Every rule the checks use (GET /api/rules), grouped by kind, with its plain
// description, its source and section, the version in force and its dates; and every dated version of the code sets,
// tables and guidelines they read (GET /api/versions), with publisher, dates and the link. ?rule=<rule id> opens one
// rule; ?version=<version id> finds one version. Without an app server both come from the rules view's snapshot.

import './library.css';
import { fmtDate, h, plainSection, syn, type Child } from '../../kit';
import type { Rule, RuleVersion } from '../../api';
import { MODULE_LABEL } from '../changes/model';
import { keyWords, prose } from '../rules/detail';
import { loadRegistry, ruleDetail, type Clocks, type Registry } from '../rules/model';
import { defineView, type ViewContext } from '../types';

const KINDS: [string, string, string][] = [
  ['coding', 'Coding guideline rules', 'How the official guidelines turn a provider\'s words into codes, and the sequencing and reporting rules around them.'],
  ['setting', 'Setting rules', 'Rules that differ between hospital stays and outpatient visits, such as how an uncertain diagnosis is coded.'],
  ['edit', 'Edits', 'Claim checks: code pairs that can\'t be billed together, unit limits, and codes valid on the date.'],
  ['pricing', 'Pricing', 'How a claim is priced from its codes.'],
  ['quality', 'Quality measures', 'Which encounters a quality measure or a public report counts, and what a code does to them.'],
  ['payer_policy', 'Payer policies', 'A payer\'s own billing and review rules, each from its bulletin or policy.'],
  ['query_template', 'Query practice', 'How a question to the physician must be worded so it doesn\'t lead to an answer.'],
  ['signal', 'Clinical signals', 'Criteria in labs, vitals and the notes that suggest a condition the record may not name. A signal can only start a query to the physician; it never adds a code.'],
];

/** Each family of the knowledge base: what it is and who publishes it, in reading order. */
const FAMILIES: [string, string, string][] = [
  ['icd10cm', 'ICD-10-CM diagnosis codes', 'CDC (NCHS), with CMS'],
  ['icd10pcs', 'ICD-10-PCS hospital procedure codes', 'CMS'],
  ['cpt', 'CPT codes, by number only (the descriptions are licensed by the AMA)', 'AMA'],
  ['hcpcs', 'HCPCS codes for supplies, drugs and services', 'CMS'],
  ['coding_guideline', 'ICD-10-CM Official Guidelines for Coding and Reporting', 'CDC (NCHS) and CMS'],
  ['em_guideline', 'CPT evaluation and management guidelines', 'AMA'],
  ['query_practice', 'Guidelines for compliant physician queries', 'AHIMA and ACDIS'],
  ['msdrg', 'MS-DRG grouper', 'CMS'],
  ['msdrg_weights', 'MS-DRG weights (Table 5 of the inpatient payment rule)', 'CMS'],
  ['ccmcc', 'CC and MCC lists', 'CMS'],
  ['mce', 'Medicare Code Editor', 'CMS'],
  ['ncci', 'NCCI edits', 'CMS'],
  ['pricing_ipps', 'Inpatient payment rates (IPPS)', 'CMS'],
  ['pricing_opps', 'Outpatient payment rates (OPPS)', 'CMS'],
  ['pricing_pfs', 'Physician fee schedule', 'CMS'],
  ['pricing_rule', 'Payment rules', 'CMS'],
  ['pricing_nc_medicaid_base', 'NC Medicaid hospital DRG base rates', 'NC Medicaid'],
  ['pricing_nc_medicaid_weights', 'NC Medicaid DRG weights', 'NC Medicaid'],
  ['hcc', 'CMS-HCC risk adjustment model', 'CMS'],
  ['elixhauser', 'Elixhauser comorbidity software', 'AHRQ (HCUP)'],
  ['ahrq_qi', 'AHRQ Quality Indicators', 'AHRQ'],
  ['ecqm', 'Hospital eCQM specifications', 'CMS (eCQI)'],
  ['smm', 'Severe maternal morbidity code list', 'CDC'],
  ['vital_records', 'Birth certificate facility worksheet', 'CDC (NCHS)'],
  ['status_rule', 'Inpatient or outpatient status (the two-midnight rule)', 'CMS'],
  ['signal_criteria', 'Clinical criteria behind the signals', 'Clinical societies and agencies'],
  ['payer_policy', 'Payer policies', 'Payers'],
  ['house_rule', 'House rules', 'This health system'],
  ['profile', 'Health system profile: hospitals, payers and contracts', 'This health system'],
];

const HOSTS: [RegExp, string][] = [
  [/cms\.gov$|federalregister\.gov$/, 'CMS'], [/cdc\.gov$/, 'CDC'], [/ama-assn\.org$/, 'AMA'], [/ahrq\.gov$/, 'AHRQ'], [/healthit\.gov$/, 'CMS (eCQI)'],
  [/ahima\.org$/, 'AHIMA'], [/bcbsnc\.com$/, 'Blue Cross NC'], [/uhcprovider\.com$/, 'UnitedHealthcare'], [/aetna\.com$/, 'Aetna'],
  [/providernewsroom\.com$/, 'Cigna'], [/carolinacompletehealth\.com$/, 'Carolina Complete Health'], [/ncdhhs\.(gov|servicenowservices\.com)$/, 'NC Medicaid'],
  [/scdhhs\.gov$/, 'SC Medicaid'], [/acog\.org$/, 'ACOG'], [/who\.int$/, 'WHO'], [/kdigo\.org$/, 'KDIGO'], [/jointcommission/, 'The Joint Commission'], [/doi\.org$/, 'Journal article'],
];
const hostOf = (u?: string | null): string => { try { return u ? new URL(u).hostname.replace(/^www\./, '') : ''; } catch { return ''; } };
const publisherOf = (u?: string | null, fallback = ''): string => { const host = hostOf(u); return HOSTS.find(([re]) => re.test(host))?.[1] ?? (host || fallback); };
const lastDay = (iso?: string | null): string | null => {
  if (!iso) return null;
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number) as [number, number, number];
  return fmtDate(new Date(y, m - 1, d - 1).getTime());
};
const applies = (from?: string | null, to?: string | null): string =>
  from ? `${fmtDate(from.slice(0, 10))} ${to ? `to ${lastDay(to)}` : 'onward'}` : 'no start date';
const urlIn = (text?: string | null): string | null => text?.match(/https?:\/\/\S+/)?.[0]?.replace(/[.,;)]+$/, '') ?? null;
const docOf = (citation: string): string => citation.replace(/\s*https?:\/\/\S+/g, '').replace(/[\s.,;]+$/, '').trim();
const sectionsOf = (citation: string): string[] => {
  const m = citation.match(/Sections? ([IVX]+\.[A-Za-z0-9.]+(?:(?:,| and) [IVX]+\.[A-Za-z0-9.]+)*)/);
  return m ? m[1]!.split(/,\s*| and /).map((x) => x.trim()).filter(Boolean) : [];
};

type RV = RuleVersion & Partial<Clocks> & { body?: unknown; tests?: unknown };

export default defineView({
  id: 'library',
  title: 'Rules and sources',
  plain: true,
  async mount(ctx: ViewContext) {
    const page = ctx.page;
    const reg: Registry = await loadRegistry();
    const now = new Date();
    const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
    const inForce = (from?: string | null, to?: string | null) => !!from && from.slice(0, 10) <= today && (!to || to.slice(0, 10) > today);
    const state = (from?: string | null, to?: string | null): ['now' | 'later' | 'past', string] =>
      inForce(from, to) ? ['now', 'In force'] : from && from.slice(0, 10) > today ? ['later', 'Applies later'] : ['past', 'Past'];

    const rules = reg.rules.slice().sort((a, b) => a.title.localeCompare(b.title));
    const versions = reg.versions;
    const families = new Set(versions.map((v) => v.family));
    const search = h('input', { class: 'pl-field lb-search', type: 'search', placeholder: 'Find a rule, a code set or a source', 'aria-label': 'Find' });

    page.append(
      h('header', { class: 'lb-head' },
        h('div', { class: 'pl-eyebrow' }, h('a', { class: 'pl-link', href: '#/about' }, 'About'), ' · Rules and sources'),
        h('h1', { class: 'pl-h1' }, 'The rules, and what they rest on'),
        h('p', { class: 'pl-lede' },
          `The checks use ${rules.length} written rules and read ${versions.length} dated versions of ${families.size} code sets, tables and guidelines. `,
          'Each comes from a named source with its section, and each version keeps the dates it applies. Licensed content stays out: CPT appears by code number only, and AHA Coding Clinic is followed for its publication dates, never read.'),
        h('div', { class: 'lb-tools' },
          h('nav', { class: 'lb-jump', 'aria-label': 'On this page' },
            h('a', { class: 'pl-link', href: '#/library', 'data-jump': 'lb-rules' }, `The rules (${rules.length})`),
            h('a', { class: 'pl-link', href: '#/library', 'data-jump': 'lb-kb' }, `The knowledge base (${versions.length})`),
            h('a', { class: 'pl-link', href: '#/library', 'data-jump': 'lb-not' }, 'What isn\'t used')),
          search)),
    );
    page.querySelectorAll<HTMLAnchorElement>('[data-jump]').forEach((a) => a.addEventListener('click', (e) => {
      e.preventDefault();
      page.querySelector(`#${a.dataset.jump}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }));

    // The rules, by kind ---------------------------------------------------------------------------------------------------
    const ruleRows = new Map<string, HTMLElement>();
    const ruleSec = h('div', { id: 'lb-rules' });
    const kinds = [...KINDS, ...[...new Set(rules.map((r) => r.kind))].filter((k) => !KINDS.some(([x]) => x === k))
      .map((k) => [k, k.replace(/_/g, ' '), ''] as [string, string, string])];
    const ruleBlocks: { el: HTMLElement; rows: { el: HTMLElement; text: string }[] }[] = [];
    for (const [kind, label, means] of kinds) {
      const list = rules.filter((r) => r.kind === kind);
      if (!list.length) continue;
      const rows = list.map((r) => {
        const vs = (r.versions ?? []) as RV[];
        const cur = vs.find((v) => inForce(v.valid_from, v.valid_to)) ?? vs.find((v) => v.status === 'live') ?? vs[vs.length - 1];
        const url = urlIn(r.citation) ?? cur?.source_url ?? null;
        // The document, and its sections on a line of their own
        const full = docOf(r.citation);
        const split = full.match(/^(.*?),\s*((?:Sections?|Appendix|Chapter)\b.*)$/);
        const doc = split ? split[1]! : full;
        const secLine = split ? split[2]! : sectionsOf(r.citation).length ? `Section ${sectionsOf(r.citation).join(', ')}` : '';
        const [st, stLabel] = state(cur?.valid_from, cur?.valid_to);
        const tr = h('tr', { class: 'lb-rule', 'data-rule': r.rule_id, tabindex: '0', title: 'Open the rule' },
          h('td', null, h('span', { class: 'lb-t' }, r.title), h('span', { class: 'sub pl-mono' }, r.rule_id)),
          h('td', null, h('span', { class: 'lb-doc' }, doc || 'Our own rule'), secLine ? h('span', { class: 'sub' }, secLine) : null),
          h('td', null, cur ? [h('span', null, cur.version), h('span', { class: `sub lb-st ${st}` }, stLabel)] : '–'),
          h('td', { class: 'lb-dates' }, cur ? applies(cur.valid_from, cur.valid_to) : '–'),
          h('td', null, url ? h('a', { class: 'pl-link', href: url, target: '_blank', rel: 'noopener noreferrer' }, publisherOf(url, 'the source'))
            : /\bCPT\b|\bAMA\b/.test(full)
              ? h('span', { class: 'pl-faint', title: 'The AMA\'s CPT guidelines are licensed; the rule cites them by section.' }, 'AMA, licensed')
              : h('span', { class: 'pl-faint', title: `Kept by ${r.owner}` }, 'No public page')));
        tr.addEventListener('click', (e) => { if ((e.target as HTMLElement).closest('a')) return; void toggleRule(r.rule_id); });
        tr.addEventListener('keydown', (e) => { if (e.key === 'Enter') void toggleRule(r.rule_id); });
        ruleRows.set(r.rule_id, tr);
        return { el: tr, text: `${r.title} ${r.rule_id} ${r.citation} ${label}`.toLowerCase() };
      });
      const block = h('div', { class: 'lb-kind', 'data-kind': kind },
        h('div', { class: 'lb-kh' }, h('h3', null, label), h('span', { class: 'n' }, `${list.length} ${list.length === 1 ? 'rule' : 'rules'}`)),
        means ? h('p', { class: 'lb-means' }, means) : null,
        h('table', { class: 'pl-tbl lb-tbl' },
          h('thead', null, h('tr', null, h('th', null, 'Rule'), h('th', null, 'Source and section'), h('th', null, 'Version in force'), h('th', null, 'Applies'), h('th', null, 'Link'))),
          h('tbody', null, rows.map((x) => x.el))));
      ruleBlocks.push({ el: block, rows });
      ruleSec.append(block);
    }

    // The knowledge base, by family ------------------------------------------------------------------------------------------
    const kbSec = h('div', { id: 'lb-kb' });
    const famOrder = [...FAMILIES.map(([f]) => f), ...[...families].filter((f) => !FAMILIES.some(([x]) => x === f))];
    const versionRows = new Map<string, HTMLElement>();
    const kbBlocks: { el: HTMLElement; rows: { el: HTMLElement; text: string }[] }[] = [];
    for (const fam of famOrder) {
      const list = versions.filter((v) => v.family === fam).sort((a, b) => (a.valid_from ?? '').localeCompare(b.valid_from ?? ''));
      if (!list.length) continue;
      const [, label, pub] = FAMILIES.find(([f]) => f === fam) ?? [fam, fam.replace(/_/g, ' '), ''];
      const own = fam === 'house_rule' || fam === 'profile';
      const rows = list.map((v) => {
        const [st, stLabel] = state(v.valid_from, v.valid_to);
        const tr = h('tr', { 'data-version': v.version_id },
          h('td', null, h('span', null, v.label), v.label !== v.version_id ? h('span', { class: 'sub pl-mono' }, v.version_id) : null),
          h('td', null, publisherOf(v.source_url, pub) || pub),
          h('td', { class: 'lb-dates' }, applies(v.valid_from, v.valid_to), h('span', { class: `sub lb-st ${st}` }, stLabel)),
          h('td', { class: 'lb-dates' }, v.published_on ? fmtDate(v.published_on) : h('span', { class: 'pl-faint' }, 'not given')),
          h('td', null, v.source_url ? h('a', { class: 'pl-link', href: v.source_url, target: '_blank', rel: 'noopener noreferrer' }, hostOf(v.source_url))
            : h('span', { class: 'pl-faint' }, own ? 'kept here' : '–')));
        versionRows.set(v.version_id, tr);
        return { el: tr, text: `${label} ${v.label} ${v.version_id} ${pub} ${hostOf(v.source_url)}`.toLowerCase() };
      });
      const block = h('div', { class: 'lb-fam', 'data-family': fam },
        h('div', { class: 'lb-kh' }, h('h3', null, label), h('span', { class: 'n' }, `${pub ? `${pub} · ` : ''}${list.length} ${list.length === 1 ? 'version' : 'versions'}`),
          own ? syn() : null),
        h('table', { class: 'pl-tbl lb-tbl lb-vtbl' },
          h('thead', null, h('tr', null, h('th', null, 'Version'), h('th', null, 'Publisher'), h('th', null, 'Applies'), h('th', null, 'Published'), h('th', null, 'Link'))),
          h('tbody', null, rows.map((x) => x.el))));
      kbBlocks.push({ el: block, rows });
      kbSec.append(block);
    }

    page.append(
      plainSection('The rules', `${rules.length} rules in ${ruleBlocks.length} kinds · press a rule for its full text and versions`, ruleSec),
      plainSection('The knowledge base', `${versions.length} dated versions in ${families.size} families`, kbSec),
      h('section', { class: 'pl-sec', id: 'lb-not' },
        h('div', { class: 'pl-sec-head' }, h('h2', { class: 'pl-sec-title' }, 'What isn\'t used'), h('span', { class: 'pl-sec-note' }, 'licensed content')),
        h('dl', { class: 'pl-kv lb-not' },
          h('dt', null, 'AHA Coding Clinic'),
          h('dd', null, 'The American Hospital Association\'s quarterly coding advice is licensed. The change watch follows its publication dates so a coder knows when a new issue is out; its content is never read or used by a rule.'),
          h('dt', null, 'CPT descriptions'),
          h('dd', null, 'The AMA licenses the CPT descriptions. CPT codes appear here by number, with short labels of our own.'))),
    );

    // Find -------------------------------------------------------------------------------------------------------------------
    search.addEventListener('input', () => {
      const q = search.value.trim().toLowerCase();
      page.querySelectorAll('.lb-detail').forEach((d) => d.remove());
      page.querySelectorAll('.lb-rule.on').forEach((r) => r.classList.remove('on'));
      for (const b of [...ruleBlocks, ...kbBlocks]) {
        let any = false;
        for (const r of b.rows) { const on = !q || r.text.includes(q); r.el.hidden = !on; any ||= on; }
        b.el.hidden = !any;
      }
    });

    // One rule, opened in place ------------------------------------------------------------------------------------------------
    async function toggleRule(id: string, scroll = false): Promise<void> {
      const tr = ruleRows.get(id);
      if (!tr) return;
      const open = tr.nextElementSibling?.classList.contains('lb-detail');
      page.querySelectorAll('.lb-detail').forEach((d) => d.remove());
      page.querySelectorAll('.lb-rule.on').forEach((r) => r.classList.remove('on'));
      if (open && !scroll) return;
      tr.classList.add('on');
      const r = (await ruleDetail(reg, id)) ?? reg.rules.find((x) => x.rule_id === id) ?? null;
      if (!r || ctx.signal.aborted) return;
      tr.after(h('tr', { class: 'lb-detail' }, h('td', { colspan: 5 }, ruleDetailView(r))));
      if (scroll) { tr.scrollIntoView({ block: 'start', behavior: 'auto' }); page.parentElement?.scrollBy(0, -96); }
    }

    function ruleDetailView(r: Rule): HTMLElement {
      const vs = (r.versions ?? []) as RV[];
      const cur = vs.find((v) => inForce(v.valid_from, v.valid_to)) ?? vs[vs.length - 1];
      const body = (cur?.body ?? null) as Record<string, unknown> | null;
      const rows: Child[] = [];
      for (const [k, v] of Object.entries(body ?? {})) {
        if (k === 'citation' || v == null || (k === 'action' && typeof body?.action_text === 'string')) continue;
        const name = k === 'action_text' ? 'Action' : keyWords(k);
        rows.push(h('dt', null, name[0]!.toUpperCase() + name.slice(1)), h('dd', null, prose(v)));
      }
      const tests = Array.isArray(cur?.tests) ? cur!.tests.length : typeof cur?.tests === 'number' ? cur.tests : 0;
      return h('div', { class: 'lb-open' },
        h('div', { class: 'lb-open-main' },
          h('p', { class: 'lb-cite' }, docOf(r.citation)),
          cur?.change_note ? h('p', { class: 'pl-muted' }, cur.change_note) : null,
          rows.length ? h('dl', { class: 'pl-kv lb-body' }, rows) : null),
        h('div', { class: 'lb-open-side' },
          h('dl', { class: 'pl-kv' },
            h('dt', null, 'Kept by'), h('dd', null, r.owner),
            h('dt', null, 'Used in'), h('dd', null, r.module === 'all' ? 'every module' : MODULE_LABEL[r.module] ?? r.module),
            h('dt', null, 'Tests'), h('dd', null, tests ? `${tests} worked ${tests === 1 ? 'example' : 'examples'}` : 'none yet'),
            cur?.approved_by ? [h('dt', null, 'Approved by'), h('dd', null, cur.approved_by.replace(/ \(Simulated\)/, ''), /simulated/i.test(cur.approved_by) ? [' ', syn()] : null)] : null),
          h('div', { class: 'lb-vers' }, h('span', { class: 'pl-label' }, 'Versions'),
            vs.map((v) => h('div', null, h('b', null, v.version), ` ${applies(v.valid_from, v.valid_to)}`, h('span', { class: 'pl-faint' }, ` · ${v.status}`))))));
    }

    // ?rule= and ?version= ---------------------------------------------------------------------------------------------------------
    function openFrom(q: URLSearchParams): void {
      const ruleQ = q.get('rule'), versionQ = q.get('version');
      if (ruleQ && ruleRows.has(ruleQ)) { void toggleRule(ruleQ, true); return; }
      if (versionQ && versionRows.has(versionQ)) {
        page.querySelectorAll('tr.on').forEach((x) => x.classList.remove('on'));
        const tr = versionRows.get(versionQ)!;
        tr.classList.add('on');
        tr.scrollIntoView({ block: 'center' });
      }
    }
    openFrom(ctx.route.query);
    return { update(route) { openFrom(route.query); } };
  },
});
