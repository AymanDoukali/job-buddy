import type { MatchOut } from '../../src/api/protocol';

type Verdict = MatchOut['verdict'];
type PrefStatus = MatchOut['preferences'][number]['status'];

export const VERDICT_LABEL: Record<Verdict, string> = {
  strong: 'Strong match',
  good: 'Good match',
  partial: 'Partial match',
  weak: 'Weak match',
};

export const STATUS_ICON: Record<PrefStatus, string> = {
  ok: '✓',
  mismatch: '✗',
  unknown: '?',
  'n/a': '–',
};

export const PREF_LABEL: Record<MatchOut['preferences'][number]['key'], string> = {
  location: 'Location',
  work_mode: 'Work mode',
  contract: 'Contract',
  salary: 'Salary',
  deal_breakers: 'Deal-breakers',
};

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
