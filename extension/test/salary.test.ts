import { describe, expect, it } from 'vitest';
import { parseSalary } from '../src/extractors/salary';

type Expected = [min: number, max: number | null, cur: string, period: string | null];

describe('parseSalary', () => {
  it.each<[string, Expected]>([
    ['Salary: €45,000 - €55,000 a year', [45000, 55000, 'EUR', 'year']],
    ['$80K–$100K per year', [80000, 100000, 'USD', 'year']],
    ['45-55k€ par an', [45000, 55000, 'EUR', 'year']],
    ['45 000 € - 55 000 € par an', [45000, 55000, 'EUR', 'year']],
    ['£300 - £400 per day', [300, 400, 'GBP', 'day']],
    ['35-45€/h', [35, 45, 'EUR', 'hour']],
    ['TJM 450 - 550 €', [450, 550, 'EUR', 'day']],
    ['3 500 - 4 200 € brut par mois', [3500, 4200, 'EUR', 'month']],
    ['Up to $120,000', [120000, null, 'USD', 'year']],
    ['from 60k EUR yearly', [60000, null, 'EUR', 'year']],
    ['CHF 90.000 - 110.000', [90000, 110000, 'CHF', 'year']],
    ['Rémunération : 40 à 50 K€ brut annuel', [40000, 50000, 'EUR', 'year']],
    ['Salaire entre 35 000 et 45 000 euros par an', [35000, 45000, 'EUR', 'year']],
    ['40k-50k€', [40000, 50000, 'EUR', 'year']],
    ['38-42 K€ / an', [38000, 42000, 'EUR', 'year']],
    ['De 2 800 à 3 400 € brut mensuel', [2800, 3400, 'EUR', 'month']],
    ['À partir de 3000€ net/mois', [3000, null, 'EUR', 'month']],
    ['TJM : 500 - 600 €/jour', [500, 600, 'EUR', 'day']],
    ['45K€', [45000, null, 'EUR', 'year']],
    ['42K € par yr - 50K € par yr', [42000, 50000, 'EUR', 'year']],
    ['70K € par yr - 120K € par yr', [70000, 120000, 'EUR', 'year']],
    ['40K € par an', [40000, null, 'EUR', 'year']],
    ['$80K/yr - $100K/yr', [80000, 100000, 'USD', 'year']],
  ])('%s', (text, [min, max, cur, period]) => {
    expect(parseSalary(text)).toEqual({
      salary_min: min,
      salary_max: max,
      salary_currency: cur,
      salary_period: period,
    });
  });

  it.each([
    '5-10 years of experience',
    'Our revenue grew to $10M last year',
    "Une entreprise de 250 collaborateurs avec 10 M€ de chiffre d'affaires",
    "Expérience de 3 à 5 ans, 2 jours de télétravail",
    'Disponible de 9h à 18h',
    'We raised €25 million in Series B',
    'Join 2 000 colleagues in 12 countries',
    '',
  ])('ignores: %s', (text) => expect(parseSalary(text)).toBeNull());
});
