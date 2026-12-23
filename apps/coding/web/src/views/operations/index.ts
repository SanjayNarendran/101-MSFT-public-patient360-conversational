// Placeholder for operations: the agent's actions as flight strips, the work queues and the deadlines.

import { wallNow } from '../../kit';
import { placeholder } from '../placeholder';
import { defineView } from '../types';

export default defineView({
  id: 'operations',
  title: 'Operations',
  async mount(ctx) {
    const mode = ctx.mode();
    return placeholder(ctx, {
      rail: {
        eyebrow: `Operations · ${mode === 'auto' ? 'Auto' : 'Approval'} mode`,
        headline: ['The agent drafts ', { value: 10 }, ' kinds of action, and each moves through up to ', { value: 9 }, ' states with a receipt.'],
        lede: mode === 'auto'
          ? 'In Auto mode, actions inside the agreed tiers go out on their own after a veto window; the rest wait for a person.'
          : 'In Approval mode, a person approves every action before it goes to the target system.',
        sections: [
          { title: 'Flight strips', meta: 'tier · veto · receipt', body: 'What the agent drafted, its tier (acts alone, needs approval, escalates), the veto window, and a receipt with inputs, checks, rule versions, model and tokens.' },
          { title: 'Answers from the target systems', meta: 'acknowledged · rejected', body: 'The target system acknowledges or rejects; a rejection retries safely. Before submission an action can be withdrawn; after it, only a new action reverses it.' },
          { title: 'Work queues and deadlines', meta: 'by role', body: 'Discharged and not final billed, timely filing, query responses, QRDA by 1 March, birth certificates in 10 days, discharge data in 60.' },
        ],
      },
      stage: { eyebrow: 'Stage · operations', text: "The agent's actions run here as flight strips, newest on top." },
      strip: { axis: { domain: [wallNow().getTime() - 7 * 864e5, wallNow().getTime() + 864e5], label: 'The last week' } },
    });
  },
});
