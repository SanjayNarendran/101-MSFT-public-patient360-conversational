// A placeholder view: a real rail (eyebrow, headline with numbers, tags, lede, KPI row, numbered sections), an empty stage
// that says what will draw there, the strip, and a short demo. The owners of each view replace their folder's index.ts.

import { h, step, type Step } from '../kit';
import type { RailContent } from '../shell/rail';
import type { StripContent } from '../shell/strip';
import type { ViewContext, ViewInstance } from './types';

export interface PlaceholderSpec {
  rail: RailContent;
  /** What draws on this stage when the view is built: a short eyebrow and one sentence. */
  stage: { eyebrow: string; text: string };
  strip?: StripContent;
  /** Extra demo steps after the default ones. */
  demo?: Step[];
}

export function emptyStage(ctx: ViewContext, eyebrow: string, text: string): HTMLElement {
  const note = h('div', { class: 'empty-note', style: 'inset:0' },
    h('div', { class: 'frame', 'aria-hidden': 'true' }),
    h('div', { class: 'eyebrow' }, eyebrow),
    h('p', null, text));
  ctx.shell.body.append(note);
  return note;
}

export async function placeholder(ctx: ViewContext, spec: PlaceholderSpec): Promise<ViewInstance> {
  emptyStage(ctx, spec.stage.eyebrow, spec.stage.text);
  const axis = spec.strip ? ctx.shell.strip.set(spec.strip) : null;
  const sections = spec.rail.sections ?? [];
  if (sections[0] && !sections.some((x) => x.open)) sections[0].open = true;
  // Under ?autoplay=1 the demo counts the numbers up, so the first paint holds them still.
  const autoplay = new URLSearchParams(location.search).has('autoplay');
  const ready = ctx.shell.rail.set(spec.rail, { animate: !autoplay });
  const steps: Step[] = [
    step.wait(300, 'headline'),
    step.act(() => ctx.shell.rail.play()),
    step.wait(1200),
  ];
  if (sections.length > 1) steps.push(step.highlight('.rail .sx:nth-of-type(2) .sx-head', { click: true, mark: 'section', hold: 1400 }));
  if (axis) {
    steps.push(
      step.highlight('.strip .taxis', { ring: false, hold: 300, mark: 'strip' }),
      step.act(() => {
        const v = axis.view;
        const span = v.t1 - v.t0;
        return axis.zoomRange(v.t0 + span * 0.55, v.t0 + span * 0.8, 450);
      }),
      step.wait(1500),
      step.act(() => axis.reset(450)),
      step.wait(900),
    );
  }
  steps.push(...(spec.demo ?? []), step.wait(600, 'end'));
  ctx.demo(steps);
  await ready;
  return {};
}
