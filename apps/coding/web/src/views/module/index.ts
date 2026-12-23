// Placeholder for a module's insight page (#/module/{module}). The rail reads GET /api/headline?module= when the server
// has it; the module list comes from SPEC 3.5 and the research doc's section 10.3.

import { h } from '../../kit';
import type { Headline, ModuleKey } from '../../api';
import { placeholder } from '../placeholder';
import { defineView, type ViewContext } from '../types';

export const MODULES: { key: ModuleKey; title: string; covers: string; users: string }[] = [
  { key: 'inpatient', title: 'Inpatient DRG and clinical validation', covers: 'Principal diagnosis, CC and MCC, POA; sepsis, respiratory failure, encephalopathy, malnutrition, kidney injury and heart failure against each payer\'s criteria by date.', users: 'Coders, CDI, physician advisors' },
  { key: 'births', title: 'Births', covers: 'Mother and newborn: delivery DRGs, the 2027 labor-day and delivery codes, PC-02 and PC-07, the birth certificate and the mother-baby link.', users: "Women's services, coders, quality, registrars" },
  { key: 'quality', title: 'Quality coding', covers: 'POA accuracy, PSI 90 and HAC with failure to rescue, Elixhauser and mortality risk, eCQM data.', users: 'Quality, CDI' },
  { key: 'denials', title: 'Denials and audit defense', covers: 'Payer downgrades, RAC and MAC targets, and appeal packets that cite the rules in force on the date of service.', users: 'Denials, revenue integrity' },
  { key: 'status', title: 'Patient status', covers: 'The two-midnight rule, observation hours, and stays of 0 to 1 day.', users: 'Utilization management, physician advisors' },
  { key: 'emergency', title: 'Emergency levels', covers: "Facility levels from each hospital's guideline and professional levels from the decision making.", users: 'Revenue integrity, professional coders' },
  { key: 'profee', title: 'Professional fees', covers: 'E/M levels, modifiers 25 and 59, global periods and NCCI.', users: 'Professional coders, medical group' },
  { key: 'outpatient', title: 'Outpatient and surgery claims', covers: 'I/OCE, NCCI and MUE within licence limits, units and medical necessity.', users: 'Revenue integrity, charge capture' },
  { key: 'hcc', title: 'Risk adjustment', covers: 'CMS-HCC V28, RADV readiness, and the 2027 rule on chart reviews.', users: 'Population health, compliance' },
  { key: 'crossrecord', title: 'Cross-record consistency', covers: 'The claim against eCQM data, the problem list, certificates, registries and the state file.', users: 'Quality, registrars, informatics' },
];

async function build(ctx: ViewContext, key: string) {
  const m = MODULES.find((x) => x.key === key) ?? MODULES[0]!;
  let hl: Headline | null = null;
  try { hl = await ctx.api.headline(m.key); } catch { hl = null; }
  const others = h('div', { class: 'tags', style: 'margin-top:.2rem' },
    MODULES.filter((x) => x.key !== m.key).map((x) => {
      const b = h('button', { type: 'button', class: 'btn ghost', style: 'padding:.15rem .45rem' }, x.title);
      b.addEventListener('click', () => void ctx.navigate(`#/module/${x.key}`));
      return b;
    }));
  ctx.setScope({ serviceLine: null, encounter: null });
  return placeholder(ctx, {
    rail: {
      eyebrow: `Module · ${m.title}`,
      headline: hl?.parts ?? [`${m.title} reads the same evidence record as the other `, { value: MODULES.length - 1 }, ' modules.'],
      tags: hl?.tags,
      lede: hl?.lede ?? m.covers,
      kpis: hl?.kpis?.map((k) => ({ key: k.key, label: k.label, value: k.value, format: k.format, tone: k.tone, unit: k.unit, note: k.note, receipts: k.receipts })),
      sections: [
        { title: 'Who uses it', meta: m.key, body: m.users + '.' },
        { title: 'What it finds', body: 'Patterns by hospital, service line, physician, payer and condition, each with its dollar and quality effect in both directions.' },
        { title: 'The other modules', meta: `${MODULES.length - 1}`, body: others },
      ],
    },
    stage: { eyebrow: `Stage · ${m.title}`, text: "The module's insight page draws here." },
    strip: { axis: { domain: ['2025-10-01', '2027-04-01'], future: 'forecast', label: 'Discharges from 1 Oct 2025' }, legend: [{ label: 'Forecast · Simulated', swatch: 'hatch', color: 'ink', hatch: 'forecast' }] },
  });
}

export default defineView({
  id: 'module',
  title: 'Modules',
  async mount(ctx) {
    await build(ctx, ctx.route.params.module ?? 'inpatient');
    return { update: () => false };
  },
});
