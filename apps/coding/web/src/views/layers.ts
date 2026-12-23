// Strip layers shared by the placeholder views: rule changes on the time axis, and an encounter's events.

import { toMs, type AxisFrame, type AxisLayer } from '../kit';
import type { CwItem, EncounterDetail } from '../api';

const ORDER: Record<string, number> = { final: 0, correction: 0, guidance: 1, bulletin: 1, meeting: 2, expected: 3, proposed: 3 };

/** Changes pile up at their effective dates, one block each, with a stem back to the date each was published.
 *  Proposals are hatched; a change waiting for a person is orange. */
export function changesLayer(items: CwItem[]): AxisLayer {
  const piles = new Map<number, CwItem[]>();
  for (const it of items) {
    if (!it.effective_on) continue;
    const t = toMs(it.effective_on);
    const pile = piles.get(t) ?? [];
    pile.push(it);
    piles.set(t, pile);
  }
  for (const pile of piles.values()) pile.sort((a, b) => (ORDER[a.kind] ?? 1) - (ORDER[b.kind] ?? 1));
  return (f: AxisFrame) => {
    const { g, colors: C } = f;
    const w = 7, hgt = 6, gap = 2, base = f.y1 - 2;
    for (const [t, pile] of piles) {
      const x = Math.round(f.x(t));
      pile.forEach((it, i) => {
        const y = base - (i + 1) * (hgt + gap);
        if (it.published_on) {
          const xp = Math.round(f.x(toMs(it.published_on)));
          g.strokeStyle = C.borderStrong;
          g.lineWidth = 1;
          g.beginPath();
          g.moveTo(xp, y + hgt / 2 + 0.5);
          g.lineTo(x - w / 2, y + hgt / 2 + 0.5);
          g.stroke();
          g.fillStyle = C.text2;
          g.fillRect(xp - 1, y, 2, hgt);
        }
        if (it.kind === 'proposed' || it.kind === 'expected') {
          g.fillStyle = f.hatch.blue;
          g.fillRect(x - w / 2, y, w, hgt);
          g.strokeStyle = C.blue;
          g.strokeRect(x - w / 2 + 0.5, y + 0.5, w - 1, hgt - 1);
        } else {
          g.fillStyle = it.status === 'needs_review' ? C.accent : C.text;
          g.fillRect(x - w / 2, y, w, hgt);
        }
      });
      if (pile.length >= 3) {
        g.font = f.font.label;
        g.fillStyle = C.text2;
        g.textAlign = 'center';
        g.fillText(String(pile.length), x, base - pile.length * (hgt + gap) - 5);
        g.textAlign = 'left';
      }
    }
  };
}

/** An encounter's events: notes at signing, medicines given, abnormal labs and the signals that fired. */
export function encounterLayer(e: EncounterDetail): AxisLayer {
  return (f: AxisFrame) => {
    const { g, colors: C } = f;
    const rows = 4, top = f.y0 + 4, rh = (f.y1 - f.y0 - 8) / rows;
    const yRow = (i: number) => top + rh * i + rh / 2;
    // Notes, at the time they were signed, with a hairline back to the time they describe.
    for (const n of e.lanes.notes) {
      if (!n.signed_ts) continue;
      const xs = f.x(toMs(n.signed_ts)), xf = f.x(toMs(n.service_from)), y = yRow(0);
      g.strokeStyle = C.borderStrong;
      g.beginPath(); g.moveTo(xf, y + 0.5); g.lineTo(xs, y + 0.5); g.stroke();
      g.fillStyle = n.spans.some((s) => s.finding_ids.length) ? C.accent : C.text;
      g.fillRect(Math.round(xs) - 2, y - 7, 4, 14);
    }
    // Medicines given
    for (const m of e.lanes.meds) {
      const x = f.x(toMs(m.ts)), y = yRow(1);
      g.fillStyle = m.group === 'antibiotic' ? C.blue : C.text2;
      g.beginPath(); g.arc(x, y, 3.2, 0, Math.PI * 2); g.fill();
    }
    // Labs outside their range
    for (const l of e.lanes.labs) for (const p of l.points) {
      if (!p.flag) continue;
      const x = f.x(toMs(p.ts)), y = yRow(2);
      g.fillStyle = C.accent;
      g.fillRect(Math.round(x) - 1, y - 6, 2, 12);
    }
    // Signals from the structured data
    for (const s of e.lanes.signals) {
      const x = f.x(toMs(s.ts)), y = yRow(3);
      g.strokeStyle = C.accent;
      g.lineWidth = 1.5;
      g.beginPath(); g.arc(x, y, 4.5, 0, Math.PI * 2); g.stroke();
      g.lineWidth = 1;
    }
  };
}
