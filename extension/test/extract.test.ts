import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { detectSite, extractJob, inferRemoteMode } from '../src/extractors';
import { detectLanguage, inferEmploymentType } from '../src/extractors/infer';

function load(name: string): Document {
  const html = readFileSync(join(import.meta.dirname, 'fixtures', name), 'utf8');
  return new DOMParser().parseFromString(html, 'text/html');
}

describe('extractJob: JSON-LD', () => {
  const res = extractJob(load('jsonld-greenhouse.html'), 'https://boards.greenhouse.io/acme/jobs/123?gh_src=x');

  it('extracts the main fields', () => {
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    expect(res.job).toMatchObject({
      title: 'Backend Engineer',
      company: 'Acme',
      location: 'Paris, FR',
      employment_type: 'Full time',
      site: 'greenhouse',
      extractor: 'json-ld',
      confidence: 'high',
      posted_at: '2026-10-01',
      canonical_url: 'https://boards.greenhouse.io/acme/jobs/123',
    });
  });

  it('reads structured salary, including string amounts', () => {
    if (!res.ok) throw new Error('not ok');
    expect(res.job).toMatchObject({
      salary_min: 50000,
      salary_max: 65000,
      salary_currency: 'EUR',
      salary_period: 'year',
    });
  });

  it('decodes a double-encoded HTML description into readable text', () => {
    if (!res.ok) throw new Error('not ok');
    expect(res.job.description_text).toContain('Build APIs with Python and PostgreSQL.');
    expect(res.job.description_text).toContain('- Design services');
    expect(res.job.description_text).not.toContain('<');
  });

  it('infers hybrid from the text', () => {
    if (!res.ok) throw new Error('not ok');
    expect(res.job.remote_mode).toBe('hybrid');
  });
});

describe('extractJob: JSON-LD in @graph, salary only in text', () => {
  const res = extractJob(load('jsonld-graph-no-salary.html'), 'https://jobs.globex.example/de');
  it('falls back to the salary regex and honours TELECOMMUTE', () => {
    if (!res.ok) throw new Error('not ok');
    expect(res.job).toMatchObject({
      title: 'Data Engineer',
      company: 'Globex',
      remote_mode: 'remote',
      salary_min: 55000,
      salary_max: 65000,
      salary_currency: 'EUR',
      salary_period: 'year',
      language: 'fr',
      site: 'other',
    });
  });
});

describe('extractJob: pages that are not a single job', () => {
  it('refuses result pages listing several postings', () => {
    expect(extractJob(load('jsonld-multiple.html'), 'https://jobs.example/search')).toEqual({
      ok: false,
      reason: 'multiple',
    });
  });

  it('picks the matching posting when the page URL is one of them', () => {
    const res = extractJob(load('jsonld-multiple.html'), 'https://jobs.example/b');
    expect(res.ok && res.job.title).toBe('Dev B');
  });

  it('reports no job for an ordinary article', () => {
    expect(extractJob(load('not-a-job.html'), 'https://blog.example/readme')).toEqual({
      ok: false,
      reason: 'no-job',
    });
  });
});

describe('extractJob: heuristic fallback', () => {
  const res = extractJob(load('heuristic-job.html'), 'https://www.initech.example/careers/devops');
  it('extracts with low confidence and without page chrome', () => {
    if (!res.ok) throw new Error('not ok');
    expect(res.job).toMatchObject({
      title: 'Ingénieur DevOps',
      company: 'Initech',
      extractor: 'heuristic',
      confidence: 'low',
      salary_min: 45000,
      salary_max: 55000,
      salary_period: 'year',
      remote_mode: 'hybrid',
    });
    expect(res.job.description_text).toContain('Kubernetes');
    expect(res.job.description_text).not.toContain('Accueil');
    expect(res.job.description_text).not.toContain('© Initech');
  });
});

