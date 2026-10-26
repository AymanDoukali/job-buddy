import type { JobOut } from '../../src/api/protocol';

export function formatSalary(j: Pick<JobOut, 'salary_min' | 'salary_max' | 'salary_currency' | 'salary_period'>): string | null {
  if (j.salary_min == null && j.salary_max == null) return null;
  const n = (v: number) => v.toLocaleString('en', { maximumFractionDigits: 2 });
  const lo = j.salary_min ?? j.salary_max!;
  const hi = j.salary_max ?? j.salary_min!;
  const amount = lo === hi ? n(lo) : `${n(lo)} – ${n(hi)}`;
  return [amount, j.salary_currency, j.salary_period ? `/ ${j.salary_period}` : null].filter(Boolean).join(' ');
}

/** The link to open for a saved job: the clean canonical address when there is one, else the page it came from. */
export function postingUrl(j: Pick<JobOut, 'canonical_url' | 'source_url'>): string | null {
  return safeHref(j.canonical_url) ?? safeHref(j.source_url);
}

/** Only http(s) links are ever made clickable: the address comes from a web page, so never `javascript:` and co. */
export function safeHref(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const u = new URL(url);
    return u.protocol === 'http:' || u.protocol === 'https:' ? u.href : null;
  } catch {
    return null;
  }
}

/** "linkedin.com/jobs/view/123" for a link label: no scheme, no www, no query. */
export function shortUrl(url: string): string {
  try {
    const u = new URL(url);
    const path = u.pathname.replace(/\/$/, '');
    const text = `${u.hostname.replace(/^www\./, '')}${path}`;
    return text.length > 48 ? `${text.slice(0, 47)}…` : text;
  } catch {
    return url;
  }
}
