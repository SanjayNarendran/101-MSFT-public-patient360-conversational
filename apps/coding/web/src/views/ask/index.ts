// Placeholder for Ask: chat with tools over the data and the rules.

import { placeholder } from '../placeholder';
import { defineView } from '../types';

export default defineView({
  id: 'ask',
  title: 'Ask',
  async mount(ctx) {
    const n = ctx.profile?.hospitals.length ?? 0;
    ctx.shell.layout({ strip: false });
    return placeholder(ctx, {
      rail: {
        eyebrow: 'Ask · GitHub Copilot',
        headline: ['Ask about the encounters, codes and rules of ', { value: n }, ' hospitals; every answer cites its source.'],
        lede: 'Answers show the tools they called and the tokens they used. A cheaper mode runs the same questions as code.',
        sections: [
          { title: 'Tools over the data', body: 'Encounters, findings, actions, rules with both clocks, and the change watch.' },
          { title: 'Cached answers', body: 'Model outputs in the demo come from a cache and say so.' },
        ],
      },
      stage: { eyebrow: 'Stage · ask', text: 'The conversation and its sources draw here.' },
    });
  },
});
