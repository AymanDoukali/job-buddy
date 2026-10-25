import type { MatchOut } from '../../src/api/protocol';

type Verdict = MatchOut['verdict'];
type PrefStatus = MatchOut['preferences'][number]['status'];
type SkillLevel = MatchOut['coverage']['required_matched'][number]['level'];

export const VERDICT_LABEL: Record<Verdict, string> = {
  strong: 'Strong match',
  good: 'Good match',
  partial: 'Partial match',
  weak: 'Weak match',
};

export const STATUS_ICON: Record<PrefStatus, string> = {
  ok: '✓',
  mismatch: '✗',
  uncertain: '≈',
  unknown: '?',
  'n/a': '–',
};

export const STATUS_HELP: Record<PrefStatus, string> = {
  ok: 'Compatible',
  mismatch: 'Confirmed incompatibility (counted)',
  uncertain: 'Possible incompatibility, not confirmed (not counted)',
  unknown: 'The job does not say',
  'n/a': 'You set no preference',
};

export const PREF_LABEL: Record<MatchOut['preferences'][number]['key'], string> = {
  location: 'Location',
  work_mode: 'Work mode',
  contract: 'Contract',
  salary: 'Salary',
  deal_breakers: 'Deal-breakers',
};

export const BASIS_LABEL = { rule: 'rule', ai: 'AI', none: '' } as const;

/** How strongly the profile documents a skill. */
export const LEVEL_MARK: Record<SkillLevel, string> = { demonstrated: '●', listed: '◐', mentioned: '○' };
export const LEVEL_LABEL: Record<SkillLevel, string> = {
  demonstrated: 'Used in an experience or project',
  listed: 'Only listed in a skills group',
  mentioned: 'Only mentioned in your summary or education',
};

export const GAP_STATUS_LABEL = {
  not_documented: 'Not documented in your profile',
  confirmed: 'Your profile shows otherwise',
} as const;

/** "Geoptis — AI Engineer, Project — X" for the profile item ids a point cites. */
export function evidenceLabels(ids: string[], evidence: Record<string, string>): string {
  return ids.map((id) => evidence[id] ?? id).join(', ');
}

export function formatCost(usd: number | null | undefined): string {
  if (usd == null) return 'cost unknown';
  if (usd === 0) return '$0 (cached)';
  return usd < 0.0001 ? '< $0.0001' : `$${usd.toFixed(4)}`;
}

/** Why a stored match is out of date, or null when it is current. */
export function staleReason(m: Pick<MatchOut, 'stale'>): string | null {
  return m.stale ? 'The job or your profile changed since this score. Score again to refresh it.' : null;
}

const pct = (x: number) => `${Number((x * 100).toFixed(1))}%`;

/** "35%" normally; "38.5% (default 25%)" when another component was unavailable. */
export function weightText(c: Pick<MatchOut['components'][number], 'weight' | 'default_weight' | 'available'>): string {
  if (!c.available) return 'unavailable';
  return Math.abs(c.weight - c.default_weight) < 0.0005
    ? pct(c.weight)
    : `${pct(c.weight)} (default ${pct(c.default_weight)})`;
}

export function monthsText(months: number): string {
  if (months < 12) return `${months} month${months === 1 ? '' : 's'}`;
  const years = months / 12;
  return `${Number(years.toFixed(1))} year${years === 1 ? '' : 's'}`;
}

/** "Relevant: 1.2 years of 2.5 years total (the posting asks for 3+)". */
export function experienceText(e: MatchOut['experience']): string {
  const asked = e.required_years != null ? ` (the posting asks for ${e.required_years}+)` : '';
  return `${monthsText(e.relevant_months)} relevant of ${monthsText(e.total_months)} total${asked}`;
}

/** The sentence under the similarity bar: what it is, the raw value, and whether it was clamped. */
export function similarityNote(s: MatchOut['similarity']): string {
  if (s.mean_top_cosine == null) return '';
  const raw = `Raw cosine ${s.mean_top_cosine.toFixed(3)}, mapped from ${s.bounds_low} → 0 to ${s.bounds_high} → 100.`;
  if (s.saturated === 'high') return `${raw} Above the upper bound: clamped to 100, the real closeness may be higher.`;
  if (s.saturated === 'low') return `${raw} Below the lower bound: clamped to 0.`;
  return raw;
}
