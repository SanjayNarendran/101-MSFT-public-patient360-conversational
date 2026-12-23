// The encounter replay (#/encounter/{csn}): the stay as one strip, read like a fetal monitor or an ICU chart. The rail
// tells the story and carries the ladder (billed against one reprice with every change); the stage holds the replay
// controls, the version control, the strip with its lanes, the clinic conversation where there is one, the records built
// from the stay and the legend. Findings open in the right panel with their receipts and their actions.

import './encounter.css';
import { button, fmtClock, fmtDate, fmtNum, h, legend, ringOnce, seg, tag, toMs, wallNow, type Child, type HeadlinePart, type SegHandle } from '../../kit';
import type { ActionVerb, EncounterDetail, Filters, Finding } from '../../api';
import { defineView } from '../types';
import { lanesFor, type DrawCtx, type Hit, type Moment } from './lanes';
import { codeRows, codeText, domainOf, evidenceThread, ladders, liveRows, money, pc08Line, RECORD_WORDS, servedHeadline, SETTING_WORDS, signedByAnswers, stayLength, waitingOf, X, type ActionX, type CodeRow, type EncX } from './model';
import { EncStrip } from './strip';
import { contrastCard, facilityBlock, LadderView, proClaimBlock } from './ladder';
import { recordsView } from './records';
import { ActionStore, codePanel, compliancePanel, findingPanel, findingRow, findingsListPanel, notePanel, revealActions, signalPanel, transcriptPanel } from './panel';
import { alternatives, applyReplay, defaultState, isDefault, queryWith, replayOptions, shortVersion, stateFromQuery, VersionControl, versionsLine, type ReplayResult, type VersionState } from './versions';
import { Conversation } from './conversation';
import { demoFor, type DemoApi } from './demo';

/** The scene's camera may glide into this view (u1a-scene reads this). */
export const sceneCamera = true;

const RATES = [60e3, 2 * 60e3, 5 * 60e3, 10 * 60e3, 15 * 60e3, 30 * 60e3, 3600e3, 2 * 3600e3, 3 * 3600e3, 4 * 3600e3, 6 * 3600e3, 8 * 3600e3, 12 * 3600e3, 24 * 3600e3];
const near = (v: number) => RATES.reduce((a, b) => (Math.abs(Math.log(b / v)) < Math.abs(Math.log(a / v)) ? b : a));
const rateLabel = (r: number) => (r >= 3600e3 ? `${r / 3600e3} h/s` : `${r / 60e3} min/s`);

