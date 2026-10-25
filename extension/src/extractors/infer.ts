import type { JobIn } from './types';

/**
 * Text inferences for listings that don't say it in structured data. Most listings are French,
 * so every rule covers French and English. Rules stay conservative: no match -> undefined.
 */

const REMOTE = new RegExp(
  [
    String.raw`100\s?%\s*(?:remote|t[ée]l[ée]travail|en t[ée]l[ée]travail|[àa] distance)`,
    String.raw`\b(?:fully|full|100\s?%)[- ]remote\b`,
    String.raw`\bremote[- ]first\b`,
    String.raw`t[ée]l[ée]travail\s+(?:complet|total|int[ée]gral)`,
    String.raw`(?:poste|travail)\s+(?:enti[èe]rement\s+)?[àa] distance`,
  ].join('|'),
  'i',
);

const HYBRID = new RegExp(
  [
    String.raw`\bhybrid(?:e)?\b`,
    String.raw`t[ée]l[ée]travail\s+(?:partiel|hybride|occasionnel|possible|autoris[ée]|flexible|\d)`,
    String.raw`(?:\d|un|deux|trois|quatre|plusieurs)\s+jours?\s+(?:de\s+|en\s+|par\s+semaine\s+(?:de|en)\s+)?(?:t[ée]l[ée]travail|remote|[àa] domicile)`,
    String.raw`t[ée]l[ée]travail\s*:?\s*(?:\d|un|deux|trois)\s+jours?`,
    String.raw`(?:\d|two|three|four)\s+days?\s+(?:a|per|each)\s+week\s+(?:remote|from home|at home)`,
  ].join('|'),
  'i',
);

const ONSITE = /100\s?%\s*(?:pr[ée]sentiel|sur site|on[- ]?site)|pr[ée]sentiel\s+(?:uniquement|exclusivement)|on[- ]site only/i;

export function inferRemoteMode(text: string): JobIn['remote_mode'] | undefined {
  if (HYBRID.test(text)) return 'hybrid';
  if (REMOTE.test(text)) return 'remote';
  if (ONSITE.test(text)) return 'onsite';
  return undefined;
}

/** French contract types first (what recruiters in France actually filter on). */
export function inferEmploymentType(title: string, text: string): string | undefined {
  const rules: [RegExp, string][] = [
    [/\bcdi\b/i, 'CDI'],
    [/\bcdd\b/i, 'CDD'],
    [/\balternance\b|\bapprentissage\b|contrat\s+(?:de\s+)?professionnalisation/i, 'Alternance'],
    [/int[ée]rim\b|\bmission d'int[ée]rim/i, 'Intérim'],
    [/\bfreelance\b|\bind[ée]pendant\b|\bportage salarial\b/i, 'Freelance'],
  ];
  for (const [re, label] of rules) if (re.test(title)) return label;
  // "stage" is also an ordinary word, so outside the title require a contract-like context.
  if (/\bstage\b|\binternship\b/i.test(title)) return 'Stage';
  for (const [re, label] of rules) if (re.test(text)) return label;
  if (
    /(?:contrat|type de contrat|nature du contrat)\s*:?\s*stage|\bstage de (?:fin d'[ée]tudes|\d+\s*(?:mois|semaines))|\binternship of\b/i.test(
      text,
    )
  ) {
    return 'Stage';
  }
  return undefined;
}

const FR_WORDS = new Set(
  'le la les des du de un une et est sont pour avec dans sur vous nous votre notre au aux que qui en l d qu ce cette ses vos nos par ou'.split(
    ' ',
  ),
);
const EN_WORDS = new Set(
  'the and with for you we our your will are is of to in an that this be as on or at by from have has'.split(
    ' ',
  ),
);

/** 'fr' | 'en' from stopword frequencies; undefined when unclear. Page `lang` attributes lie often. */
export function detectLanguage(text: string): 'fr' | 'en' | undefined {
  const words = text.slice(0, 5000).toLowerCase().split(/[^\p{L}]+/u);
  let fr = 0;
  let en = 0;
  for (const w of words) {
    if (FR_WORDS.has(w)) fr++;
    if (EN_WORDS.has(w)) en++;
  }
  if (fr + en < 15) return undefined;
  const share = fr / (fr + en);
  return share >= 0.65 ? 'fr' : share <= 0.35 ? 'en' : undefined;
}

/** "fr-FR" -> "fr". */
export function normalizeLang(lang: string | undefined | null): string | undefined {
  const m = /^[a-z]{2}/i.exec(lang?.trim() ?? '');
  return m ? m[0].toLowerCase() : undefined;
}

const UNIT_DAYS: [RegExp, number][] = [
  [/^(?:minute|heure|hour)/i, 0],
  [/^(?:jour|day)/i, 1],
  [/^(?:semaine|week)/i, 7],
  [/^mois|^month/i, 30],
  [/^(?:an|year)/i, 365],
];

/**
 * "il y a 3 semaines" / "2 days ago" -> approximate ISO date (YYYY-MM-DD, UTC).
 * Job boards only give relative ages, so this is an estimate, good to the day or so.
 */
export function parseRelativeDate(text: string, now: Date = new Date()): string | undefined {
  const m =
    /il y a\s+(\d+)\s+([a-zéû]+)/i.exec(text) ?? /(\d+)\s+([a-z]+)\s+ago/i.exec(text);
  if (!m) return undefined;
  const unit = UNIT_DAYS.find(([re]) => re.test(m[2]!));
  if (!unit) return undefined;
  const d = new Date(now.getTime() - Number(m[1]) * unit[1] * 86_400_000);
  return d.toISOString().slice(0, 10);
}
