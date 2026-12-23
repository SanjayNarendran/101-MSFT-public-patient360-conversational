// The rule-change horizon in the strip under the stage. Each change sits at its effective date as a block in a pile, with
// a stem back to the day it was published; proposals are hatched, expected events dashed, changes waiting for a person
// orange, other changes grey. The FY2027 weights carry two more marks: the correction notice and the day it went live in
// this system's pricer. The playhead is the as-of date for reproduction; dragging it across those days moves the claims
// they touch. Zoomed to six months or less, every pile names its lead change.

import { fmtDate, toMs, type AxisFrame, type AxisLayer } from '../../kit';
import type { CwItem, Version } from '../../api';

/** A change the scene names; short is the name when the full one has no room (the pile's tooltip has the rest). */
export interface KeyChange { id: string; label: string; short: string; item: CwItem }
export interface Pile { t: number; x: number; y0: number; y1: number; items: CwItem[]; key: KeyChange | null }

const RANK: Record<string, number> = { final: 0, correction: 0, guidance: 2, bulletin: 2, meeting: 3, expected: 4, proposed: 4 };

/** The changes the scene names: the FY2027 weights, their correction, and the January 2027 maternity codes. */
export function keyChanges(items: CwItem[]): { fr?: CwItem; cn?: CwItem; cpt?: CwItem; list: KeyChange[] } {
  const by = (re: RegExp, kind?: string[]) => items.find((i) => re.test(i.title) && (!kind || kind.includes(i.kind)));
  const fr = by(/IPPS.*final rule|final rule.*IPPS|MS-DRG v44 with the FY2027/i, ['final']) ?? by(/FY2027 IPPS/i, ['final']);
  const cn = items.find((i) => i.kind === 'correction' && /IPPS|weight|1849/i.test(i.title));
  const cpt = by(/CPT 2027/i, ['final']) ?? items.find((i) => /maternity/i.test(i.title) && i.effective_on === '2027-01-01');
  const list: KeyChange[] = [];
  if (fr) list.push({ id: fr.item_id, label: cn ? 'FY2027 weights, corrected 29 Sep' : 'FY2027 · MS-DRG v44', short: 'FY2027 weights', item: fr });
  if (cn) list.push({ id: cn.item_id, label: 'FY2027 weights, corrected 29 Sep', short: 'FY2027 weights', item: cn });
  if (cpt) list.push({ id: cpt.item_id, label: 'CPT 2027 · maternity codes', short: 'CPT 2027 maternity', item: cpt });
  return { fr, cn, cpt, list };
}

export interface HorizonState {
  /** Days to call out on the axis: the local deployment of the corrected weights. */
  deployedOn: string | null;
  /** The key change to light (a ring and its label in bold). */
  lit: string | null;
  /** Show every change's stem (when zoomed into a stretch); otherwise the key changes carry stems. */
  allStems: boolean;
  /** Zoomed to six months or less: every pile names its lead change. */
  names?: boolean;
}

/** A short name for a pile's lead change: "ICD-10-CM FY2027", "MS-DRG v44", "CMS-1849-CN", "CPT 2027", "NCCI Q1 2027";
 * a payer's bulletin is the payer's name and its kind. The pile's tooltip has the full titles. */
export function pileName(it: CwItem): string {
  const t = it.title;
  const fy = /\bFY\s?(20\d\d)\b/.exec(t)?.[1];
  const cms = /CMS-\d{4}-[A-Z]{1,3}/.exec(t)?.[0];
  if (cms) return cms;
  if (/ICD-10-CM/.test(t) && fy) return `ICD-10-CM FY${fy}`;
  const drg = /MS-DRG v(\d+)/.exec(t);
  if (drg) return `MS-DRG v${drg[1]}`;
  const cpt = /\bCPT (20\d\d)\b/.exec(t);
  if (cpt) return `CPT ${cpt[1]}`;
  const ncci = /NCCI.*?(20\d\d) Q(\d)/.exec(t);
  if (ncci) return `NCCI Q${ncci[2]} ${ncci[1]}`;
  const opps = /\b(CY20\d\d) (OPPS|physician fee schedule)/i.exec(t);
  if (opps) return `${opps[1]} ${opps[2]!.toLowerCase() === 'opps' ? 'OPPS' : 'PFS'}`;
  if (/eCQM/.test(t)) return `eCQM ${/(20\d\d)/.exec(t)?.[1] ?? ''}`.trim();
  if (/HCPCS/.test(t)) return `HCPCS ${/(January|April|July|October) (20\d\d)/.exec(t)?.slice(1).join(' ') ?? ''}`.trim();
  const payer = /^(Blue Cross NC|UnitedHealthcare|Aetna|Cigna|Humana|NC Medicaid|AmeriHealth Caritas NC|Healthy Blue|WellCare|Carolina Complete Health)\b/.exec(t);
  if (payer) return `${payer[1]} ${it.kind === 'bulletin' ? 'bulletin' : it.kind}`;
  if (it.kind === 'meeting') return t.replace(/,.*$/, '').replace(/\s+meeting$/i, '') + ' meeting';
  return t.split(/\s+/).slice(0, 3).join(' ');
}

