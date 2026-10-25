import { describe, expect, it } from 'vitest';
import { evidenceLabels, formatCost, staleReason } from '../entrypoints/sidepanel/match-format';

describe('match-format', () => {
  it('names the profile items a point cites, falling back to the id', () => {
    const evidence = { exp1: 'AI Engineer — Geoptis' };
    expect(evidenceLabels(['exp1', 'p9'], evidence)).toBe('AI Engineer — Geoptis, p9');
    expect(evidenceLabels([], evidence)).toBe('');
  });

  it('formats cost, including cached and unknown', () => {
    expect(formatCost(null)).toBe('cost unknown');
    expect(formatCost(0)).toBe('$0 (cached)');
    expect(formatCost(0.00002)).toBe('< $0.0001');
    expect(formatCost(0.0123)).toBe('$0.0123');
  });

  it('only explains staleness when the match is stale', () => {
    expect(staleReason({ stale: false })).toBeNull();
    expect(staleReason({ stale: true })).toMatch(/Score again/);
  });
});
