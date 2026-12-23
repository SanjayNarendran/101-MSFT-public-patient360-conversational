// Placeholder for the accuracy lab. Its figures are published results from real charts (the research doc, section 6).

import { tag } from '../../kit';
import { placeholder } from '../placeholder';
import { defineView } from '../types';

export default defineView({
  id: 'accuracy',
  title: 'Accuracy',
  async mount(ctx) {
    return placeholder(ctx, {
      rail: {
        eyebrow: 'Accuracy lab · published results beside ours',
        headline: ['On real charts the best trained classifier matched the whole encounter ', { value: 0.004, format: 'pct1', tone: 'accent' }, ' of the time.'],
        tags: [tag('source', 'Edin et al., SIGIR 2023 · MIMIC-IV')],
        lede: 'The lab scores rules only, the LLM only, the hybrid, the current final codes and threshold-only coding on a frozen synthetic challenge set, in both directions: missed codes and unsupported codes.',
        kpis: [
          { label: 'GPT-4, code from its description', value: 0.339, format: 'pct1', note: 'Soroush, NEJM AI 2024' },
          { label: 'Micro-F1, trained classifier', value: 58.5, format: 'dec1', note: 'Edin, SIGIR 2023' },
          { label: 'Coders agreeing on principal', value: 0.468, format: 'pct1', note: 'Stausberg 2008' },
        ],
        sections: [
          { title: 'Precision and recall by family', meta: 'ICD-10-CM · PCS · CPT', body: 'DRG match, dollars in both directions, invalid codes, codes without provider evidence, false positives and abstentions.' },
          { title: 'Two answers per case', body: 'Each case holds the clinical truth and what the documentation supports. A condition present but undocumented counts as a correct query, never as a correct code.' },
          { title: 'A gallery of failures', body: 'The cases each method got wrong, with the evidence it saw.' },
        ],
        foot: 'The challenge set is synthetic and frozen before the engines are built; whole case templates are held out.',
      },
      stage: { eyebrow: 'Stage · accuracy lab', text: 'The methods scored side by side draw here.' },
    });
  },
});
