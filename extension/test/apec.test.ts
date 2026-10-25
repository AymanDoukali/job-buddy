import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { extractJob } from '../src/extractors';
import { expandApecDescription } from '../src/extractors/apec';

// Full "Descriptif du poste" block as shown on the APEC page (real posting text).
const FULL = readFileSync(join(import.meta.dirname, 'fixtures', 'apec-description.txt'), 'utf8').trim();

// What APEC's JSON-LD `description` contains: intro + missions only, paragraphs glued together.
const JSONLD =
  'Notre client est une start-up technologique développant une infrastructure de marché destinée aux opérations aériennes.Sa plateforme permet aux compagnies aériennes d’échanger des créneaux de décollage afin de réduire les retards et d’améliorer leur performance opérationnelle. Après une levée de fonds récente et plusieurs premiers déploiements auprès de grandes compagnies européennes, l’entreprise renforce son équipe technique.Vous rejoignez une équipe resserrée composée d’un CTO, d’un Lead Engineer et de deux ingénieurs. Vous prenez en charge les sujets de Machine Learning appliqués à la modélisation et à la prévision des opérations aériennes.MissionsTraiter et analyser d’importants volumes de données opérationnellesDévelopper des modèles de Machine Learning appliqués aux séries temporellesTravailler sur des problématiques de chaînes de Markov, de théorie des graphes ou de données géospatialesTransformer les modèles développés en solutions fiables et exploitables en productionMettre en place le suivi, le réentraînement et l’amélioration continue des modèlesCollaborer avec le CTO et le Lead Engineer sur l’intégration des modèles au produitParticiper aux réflexions produit et aux travaux de recherche appliquée';

const HEADER = ['AI/ML Engineer F/H', 'BLUETHINK', 'PARIS 08 - 75', 'Postuler', 'Sauvegarder'].join('\n');
const FOOTER = ['Postuler', 'Partager', 'Offres similaires', 'Data Scientist Senior', 'Autre société'].join('\n');
const page = (...parts: string[]) => parts.join('\n\n');

describe('expandApecDescription', () => {
  it('replaces the truncated JSON-LD text with the full, structured description', () => {
    const out = expandApecDescription(page(HEADER, FULL, FOOTER), JSONLD)!;
    expect(out.startsWith('Notre client est une start-up')).toBe(true);
    expect(out).toContain('Profil recherché');
    expect(out).toContain('Environnement technique');
    expect(out.endsWith('données temps réel.')).toBe(true);
    // paragraph structure is back
    expect(out).toContain('aériennes.\n\nSa plateforme');
    expect(out).toContain('Missions\n\nTraiter et analyser');
    for (const chrome of ['Postuler', 'Partager', 'Offres similaires', 'Data Scientist Senior', 'BLUETHINK']) {
      expect(out).not.toContain(chrome);
    }
  });

  it('trims trailing page chrome even when no known end marker follows', () => {
    const out = expandApecDescription(page(HEADER, FULL, 'Suivre', 'Aide', 'Mentions'), JSONLD)!;
    expect(out.endsWith('données temps réel.')).toBe(true);
  });

  it('keeps the JSON-LD text when the page block is a different posting', () => {
    const other = 'Descriptif du poste\nUne tout autre annonce, pour un poste de comptable dans une PME de Lyon, avec une longue description sans rapport.';
    expect(expandApecDescription(page(HEADER, other), JSONLD)).toBeUndefined();
  });

  it('keeps the JSON-LD text when the heading is missing or there is no JSON-LD text', () => {
    expect(expandApecDescription(page(HEADER, FULL.replace('Descriptif du poste', 'Autre')), JSONLD)).toBeUndefined();
    expect(expandApecDescription(page(HEADER, FULL), undefined)).toBeUndefined();
  });

  it('never returns something shorter than the JSON-LD text', () => {
    const short = 'Descriptif du poste\nNotre client est une start-up technologique développant une infrastructure de marché destinée aux opérations aériennes.';
    expect(expandApecDescription(page(HEADER, short), JSONLD)).toBeUndefined();
  });
});

describe('extractJob on an APEC page', () => {
  const url = 'https://www.apec.fr/candidat/recherche-emploi.html/emploi/detail-offre/123456789W';
  const ld = {
    '@context': 'https://schema.org',
    '@type': 'JobPosting',
    title: 'AI/ML Engineer F/H',
    description: JSONLD,
    datePosted: '2026-10-24',
    employmentType: 'FULL_TIME',
    hiringOrganization: { '@type': 'Organization', name: 'BLUETHINK' },
    jobLocation: { '@type': 'Place', address: { '@type': 'PostalAddress', addressLocality: 'PARIS 08', addressRegion: 'PARIS', addressCountry: 'FR' } },
    baseSalary: { '@type': 'MonetaryAmount', currency: 'EUR', value: { minValue: 65000, maxValue: 85000, unitText: 'YEAR' } },
  };
  const html = `<html lang="fr"><head><script type="application/ld+json">${JSON.stringify(ld)}</script></head><body><main>
    <h1>AI/ML Engineer F/H</h1><p>BLUETHINK</p>
    ${FULL.split('\n').map((l) => `<p>${l}</p>`).join('')}
    <p>Postuler</p><p>Offres similaires</p><p>Data Scientist Senior</p></main></body></html>`;
  const res = extractJob(new DOMParser().parseFromString(html, 'text/html'), url);

  it('keeps JSON-LD metadata and uses the full description from the page', () => {
    if (!res.ok) throw new Error('not ok');
    expect(res.job).toMatchObject({
      site: 'apec',
      extractor: 'json-ld',
      title: 'AI/ML Engineer F/H',
      company: 'BLUETHINK',
      salary_min: 65000,
      salary_max: 85000,
      salary_period: 'year',
      posted_at: '2026-10-24',
      language: 'fr',
    });
    expect(res.job.description_text).toContain('Profil recherché');
    expect(res.job.description_text).toContain('Environnement technique');
    expect(res.job.description_text).not.toContain('Offres similaires');
  });
});
