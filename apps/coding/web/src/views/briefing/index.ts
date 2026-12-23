// Placeholder for the briefing: the presenter story that plays on its own.

import { wallNow } from '../../kit';
import { placeholder } from '../placeholder';
import { defineView } from '../types';

export default defineView({
  id: 'briefing',
  title: 'Briefing',
  async mount(ctx) {
    return placeholder(ctx, {
      rail: {
        eyebrow: 'Briefing · for the big screen',
        headline: ['The briefing runs about ', { value: 2 }, ' minutes and opens with one inpatient encounter.'],
        lede: 'It plays on its own with Space, beat by beat, and every figure it shows comes from the same receipts as the views.',
        sections: [
          { title: 'Medicine', meta: 'the inpatient encounter', body: 'Sepsis with organ dysfunction the notes document and the claim leaves out.' },
          { title: 'Quality', meta: 'POA · PSI 90 · PC-07', body: 'How the same codes move public ratings.' },
          { title: 'Births and the January change', meta: '1 Jan 2027', body: 'A delivery across the CPT maternity change, with the newborn and the birth certificate.' },
        ],
      },
      stage: { eyebrow: 'Stage · briefing', text: 'The presenter story plays here.' },
      strip: { axis: { domain: [wallNow().getTime() - 864e5, wallNow().getTime() + 864e5 * 0.1], playhead: null, label: 'The story' } },
    });
  },
});
