import { describe, expect, it } from 'vitest';
import {
  evidenceLabels,
  experienceText,
  formatCost,
  monthsText,
  similarityNote,
  staleReason,
  weightText,
} from '../entrypoints/sidepanel/match-format';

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

  it('discloses weights that differ from the defaults', () => {
    const base = { weight: 0.35, default_weight: 0.35, available: true };
    expect(weightText(base)).toBe('35%');
    expect(weightText({ weight: 0.385, default_weight: 0.25, available: true })).toBe('38.5% (default 25%)');
    expect(weightText({ weight: 0, default_weight: 0.35, available: false })).toBe('unavailable');
  });

  it('shows relevant against total experience', () => {
    expect(monthsText(1)).toBe('1 month');
    expect(monthsText(8)).toBe('8 months');
    expect(monthsText(30)).toBe('2.5 years');
    expect(experienceText({ total_months: 30, relevant_months: 14, relevant_ids: [], required_years: 3 })).toBe(
      '1.2 years relevant of 2.5 years total (the posting asks for 3+)',
    );
    expect(experienceText({ total_months: 6, relevant_months: 0, relevant_ids: [], required_years: null })).toBe(
      '0 months relevant of 6 months total',
    );
  });

  it('says when the raw similarity was clamped by the bounds', () => {
    const s = { score: 100, mean_top_cosine: 0.8123, top_items: [], bounds_low: 0.3, bounds_high: 0.7 };
    expect(similarityNote({ ...s, saturated: null })).toBe('Raw cosine 0.812, mapped from 0.3 → 0 to 0.7 → 100.');
    expect(similarityNote({ ...s, saturated: 'high' })).toMatch(/clamped to 100/);
    expect(similarityNote({ ...s, saturated: 'low' })).toMatch(/clamped to 0/);
    expect(similarityNote({ ...s, mean_top_cosine: null, saturated: null })).toBe('');
  });
});
