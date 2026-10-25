import { describe, expect, it } from 'vitest';
import {
  csvToList,
  emptyProfile,
  hasSkill,
  linesToList,
  listToCsv,
  listToLines,
  month,
  normalizeProfile,
  withSkill,
} from '../src/profile/model';

describe('normalizeProfile', () => {
  it('gives a complete empty profile', () => {
    const p = emptyProfile();
    expect(p.experiences).toEqual([]);
    expect(p.preferences).toMatchObject({ salary_currency: 'EUR', salary_period: 'year', min_salary: null });
  });

  it('rejects non-objects', () => {
    expect(() => normalizeProfile('x')).toThrow();
    expect(() => normalizeProfile([])).toThrow();
    expect(() => normalizeProfile(null)).toThrow();
  });

  it('fills ids, trims text, drops unknown keys and junk items', () => {
    const p = normalizeProfile({
      secret: 'x',
      summary: '  Ingénieur IA  ',
      experiences: [
        { id: 'keep', company: ' Acme ', title: 'Dev', start: '2022-3', end: '', bullets: [' a ', '', 5], extra: 1 },
        'not an object',
        { company: 'No id' },
      ],
    });
    expect(p).not.toHaveProperty('secret');
    expect(p.summary).toBe('Ingénieur IA');
    expect(p.experiences).toHaveLength(2);
    expect(p.experiences[0]).toEqual({
      id: 'keep', company: 'Acme', title: 'Dev', location: '', start: '2022-03', end: null, bullets: ['a'], skills: [],
    });
    expect(p.experiences[1]!.id).toMatch(/^[0-9a-f]{8}$/);
  });

  it('keeps only valid preference values', () => {
    const p = normalizeProfile({
      preferences: { remote_modes: ['hybrid', 'moon'], min_salary: '45000', salary_period: 'decade', salary_currency: '' },
    });
    expect(p.preferences).toMatchObject({
      remote_modes: ['hybrid'],
      min_salary: 45000,
      salary_period: 'year',
      salary_currency: 'EUR',
    });
  });

  it('is idempotent', () => {
    const once = normalizeProfile({ experiences: [{ company: 'A' }], skills: [{ name: 'Langages', items: ['Python'] }] });
    expect(normalizeProfile(once)).toEqual(once);
  });
});

describe('month', () => {
  it.each([
    ['2022-03', '2022-03'],
    ['2022-3', '2022-03'],
    ['2022-13', null],
    ['March 2022', null],
    ['', null],
    [undefined, null],
  ])('%s -> %s', (input, out) => expect(month(input)).toBe(out));
});

describe('editor text helpers', () => {
  it('round-trips lines and comma lists', () => {
    expect(linesToList(' a \n\n b ')).toEqual(['a', 'b']);
    expect(listToLines(['a', 'b'])).toBe('a\nb');
    expect(csvToList('Python, SQL; Docker\nGo')).toEqual(['Python', 'SQL', 'Docker', 'Go']);
    expect(listToCsv(['A', 'B'])).toBe('A, B');
    expect(listToLines(undefined)).toBe('');
  });
});

describe('adding a skill from a job match', () => {
  const base = () =>
    normalizeProfile({
      skills: [{ id: 'g1', name: 'Langages', items: ['Python'] }],
      experiences: [{ id: 'e1', skills: ['Docker'] }],
    });

  it('creates the "Added from job matches" group, then reuses it', () => {
    const once = withSkill(base(), 'Rust');
    expect(once.skills.map((g) => g.id)).toEqual(['g1', 'added-from-matches']);
    expect(once.skills[1]!.items).toEqual(['Rust']);
    expect(withSkill(once, 'Terraform').skills[1]!.items).toEqual(['Rust', 'Terraform']);
  });

  it('does nothing when the skill is already there, ignoring case and accents', () => {
    const p = base();
    expect(withSkill(p, ' python ')).toBe(p);
    expect(withSkill(p, 'DOCKER')).toBe(p); // listed on an experience
    expect(hasSkill(normalizeProfile({ skills: [{ id: 'g', name: '', items: ['Génie logiciel'] }] }), 'genie logiciel')).toBe(true);
  });

  it('does not modify the original and ignores blanks', () => {
    const p = base();
    withSkill(p, 'Rust');
    expect(p.skills).toHaveLength(1);
    expect(withSkill(p, '   ')).toBe(p);
  });
});
