import { describe, expect, it } from 'vitest';
import type { JobOut } from '../src/api/protocol';
import { fromForm, sameForm, toForm } from '../src/jobs/edit';

const job = {
  id: 1,
  title: 'Ingénieur IA',
  company: 'Acme',
  location: null,
  remote_mode: 'hybrid',
  employment_type: 'CDI',
  salary_min: 45000,
  salary_max: 55000,
  salary_currency: 'EUR',
  salary_period: 'year',
  description_text: 'Description',
  posted_at: '2026-10-01',
  site: 'other',
  source_url: 'https://x.test/1',
  extractor: 'site',
  confidence: 'low',
  user_edited: false,
} as unknown as JobOut;

describe('job edit form', () => {
  it('round-trips an unchanged job and detects no change', () => {
    const form = toForm(job);
    expect(sameForm(form, toForm(job))).toBe(true);
    const res = fromForm(form);
    expect(res.ok && res.update.title).toBe('Ingénieur IA');
    expect(res.ok && res.update.location).toBeNull();
    expect(res.ok && res.update.salary_max).toBe(55000);
  });

  it('turns blanks into null and normalises amounts and codes', () => {
    const res = fromForm({
      ...toForm(job),
      company: '  ',
      remote_mode: '',
      salary_min: '50 000',
      salary_max: '60000,5',
      salary_currency: ' eur ',
      language: 'FR',
    });
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    expect(res.update.company).toBeNull();
    expect(res.update.remote_mode).toBeNull();
    expect(res.update.salary_min).toBe(50000);
    expect(res.update.salary_max).toBe(60000.5);
    expect(res.update.salary_currency).toBe('EUR');
    expect(res.update.language).toBe('fr');
  });

  it.each([
    [{ title: ' ' }, /title/],
    [{ description_text: '' }, /description/],
    [{ salary_min: 'abc' }, /Minimum salary/],
    [{ salary_max: '-5' }, /Maximum salary/],
    [{ salary_min: '70000', salary_max: '60000' }, /higher/],
  ])('refuses %j', (patch, message) => {
    const res = fromForm({ ...toForm(job), ...patch });
    expect(res.ok).toBe(false);
    expect(!res.ok && res.error).toMatch(message);
  });
});

describe('posting links', () => {
  it('prefers the canonical address and only allows http(s)', async () => {
    const { postingUrl, safeHref, shortUrl } = await import('../entrypoints/sidepanel/format');
    expect(postingUrl({ canonical_url: 'https://www.linkedin.com/jobs/view/42', source_url: 'https://x.test/search' })).toBe(
      'https://www.linkedin.com/jobs/view/42',
    );
    expect(postingUrl({ canonical_url: 'javascript:alert(1)', source_url: 'https://x.test/a' })).toBe('https://x.test/a');
    expect(safeHref('javascript:alert(1)')).toBeNull();
    expect(safeHref('not a url')).toBeNull();
    expect(shortUrl('https://www.indeed.com/viewjob?jk=abc')).toBe('indeed.com/viewjob');
  });
});
