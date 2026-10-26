import type { JobOut, JobUpdate } from '../api/protocol';

/** The editable fields as the strings an input holds. Empty string = unknown. */
export type JobForm = {
  title: string;
  company: string;
  location: string;
  remote_mode: '' | 'onsite' | 'hybrid' | 'remote';
  employment_type: string;
  salary_min: string;
  salary_max: string;
  salary_currency: string;
  salary_period: '' | 'hour' | 'day' | 'week' | 'month' | 'year';
  posted_at: string;
  valid_through: string;
  language: string;
  apply_url: string;
  description_text: string;
};

export const REMOTE_OPTIONS = [
  ['', 'Not specified'],
  ['onsite', 'On site'],
  ['hybrid', 'Hybrid'],
  ['remote', 'Remote'],
] as const;

export const PERIOD_OPTIONS = [
  ['', '—'],
  ['hour', 'hour'],
  ['day', 'day'],
  ['week', 'week'],
  ['month', 'month'],
  ['year', 'year'],
] as const;

export function toForm(j: JobOut): JobForm {
  return {
    title: j.title,
    company: j.company ?? '',
    location: j.location ?? '',
    remote_mode: j.remote_mode ?? '',
    employment_type: j.employment_type ?? '',
    salary_min: j.salary_min == null ? '' : String(j.salary_min),
    salary_max: j.salary_max == null ? '' : String(j.salary_max),
    salary_currency: j.salary_currency ?? '',
    salary_period: j.salary_period ?? '',
    posted_at: j.posted_at ?? '',
    valid_through: j.valid_through ?? '',
    language: j.language ?? '',
    apply_url: j.apply_url ?? '',
    description_text: j.description_text,
  };
}

export function sameForm(a: JobForm, b: JobForm): boolean {
  return (Object.keys(a) as (keyof JobForm)[]).every((k) => a[k] === b[k]);
}

/** "50 000", "50,5" and "50000" are all fine; anything else is not a salary. */
function parseAmount(raw: string, label: string): { value: number | null; error?: string } {
  const s = raw.replace(/[\s  ]/g, '').replace(',', '.');
  if (!s) return { value: null };
  const n = Number(s);
  if (!Number.isFinite(n) || n < 0) return { value: null, error: `${label} must be a positive number.` };
  return { value: n };
}

export type FormResult = { ok: true; update: JobUpdate } | { ok: false; error: string };

/** The server payload for a form, or the first problem to show the user. */
export function fromForm(f: JobForm): FormResult {
  const title = f.title.trim();
  if (!title) return { ok: false, error: 'The title cannot be empty.' };
  const description = f.description_text.trim();
  if (!description) return { ok: false, error: 'The description cannot be empty.' };
  const min = parseAmount(f.salary_min, 'Minimum salary');
  if (min.error) return { ok: false, error: min.error };
  const max = parseAmount(f.salary_max, 'Maximum salary');
  if (max.error) return { ok: false, error: max.error };
  if (min.value != null && max.value != null && min.value > max.value) {
    return { ok: false, error: 'The minimum salary is higher than the maximum.' };
  }
  const text = (s: string) => s.trim() || null;
  return {
    ok: true,
    update: {
      title,
      company: text(f.company),
      location: text(f.location),
      remote_mode: f.remote_mode || null,
      employment_type: text(f.employment_type),
      salary_min: min.value,
      salary_max: max.value,
      salary_currency: text(f.salary_currency)?.toUpperCase() ?? null,
      salary_period: f.salary_period || null,
      description_text: description,
      posted_at: text(f.posted_at),
      valid_through: text(f.valid_through),
      language: text(f.language)?.toLowerCase() ?? null,
      apply_url: text(f.apply_url),
    },
  };
}