export function horizonLayer(items: CwItem[], keys: KeyChange[], state: HorizonState, out: { piles: Pile[] }): AxisLayer {
  const piles = new Map<number, CwItem[]>();
  for (const it of items) {
    if (!it.effective_on) continue;
    const t = toMs(it.effective_on);
    const p = piles.get(t) ?? [];
    p.push(it);
    piles.set(t, p);
  }
  for (const p of piles.values()) p.sort((a, b) => (RANK[a.kind] ?? 2) - (RANK[b.kind] ?? 2));
  const keyBy = new Map(keys.map((k) => [k.id, k]));

  return (f: AxisFrame) => {
    const { g, colors: C } = f;
    const s = f.font.scale;
    const bw = 11 * s, bh = 6 * s, gap = 2 * s, base = f.y1 - 3 * s;
    const maxBlocks = Math.max(3, Math.floor((f.y1 - f.y0 - 34 * s) / (bh + gap)));
    out.piles = [];

    // What a label may not cover: the playhead, the piles and their counts, the FY marks, the deployment mark.
    type Box = [number, number, number, number];
    const taken: Box[] = [];
    const hit = (a: Box, b: Box) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
    if (f.playhead != null) {
      // The playhead's line, and the hand that drags it by its pill in the row above the axis.
      const xp = f.x(f.playhead);
      taken.push([xp - 7 * s, f.y0 - 4, xp + 7 * s, f.y1], [xp - 4 * s, f.y0 - 4, xp + 26 * s, f.y0 + 16 * s]);
    }

    // FY boundaries: a hairline at each 1 October, named beside it, on the side away from the playhead.
    g.strokeStyle = C.borderStrong;
    g.setLineDash([2 * s, 3 * s]);
    for (const y of [2025, 2026, 2027]) {
      const x = Math.round(f.x(new Date(y, 9, 1).getTime())) + 0.5;
      if (x < f.x0 || x > f.x1) continue;
      g.beginPath(); g.moveTo(x, f.y0); g.lineTo(x, f.y1); g.stroke();
      g.setLineDash([]);
      g.font = f.font.label;
      const text = `FY${y + 1}`, tw = g.measureText(text).width;
      // Beside its line, right then left; when the playhead stands on the line, clear of it and of the hand on its pill.
      const at = (lx: number): Box => [lx - 2 * s, f.y0, lx + tw + 2 * s, f.y0 + 13 * s];
      const xp = f.playhead != null ? f.x(f.playhead) : x;
      const spots = [x + 4 * s, x - 4 * s - tw, Math.max(x, xp) + 30 * s, Math.min(x, xp) - 12 * s - tw];
      const box = spots.map(at).find((b) => b[0] >= f.x0 && b[2] <= f.x1 && !taken.some((t) => hit(t, b))) ?? at(spots[0]!);
      g.fillStyle = C.faint;
      g.fillText(text, box[0] + 2 * s, f.y0 + 10 * s);
      taken.push(box);
      g.setLineDash([2 * s, 3 * s]);
    }
    g.setLineDash([]);

    const sorted = [...piles.entries()].sort((a, b) => a[0] - b[0]);
    const labels: { x: number; top: number; forms: string[]; lit: boolean; key: boolean }[] = [];
    const counts: { x: number; y: number; text: string }[] = [];
    for (const [t, pile] of sorted) {
      const x = Math.round(f.x(t));
      if (x < f.x0 - 10 || x > f.x1 + 10) continue;
      const shown = pile.slice(0, maxBlocks);
      const key = pile.map((i) => keyBy.get(i.item_id)).find(Boolean) ?? null;
      shown.forEach((it, i) => {
        const y = base - (i + 1) * (bh + gap);
        const isKey = keyBy.has(it.item_id);
        const lit = state.lit != null && state.lit === it.item_id;
        // The stem back to publication: for key changes always, for the rest when zoomed in.
        if (it.published_on && (isKey || state.allStems)) {
          const xp = Math.round(f.x(toMs(it.published_on)));
          g.strokeStyle = isKey ? (lit ? C.text : C.text2) : C.borderStrong;
          g.lineWidth = isKey ? 1.2 * s : 1;
          g.beginPath();
          g.moveTo(xp, y + bh / 2 + 0.5);
          g.lineTo(x - bw / 2, y + bh / 2 + 0.5);
          g.stroke();
          g.fillStyle = isKey ? C.text : C.text2;
          g.fillRect(xp - 1, y - 1 * s, 2 * s, bh + 2 * s);
        }
        if (it.kind === 'proposed') {
          g.fillStyle = f.hatch.blue;
          g.fillRect(x - bw / 2, y, bw, bh);
          g.strokeStyle = C.blue;
          g.lineWidth = 1;
          g.strokeRect(x - bw / 2 + 0.5, y + 0.5, bw - 1, bh - 1);
        } else if (it.kind === 'expected') {
          g.strokeStyle = C.text2;
          g.lineWidth = 1;
          g.setLineDash([2, 2]);
          g.strokeRect(x - bw / 2 + 0.5, y + 0.5, bw - 1, bh - 1);
          g.setLineDash([]);
        } else {
          g.fillStyle = it.status === 'needs_review' ? C.accent : isKey ? C.text : it.kind === 'final' || it.kind === 'correction' ? C.text2 : C.faint;
          g.fillRect(x - bw / 2, y, bw, bh);
        }
        if (lit) {
          g.strokeStyle = C.text;
          g.lineWidth = 1.5 * s;
          g.strokeRect(x - bw / 2 - 2, y - 2, bw + 4, bh + 4);
        }
      });
      const top = base - shown.length * (bh + gap);
      if (key) {
        // Longest first: the name and the pile's count, the name, the short name with the count, the short name.
        const forms = pile.length > 1 ? [`${key.label} · ${pile.length} changes`, key.label, `${key.short} · ${pile.length}`, key.short] : [key.label, key.short];
        labels.push({ x, top, forms, lit: pile.some((i) => i.item_id === state.lit), key: true });
      } else {
        if (state.names) {
          const name = pileName(pile[0]!);
          labels.push({ x, top, forms: pile.length > 1 ? [`${name} · ${pile.length}`, name] : [name], lit: false, key: false });
        }
        // A pile taller than its blocks says how many more it holds, on the strip's own colour (off the forecast hatch).
        if (pile.length > shown.length || (!state.names && pile.length >= 3)) {
          counts.push({ x, y: top - 4 * s, text: pile.length > shown.length ? `+${pile.length - shown.length}` : String(pile.length) });
        }
      }
      taken.push([x - bw / 2 - 2 * s, top - (counts.some((c) => c.x === x) ? 14 : 2) * s, x + bw / 2 + 2 * s, f.y1]);
      out.piles.push({ t, x, y0: top, y1: base, items: pile, key });
    }

    // The deployment mark's label, when shown, is placed before the names so they keep clear of it: beside its mark on the
    // right, else just past the playhead when it stands there, else on the left, wherever no pile, count or line is.
    const deployed = state.deployedOn && (state.allStems || state.lit === 'deployed') ? Math.round(f.x(toMs(state.deployedOn))) : null;
    let liveLabel: { text: string; lx: number } | null = null;
    if (deployed != null && deployed >= f.x0 && deployed <= f.x1) {
      g.font = f.font.label;
      const text = `live here ${fmtDate(state.deployedOn!).replace(/ \d{4}$/, '')}`, tw = g.measureText(text).width;
      const at = (lx: number): Box => [lx - 2 * s, base - 18 * s, lx + tw + 2 * s, base + 4 * s];
      const xp = f.playhead != null ? f.x(f.playhead) : null;
      const spots = [deployed + 6 * s, ...(xp != null && xp >= deployed - 8 * s ? [xp + 9 * s] : []), deployed - 6 * s - tw];
      const lx = spots.find((x) => x >= f.x0 && x + tw <= f.x1 && !taken.some((b) => hit(b, at(x)))) ?? spots[0]!;
      liveLabel = { text, lx };
      taken.push(at(lx));
    }

    for (const c of counts) {
      g.font = f.font.label;
      const tw = g.measureText(c.text).width;
      g.fillStyle = C.panel;
      g.fillRect(c.x - tw / 2 - 3 * s, c.y - 10 * s, tw + 6 * s, 13 * s);
      g.fillStyle = C.text2;
      g.textAlign = 'center';
      g.fillText(c.text, c.x, c.y);
      g.textAlign = 'left';
    }

    // Changes by name: the key changes first, then (zoomed in) each pile's lead change. Each takes the first free place:
    // beside its pile on one of three lines, then further out with an elbow leader, then in a shorter form (the pile's
    // tooltip has the rest). A name never covers the playhead or its pill, a pile, a count, the FY marks, the deployment
    // mark, another name or another name's leader; a leader only has to keep off the names (it may run up the playhead
    // when the pile sits under it).
    const keyFont = `600 ${(13.5 * s).toFixed(1)}px "Fira Sans Condensed"`, leadFont = `500 ${(12.5 * s).toFixed(1)}px "Fira Sans Condensed"`;
    const rows = [0, 1, 2].map((r) => f.y0 + (24 + r * 16) * s).filter((ly) => ly + 4 * s < base - 8 * s);
    const order = [...labels].sort((a, b) => Number(b.key) - Number(a.key) || Number(b.lit) - Number(a.lit) || a.x - b.x);
    const names: Box[] = [];
    for (const l of order) {
      g.font = l.key ? keyFont : leadFont;
      let placed: { text: string; lx: number; ly: number; box: Box; tw: number } | null = null;
      for (const text of l.forms) {
        const tw = g.measureText(text).width;
        const spots: number[] = [l.x + 6 * s, l.x - 6 * s - tw];
        for (const k of [1, 2, 3, 4]) spots.push(l.x + 6 * s + k * 44 * s, l.x - 6 * s - tw - k * 44 * s);
        for (const lx of spots) {
          if (lx < f.x0 + 2 || lx + tw > f.x1 - 2) continue;
          for (const ly of rows) {
            const box: Box = [lx - 3 * s, ly - 11 * s, lx + tw + 3 * s, ly + 4 * s];
            const leader: Box = [l.x - 1, ly - 4 * s, l.x + 1, l.top - 3 * s];
            if (ly + 4 * s > l.top - 2 * s) continue;
            if (taken.some((b) => hit(b, box)) || names.some((b) => hit(b, leader))) continue;
            placed = { text, lx, ly, box, tw };
            break;
          }
          if (placed) break;
        }
        if (placed) break;
      }
      if (!placed) continue;
      const { text, lx, ly, box, tw } = placed;
      taken.push(box, [l.x - 1, ly - 4 * s, l.x + 1, l.top - 3 * s]);
      names.push(box);
      const mid = ly - 4 * s;
      const edge = lx >= l.x ? lx - 3 * s : lx + tw + 3 * s;
      g.strokeStyle = l.lit ? C.text : l.key ? C.text2 : C.borderStrong;
      g.lineWidth = 1;
      g.beginPath();
      g.moveTo(l.x + 0.5, l.top - 2 * s);
      g.lineTo(l.x + 0.5, mid);
      if (Math.abs(edge - l.x) > 8 * s) g.lineTo(edge, mid);
      g.stroke();
      g.fillStyle = C.panel;
      g.fillRect(box[0], box[1], box[2] - box[0], box[3] - box[1]);
      g.fillStyle = l.lit || l.key ? (l.lit ? C.text : C.text2) : C.text2;
      g.fillText(text, lx, ly);
    }

    // The day the corrected weights went live here: a blue mark on the baseline, joined to the effective date.
    if (state.deployedOn) {
      const xd = Math.round(f.x(toMs(state.deployedOn)));
      const xe = Math.round(f.x(toMs('2026-10-01')));
      if (xd >= f.x0 && xd <= f.x1) {
        g.strokeStyle = C.blue;
        g.lineWidth = 2 * s;
        g.beginPath();
        g.moveTo(Math.max(f.x0, xe), base + 1.5 * s);
        g.lineTo(xd, base + 1.5 * s);
        g.stroke();
        g.fillStyle = C.blue;
        g.fillRect(xd - 3.5 * s, base - 5 * s, 7 * s, 7 * s);
        if (liveLabel) {
          g.font = f.font.label;
          g.fillStyle = C.blue;
          g.fillText(liveLabel.text, liveLabel.lx, base - 8 * s);
        }
      }
    }
  };
}

/** The day this system deployed the corrected FY2027 weights, from the versions with both clocks. */
export function deployedOn(versions: Version[], fallback: string | null): string | null {
  const cn = versions.find((v) => v.version_id === 'CMS-1849-CN');
  const local = (cn?.local as { deployed_on?: string | null } | undefined)?.deployed_on;
  return local ?? cn?.deployed_on ?? fallback;
}
