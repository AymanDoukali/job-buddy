import type { JobIn } from './types';

export type Salary = Pick<
  JobIn,
  'salary_min' | 'salary_max' | 'salary_currency' | 'salary_period'
>;

const CURRENCIES: Record<string, string> = {
  '€': 'EUR', eur: 'EUR', euro: 'EUR', euros: 'EUR',
  $: 'USD', usd: 'USD', dollar: 'USD', dollars: 'USD',
  '£': 'GBP', gbp: 'GBP',
  chf: 'CHF', cad: 'CAD',
};

const CUR = String.raw`(?:€|\$|£|EUR|USD|GBP|CHF|CAD|euros?|dollars?)`;
const NUM = String.raw`\d{1,3}(?:[ .,  ]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?`;
const SP = String.raw`[ \t  ]*`;
const K = String.raw`[kK]?`;

const RANGE = new RegExp(
  `(?<c1>${CUR})?${SP}(?<n1>${NUM})${SP}(?<k1>${K})${SP}(?<c2>${CUR})?${SP}` +
    `(?:(?:par|per|/)${SP}[a-z]{2,6}\\.?${SP})?` +
    `(?:-|–|—|to|à|et|and)${SP}(?<c3>${CUR})?${SP}(?<n2>${NUM})${SP}(?<k2>${K})${SP}(?<c4>${CUR})?`,
  'i',
);
const SINGLE_CUR_FIRST = new RegExp(`(?<c>${CUR})${SP}(?<n>${NUM})${SP}(?<k>${K})`, 'i');
const SINGLE_CUR_LAST = new RegExp(`(?<n>${NUM})${SP}(?<k>${K})${SP}(?<c>${CUR})`, 'i');

const PERIODS: [RegExp, NonNullable<JobIn['salary_period']>][] = [
  [/per\s+hour|par\s+(?:hr|hour)|an\s+hour|hourly|\/\s*h(?:r|our)?\b|par\s+heure|\/heure|de l['’]heure/i, 'hour'],
  [/per\s+day|par\s+day|a\s+day|daily|\/\s*day|par\s+jour|\/jour|tjm|taux journalier/i, 'day'],
  [/per\s+week|par\s+(?:wk|week)|a\s+week|weekly|\/\s*week|par\s+semaine/i, 'week'],
  [/per\s+month|par\s+(?:mo|month)|a\s+month|monthly|\/\s*month|par\s+mois|\/mois|mensuel/i, 'month'],
  [/per\s+year|par\s+(?:yr|year)|a\s+year|yearly|annual|annually|p\.?a\.?\b|\/\s*y(?:ea)?r|par\s+an|\/an\b|annuel|brut\s+annuel/i, 'year'],
];

function toNumber(raw: string): number {
  let s = raw.replace(/[\s  ]/g, '');
  // "55,000" / "55.000" (thousands) vs "45,5" (decimal)
  s = s.replace(/[.,](?=\d{3}(?:\D|$))/g, '');
  return Number(s.replace(',', '.'));
}

function currencyOf(...candidates: (string | undefined)[]): string | undefined {
  const hit = candidates.find(Boolean);
  return hit ? CURRENCIES[hit.toLowerCase()] : undefined;
}

function periodNear(text: string, start: number, end: number): Salary['salary_period'] {
  const matched = text.slice(start, end);
  const after = text.slice(end, end + 40);
  const before = text.slice(Math.max(0, start - 30), start);
  for (const window of [matched, after, before]) {
    for (const [re, period] of PERIODS) if (re.test(window)) return period;
  }
  return null;
}

/** "10M", "2 million" right after a figure is revenue/funding, not pay. */
function isBigMoney(text: string, end: number): boolean {
  return /^\s*(?:m\b|mn\b|million|bn\b|billion|md\b|milliard)/i.test(text.slice(end, end + 12));
}

function finish(
  min: number,
  max: number | null,
  currency: string,
  period: Salary['salary_period'],
): Salary | null {
  if (!Number.isFinite(min) || min <= 0) return null;
  let p = period;
  if (!p) p = min >= 20000 ? 'year' : min < 200 ? 'hour' : null;
  return { salary_min: min, salary_max: max, salary_currency: currency, salary_period: p };
}

/** Best-effort salary from free text. Requires a currency marker so "5-10 years" never matches. */
export function parseSalary(text: string): Salary | null {
  const range = RANGE.exec(text);
  if (range?.groups) {
    const g = range.groups;
    const currency = currencyOf(g.c1, g.c2, g.c3, g.c4);
    const end = range.index + range[0].length;
    if (currency && !isBigMoney(text, end)) {
      let a = toNumber(g.n1!);
      let b = toNumber(g.n2!);
      const k = Boolean(g.k1 || g.k2);
      if (k) {
        if (g.k1 || a < 1000) a *= 1000;
        if (g.k2 || b < 1000) b *= 1000;
      }
      if (a > 0 && b >= a) {
        return finish(a, b, currency, periodNear(text, range.index, end));
      }
    }
  }

  for (const re of [SINGLE_CUR_FIRST, SINGLE_CUR_LAST]) {
    const m = re.exec(text);
    if (!m?.groups) continue;
    const end = m.index + m[0].length;
    if (isBigMoney(text, end)) continue;
    let n = toNumber(m.groups.n!);
    if (m.groups.k) n *= 1000;
    const currency = currencyOf(m.groups.c);
    const s = currency && finish(n, null, currency, periodNear(text, m.index, end));
    if (s) return s;
  }
  return null;
}
