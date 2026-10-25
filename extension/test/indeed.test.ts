import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { extractJob } from '../src/extractors';
import { indeedJobKey, parseIndeedText } from '../src/extractors/indeed';
import { parseSalary } from '../src/extractors/salary';

// Real text captured from Indeed FR: recommended-jobs list with one job open below it.
const FR = readFileSync(join(import.meta.dirname, 'fixtures', 'indeed-fr-detail.txt'), 'utf8');

function docFromText(text: string): Document {
  const body = text
    .split('\n')
    .map((l) => `<p>${l.replace(/&/g, '&amp;').replace(/</g, '&lt;')}</p>`)
    .join('');
  return new DOMParser().parseFromString(`<html lang="fr"><body><main>${body}</main></body></html>`, 'text/html');
}

describe('parseIndeedText (FR, list + open job)', () => {
  const job = parseIndeedText(FR)!;

  it('takes the open job, not the first card of the list', () => {
    expect(job).toMatchObject({
      title: 'Ingénieur Data Analyst H/F',
      company: 'UEM',
      location: 'Metz (57)',
      employment_type: 'CDI',
      salary_min: 43000,
      salary_max: 51000,
      salary_currency: 'EUR',
      salary_period: 'year',
    });
  });

  it('keeps only the description of the open job', () => {
    const d = job.description_text!;
    expect(d).toContain('Qui sommes nous ?');
    expect(d).toContain('Excel est indispensable');
    expect(d).toContain("Niveau d'études");
    for (const noise of ['Soutien scolaire', 'Crédit Agricole', 'Emplois recommandés', 'Bienvenue', 'Continuer pour postuler']) {
      expect(d).not.toContain(noise);
    }
  });

  it('returns null when only the list is on the page', () => {
    const listOnly = FR.split('Ingénieur Data Analyst H/F\n\nUEM\nMetz (57)')[0]!;
    expect(parseIndeedText(listOnly)).toBeNull();
  });

  it('copes with a job that has no salary line and a different contract', () => {
    const text = [
      'Développeur Python (H/F)',
      'Initech',
      'Lyon (69)',
      'Continuer pour postuler',
      'Détails du poste',
      'CDD',
      'Description du poste',
      'Vous développez des API.',
    ].join('\n');
    const j = parseIndeedText(text)!;
    expect(j).toMatchObject({ title: 'Développeur Python (H/F)', company: 'Initech', location: 'Lyon (69)', employment_type: 'CDD' });
    expect(j.salary_min).toBeUndefined();
  });
});

describe('extractJob on Indeed URLs', () => {
  const url = 'https://fr.indeed.com/jobs?q=data&l=Metz&vjk=0123456789abcdef&from=serp';

  it('saves a per-job canonical URL on the same Indeed domain', () => {
    const res = extractJob(docFromText(FR), url);
    if (!res.ok) throw new Error(`not ok: ${res.reason}`);
    expect(res.job).toMatchObject({
      site: 'indeed',
      extractor: 'site',
      confidence: 'high',
      canonical_url: 'https://fr.indeed.com/viewjob?jk=0123456789abcdef',
      title: 'Ingénieur Data Analyst H/F',
      language: 'fr',
    });
  });

  it('asks to open a job when only the list is visible', () => {
    const listOnly = FR.split('Ingénieur Data Analyst H/F\n\nUEM\nMetz (57)')[0]!;
    expect(extractJob(docFromText(listOnly), 'https://fr.indeed.com/')).toEqual({ ok: false, reason: 'select-job' });
  });

  it('reports no job on unrelated Indeed pages', () => {
    expect(extractJob(docFromText('Avis sur les entreprises'), 'https://fr.indeed.com/cmp/Uem')).toEqual({
      ok: false,
      reason: 'no-job',
    });
  });
});

describe('indeedJobKey', () => {
  it.each([
    ['https://fr.indeed.com/jobs?q=x&vjk=abc123', 'abc123'],
    ['https://fr.indeed.com/viewjob?jk=def456&from=serp', 'def456'],
    ['https://fr.indeed.com/jobs?q=x', undefined],
  ])('%s -> %s', (url, key) => expect(indeedJobKey(url)).toBe(key));
});

describe('French pay formats seen on Indeed', () => {
  it.each([
    ['De 43 000 € à 51 000 € par an', [43000, 51000, 'EUR', 'year']],
    ['De 16,49 € à 24,89 € de l’heure', [16.49, 24.89, 'EUR', 'hour']],
    ['43 000 € par an', [43000, null, 'EUR', 'year']],
    ['À partir de 2 517 € par mois', [2517, null, 'EUR', 'month']],
    ['De 4 000 € à 5 000 € par mois', [4000, 5000, 'EUR', 'month']],
    ['43-51 k€', [43000, 51000, 'EUR', 'year']],
  ])('%s', (text, [min, max, cur, period]) => {
    expect(parseSalary(text as string)).toEqual({
      salary_min: min,
      salary_max: max,
      salary_currency: cur,
      salary_period: period,
    });
  });
});

describe('dedicated sites still use JSON-LD when no job is open in the text', () => {
  it('reads a standalone Indeed job page with structured data', () => {
    const html = `<html lang="fr"><head><script type="application/ld+json">${JSON.stringify({
      '@type': 'JobPosting',
      title: 'Développeur Python',
      description: '<p>Vous développez des API pour nos clients.</p>',
      hiringOrganization: { name: 'Initech' },
    })}</script></head><body><main><p>Page chargée</p></main></body></html>`;
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const res = extractJob(doc, 'https://fr.indeed.com/viewjob?jk=abc');
    if (!res.ok) throw new Error('not ok');
    expect(res.job).toMatchObject({ title: 'Développeur Python', company: 'Initech', extractor: 'json-ld', site: 'indeed' });
  });
});
