import { describe, expect, it } from 'vitest';
import type { CvDraft } from '../src/api/protocol';
import {
  atsLine,
  atsState,
  availableUses,
  cvFileName,
  emptyPending,
  layoutText,
  pendingCount,
  sectionUses,
  shownText,
  skillsLines,
  summaryText,
  toEdits,
  wordDiff,
} from '../entrypoints/sidepanel/cv-format';

type Summary = NonNullable<CvDraft['summary']>;
type Skills = NonNullable<CvDraft['skills']>;
type Ats = NonNullable<CvDraft['ats']>;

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

describe('the Profil and the Skills block', () => {
  const summary: Summary = {
    original: 'Profil d origine.',
    tailored: 'Profil adapté.',
    short: 'Profil court.',
    use: 'tailored',
    verification: 'verified',
    problems: [],
    judge: null,
    short_verification: 'verified',
    short_problems: [],
  };
  const skills: Skills = {
    original: [{ label: 'Langages', items: ['Python', 'SQL'] }],
    tailored: [{ label: 'Langages & outils', items: ['Python', 'Rust'] }],
    short: null,
    use: 'original',
    verification: 'verified',
    problems: [],
    short_verification: null,
    dropped: [],
    declared_only: [],
  };

  it('offers only the wordings that passed the checks', () => {
    expect(sectionUses(summary)).toEqual(['original', 'tailored', 'short']);
    expect(sectionUses({ ...summary, verification: 'rejected' })).toEqual(['original', 'short']);
    expect(sectionUses({ ...summary, short_verification: 'rejected' })).toEqual(['original', 'tailored']);
    expect(sectionUses(skills)).toEqual(['original', 'tailored']);
    expect(sectionUses({ ...skills, tailored: null })).toEqual(['original']);
  });

  it('shows the text of the chosen wording, falling back to the master’s', () => {
    expect(summaryText(summary, 'tailored')).toBe('Profil adapté.');
    expect(summaryText(summary, 'short')).toBe('Profil court.');
    expect(summaryText(summary, 'original')).toBe('Profil d origine.');
    expect(summaryText({ ...summary, short: null }, 'short')).toBe('Profil d origine.');
    expect(skillsLines(skills, 'tailored')).toEqual(['Langages & outils: Python, Rust']);
    expect(skillsLines(skills, 'short')).toEqual(['Langages: Python, SQL']);
  });

  it('puts the section wordings in the edits, next to the entries', () => {
    const p = emptyPending();
    p.summary = 'original';
    p.skills = 'short';
    p.bullets['E1.b1'] = { entry: 'exp-cdd', use: 'short' };
    expect(pendingCount(p)).toBe(3);
    expect(toEdits(p)).toEqual({
      entries: [{ id: 'exp-cdd', bullets: [{ id: 'E1.b1', use: 'short' }] }],
      summary: { use: 'original' },
      skills: { use: 'short' },
    });
    expect(toEdits(emptyPending())).toEqual({ entries: [] });
  });
});

describe('ATS coverage', () => {
  const item = (over: Partial<Ats['items'][number]>): Ats['items'][number] => ({
    id: 'R1',
    term: 'RAG',
    importance: 'must',
    level: 'demonstrated',
    in_master: false,
    in_cv: false,
    where: [],
    ...over,
  });
  const ats = (over: Partial<Ats>): Ats => ({
    items: [],
    must_total: 4,
    must_in_master: 2,
    must_in_cv: 3,
    should_total: 0,
    should_in_master: 0,
    should_in_cv: 0,
    ...over,
  });

  it('says how many must-have keywords the CV words, against the master', () => {
    expect(atsLine(ats({}))).toBe('Must-have keywords worded on the CV: 3/4 (your master: 2/4)');
    expect(atsLine(ats({ must_total: 0 }))).toBe('The posting names no keyword to look for.');
  });

  it('tells a keyword that is worded, one the profile could back, and one it cannot', () => {
    expect(atsState(item({ in_cv: true, where: ['skills'] }))).toBe('covered');
    expect(atsState(item({ in_cv: false, level: 'listed' }))).toBe('missing');
    expect(atsState(item({ in_cv: false, level: 'declared' }))).toBe('missing');
    expect(atsState(item({ in_cv: false, level: 'none' }))).toBe('gap');
  });
});
