import type { components } from '../api/schema';

/** Job fields as the server accepts them (generated from the FastAPI schema). */
export type JobIn = components['schemas']['JobIn'];
export type Site = JobIn['site'];

export type ExtractOutcome =
  | { ok: true; job: JobIn }
  /** `multiple`: the page lists several postings (search results), so we refuse to guess. */
  | { ok: false; reason: 'no-job' | 'multiple' | 'select-job' };