describe('detectSite', () => {
  it.each([
    ['https://www.linkedin.com/jobs/view/1', 'linkedin'],
    ['https://fr.indeed.com/viewjob?jk=1', 'indeed'],
    ['https://uk.indeed.co.uk/viewjob?jk=1', 'indeed'],
    ['https://www.welcometothejungle.com/fr/companies/x/jobs/y', 'wttj'],
    ['https://boards.greenhouse.io/acme/jobs/1', 'greenhouse'],
    ['https://jobs.lever.co/acme/abc', 'lever'],
    ['https://acme.wd3.myworkdayjobs.com/en-US/careers/job/x', 'workday'],
    ['https://www.apec.fr/candidat/recherche-emploi.html/emploi/detail-offre/123', 'apec'],
    ['https://candidat.francetravail.fr/offres/recherche/detail/123', 'francetravail'],
    ['https://candidat.pole-emploi.fr/offres/recherche/detail/123', 'francetravail'],
    ['https://www.hellowork.com/fr-fr/emplois/123.html', 'hellowork'],
    ['https://example.com/jobs/1', 'other'],
    ['https://notlinkedin.com/jobs/1', 'other'],
  ])('%s -> %s', (url, site) => expect(detectSite(url)).toBe(site));
});

describe('inferRemoteMode', () => {
  it.each([
    ['Hybrid role, 2 days on site', 'hybrid'],
    ['Télétravail hybride possible', 'hybrid'],
    ['This is a fully remote position', 'remote'],
    ['100% remote', 'remote'],
    ['Télétravail complet', 'remote'],
    ['2 jours de télétravail par semaine', 'hybrid'],
    ['Télétravail partiel possible', 'hybrid'],
    ['Télétravail : 3 jours par semaine', 'hybrid'],
    ['Poste en full remote', 'remote'],
    ['100 % télétravail', 'remote'],
    ['Poste 100% à distance', 'remote'],
    ['Poste en présentiel uniquement', 'onsite'],
    ['We value remote work occasionally', undefined],
    ['On-site in Lyon', undefined],
  ])('%s -> %s', (text, mode) => expect(inferRemoteMode(text)).toBe(mode));
});

describe('extractJob: French listing on a page with a wrong lang attribute', () => {
  const res = extractJob(load('jsonld-fr-lang-en.html'), 'https://jobs.waynetech.example/data-lyon');
  it('keeps French values and detects the real language', () => {
    if (!res.ok) throw new Error('not ok');
    expect(res.job).toMatchObject({
      title: 'Ingénieur Data H/F',
      company: 'Wayne Tech',
      location: 'Lyon, Auvergne-Rhône-Alpes, FR',
      employment_type: 'CDI',
      remote_mode: 'hybrid',
      salary_min: 40000,
      salary_max: 50000,
      salary_currency: 'EUR',
      salary_period: 'year',
      language: 'fr',
    });
  });
});

describe('inferEmploymentType', () => {
  it.each([
    ['Développeur Python (CDI)', '', 'CDI'],
    ['Développeur', 'Contrat : CDD de 6 mois', 'CDD'],
    ['Data analyst en alternance', '', 'Alternance'],
    ['Stage - Data scientist', '', 'Stage'],
    ['Data scientist', 'Type de contrat : Stage de 6 mois', 'Stage'],
    ['Consultant freelance DevOps', '', 'Freelance'],
    ['Développeur', 'Vous serez en phase de stage de maturité du produit', undefined],
    ['Développeur', 'Nous recrutons', undefined],
  ])('%s | %s -> %s', (title, text, expected) => expect(inferEmploymentType(title, text)).toBe(expected));
});

describe('detectLanguage', () => {
  it('detects French and English, and abstains on short text', () => {
    expect(detectLanguage("Au sein de l'équipe produit, vous participez à la conception de nos services et vous travaillez avec les développeurs pour livrer des fonctionnalités. Nous recherchons une personne qui aime apprendre et qui sait communiquer avec les équipes.")).toBe('fr');
    expect(detectLanguage('You will work with our team to build the platform and we are looking for someone who is able to ship features to our users with the right quality.')).toBe('en');
    expect(detectLanguage('Python SQL')).toBeUndefined();
  });
});
