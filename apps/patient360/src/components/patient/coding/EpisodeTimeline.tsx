import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import type { CodingAccount, CodingEncounter } from '@/components/patient/coding/types';
import { fmtDay, fmtRange, fmtTime, LANES, type EvItem, type Focus, type Lane } from '@/lib/codingView';

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const GUTTER = 150;
const GAP = 64;
const PAD_R = 16;
/** The narrowest an encounter's stretch may be, so its name, account and claims fit. */
const MIN_SEG = 155;

/** How each kind of encounter is drawn: hospital stays dark, emergency and observation blue, surgery purple, visits green. */
const KIND: Record<string, { group: string; colour: string }> = {
  inpatient: { group: 'Hospital stay', colour: 'var(--ink-2)' },
  delivery: { group: 'Hospital stay', colour: 'var(--ink-2)' },
  newborn: { group: 'Hospital stay', colour: 'var(--ink-2)' },
  ed: { group: 'Emergency or observation', colour: 'var(--c-rad)' },
  observation: { group: 'Emergency or observation', colour: 'var(--c-rad)' },
  ed_obs: { group: 'Emergency or observation', colour: 'var(--c-rad)' },
  surgery: { group: 'Surgery', colour: 'var(--c-path)' },
  clinic: { group: 'Clinic or office visit', colour: 'var(--c-gen)' },
  preop: { group: 'Clinic or office visit', colour: 'var(--c-gen)' },
  prenatal: { group: 'Clinic or office visit', colour: 'var(--c-gen)' },
  postpartum: { group: 'Clinic or office visit', colour: 'var(--c-gen)' },
};
export const kindOf = (k: string) => KIND[k] ?? { group: 'Other encounter', colour: 'var(--ink-3)' };

function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T | null>(null);
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setW(el.clientWidth));
    ro.observe(el);
    setW(el.clientWidth);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

interface Seg {
  t0: number;
  t1: number;
  x0: number;
  x1: number;
  encs: CodingEncounter[];
  /** A run of short visits (prenatal care) drawn on one linear stretch, labelled together. */
  series?: boolean;
}

const at = (iso: string | null | undefined) => {
  const m = iso ? /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/.exec(iso) : null;
  return m ? Date.UTC(+m[1], +m[2] - 1, +m[3], m[4] ? +m[4] : 0, m[5] ? +m[5] : 0) : NaN;
};

/**
 * The axis: each encounter gets a stretch of the width (more for longer stays, by the square root of its hours), and
 * the time between encounters a short break marked with how long it was. Evidence that falls in a break is placed
 * in it by time.
 */