export default defineView({
  id: 'encounter',
  title: 'Encounter',
  async mount(ctx) {
    const csn = ctx.route.params.csn || '9100000001';
    let base: EncX;
    try {
      base = X(await ctx.api.encounter(csn));
    } catch (err) {
      await ctx.shell.rail.set({ eyebrow: 'Encounter', headline: [`No encounter ${csn} was found.`], lede: String((err as Error).message ?? err) });
      return {};
    }
    if (ctx.signal.aborted) return {};
    ctx.shell.layout({ strip: false });
    ctx.setScope({ hospital: base.hospital.hospital_id, encounter: { csn: base.csn, label: `Encounter ${base.csn}` } });
    const autoplay = new URLSearchParams(location.search).has('autoplay');

    // The rules a link asks for (?mode=&as_of=&version=, the replay API's names) apply before the first paint
    const { alts } = await alternatives(ctx.api, base);
    if (ctx.signal.aborted) return {};
    const asked = stateFromQuery(ctx.route.query, base, alts);
    let opened: ReplayResult | null = null;
    if (asked && !isDefault(asked, base)) {
      try { opened = applyReplay(base, await ctx.api.replay(base.csn, replayOptions(asked, base)), asked); } catch { opened = null; }
      if (ctx.signal.aborted) return {};
    }

    // State -------------------------------------------------------------------------------------------------------
    // e0 is the stay under the rules chosen; e is the same with what the actions have done since (a draft note signed
    // with an answer), and the code rows add the codes a signed answer brings
    let e0: EncX = opened?.e ?? base;
    const store = new ActionStore(e0.actions);
    const overlay = (x: EncX): EncX => {
      const signed = signedByAnswers(x, store.all());
      if (!signed.size) return x;
      return { ...x, lanes: { ...x.lanes, notes: x.lanes.notes.map((n) => (!n.signed_ts && signed.has(n.note_id) ? { ...n, signed_ts: signed.get(n.note_id)! } : n)) } };
    };
    let e: EncX = overlay(e0);
    let rows: CodeRow[] = liveRows(e, codeRows(e), store.all());
    let ladViews: LadderView[] = [];
    let focus: string | null = null;

    // Stage skeleton ------------------------------------------------------------------------------------------------
    const clock = h('div', { class: 'enc-clock' });
    const where = h('div', { class: 'enc-where' });
    const caption = h('div', { class: 'enc-caption', 'aria-live': 'polite' });
    const playBtn = button('Replay the stay', { kind: 'primary', key: 'P', onClick: () => togglePlay() });
    playBtn.classList.add('enc-play');
    const span = () => domainOf(e)[1] - domainOf(e)[0];
    const rates = () => [near(span() / 60), near(span() / 20), near(span() / 7)].filter((r, i, a) => a.indexOf(r) === i);
    let speed = rates()[Math.min(1, rates().length - 1)]!;
    let speedSeg: SegHandle<string> | null = null;
    const speedHost = h('span', { class: 'enc-speed' });
    const makeSpeed = () => {
      const rs = rates();
      speed = rs[Math.min(1, rs.length - 1)]!;
      speedSeg = seg(rs.map((r) => ({ value: String(r), label: rateLabel(r), title: `${rateLabel(r).replace('/s', '')} of the stay each second` })), String(speed),
        (v) => { speed = Number(v); strip.setSpeed(speed); }, { label: 'Replay speed', small: true });
      speedHost.replaceChildren(speedSeg.el);
    };
    const vcHost = h('div', { class: 'enc-vc' });
    const selHost = h('div', { class: 'enc-sel' });
    const header = h('div', { class: 'enc-head' },
      h('div', { class: 'enc-when' }, clock, where),
      h('div', { class: 'enc-ctl' }, playBtn, speedHost),
      h('span', { class: 'spacer' }), vcHost);
    const stripHost = h('div', { class: 'enc-striphost' });
    const convHost = h('div', { class: 'enc-convhost' });
    const recHost = h('div', { class: 'enc-rechost' });
    const legendHost = h('div', { class: 'enc-legend' });
    const root = h('div', { class: `enc t-${e.template}` }, header, h('div', { class: 'enc-capline' }, caption, linkChip(e, (r) => void ctx.navigate(r)), selHost), stripHost, convHost, recHost, legendHost);
    ctx.shell.body.append(root);

    // Panel -----------------------------------------------------------------------------------------------------------
    const act = async (a: ActionX, verb: string) => {
      const v = verb as ActionVerb;
      let simulated = ctx.api.state.mode !== 'live';
      try {
        const msg = await ctx.api.act(a.action_id, v);
        if (!simulated && msg?.state) store.apply({ ...msg, detail: msg.detail ?? {} });
        if (!simulated && msg?.action) store.refresh(msg.action as ActionX);
      } catch {
        simulated = true;
        ctx.stream.emitLocal('action', { action_id: a.action_id, state: NEXT[v], ts: nowTs(), detail: { by: 'you', simulated: true } });
      }
      if (simulated) followScript(a.action_id, NEXT[v]);
    };
    const followScript = (id: string, after: string) => {
      // The fixture connector: after a person's verb, the target system answers from the case's script
      const a = store.get(id);
      const life = a?.lifecycle ?? a?.script;
      if (!life?.length) return;
      const at = life.findIndex((s, k) => s.state === after && k > 0);
      let i = at >= 0 ? at + 1 : 0;
      const next = () => {
        const s = life[i];
        if (!s || ctx.signal.aborted) return;
        if (s.state === 'retrying') return; // a person fixes it and sends it again
        // The target system answers now; a step the script dates on another day (the remittance) keeps its date
        const ts = s.offset_s != null ? nowTs() : s.ts;
        ctx.stream.emitLocal('action', { action_id: id, state: s.state as ActionX['state'], ts, detail: s.detail });
        i++;
        if (s.state === 'rejected') return;
        setTimeout(next, s.state === 'submitted' ? 1600 : 1200);
      };
      setTimeout(next, 1100);
    };
    // The stream: a step of an action on this stay, or a draft the agent just made for it. Live, the stay's actions are
    // then read again as a list (a burst of steps reads once), for what each now waits on, its receipt, and new drafts
    const live = () => ctx.api.state.mode === 'live';
    let syncing = 0;
    const syncActions = () => {
      if (!live() || syncing) return;
      syncing = window.setTimeout(() => {
        syncing = 0;
        void ctx.api.actions({ csn: e.csn, limit: 100 } as unknown as Filters).then((list) => {
          if (ctx.signal.aborted) return;
          for (const a of list as ActionX[]) {
            if (store.has(a.action_id)) store.refresh(a);
            else if (a.csn === e.csn) store.add(a);
          }
        }).catch(() => {});
      }, 250);
    };
    ctx.on('action', (m) => {
      if (store.has(m.action_id)) store.apply(m);
      else if (!(m.new && m.csn === e.csn)) return;
      syncActions();
    });
    const deps = {
      store, act: (a: ActionX, verb: string) => void act(a, verb),
      openNote: (id: string, fid: string) => openNote(id, fid), openTranscript: (id: string, fid: string) => openTranscript(id, fid),
    };
    const openFinding = (id: string) => {
      const f = e.findings.find((x) => x.finding_id === id);
      if (!f) return;
      focus = id;
      strip.select(rows.find((r) => r.findingId === id)?.id ?? id);
      ctx.shell.panel.open(findingPanel(e, f, deps));
      // The thread ends on the ladder: the rung this finding moves the claim to
      window.setTimeout(() => { for (const l of ladViews) l.pulse(id); }, 450);
    };
    const openNote = (id: string, fid: string | null = focus) => {
      const n = e.lanes.notes.find((x) => x.note_id === id);
      if (!n) return;
      strip.select(id);
      ctx.shell.panel.open(notePanel(e, n, fid, fid ? () => openFinding(fid) : undefined));
    };
    const openTranscript = (id: string, fid: string | null = focus) => {
      const t = e.lanes.transcripts.find((x) => x.transcript_id === id);
      if (t) ctx.shell.panel.open(transcriptPanel(e, t, fid));
    };
    ctx.shell.panel.onClose(() => { focus = null; strip.select(null); strip.redraw(); });
    const onPick = (hit: Hit) => {
      if (hit.kind === 'note') openNote(hit.id);
      else if (hit.kind === 'code') {
        const r = rows.find((x) => x.id === hit.id);
        if (!r) return;
        if (r.findingId) openFinding(r.findingId);
        else { strip.select(r.id); ctx.shell.panel.open(codePanel(e, r, (id) => openNote(id, null))); }
      } else if (hit.kind === 'signal') {
        const s = e.lanes.signals.find((x) => x.signal_id === hit.id);
        if (s) ctx.shell.panel.open(signalPanel(e, s, openFinding));
      } else if (hit.kind === 'transcript') openTranscript(hit.id);
      else if (hit.kind === 'baby' || hit.kind === 'mother') void ctx.navigate(`#/encounter/${hit.id}`);
    };

    // Strip -----------------------------------------------------------------------------------------------------------
    const overlays = (): ((c: DrawCtx) => void)[] => [birthsOverlay(e)].filter((f): f is (c: DrawCtx) => void => !!f);
    const [T0, T1] = domainOf(e);
    let lastMoment: Moment | null = null;
    let moments: Moment[] = [];
    const strip: EncStrip = new EncStrip(stripHost, {
      domain: [T0, T1], lanes: lanesFor(e, rows, () => focus), overlays: overlays(), playhead: T1,
      onPick, focus: () => focus,
      // The focused finding's thread: indicator to note to code, the other lanes veiled
      threads: () => { const f = focus ? e.findings.find((x) => x.finding_id === focus) : null; return f ? evidenceThread(e, rows, f) : null; },
      onPlayhead: (t) => onPlayhead(t),
      onFrame: (t) => paintClock(t),
      onMoment: (m) => { lastMoment = m; setCaption(m.text, m.ts); },
    });
    strip.setPins(birthsPins(e));
    moments = strip.allMoments();
    makeSpeed();
    const sizeStrip = () => {
      // The strip's lanes at their least, but never so tall that the records and the legend fall off the stage
      const need = e.template === 'clinic' ? strip.minHeight() : Math.min(strip.minHeight(), Math.max(288, root.clientHeight - 300));
      stripHost.style.minHeight = `${need}px`;
      if (e.template === 'clinic') stripHost.style.height = `${need}px`;
    };
    sizeStrip();
    const focusWindow = (): [number, number] | null => {
      if (!e.lanes.labor) return null;
      const rbc = e.lanes.meds.find((m) => m.group === 'blood');
      const b = rbc ? toMs(rbc.ts) + 5 * 3600e3 : toMs(e.lanes.labor.delivery_ts) + 24 * 3600e3;
      return [toMs(e.admit_ts) - 3600e3, b];
    };
    const fw = focusWindow();
    if (fw) void strip.zoomRange(fw[0], fw[1], 0);

    // What the actions do to the stay: a question answered and signed closes its row and signs its draft; the coding
    // change drafted from the answer adds its codes. The strip redraws when that changes, not on every step
    const laneKey = () => store.all().filter((a) => (a.kind === 'cdi_query' && a.state === 'done')
      || (a.kind === 'coding_change' && !!(a.payload as { from_query?: string }).from_query)).map((a) => `${a.action_id}:${a.state}`).join('|');
    const convKey = () => store.all().filter((a) => a.kind === 'cdi_query' && a.events.some((x) => typeof x.detail?.answer === 'string')).map((a) => a.action_id).join('|');
    let lastLane = laneKey(), lastConv = convKey();
    const offLive = store.on(() => {
      const lk = laneKey(), ck = convKey();
      if (lk !== lastLane) {
        lastLane = lk;
        lastConv = ck;
        e = overlay(e0);
        rows = liveRows(e, codeRows(e), store.all());
        strip.setLanes(lanesFor(e, rows, () => focus), overlays());
        moments = strip.allMoments();
        sizeStrip();
        if (conv) buildConversation();
      } else if (ck !== lastConv) {
        lastConv = ck;
        if (conv) buildConversation();
      }
    });

    let conv: Conversation | null = null;
    const buildConversation = () => {
      conv?.destroy();
      conv = null;
      convHost.replaceChildren();
      if (e.template === 'clinic' && e.lanes.transcripts.length) {
        // The answers the physician has given (each question's chosen option), from the actions' events
        const answers = new Map<string, string>();
        for (const a of store.all()) {
          const qid = (a.payload as { query_id?: string }).query_id, ans = [...a.events].reverse().find((x) => typeof x.detail?.answer === 'string')?.detail.answer;
          if (a.kind === 'cdi_query' && qid && typeof ans === 'string') answers.set(qid, ans);
        }
        conv = new Conversation(e, { onFinding: openFinding, onTurn: () => {}, answers });
        convHost.append(conv.el);
      }
      root.classList.toggle('has-conv', !!conv);
    };
    buildConversation();

    // Records, legend ---------------------------------------------------------------------------------------------
    // The newborn's records sit beside the mother's (the delivery and the baby are one story); the chip counts its findings
    let baby: EncX | null = null;
    const buildRecords = () => {
      // The newborn's own claim, and any other record of hers that differs and isn't the one the mother's list already has
      // (the birth certificate is one record for both)
      const own = baby?.records.filter((r) => r.record === 'facility_claim' || (r.status !== 'agree' && !e.records.some((m) => m.record === r.record && m.label === r.label))) ?? [];
      const linked = baby ? { records: own, label: `Newborn ${baby.csn}`, open: () => void ctx.navigate(`#/encounter/${baby!.csn}`) } : null;
      recHost.replaceChildren(recordsView(e, { onFinding: openFinding, onCompliance: () => ctx.shell.panel.open(compliancePanel(e)), store, linked }));
    };
    buildRecords();
    if (e.links.baby_csn) {
      void ctx.api.encounter(e.links.baby_csn).then((b) => {
        if (ctx.signal.aborted) return;
        baby = X(b);
        const n = baby.findings.length;
        const chip = root.querySelector<HTMLElement>('.enc-link');
        if (chip && n) chip.append(h('span', { class: 'n', title: `${n} finding${n === 1 ? '' : 's'} on the newborn's record` }, `${n} finding${n === 1 ? '' : 's'}`));
        buildRecords();
      }).catch(() => {});
    }
    legendHost.replaceChildren(legend([
      { label: 'Clinical band', swatch: 'hatch', color: 'accent', hatch: 'failed' },
      { label: 'Outside the band', swatch: 'dot', color: 'accent' },
      { label: 'Provider statement', swatch: 'line', color: 'blue' },
      { label: 'Clinical indicator', swatch: 'ring', color: 'accent' },
      { label: 'Documented and coded', swatch: 'solid', color: 'neutral' },
      { label: 'Proposed', swatch: 'hatch', color: 'blue', hatch: 'proposed' },
      { label: 'Unsupported or invalid', swatch: 'outline', color: 'accent' },
      { label: 'Question waiting', swatch: 'dash', color: 'ink' },
    ], { tail: h('span', { class: 'keys' }, h('span', { class: 'key' }, 'P'), ' replay · ', h('span', { class: 'key' }, '['), h('span', { class: 'key' }, ']'), ' moments · wheel zooms · drag the playhead') }),
    // The CPT notice stays on the stage, where the CPT codes are, whatever the rail has room for
    h('span', { class: 'spacer' }), ...(cptNotice(e) ? [h('span', { class: 'enc-cpt' }, cptNotice(e))] : []), tag('sim'));

    // Header, clock, caption ------------------------------------------------------------------------------------------
    const setCaption = (text: string, ts: number | null) => {
      caption.classList.remove('in');
      void caption.offsetWidth;
      caption.replaceChildren(ts != null ? h('span', { class: 'mono' }, fmtClock(ts)) : '', h('span', null, text));
      caption.classList.add('in');
    };
    let lastClock = '';
    // The header clock reads the playhead the strip has just drawn, so it never differs from the playhead's own tag
    const paintClock = (t: number) => {
      const whole = t >= strip.domain[1] - 60e3;
      const s = whole ? 'whole' : fmtClock(t);
      if (s !== lastClock) {
        lastClock = s;
        clock.textContent = whole ? 'The whole stay' : s;
        const a = new Date(toMs(e.admit_ts)), d = new Date(t);
        const day = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime() - new Date(a.getFullYear(), a.getMonth(), a.getDate()).getTime()) / 864e5) + 1;
        const unit = [...(e.adt ?? [])].reverse().find((r) => toMs(r.ts) <= t && (r.event === 'arrival' || r.event === 'transfer'))?.unit;
        const before = t < toMs(e.admit_ts), after = e.discharge_ts && t > toMs(e.discharge_ts);
        where.textContent = whole ? `${stayLength(e)} · as known on ${fmtClock(toMs(e.now_ts)).split(' · ')[0]}` : before ? 'Before arrival' : after ? `After discharge · ${stayLength(e)}` : `${e.setting === 'clinic' ? 'The visit' : `Day ${day}`}${unit ? ` · ${unit}` : ''}`;
      }
    };
    const onPlayhead = (t: number) => {
      // While playing, the clock follows the drawn frames; a seek or a drag shows at once
      if (!strip.isPlaying) paintClock(t);
      for (const l of ladViews) l.at(t);
      conv?.at(t, strip.isPlaying);
      if (!strip.isPlaying) {
        const m = [...moments].reverse().find((x) => x.ts <= t);
        if (m && m !== lastMoment) { lastMoment = m; setCaption(m.text, m.ts); }
      }
    };

    // Play control
    const paintPlay = () => {
      const playing = strip.isPlaying;
      playBtn.firstChild!.textContent = playing ? 'Pause' : strip.playhead >= strip.domain[1] - 60e3 ? 'Replay the stay' : 'Resume';
      playBtn.classList.toggle('on', playing);
    };
    const togglePlay = () => {
      if (strip.isPlaying) { strip.pause(); paintClock(strip.playhead); paintPlay(); return; }
      const p = strip.play(speed);
      paintPlay();
      void p.then(paintPlay);
    };

    // Rail --------------------------------------------------------------------------------------------------------------
    const renderRail = async (animate: boolean) => {
      const lads = ladders(e, rows);
      ladViews = lads.map((l) => new LadderView(l));
      for (const l of ladViews) l.at(strip.playhead, false);
      // The claim and its payer-review what-if together; a question's what-if, the inpatient contrast and the
      // professional claim each in a section of their own, so the rail can fold what doesn't fit
      const ladderBody = h('div', { class: 'lads' }, facilityBlock(e), ladViews.filter((l) => !l.l.ifYes).map((l) => l.el));
      const own: { id: string; title: string; meta?: string; body: HTMLElement; open: boolean }[] = [];
      ladViews.filter((l) => l.l.ifYes).forEach((l, i) => own.push({ id: i ? `ifyes-${i}` : 'ifyes', title: l.l.title, body: l.el, open: true,
        meta: `${l.l.delta > 0 ? '+' : l.l.delta < 0 ? '−' : ''}${money(Math.abs(l.l.delta))} · DRG ${l.l.recomputed}` }));
      const contrast = contrastCard(e, base);
      const ip = e.setting_contrast?.if_inpatient;
      // The weights this what-if is priced on are chosen here, beside it; they price nothing else on an outpatient stay
      if (contrast && vc.altEl && /^CMS-/.test(alts[0]?.key ?? '')) contrast.append(h('div', { class: 'cc-w' }, h('span', { class: 'k' }, 'Priced on'), vc.altEl));
      if (contrast && ip) own.push({ id: 'setting', title: contrast.querySelector('.lad-h .lt')?.textContent ?? 'Inpatient what-if', meta: `DRG ${ip.drg} · ${money(ip.price)}`, body: contrast, open: true });
      if (e.pro_claim) {
        const pc = e.pro_claim;
        own.push({ id: 'pro', title: pc.label, meta: `CPT ${pc.year.replace(/^CY/, '')} · ${money(pc.total)}`, open: true,
          body: proClaimBlock(pc, e.versions.mode === 'reprice' && !!pc.compare && pc.year > pc.compare.year) });
      }
      const fBody = h('div', { class: 'frows' }, e.findings.map((f) => findingRow(f, () => openFinding(f.finding_id))));
      const sections = [
        { id: 'claim', title: 'What the claim comes to', meta: ladMeta(e), body: ladderBody, open: true },
        ...own,
        { id: 'findings', title: 'Findings with receipts', meta: `${e.findings.length} · ${store.all().length} actions`, body: fBody, open: e.findings.length <= 4 },
        { id: 'rules', title: 'Rules in force', meta: e.versions.mode === 'reprice' ? 'repriced' : `${e.versions.as_of.slice(0, 10) === base.versions.as_of.slice(0, 10) ? 'decided' : 'as of'} ${fmtDate(e.versions.as_of)}`, body: versionsLine(e), open: e.findings.length <= 2 },
        ...extraSections(e, () => ctx.shell.panel.open(compliancePanel(e))),
      ];
      await ctx.shell.rail.set({
        eyebrow: `Encounter ${e.csn} · ${e.service_line ?? e.attending.specialty} · ${e.hospital.short}`,
        headline: servedHeadline(e) ?? headlineFor(e, rows),
        tags: [...e.tags, e.payer.name, ...(e.versions.mode === 'reprice' ? [tag('proposed', 'Repriced')] : [])],
        lede: h('span', null, h('b', null, e.patient.name), `, ${e.patient.age === 0 ? 'newborn' : e.patient.age}. ${capital(SETTING_WORDS[e.setting] ?? 'stay')}, ${fmtClock(toMs(e.admit_ts))} to ${e.discharge_ts ? fmtClock(toMs(e.discharge_ts)) : 'now'}, ${stayLength(e)}.`),
        sections,
        // The pricing method stays with the claim's ladder (its sub line and tooltip); the foot carries it only when no
        // ladder does. The CPT notice sits on the stage beside the legend
        foot: d0(e) ? '' : e.drg.payer_method,
      }, { animate: animate && !autoplay });
      fitRail();
    };
    // Fold the rail's sections until it fits the screen, the least needed first; a person (or the demo) opens them again
    const FOLD = ['rules', 'status', 'compliance', 'quality', 'findings', 'pro', 'ifyes', 'setting', 'claim'];
    const fitRail = (keep?: string) => {
      const rail = ctx.shell.rail;
      let over = rail.el.scrollHeight - rail.el.clientHeight;
      for (const id of FOLD) {
        if (over <= 0) break;
        // The claim folds only to make room for a section the demo opened
        if (id === keep || (id === 'claim' && !keep)) continue;
        const sec = rail.section(id);
        if (!sec?.classList.contains('open')) continue;
        const body = sec.querySelector<HTMLElement>('.sx-body');
        over -= (body?.getBoundingClientRect().height ?? 0) + 8;
        sec.classList.remove('open');
        sec.querySelector('.sx-head')?.setAttribute('aria-expanded', 'false');
      }
    };

    // Version control -------------------------------------------------------------------------------------------------
    const versionCaption = (st: VersionState, r: ReplayResult | null): string | null => {
      if (r?.scenario) return `${r.scenario.label}. ${r.scenario.note ?? ''}`;
      const name = st.version ? alts.find((a) => a.key === st.version)?.short ?? shortVersion(st.version) : '';
      const kept = r?.kept.includes('setting_contrast') ? ` The replay leaves out the inpatient contrast, so its card stays on ${X(base).setting_contrast?.if_inpatient.version_id}.` : '';
      if (r?.live) {
        if (st.mode === 'reproduce') return `Reproduce as of ${fmtDate(st.asOf)}: the rules recorded, and deployed here, by then.${kept}`;
        const shift = (r.e.versions as { shift_days?: number }).shift_days;
        return `Reprice under ${name || 'the versions in force'}${shift ? `, the same care moved ${shift} days later` : ''}.${kept}`;
      }
      if (st.mode !== 'reprice' || !st.version) return null;
      return st.version === alts[0]?.key
        ? `Reprice under ${name}, the version in force for this stay: the same claim as decided.`
        : `This replay has no reprice under ${name} yet, so the strip shows the claim as decided.`;
    };
    // Keep the address naming what is on screen, without a new history entry or a remount
    const writeQuery = (st: VersionState) => {
      const [path, qs = ''] = location.hash.split('?') as [string, string?];
      if (!path.startsWith('#/encounter')) return;
      const next = queryWith(qs, st, base);
      const hash = `${path}${next ? `?${next}` : ''}`;
      if (hash !== location.hash) history.replaceState(history.state, '', `${location.pathname}${location.search}${hash}`);
    };
    const setVersion = async (st: VersionState) => {
      writeQuery(st);
      let ans: EncounterDetail;
      try { ans = await ctx.api.replay(base.csn, replayOptions(st, base)); } catch { return; }
      if (ctx.signal.aborted) return;
      const res = applyReplay(base, ans, st);
      const rel = strip.playhead - toMs(e.admit_ts);
      e0 = res.e;
      e = overlay(e0);
      rows = liveRows(e, codeRows(e), store.all());
      root.classList.add('swap');
      await new Promise((r) => setTimeout(r, 200));
      const [a, b] = domainOf(e);
      strip.setDomain([a, b], Math.min(b, toMs(e.admit_ts) + rel));
      strip.setLanes(lanesFor(e, rows, () => focus), overlays());
      strip.setPins(birthsPins(e));
      moments = strip.allMoments();
      sizeStrip();
      buildConversation();
      buildRecords();
      requestAnimationFrame(() => root.classList.remove('swap'));
      await renderRail(true);
      lastClock = '';
      onPlayhead(strip.playhead);
      const cap = versionCaption(st, res);
      if (cap) setCaption(cap, strip.playhead);
      void ringOnce(vc.el, { color: 'blue', spread: 8 });
    };
    const vc = new VersionControl(base, alts, (st) => void setVersion(st), asked ?? undefined);
    if (asked) writeQuery(asked);
    vcHost.replaceChildren(vc.el);
    selHost.replaceChildren();

    // Keys, mini-map ----------------------------------------------------------------------------------------------------
    const jump = (dir: number) => {
      const t = strip.playhead;
      const m = dir > 0 ? moments.find((x) => x.ts > t + 1000) : [...moments].reverse().find((x) => x.ts < t - 1000);
      if (!m) return;
      void strip.seek(m.ts, true).then(() => strip.ring(m.kind === 'turn' ? 'transcript' : m.kind, m.id, m.ring ?? 'accent'));
      setCaption(m.text, m.ts);
    };
    ctx.keys([
      { key: 'p', label: 'Replay the stay, or pause it', run: () => togglePlay() },
      { key: 'r', label: 'Replay from the arrival', run: () => { strip.pause(); void strip.seek(strip.domain[0]).then(togglePlay); } },
      { key: 'f', label: 'Show every finding with its receipts', run: () => ctx.shell.panel.open(findingsListPanel(e, openFinding)) },
      { key: ']', label: 'Next moment on the strip', run: () => jump(1) },
      { key: '[', label: 'Previous moment on the strip', run: () => jump(-1) },
    ]);
    void minimap(ctx.signal);

    await renderRail(true);
    lastClock = '';
    onPlayhead(T1);
    setCaption(asked && opened ? versionCaption(asked, opened) ?? openingCaption(rows) : openingCaption(rows), null);

    // Demo ------------------------------------------------------------------------------------------------------------
    const waitFor = (pred: () => boolean, ms: number) => new Promise<void>((res) => {
      const t0 = performance.now();
      const look = () => {
        if (pred() || performance.now() - t0 > ms || ctx.signal.aborted) { res(); return; }
        setTimeout(look, 200);
      };
      look();
    });
    const dapi: DemoApi = {
      e: () => e, rows: () => rows, strip, store,
      play: async (until, seconds) => {
        if (strip.playhead >= until - 60e3) await strip.seek(strip.domain[0]);
        const sp = Math.max(30e3, (until - strip.playhead) / seconds);
        speed = sp;
        const p = strip.play(sp, until);
        paintPlay();
        await p;
        paintPlay();
      },
      seek: (t, animate = true) => strip.seek(t, animate),
      zoom: (a, b, ms = 700) => strip.zoomRange(a, b, ms),
      resetZoom: (ms = 700) => strip.resetZoom(ms),
      openFinding, openNote: (id) => openNote(id), closePanel: () => ctx.shell.panel.close(),
      anchor: (kind, id) => strip.anchor(kind, id),
      ladder: (id) => document.querySelector<HTMLElement>(`.rail [data-ladder="${CSS.escape(id)}"]`),
      record: (group) => root.querySelector<HTMLElement>(`.enc-records [data-group="${group}"]`),
      actionButton: (actionId, text) => [...document.querySelectorAll<HTMLButtonElement>(`.side [data-action="${CSS.escape(actionId)}"] .act-f button`)].find((b) => b.textContent?.includes(text)) ?? null,
      actionEl: (actionId) => document.querySelector<HTMLElement>(`.side [data-action="${CSS.escape(actionId)}"]`),
      setVersion: (st) => { vc.set(st); return new Promise((r) => setTimeout(r, 1200)); },
      versionEl: () => vc.el,
      conversation: () => conv,
      caption: (text, ts) => setCaption(text, ts ?? strip.playhead),
      alts: () => alts.map((a) => ({ key: a.key, short: a.short })),
      stateOf: (id) => store.get(id)?.state ?? null,
      waitState: (id, states, ms) => waitFor(() => { const st = store.get(id)?.state; return !!st && states.includes(st); }, ms),
      waitUntil: (pred, ms) => waitFor(pred, ms),
      waitingOf: (id) => { const a = store.get(id); return a ? waitingOf(a) : null; },
      actions: () => store.all(),
      linkChip: () => root.querySelector<HTMLElement>('.enc-link'),
      railSection: (id) => document.querySelector<HTMLElement>(`.rail .sx[data-id="${id}"]`),
      openRail: (id) => new Promise<void>((res) => {
        ctx.shell.rail.open(id, false);
        // Measure once the section has opened, then fold others (never this one) until the rail fits
        window.setTimeout(() => { fitRail(id); window.setTimeout(res, 450); }, 450);
      }),
      navigate: (r) => ctx.navigate(r),
      revealActions,
    };
    ctx.demo(demoFor(e, dapi));
    // The browser tests drive the replay through the same handle as the demo scripts
    (root as HTMLElement & { encApi?: DemoApi }).encApi = dapi;

    return {
      // Another link to this encounter (the address edited, back and forward): the same view takes the new rules
      update: (route) => {
        if ((route.params.csn || '9100000001') !== base.csn) return false;
        vc.set(stateFromQuery(route.query, base, alts) ?? defaultState(base, alts));
        return true;
      },
      unmount() { strip.destroy(); conv?.destroy(); offLive(); },
    };
  },
});

