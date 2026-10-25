import type { JobOut } from '../../src/api/protocol';

export function formatSalary(j: Pick<JobOut, 'salary_min' | 'salary_max' | 'salary_currency' | 'salary_period'>): string | null {
  if (j.salary_min == null && j.salary_max == null) return null;
  const n = (v: number) => v.toLocaleString('en', { maximumFractionDigits: 2 });
  const lo = j.salary_min ?? j.salary_max!;
  const hi = j.salary_max ?? j.salary_min!;
  const amount = lo === hi ? n(lo) : `${n(lo)} – ${n(hi)}`;
  return [amount, j.salary_currency, j.salary_period ? `/ ${j.salary_period}` : null].filter(Boolean).join(' ');
}