function layout(encs: CodingEncounter[], items: EvItem[], plotW: number) {
  const raw = encs
    .map((enc) => {
      const s = at(enc.start);
      let e = at(enc.end);
      if (!Number.isFinite(e) || e < s) e = s + HOUR;
      const near = items.filter((i) => i.csn === enc.csn && i.t0 >= s - DAY && i.t0 <= e + DAY).flatMap((i) => [i.t0, i.t1 ?? i.t0]);
      let a = Math.min(s, ...near);
      let z = Math.max(e, ...near);
      const pad = Math.max((z - a) * 0.03, 0.5 * HOUR);
      a -= pad;
      z += pad;
      if (z - a < 6 * HOUR) {
        const mid = (a + z) / 2;
        a = mid - 3 * HOUR;
        z = mid + 3 * HOUR;
      }
      return { t0: a, t1: z, encs: [enc] };
    })
    .filter((r) => Number.isFinite(r.t0))
    .sort((p, q) => p.t0 - q.t0);
  const merged: { t0: number; t1: number; encs: CodingEncounter[]; series?: boolean }[] = [];
  for (const r of raw) {
    const last = merged[merged.length - 1];
    if (last && r.t0 <= last.t1 + 3 * HOUR) {
      last.t1 = Math.max(last.t1, r.t1);
      last.encs.push(...r.encs);
    } else merged.push({ ...r, encs: [...r.encs] });
  }
  // Many short visits (a pregnancy's prenatal care) would each get a sliver: a run of them within two months of each
  // other shares one stretch, on a linear scale, so the hospital stays keep their room.
  const short = (m: { t0: number; t1: number }) => m.t1 - m.t0 <= 24 * HOUR;
  const runs: typeof merged = [];
  for (const m of merged) {
    const last = runs[runs.length - 1];
    if (merged.length > 5 && last && short(m) && (last.series || short(last)) && m.t0 - last.t1 <= 60 * DAY) {
      last.t1 = m.t1;
      last.encs.push(...m.encs);
      last.series = true;
    } else runs.push({ ...m, encs: [...m.encs] });
  }
  merged.splice(0, merged.length, ...runs);
  const weights = merged.map((m) => (m.series ? Math.sqrt(m.encs.length * 6) : Math.sqrt((m.t1 - m.t0) / HOUR)));
  const room = Math.max(60, plotW - GAP * Math.max(0, merged.length - 1));
  const total = weights.reduce((s, w) => s + w, 0) || 1;
  // A short stretch gets at least MIN_SEG, taken from the longer ones in proportion to their width.
  let widths = weights.map((w) => (w / total) * room);
  for (let pass = 0; pass < 4; pass++) {
    const need = widths.reduce((s, w) => s + Math.max(0, MIN_SEG - w), 0);
    const spare = widths.reduce((s, w) => s + (w > MIN_SEG ? w - MIN_SEG : 0), 0);
    if (need < 0.5 || spare <= 0) break;
    const take = Math.min(1, need / spare);
    widths = widths.map((w) => (w < MIN_SEG ? MIN_SEG : w - (w - MIN_SEG) * take));
  }
  const segs: Seg[] = [];
  let x = GUTTER;
  merged.forEach((m, i) => {
    const w = widths[i];
    segs.push({ ...m, x0: x, x1: x + w });
    x += w + GAP;
  });
  const X = (t: number): number => {
    if (!segs.length || !Number.isFinite(t)) return GUTTER;
    if (t <= segs[0].t0) return segs[0].x0;
    for (let i = 0; i < segs.length; i++) {
      const s = segs[i];
      if (t <= s.t1) return t >= s.t0 ? s.x0 + ((t - s.t0) / (s.t1 - s.t0)) * (s.x1 - s.x0) : X(s.t0);
      const n = segs[i + 1];
      if (n && t < n.t0) return s.x1 + ((t - s.t1) / (n.t0 - s.t1)) * (n.x0 - s.x1);
    }
    return segs[segs.length - 1].x1;
  };
  return { segs, X };
}

/** Day ticks for a stretch of two days or more, hour ticks for a shorter one, spaced to fit. */
function ticks(s: Seg): { t: number; label: string }[] {
  const px = s.x1 - s.x0;
  const span = s.t1 - s.t0;
  if (span >= 45 * DAY) {
    const out: { t: number; label: string }[] = [];
    const d = new Date(s.t0);
    for (let m = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1); m <= s.t1; ) {
      out.push({ t: m, label: fmtDay(new Date(m).toISOString()).replace(/^1 /, '') });
      const n = new Date(m);
      m = Date.UTC(n.getUTCFullYear(), n.getUTCMonth() + 1, 1);
    }
    const every = Math.max(1, Math.ceil(out.length / Math.max(1, Math.floor(px / 46))));
    return out.filter((_, i) => i % every === 0);
  }
  if (span >= 36 * HOUR) {
    const perDay = px / (span / DAY);
    const every = perDay >= 46 ? 1 : perDay >= 24 ? 2 : 7;
    const out: { t: number; label: string }[] = [];
    let t = Math.ceil(s.t0 / DAY) * DAY;
    for (let i = 0; t <= s.t1; t += DAY, i++) if (i % every === 0) out.push({ t, label: fmtDay(new Date(t).toISOString()) });
    return out;
  }
  const step = [1, 2, 3, 4, 6, 12].find((h) => px / (span / (h * HOUR)) >= 46) ?? 12;
  const out: { t: number; label: string }[] = [];
  for (let t = Math.ceil(s.t0 / (step * HOUR)) * step * HOUR; t <= s.t1; t += step * HOUR) out.push({ t, label: fmtTime(new Date(t).toISOString()) });
  return out;
}