const NEXT: Record<ActionVerb, ActionX['state']> = { approve: 'approved', withdraw: 'withdrawn', submit: 'submitted', retry: 'retrying', reverse: 'reversed' };

function nowTs(): string {
  // The health system's wall clock, the frame server times are in
  const d = wallNow(), p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

function cptNotice(e: EncounterDetail): string {
  const x = X(e);
  const cpt = e.codes.final.some((c) => /^\d{4}[0-9FTU]$/.test(c.code)) || (x.levels?.length ?? 0) > 0 || !!x.pro_claim;
  return cpt ? 'CPT © American Medical Association. All rights reserved.' : '';
}

/** A DRG ladder is on the rail (its sub line says how the claim is priced). */
const d0 = (e: EncX): boolean => !!e.drg.as_billed?.drg;

function ladMeta(e: EncX): string {
  const d = e.drg;
  if (d.as_billed?.drg) return d.as_billed.drg === d.recomputed.drg ? `DRG ${d.as_billed.drg} holds` : `DRG ${d.as_billed.drg} → ${d.recomputed.drg}`;
  const l = e.levels?.[0];
  return l ? (l.billed === l.recomputed ? `${l.billed} stands` : `${l.billed} → ${l.recomputed}`) : '';
}

function extraSections(e: EncX, openCompliance: () => void) {
  const out: { id: string; title: string; meta?: string; body: HTMLElement; open?: boolean }[] = [];
  const two = (e.checks ?? []).find((k) => k.kind === 'two_midnight');
  if (two) out.push({ id: 'status', title: 'Patient status', meta: resultWords(two.result), body: checkBody(two) });
  const c = e.compliance as { statement?: string; safeguards?: string[] } | undefined;
  if (c) {
    out.push({ id: 'compliance', title: 'Compliance view only', meta: 'risk adjustment', body: h('div', null,
      c.statement ? h('p', null, c.statement) : null,
      c.safeguards?.length ? h('ul', { class: 'qlist' }, c.safeguards.map((x) => h('li', null, x))) : null,
      button('Open the compliance note', { kind: 'outline', onClick: openCompliance })) });
  }
  const q = e.quality as Record<string, any> | undefined;
  if (q?.pc02 || q?.pc07 || q?.pc08) {
    const bc = e.birth_certificate?.due_date ? e.birth_certificate : null;
    out.push({ id: 'quality', title: 'Quality and certificates', meta: bc ? `due ${fmtDate(bc.due_date)}` : '', body: h('ul', { class: 'qlist' },
      q.pc02 ? h('li', null, h('b', null, 'PC-02 '), `${q.pc02.version}: ${pc02Words(q.pc02)}`) : null,
      q.pc07 ? h('li', null, h('b', null, 'PC-07 '), `${q.pc07.version}: ${pc07Words(q.pc07)}`) : null,
      q.pc08 ? h('li', null, h('b', null, 'PC-08 '), pc08Line(q.pc08)) : null,
      bc ? h('li', null, h('b', null, 'Birth certificate '), `${bc.differences?.length ?? 0} field${(bc.differences?.length ?? 0) === 1 ? '' : 's'} to correct before ${fmtDate(bc.due_date)}${bc.status ? ` (${bc.status})` : ''}.`) : null) });
  }
  return out;
}

/** A check's result code as words ("observation_correct" → "observation correct"). */
const resultWords = (r: string | null | undefined): string => (r ?? '').replace(/_/g, ' ');

/** A check in the server's words: its summary, else each field of its detail by name. */
function checkBody(k: { summary?: string; detail?: Record<string, unknown> }): HTMLElement {
  if (k.summary) return h('p', null, k.summary);
  const rows: Child[] = [];
  for (const [key, v] of Object.entries(k.detail ?? {})) {
    const said = v && typeof v === 'object' && 'quote' in (v as object) ? `“${String((v as { quote: string }).quote)}”`
      : typeof v === 'string' && /^\d{4}-\d\d-\d\dT/.test(v) ? fmtClock(toMs(v))
        : typeof v === 'number' || typeof v === 'string' || typeof v === 'boolean' ? String(v) : null;
    if (said == null) continue;
    rows.push(h('li', null, h('b', null, `${capital(key.replace(/_ts$/, '').replace(/_/g, ' '))} `), said));
  }
  return h('ul', { class: 'qlist' }, rows);
}

/** PC-02 from the measure's own flags: as recorded (with the reason the server gives), then once the record is fixed. */
function pc02Words(p: { as_recorded?: { denominator?: boolean; reason?: string }; after_fix?: { denominator?: boolean }; moves_measure?: boolean }): string {
  const inBy = (x?: { denominator?: boolean }) => (x?.denominator ? 'in the measure' : 'out of the measure');
  const parts = [`${inBy(p.as_recorded)} as recorded${p.as_recorded?.reason ? ` (${p.as_recorded.reason})` : ''}`];
  if (p.after_fix) parts.push(`${inBy(p.after_fix)} once the record is fixed${p.moves_measure === false ? ', so the fix leaves it as it is' : ''}`);
  return `${parts.join('; ')}.`;
}

/** PC-07 from the measure's numerators as served, each with its basis. */
function pc07Words(p: { pc07a?: { numerator?: boolean; basis?: string }; pc07b?: { numerator?: boolean; basis?: string } }): string {
  const part = (name: string, x?: { numerator?: boolean; basis?: string }) => (x ? `${name} ${x.numerator ? 'in the numerator' : 'not in the numerator'}${x.basis ? ` (${x.basis})` : ''}` : '');
  return `${[part('07a', p.pc07a), part('07b', p.pc07b)].filter(Boolean).join('; ')}.`;
}

/** The headline sentence, with its numbers. */
function headlineFor(e: EncX, rows: CodeRow[]): HeadlinePart[] {
  // The reference cases tell their own story; any other stay (the population the engines serve) gets the same sentences
  // built from its numbers alone
  const f = e.findings;
  const d = e.drg as EncX['drg'] & { scenarios?: { id: string; recomputed: { drg: string }; as_billed: { drg: string }; delta: number }[] };
  const rec = ['as_billed', 'recomputed'];
  const missed = f.filter((x) => x.type === 'documented_not_coded' && ((x as Finding & { csn?: string }).csn ?? e.csn) === e.csn).length;
  const replaced = new Set(rows.map((r) => r.replaces).filter(Boolean));
  const changes = rows.filter((r) => !r.billed && r.status === 'proposed').length
    + rows.filter((r) => r.billed && r.status !== 'coded' && !replaced.has(r.code)).length + rows.reduce((a, r) => a + r.annots.length, 0);
  const drgMoves = !!d.as_billed?.drg && d.as_billed.drg !== d.recomputed.drg;
  const lv = (e.levels ?? []).find((l) => l.billed !== l.recomputed) ?? e.levels?.[0];
  const hasAction = (kind: string) => e.actions.some((a) => a.kind === kind);
  if (e.template === 'births' && d.as_billed?.drg) {
    if (e.versions.mode === 'reprice' && e.pro_claim?.difference) {
      const year = e.pro_claim.year.replace(/^CY/, '');
      const day = e.lanes.labor?.delivery_ts ? new Date(toMs(e.lanes.labor.delivery_ts)) : null;
      const was = e.pro_claim.compare;
      return [`Under CPT ${year} the same care${day ? `, delivered on ${day.getDate()} ${day.toLocaleString('en-US', { month: 'long' })},` : ''} bills `, { value: e.pro_claim.lines.length, tone: 'blue' }, ' services worth ',
        { value: e.pro_claim.total, format: 'usd', tone: 'blue' }, was ? ` against ${money(was.total)} under ${was.year}, ` : ', ', { value: e.pro_claim.difference, format: 'signed_usd', tone: 'blue' }, '.'];
    }
    if (drgMoves) {
      const outside = new Set(e.records.filter((r) => r.status !== 'agree' && r.record !== 'facility_claim').map((r) => r.record)).size;
      const delta = d.recomputed.price - d.as_billed.price;
      const parts: HeadlinePart[] = ['The delivery recodes from DRG ', { text: d.as_billed.drg }, ' to ', { text: d.recomputed.drg, tone: 'blue' }, ', ',
        { value: Math.abs(delta), format: 'usd', tone: delta < 0 ? 'accent' : 'blue', receipts: rec }, delta < 0 ? ' less' : ' more'];
      if (outside) parts.push(', and ', { value: outside, tone: 'accent' }, ` record${outside === 1 ? '' : 's'} outside the claim need${outside === 1 ? 's' : ''} corrections.`);
      else parts.push('.');
      return parts;
    }
  }
  if (e.template === 'newborn') {
    const z = f.find((x) => x.code_from && x.code_to && x.record === 'facility_claim');
    if (z) {
      // The codes' own titles say what each one records
      const title = (code: string) => rows.find((r) => r.code === code)?.label ?? '';
      const from = title(z.code_from!), to = title(z.code_to!);
      return ['The newborn claim carries ', { text: codeText(z.code_from!) }, from ? `, ${lowerFirst(from)}; ` : '; ', 'the record supports ', { text: codeText(z.code_to!), tone: 'blue' },
        to ? `, ${lowerFirst(to)}` : '', drgMoves ? `. DRG ${d.as_billed.drg} moves to ${d.recomputed.drg}.` : `. DRG ${d.as_billed?.drg ?? ''} stays.`];
    }
  }
  if (d.as_billed?.drg && !drgMoves && missed) {
    const sc = d.scenarios?.find((x) => !x.id.startsWith('if_answered')) as ({ label?: string; delta: number } | undefined);
    const parts: HeadlinePart[] = ['The claim leaves out ', { value: missed, tone: 'accent' }, ` documented diagnos${missed === 1 ? 'is' : 'es'}. DRG ${d.as_billed.drg} holds today`];
    // The what-if in the server's words ("If the plan removes sepsis on review")
    if (sc) parts.push('; ', { value: sc.delta, format: 'usd', tone: 'blue' }, ` rides on ${missed === 1 ? 'it' : 'them'}${sc.label ? ` ${lowerFirst(sc.label)}` : ' on review'}.`);
    else parts.push('.');
    return parts;
  }
  if (drgMoves) {
    const delta = d.recomputed.price - d.as_billed.price;
    return ['One reprice with ', { value: changes }, ` change${changes === 1 ? '' : 's'} moves DRG ${d.as_billed.drg} to DRG ${d.recomputed.drg}, `,
      { value: Math.abs(delta), format: 'usd', tone: delta < 0 ? 'accent' : 'blue', receipts: rec }, delta < 0 ? ' less.' : ' more.'];
  }
  const levelMove = lv && lv.billed !== lv.recomputed ? lv : null;
  if (e.template === 'emergency' && levelMove) {
    const wrong = rows.filter((r) => r.billed && r.status !== 'coded' && r.group === 'dx');
    const steps = Math.abs(Number(levelMove.billed.slice(-1)) - Number(levelMove.recomputed.slice(-1)));
    const down = Number(levelMove.recomputed.slice(-1)) < Number(levelMove.billed.slice(-1));
    const recordOf = (r: CodeRow) => RECORD_WORDS[f.find((x) => x.finding_id === r.findingId)?.record ?? '']?.toLowerCase() ?? 'claim';
    return [wrong.length ? `${wrong.map((r) => labelWord(r)).join(', ')} comes off the ${recordOf(wrong[0]!)}, and ` : '',
      `the emergency visit comes ${down ? 'down' : 'up'} ${steps === 1 ? 'one level' : `${steps} levels`}, `, { value: Math.abs(levelMove.delta ?? 0), format: 'usd_cents', tone: down ? 'accent' : 'blue', receipts: rec }, down ? ' less.' : ' more.'];
  }
  if (e.template === 'surgery' && levelMove && levelMove.kind === 'pair') {
    const kept = new Set(levelMove.recomputed.split('+'));
    const off = levelMove.billed.split('+').filter((c) => !kept.has(c));
    return [`${off.length === 1 ? 'One line comes' : `${off.length} lines come`} off the surgeon's claim, ${off.join(', ')}: `,
      { value: Math.abs(levelMove.delta ?? 0), format: 'usd_cents', tone: 'accent', receipts: rec },
      hasAction('replacement_claim') ? ' less allowed, and a replacement claim goes out.' : ' less allowed.'];
  }
  if (levelMove) {
    const down = (levelMove.delta ?? 0) < 0;
    return [`${levelMove.label}: ${levelMove.billed} becomes ${levelMove.recomputed}, `, { value: Math.abs(levelMove.delta ?? 0), format: 'usd_cents', tone: down ? 'accent' : 'blue', receipts: rec }, down ? ' less.' : ' more.'];
  }
  if (e.template === 'clinic' && (e.queries ?? []).length) {
    const n = (e.queries ?? []).length;
    // The questions' own subjects, as the server names them
    const about = (e.queries ?? []).map((x) => x.condition).filter(Boolean);
    return [{ value: n, tone: 'blue' }, ` question${n === 1 ? '' : 's'} go${n === 1 ? 'es' : ''} to the physician before the note is signed${about.length ? `: ${about.join('; ')}` : ''}. No code comes from the recording.`];
  }
  if (missed) return ['The claim leaves out ', { value: missed, tone: 'accent' }, ` diagnos${missed === 1 ? 'is' : 'es'} the notes document.`];
  if (f.length) return [{ value: f.length, tone: 'accent' }, ` finding${f.length === 1 ? '' : 's'} on this stay, each with its receipts.`];
  return ['The claim and the evidence agree on this stay.'];
}

const lowerFirst = (t: string) => (/^[A-Z][a-z]/.test(t) ? t.charAt(0).toLowerCase() + t.slice(1) : t);

const labelWord = (r: CodeRow) => {
  const w = (r.label.split(',')[0] ?? r.label).toLowerCase();
  return w.charAt(0).toUpperCase() + w.slice(1);
};

function openingCaption(rows: CodeRow[]): string {
  const props = rows.filter((r) => !r.billed && r.status === 'proposed').length;
  const bad = rows.filter((r) => r.billed && r.status !== 'coded').length;
  const q = rows.filter((r) => r.status === 'query').length;
  const bits = [props ? `${props} code${props === 1 ? '' : 's'} proposed` : '', bad ? `${bad} billed code${bad === 1 ? '' : 's'} wrong for this stay` : '', q ? `${q} question${q === 1 ? '' : 's'} waiting` : ''].filter(Boolean);
  return `The whole stay, as known today. ${bits.length ? `${capital(bits.join(', '))}.` : ''} Press P to replay it.`;
}

// Overlays across every lane ---------------------------------------------------------------------------------------------

function birthsOverlay(e: EncX): ((c: DrawCtx) => void) | null {
  const L = e.lanes.labor as (EncX['lanes']['labor'] & { labor_start_ts?: string }) | null;
  if (!L) return null;
  const t = toMs(L.delivery_ts);
  const start = L.labor_start_ts ? toMs(L.labor_start_ts) : toMs(e.admit_ts);
  const repriced = e.versions.mode === 'reprice' && e.pro_claim?.year === 'CY2027';
  return (c) => {
    const { g, C } = c;
    // Calendar-day lines: the midnights inside labor, where the 2027 labor codes start a new day (under those codes only)
    for (const day of repriced ? L.calendar_days : []) {
      const mid = toMs(`${day.date}T00:00:00`);
      if (mid <= start || mid >= t) continue;
      const xm = Math.round(c.x(mid)) + 0.5;
      if (xm < c.x0 || xm > c.x1) continue;
      g.strokeStyle = C.blue; g.globalAlpha = 0.9; g.setLineDash([4, 4]);
      g.beginPath(); g.moveTo(xm, c.top); g.lineTo(xm, c.top + c.h); g.stroke(); g.setLineDash([]); g.globalAlpha = 1;
    }
    const X0 = Math.round(c.x(t)) + 0.5;
    if (X0 < c.x0 || X0 > c.x1) return;
    const known = c.known(t);
    g.strokeStyle = C.text; g.lineWidth = known ? 1.4 : 1; g.globalAlpha = known ? 0.8 : 0.25;
    g.beginPath(); g.moveTo(X0, c.top); g.lineTo(X0, c.top + c.h); g.stroke(); g.lineWidth = 1; g.globalAlpha = 1;
  };
}

function birthsPins(e: EncX): { t: number; text: string }[] {
  const L = e.lanes.labor;
  if (!L?.delivery_ts) return [];
  const d = new Date(toMs(L.delivery_ts));
  return [{ t: toMs(L.delivery_ts), text: `Delivery ${d.getHours() % 12 || 12}:${String(d.getMinutes()).padStart(2, '0')} ${d.getHours() < 12 ? 'AM' : 'PM'}` }];
}

/** The mother's and the baby's records link to each other from the header. */
function linkChip(e: EncX, go: (route: string) => void): HTMLElement | null {
  const ob = e.ob?.delivery as Record<string, unknown> | null | undefined;
  if (e.links.baby_csn) {
    // What the delivery record says of the baby; nothing the payload doesn't carry (it names no sex, so neither does the chip)
    const sex = String(ob?.infant_sex ?? ob?.sex ?? '').toUpperCase();
    const facts = [sex === 'F' ? 'Girl' : sex === 'M' ? 'Boy' : '', ob?.birth_weight_g ? `${fmtNum(Number(ob.birth_weight_g))} g` : '', ob?.apgar1 != null ? `Apgar ${ob.apgar1}/${ob.apgar5}` : ''].filter(Boolean);
    const b = h('button', { type: 'button', class: 'enc-link', title: 'Open the newborn\'s record' }, h('span', { class: 'k' }, 'Newborn'),
      facts.length ? h('b', null, facts.join(', ')) : null, h('span', null, 'record →'));
    b.addEventListener('click', () => go(`#/encounter/${e.links.baby_csn}`));
    return b;
  }
  if (e.links.mother_csn) {
    const b = h('button', { type: 'button', class: 'enc-link', title: 'Open the mother\'s delivery record' }, h('span', null, '←'), h('span', { class: 'k' }, 'Mother'), h('b', null, 'the delivery record'));
    b.addEventListener('click', () => go(`#/encounter/${e.links.mother_csn}`));
    return b;
  }
  return null;
}

/** The scene's mini-map would sit in the stage's top-right corner, where this view keeps its rules control. */
async function minimap(signal: AbortSignal): Promise<void> {
  const mods = import.meta.glob('../scene/minimap.ts');
  const load = mods['../scene/minimap.ts'];
  if (!load) return;
  try {
    const m = (await load()) as { sceneMinimap?: { hide?: () => void } };
    if (!signal.aborted) m.sceneMinimap?.hide?.();
  } catch { /* the scene owns it */ }
}
