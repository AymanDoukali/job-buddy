import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { extractJob } from '../src/extractors';
import { parseRelativeDate } from '../src/extractors/infer';
import { linkedinJobId, parseLinkedInText } from '../src/extractors/linkedin';

// Real text captured from a LinkedIn search page (FR UI) with a job open in the right-hand pane.
const FR = readFileSync(join(import.meta.dirname, 'fixtures', 'linkedin-search-detail.txt'), 'utf8');
const NOW = new Date('2026-10-25T12:00:00Z');

function docFromText(text: string): Document {
  const body = text
    .split('\n')
    .map((l) => `<p>${l.replace(/&/g, '&amp;').replace(/</g, '&lt;')}</p>`)
    .join('');
  return new DOMParser().parseFromString(`<html lang="fr"><body><main>${body}</main></body></html>`, 'text/html');
}

describe('parseLinkedInText (French UI, search page with detail pane)', () => {
  const job = parseLinkedInText(FR, NOW)!;

  it('takes title, company and location from the open job, not from the list', () => {
    expect(job).toMatchObject({
      title: 'Ingénieur IA (H-F)',
      company: 'Klanik',
      location: 'Nice, Provence-Alpes-Côte d’Azur, France',
      remote_mode: 'onsite',
      employment_type: 'Temps plein',
      posted_at: '2026-10-18',
    });
  });

  it('does not pick up salaries from other jobs in the results list', () => {
    expect(job.salary_min).toBeUndefined();
    expect(job.salary_max).toBeUndefined();
  });

  it('keeps only the job description', () => {
    const d = job.description_text!;
    expect(d.startsWith('Depuis sa création')).toBe(true);
    expect(d).toContain('Missions');
    expect(d).toContain('MCP (Model Context Protocol)');
    expect(d).toContain('Certification cloud');
    for (const noise of ['Premium', 'ADENES', 'AVEST', 'abonnés', 'Voir plus', 'Plus de 99 résultats']) {
      expect(d).not.toContain(noise);
    }
  });
});

describe('parseLinkedInText (English UI, salary chip)', () => {
  const en = [
    'Acme',
    'Data Engineer',
    'Paris, Île-de-France, France · 2 days ago · 10 applicants',
    'Hybrid',
    'Full-time',
    '$80K/yr - $100K/yr',
    'Apply',
    'About the job',
    'Build data pipelines in Python and SQL.',
    '',
    'About the company',
    'Acme builds things.',
  ].join('\n');

  it('parses chips, salary and relative date', () => {
    expect(parseLinkedInText(en, NOW)).toMatchObject({
      title: 'Data Engineer',
      company: 'Acme',
      location: 'Paris, Île-de-France, France',
      remote_mode: 'hybrid',
      employment_type: 'Full-time',
      salary_min: 80000,
      salary_max: 100000,
      salary_currency: 'USD',
      salary_period: 'year',
      posted_at: '2026-10-23',
      description_text: 'Build data pipelines in Python and SQL.',
    });
  });

  it('returns null when no job detail is on the page', () => {
    expect(parseLinkedInText('Offres d’emploi\nPlus de 99 résultats\nKlanik\nNice (Sur site)', NOW)).toBeNull();
  });
});

describe('extractJob on LinkedIn URLs', () => {
  const url = 'https://www.linkedin.com/jobs/search/?currentJobId=4300000001&keywords=ia&geoId=105015875';

  it('saves a stable per-job canonical URL instead of the search URL', () => {
    const res = extractJob(docFromText(FR), url);
    if (!res.ok) throw new Error(`not ok: ${res.reason}`);
    expect(res.job).toMatchObject({
      site: 'linkedin',
      extractor: 'site',
      confidence: 'high',
      canonical_url: 'https://www.linkedin.com/jobs/view/4300000001/',
      title: 'Ingénieur IA (H-F)',
      company: 'Klanik',
      language: 'fr',
    });
  });

  it('asks the user to open a job when only the list is visible', () => {
    const listOnly = FR.split('Klanik\n\nIngénieur IA (H-F)\n\nNice, Provence')[0]!;
    expect(extractJob(docFromText(listOnly), url)).toEqual({ ok: false, reason: 'select-job' });
  });

  it('never falls back to the generic extractor on other LinkedIn pages', () => {
    expect(extractJob(docFromText(FR), 'https://www.linkedin.com/feed/')).toMatchObject({ ok: true });
    expect(extractJob(docFromText('Fil d’actualité\nQuelqu’un a publié'), 'https://www.linkedin.com/feed/')).toEqual({
      ok: false,
      reason: 'no-job',
    });
  });
});

describe('linkedinJobId', () => {
  it.each([
    ['https://www.linkedin.com/jobs/view/4300000001/', '4300000001'],
    ['https://www.linkedin.com/jobs/view/ingenieur-ia-at-klanik-4300000001?trk=x', '4300000001'],
    ['https://www.linkedin.com/jobs/search/?currentJobId=4300000002&q=x', '4300000002'],
    ['https://www.linkedin.com/jobs/search/?q=x', undefined],
  ])('%s -> %s', (url, id) => expect(linkedinJobId(url)).toBe(id));
});

describe('parseRelativeDate', () => {
  it.each([
    ['Publication il y a 1 semaine', '2026-10-18'],
    ['il y a 3 jours', '2026-10-22'],
    ['il y a 2 mois', '2026-08-26'],
    ['il y a 5 heures', '2026-10-25'],
    ['3 weeks ago', '2026-10-04'],
    ['Posted 1 day ago', '2026-10-24'],
    ['Publié récemment', undefined],
  ])('%s -> %s', (text, iso) => expect(parseRelativeDate(text, NOW)).toBe(iso));
});