const charW = 6.6;
let ctx2d: CanvasRenderingContext2D | null | undefined;

/** Width of a label in the timeline's fonts (Fira Sans 12px, Fira Mono 11px); an estimate where there is no canvas. */
function textW(text: string, mono = false): number {
  if (ctx2d === undefined) {
    try {
      // jsdom (the tests) has no canvas.
      ctx2d = /jsdom/i.test(navigator.userAgent) ? null : document.createElement('canvas').getContext('2d');
    } catch {
      ctx2d = null;
    }
  }
  if (!ctx2d) return text.length * (mono ? 6.7 : charW);
  ctx2d.font = mono ? '11px "Fira Mono", ui-monospace, monospace' : '12px "Fira Sans", system-ui, sans-serif';
  return ctx2d.measureText(text).width;
}

function fit(text: string, px: number): string {
  if (textW(text) <= px) return text;
  if (px < 30) return '';
  let n = text.length - 1;
  while (n > 1 && textW(`${text.slice(0, n)}…`) > px) n -= 1;
  return `${text.slice(0, n)}…`;
}

interface Tip {
  x: number;
  y: number;
  title: string;
  lines: string[];
}

export function EpisodeTimeline({
  encounters,
  accounts,
  items,
  cited,
  focus,
  onOpen,
  onEncounter,
  selectedCsn,
  mismatches,
}: {
  encounters: CodingEncounter[];
  accounts: CodingAccount[];
  items: EvItem[];
  /** Item keys a finding cites. */
  cited: Set<string>;
  focus: Focus | null;
  onOpen: (f: Focus) => void;
  onEncounter: (csn: string) => void;
  /** The encounter of the open finding, drawn with an outline. */
  selectedCsn: string | null;
  /** Open and critical findings by CSN, written after each encounter's label. */
  mismatches: Map<string, { open: number; critical: number }>;
}) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const [tip, setTip] = useState<Tip | null>(null);
  const plotW = Math.max(200, w - GUTTER - PAD_R);
  const { segs, X } = useMemo(() => layout(encounters, items, plotW), [encounters, items, plotW]);

  const hospital = accounts.filter((a) => a.kind === 'hospital');
  const claims = useMemo(() => [...new Map(accounts.flatMap((a) => a.claims.map((cl) => [cl.claim_id, { cl, a }] as const))).values()], [accounts]);
  const lanes = LANES.filter((l) => items.some((i) => i.lane === l.id));

  // Rows, top to bottom.
  const AXIS = 44;
  const ACC_H = hospital.length ? 26 : 0;
  // Claims sit side by side under the encounter they bill, wrapping to a second line when the stretch is full.
  const claimLayout = useMemo(() => {
    const out: { key: string; x: number; row: number; text: string; title: string; pending?: boolean }[] = [];
    for (const enc of encounters) {
      const seg = segs.find((s) => s.encs.includes(enc));
      const mine = claims.filter(({ cl, a }) => (cl.csn ? cl.csn === enc.csn : a.csns[0] === enc.csn));
      const start = X(at(enc.start));
      let x = start;
      let row = 0;
      // Professional charges that aren't on a claim yet (a PB- account): a dashed mark where the claim will be.
      for (const a of accounts.filter((y) => y.kind === 'professional' && !y.claims.length && y.csns[0] === enc.csn)) {
        const text = a.billing_status ?? 'Not on a claim yet';
        const width = textW(text) + 12;
        const left = seg ? Math.max(seg.x0, Math.min(x, seg.x1 - width)) : x;
        out.push({ key: a.account_id, x: left, row, text, title: `${a.label}${a.billing_status ? ` · ${a.billing_status}` : ''}`, pending: true });
        x = left + width + 8;
      }
      for (const { cl, a } of mine) {
        const text = `${cl.form} ${cl.claim_id}`;
        const width = textW(text, true) + 12;
        if (seg && x + width > seg.x1 && x > start) {
          row += 1;
          x = start;
        }
        const left = seg ? Math.max(seg.x0, Math.min(x, seg.x1 - width)) : x;
        out.push({
          key: `${a.account_id}:${cl.claim_id}`,
          x: left,
          row,
          text,
          title: [`${cl.form === '837I' ? 'Facility claim' : 'Professional claim'} ${cl.claim_id}`, cl.status, cl.payer, cl.billed_on ? `billed ${fmtDay(cl.billed_on, true)}` : 'not billed yet'].filter(Boolean).join(' · '),
        });
        x = left + width + 8;
      }
    }
    return out;
  }, [accounts, claims, encounters, segs, X]);
  const CLAIM_H = claimLayout.length ? 24 * (Math.max(...claimLayout.map((c) => c.row)) + 1) + 4 : 0;
  const ENC_H = 48;
  const LANE_H = 22;
  const yAcc = AXIS + 8;
  const yClaims = yAcc + ACC_H;
  const yEnc = yClaims + CLAIM_H;
  const yLanes = yEnc + ENC_H + 12;
  const H = yLanes + lanes.length * LANE_H + 4;

  const showTip = (e: React.MouseEvent, title: string, lines: string[]) => {
    const box = ref.current?.getBoundingClientRect();
    if (!box) return;
    setTip({ x: e.clientX - box.left, y: e.clientY - box.top, title, lines });
  };

  const rowName = (y: number, h: number, text: string, sub?: string, head?: boolean): ReactNode => (
    <g key={`rn-${text}`}>
      <text x={0} y={y + h / 2 + 4} className={`lane-name${head ? ' head' : ''}`}>
        {text}
        {sub && <tspan className="mono" dx={6} style={{ fill: 'var(--ink-3)' }}>{sub}</tspan>}
      </text>
    </g>
  );

  const groups = [...new Set(encounters.map((e) => kindOf(e.kind).group))];

  return (
    <div className="cd-tl" ref={ref} onMouseLeave={() => setTip(null)}>
      {w > 0 && segs.length > 0 && (
        <svg width={w} height={H} role="img" aria-label="Episode timeline: encounters, the hospital account and claims, and the evidence recorded at each encounter">
          {/* Stretches of time: each encounter's, with the breaks between them. */}
          {segs.map((s, i) => (
            <g key={`seg-${i}`}>
              <rect x={s.x0} y={AXIS} width={s.x1 - s.x0} height={H - AXIS} fill="var(--surface)" opacity={0.45} />
              <text x={s.x0 + 2} y={13} className="seg-date">
                {fit(fmtRange(new Date(s.t0 + 0.5 * HOUR).toISOString(), new Date(s.t1 - 0.5 * HOUR).toISOString()), s.x1 - s.x0)}
              </text>
              {ticks(s).map((tk) => (
                <g key={tk.t}>
                  <line x1={X(tk.t)} x2={X(tk.t)} y1={AXIS - 5} y2={H} stroke="var(--line)" strokeDasharray={s.t1 - s.t0 >= 36 * HOUR ? undefined : '1 3'} />
                  {X(tk.t) + 3 + textW(tk.label) <= s.x1 && (
                    <text x={X(tk.t) + 3} y={AXIS - 9}>
                      {tk.label}
                    </text>
                  )}
                </g>
              ))}
              <line x1={s.x0} x2={s.x1} y1={AXIS} y2={AXIS} stroke="var(--line-strong)" />
              {i < segs.length - 1 && (
                <g>
                  <path d={`M${s.x1 + GAP / 2 - 6},${AXIS + 5} l6,-10 M${s.x1 + GAP / 2},${AXIS + 5} l6,-10`} stroke="var(--ink-3)" fill="none" />
                  <text x={(s.x1 + segs[i + 1].x0) / 2} y={24} textAnchor="middle">
                    {Math.max(1, Math.round((segs[i + 1].t0 - s.t1) / DAY))} {Math.round((segs[i + 1].t0 - s.t1) / DAY) <= 1 ? 'day' : 'days'}
                  </text>
                  <text x={(s.x1 + segs[i + 1].x0) / 2} y={AXIS - 9} textAnchor="middle">
                    later
                  </text>
                </g>
              )}
            </g>
          ))}

          {/* Hospital accounts (HAR) over the encounters they cover. */}
          {ACC_H > 0 && rowName(yAcc, ACC_H - 6, 'Hospital account', undefined, true)}
          {hospital.map((a) => {
            const covered = encounters.filter((e) => a.csns.includes(e.csn));
            if (!covered.length) return null;
            const x0 = X(at(covered[0].start));
            const x1 = Math.max(x0 + 8, X(at(covered[covered.length - 1].end ?? covered[covered.length - 1].start)));
            const text = `HAR ${a.har ?? a.account_id}${a.payer ? ` · ${a.payer}` : ''}`;
            return (
              <g key={a.account_id} onMouseMove={(e) => showTip(e, `Hospital account ${a.har ?? a.account_id}`, [a.label, a.payer ?? '', a.billing_status ?? ''].filter(Boolean))}>
                <rect x={x0} y={yAcc} width={x1 - x0} height={ACC_H - 6} fill="var(--bg)" stroke="var(--ink-3)" rx={2} />
                <text x={x0 + 6} y={yAcc + 14} className="bar-label">
                  {fit(text, Math.max(x1 - x0 - 10, 180))}
                </text>
              </g>
            );
          })}

          {/* An office visit has no hospital account: it is billed on the physician group's professional claim. */}
          {ACC_H > 0 &&
            encounters
              .filter((e) => !e.har && !hospital.some((a) => a.csns.includes(e.csn)))
              .map((enc) => {
                const seg = segs.find((s) => s.encs.includes(enc));
                if (!seg || seg.series) return null;
                return (
                  <text key={`nohar-${enc.csn}`} x={seg.x0 + 4} y={yAcc + 14} style={{ fill: 'var(--ink-3)', fontSize: 11.5 }}>
                    {textW(enc.account_label ?? '') <= seg.x1 - seg.x0 - 8 ? enc.account_label : fit('No hospital account', seg.x1 - seg.x0 - 8)}
                  </text>
                );
              })}

          {/* Claims, under the encounter they bill. */}
          {CLAIM_H > 0 && rowName(yClaims, 20, 'Claims', undefined, true)}
          {claimLayout.map((c) => (
            <g key={c.key} onMouseMove={(e) => showTip(e, c.pending ? 'Not on a claim yet' : c.text, [c.title])}>
              <rect
                x={c.x}
                y={yClaims + c.row * 24 + 1}
                width={textW(c.text, !c.pending) + 12}
                height={18}
                fill="var(--bg)"
                stroke="var(--line-strong)"
                strokeDasharray={c.pending ? '3 2' : undefined}
                rx={2}
              />
              <text x={c.x + 6} y={yClaims + c.row * 24 + 14} className={c.pending ? undefined : 'mono'} style={{ fill: 'var(--ink-2)' }}>
                {c.text}
              </text>
            </g>
          ))}

          {/* Encounters as plain bars, labelled with their CSN. */}
          {rowName(yEnc + 4, 28, 'Encounters', undefined, true)}
          {segs
            .filter((s) => s.series)
            .map((s) => {
              const kinds = [...new Set(s.encs.map((e) => e.label))];
              const label = kinds.length === 1 ? `${s.encs.length} ${kinds[0].toLowerCase()}s` : `${s.encs.length} encounters`;
              const open = s.encs.reduce((n, e) => n + (mismatches.get(e.csn)?.open ?? 0), 0);
              return (
                <text key={`series-${s.t0}`} x={s.x0 + 2} y={yEnc + 11} className="bar-label">
                  {fit(`${label.charAt(0).toUpperCase()}${label.slice(1)}${open ? ` · ${open} open` : ''}`, s.x1 - s.x0 - 4)}
                </text>
              );
            })}
          {encounters.map((enc) => {
            const x0 = X(at(enc.start));
            const x1 = Math.max(x0 + 6, X(at(enc.end ?? enc.start)));
            const seg = segs.find((s) => s.encs.includes(enc));
            // A planned encounter (scheduled, not seen yet) is an outline.
            const planned = enc.status === 'planned';
            const when = planned ? `Planned for ${fmtRange(enc.start, enc.end)}` : fmtRange(enc.start, enc.end);
            if (seg?.series) {
              return (
                <rect
                  key={enc.csn}
                  className="enc-bar"
                  x={x0 - 2}
                  y={yEnc + 16}
                  width={Math.max(5, x1 - x0)}
                  height={12}
                  fill={planned ? 'var(--bg)' : kindOf(enc.kind).colour}
                  rx={1.5}
                  stroke={enc.csn === selectedCsn ? 'var(--accent)' : planned ? kindOf(enc.kind).colour : 'none'}
                  strokeWidth={enc.csn === selectedCsn ? 2 : planned ? 1.25 : 0}
                  strokeDasharray={planned && enc.csn !== selectedCsn ? '3 2' : undefined}
                  onClick={() => onEncounter(enc.csn)}
                  onMouseMove={(e) => showTip(e, `${enc.label}, CSN ${enc.csn}`, [when, [enc.department, enc.provider].filter(Boolean).join(' · '), 'Click to see its codes'].filter(Boolean))}
                />
              );
            }
            const k = kindOf(enc.kind);
            const stacked = !!seg && seg.encs.indexOf(enc) > 0;
            // A stretch too narrow for the whole label drops the CSN, then "(planned)"; both are in the tooltip.
            const options = [`${enc.label}${planned ? ' (planned)' : ''} · CSN ${enc.csn}`, `${enc.label}${planned ? ' (planned)' : ''}`, enc.label];
            const label = !seg ? options[0] : (options.find((o) => textW(o) + 4 <= seg.x1 - seg.x0) ?? enc.label);
            // The label starts at the bar, or further left when the stretch ends before the label would.
            const lx = seg ? Math.max(seg.x0, Math.min(x0, seg.x1 - textW(label) - 4)) : x0;
            const room = (seg ? seg.x1 : x1 + 200) - lx;
            const on = enc.csn === selectedCsn;
            const m = mismatches.get(enc.csn);
            const count = m ? `${m.open} open${m.critical ? `, ${m.critical} critical` : ''}` : '';
            return (
              <g
                key={enc.csn}
                className="enc-bar"
                onClick={() => onEncounter(enc.csn)}
                onMouseMove={(e) => showTip(e, `${enc.label}, CSN ${enc.csn}`, [when, [enc.department, enc.provider].filter(Boolean).join(' · '), count ? `Mismatches: ${count}` : 'No open mismatches', 'Click to see its codes'].filter(Boolean))}
              >
                <text x={lx} y={yEnc + (stacked ? 26 : 11)} className="bar-label">
                  {fit(label, room - 4)}
                </text>
                {count && (
                  // After the label when it fits, otherwise under the bar.
                  <text
                    x={textW(label) + textW(count) + 16 <= room ? lx + textW(label) + 12 : lx}
                    y={textW(label) + textW(count) + 16 <= room ? yEnc + (stacked ? 26 : 11) : yEnc + 43}
                    style={{ fill: m!.critical ? 'var(--c-alert)' : 'var(--accent-ink)', fontSize: 12 }}
                  >
                    {count}
                  </text>
                )}
                <rect
                  x={x0}
                  y={yEnc + (stacked ? 30 : 16)}
                  width={x1 - x0}
                  height={stacked ? 8 : 12}
                  fill={planned ? 'var(--bg)' : k.colour}
                  rx={2}
                  stroke={on ? 'var(--accent)' : planned ? k.colour : 'none'}
                  strokeWidth={on ? 2 : planned ? 1.25 : 0}
                  strokeDasharray={planned && !on ? '3 2' : undefined}
                />
              </g>
            );
          })}

          {/* Evidence lanes on the same axis: cited items in the accent colour, the one open in the reader in ink. */}
          <line x1={0} x2={w - PAD_R} y1={yLanes - 6} y2={yLanes - 6} stroke="var(--line)" />
          {lanes.map((l, li) => {
            const y = yLanes + li * LANE_H;
            const list = items.filter((i) => i.lane === l.id);
            const nCited = list.filter((i) => cited.has(i.key)).length;
            return (
              <g key={l.id}>
                {rowName(y, LANE_H, l.label, `${list.length}`)}
                {nCited > 0 && (
                  <text x={GUTTER - 10} y={y + LANE_H / 2 + 4} textAnchor="end" style={{ fill: 'var(--accent-ink)', fontSize: 11 }}>
                    {nCited} cited
                  </text>
                )}
                {[...list]
                  .sort((a, z) => Number(cited.has(a.key)) - Number(cited.has(z.key)))
                  .map((it) => {
                    const isCited = cited.has(it.key);
                    const on = !!focus && focus.lane === l.id && focus.id === it.key;
                    const x0 = X(it.t0);
                    const span = it.t1 !== undefined ? Math.max(5, X(it.t1) - x0) : 0;
                    const fill = on ? 'var(--ink)' : isCited ? 'var(--accent)' : it.flag ? 'var(--c-alert)' : 'var(--ink-3)';
                    const op = on || isCited ? 1 : l.id === 'vitals' ? 0.35 : 0.6;
                    return (
                      <g key={it.key}>
                        {span ? (
                          <rect x={x0} y={y + 6} width={span} height={LANE_H - 12} fill={fill} opacity={op} rx={1.5} />
                        ) : (
                          <rect x={x0 - (isCited || on ? 1.5 : 1)} y={y + (isCited || on ? 3 : 5)} width={isCited || on ? 3 : 2} height={LANE_H - (isCited || on ? 6 : 10)} fill={fill} opacity={op} />
                        )}
                        <rect
                          className="hit"
                          x={x0 - 4}
                          y={y}
                          width={Math.max(8, span + 8)}
                          height={LANE_H}
                          onClick={() => onOpen({ lane: l.id as Lane, id: it.key })}
                          onMouseMove={(e) => showTip(e, it.title, [it.detail ?? '', isCited ? 'Cited by a finding' : '', 'Click to read it'].filter(Boolean))}
                        />
                      </g>
                    );
                  })}
              </g>
            );
          })}
        </svg>
      )}
      {tip && (
        <div className="tl-tip" style={{ left: Math.min(tip.x + 14, Math.max(0, w - 330)), top: tip.y + 16 }}>
          <div className="font-medium">{tip.title}</div>
          {tip.lines.map((l) => (
            <div key={l} className="t-muted">
              {l}
            </div>
          ))}
        </div>
      )}
      <div className="cd-tl-key">
        {groups.map((g) => (
          <span key={g}>
            <span className="swatch" style={{ background: Object.values(KIND).find((k) => k.group === g)?.colour ?? 'var(--ink-3)', width: 14, height: 8 }} />
            {g}
          </span>
        ))}
        {encounters.some((e) => e.status === 'planned') && (
          <span>
            <span className="swatch" style={{ background: 'transparent', border: '1px dashed var(--ink-2)', width: 14, height: 8 }} />
            Planned, not seen yet
          </span>
        )}
        <span>
          <span className="swatch" style={{ background: 'var(--accent)', width: 3, height: 12 }} />
          Evidence a finding cites
        </span>
        <span>
          <span className="swatch" style={{ background: 'var(--ink)', width: 3, height: 12 }} />
          Open in the reader
        </span>
        <span>
          <span className="swatch" style={{ background: 'var(--c-alert)', width: 2, height: 12 }} />
          Abnormal result
        </span>
        <span className="t-faint">Time between encounters is shortened; the gaps say how long it was.</span>
      </div>
    </div>
  );
}
