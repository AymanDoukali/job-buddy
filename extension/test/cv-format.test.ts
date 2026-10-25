import { describe, expect, it } from 'vitest';
import {
  availableUses,
  cvFileName,
  emptyPending,
  layoutText,
  pendingCount,
  shownText,
  toEdits,
  wordDiff,
} from '../entrypoints/sidepanel/cv-format';

describe('wordDiff', () => {
  it('marks kept, removed and added words', () => {
    const parts = wordDiff('Conception d un chatbot RAG hybride', 'chatbot RAG hybride en production');
    const text = (kind: string) => parts.filter((p) => p.kind === kind).map((p) => p.text);
    expect(text('del')).toEqual(['Conception d un']);
    expect(text('add')).toEqual(['en production']);
    expect(text('same')).toEqual(['chatbot RAG hybride']);
  });

  it('rebuilds both sides exactly from the parts', () => {
    const before = 'a b c d e';
    const after = 'a c x e f';
    const parts = wordDiff(before, after);
    expect(parts.filter((p) => p.kind !== 'add').map((p) => p.text).join(' ')).toBe(before);
    expect(parts.filter((p) => p.kind !== 'del').map((p) => p.text).join(' ')).toBe(after);
  });

  it('is empty-safe', () => {
    expect(wordDiff('', '')).toEqual([]);
    expect(wordDiff('same words', 'same words')).toEqual([{ text: 'same words', kind: 'same' }]);
    expect(wordDiff('', 'new')).toEqual([{ text: 'new', kind: 'add' }]);
  });
});

describe('edits', () => {
  it('counts and groups pending changes by entry', () => {
    const p = emptyPending();
    expect(pendingCount(p)).toBe(0);
    p.entries['proj-pii'] = false;
    p.bullets['E1.b1'] = { entry: 'exp-cdd', use: 'original' };
    p.bullets['E1.b2'] = { entry: 'exp-cdd', included: false };
    p.bullets['E2.b3'] = { entry: 'exp-alt', included: true, use: 'tailored' };
    expect(pendingCount(p)).toBe(4);
    expect(toEdits(p)).toEqual({
      entries: [
        { id: 'proj-pii', included: false, bullets: [] },
        {
          id: 'exp-cdd',
          bullets: [
            { id: 'E1.b1', use: 'original' },
            { id: 'E1.b2', included: false },
          ],
        },
        { id: 'exp-alt', bullets: [{ id: 'E2.b3', included: true, use: 'tailored' }] },
      ],
    });
  });
});

describe('layout and names', () => {
  const base = { pages: 1, master_pages: 1, fits: true, used_pt: 809, free_pt: 2.5, master_free_pt: 2.5, overfull: 2, master_overfull: 2, warnings: [] };

  it('says whether the CV still looks like the master', () => {
    expect(layoutText(base)).toBe('1 page, like your master · 2.5 pt free (master: 2.5 pt)');
    expect(layoutText({ ...base, pages: 2, fits: false })).toBe(
      "Does not fit the master's layout: 2 pages (master: 1 page)",
    );
  });

  it('makes a safe file name', () => {
    expect(cvFileName({ company: 'Société Générale', title: "Ingénieur IA / ML (H/F)" })).toBe(
      'CV-Societe-Generale-Ingenieur-IA-ML-H-F',
    );
    expect(cvFileName({ company: null, title: '???' })).toBe('CV-job');
  });
});

describe('wordings of a bullet', () => {
  const bullet = {
    original: 'my words',
    tailored: 'rewritten words',
    short: 'short words',
    verification: 'verified',
    short_verification: 'verified',
  } as Parameters<typeof availableUses>[0];

  it('shows the text of the chosen wording', () => {
    expect(shownText(bullet, 'original')).toBe('my words');
    expect(shownText(bullet, 'tailored')).toBe('rewritten words');
    expect(shownText(bullet, 'short')).toBe('short words');
  });

  it('never offers a refused rewrite or a refused one-line version', () => {
    expect(availableUses(bullet)).toEqual(['original', 'tailored', 'short']);
    expect(availableUses({ ...bullet, verification: 'rejected' })).toEqual(['original', 'short']);
    expect(availableUses({ ...bullet, short_verification: 'rejected' })).toEqual(['original', 'tailored']);
    expect(availableUses({ ...bullet, verification: 'unchanged', short: null, short_verification: null })).toEqual([
      'original',
    ]);
  });
});
