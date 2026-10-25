import { heuristicJob, mainText } from './heuristic';
import { detectLanguage, inferEmploymentType, inferRemoteMode, normalizeLang } from './infer';
import { linkedinJob } from './linkedin';
import { expandApecDescription } from './apec';
import { indeedJob } from './indeed';
import { findJobPostings, jobFromJsonLd, postingMatchesPage } from './jsonld';
import { parseSalary } from './salary';
import type { ExtractOutcome, JobIn, Site } from './types';

export { inferRemoteMode } from './infer';
export type { ExtractOutcome, JobIn } from './types';

const SITES: [RegExp, Site][] = [
  [/(^|\.)linkedin\.com$/, 'linkedin'],
  [/(^|\.)indeed\.[a-z.]+$/, 'indeed'],
  [/(^|\.)welcometothejungle\.com$/, 'wttj'],
  [/(^|\.)greenhouse\.io$/, 'greenhouse'],
  [/(^|\.)lever\.co$/, 'lever'],
  [/(^|\.)myworkdayjobs\.com$/, 'workday'],
  [/(^|\.)apec\.fr$/, 'apec'],
  [/(^|\.)(francetravail|pole-emploi)\.fr$/, 'francetravail'],
  [/(^|\.)hellowork\.com$/, 'hellowork'],
];

export function detectSite(url: string): Site {
  const host = new URL(url).hostname;
  return SITES.find(([re]) => re.test(host))?.[1] ?? 'other';
}

const MAX = { title: 300, company: 200, location: 300, text: 60_000, html: 200_000 };
const clip = (s: string | undefined | null, n: number) => (s ? s.slice(0, n) : undefined);

function canonicalUrl(doc: Document, pageUrl: string): string {
  const href = doc.querySelector('link[rel="canonical"]')?.getAttribute('href');
  try {
    const u = new URL(href ?? '', pageUrl);
    // Only trust a canonical that stays on the same site.
    if (/^https?:$/.test(u.protocol) && u.hostname === new URL(pageUrl).hostname) return u.href;
  } catch {
    /* fall through */
  }
  return pageUrl;
}

/** Turn whatever a source (JSON-LD, site extractor, heuristic) found into a validated JobIn. */
function finalize(
  doc: Document,
  pageUrl: string,
  partial: Partial<JobIn>,
  extractor: JobIn['extractor'],
  confidence: JobIn['confidence'],
): ExtractOutcome {
  if (!partial.title || !partial.description_text) return { ok: false, reason: 'no-job' };

  const text = partial.description_text;
  if (partial.salary_min == null) Object.assign(partial, parseSalary(text) ?? {});
  partial.remote_mode ??= inferRemoteMode(`${partial.title}
${text}`);
  partial.employment_type = inferEmploymentType(partial.title, text) ?? partial.employment_type;
  // The page's `lang` attribute is often wrong on French sites, so trust the text first.
  const language =
    detectLanguage(text) ?? normalizeLang(partial.language) ?? normalizeLang(doc.documentElement.lang);

  const job: JobIn = {
    source_url: pageUrl,
    canonical_url: partial.canonical_url ?? canonicalUrl(doc, pageUrl),
    site: detectSite(pageUrl),
    title: clip(partial.title, MAX.title)!,
    company: clip(partial.company, MAX.company) ?? null,
    location: clip(partial.location, MAX.location) ?? null,
    remote_mode: partial.remote_mode ?? null,
    employment_type: clip(partial.employment_type, 100) ?? null,
    salary_min: partial.salary_min ?? null,
    salary_max: partial.salary_max ?? null,
    salary_currency: partial.salary_currency ?? null,
    salary_period: partial.salary_period ?? null,
    description_text: clip(text, MAX.text)!,
    description_html: clip(partial.description_html, MAX.html) ?? null,
    posted_at: clip(partial.posted_at, 40) ?? null,
    valid_through: clip(partial.valid_through, 40) ?? null,
    language: language ?? null,
    extractor,
    confidence,
  };
  return { ok: true, job };
}

/** Pages where a job list lives, so "open a job first" is the right advice. */
function looksLikeJobArea(site: Site, pageUrl: string): boolean {
  const u = new URL(pageUrl);
  if (site === 'linkedin') return u.pathname.startsWith('/jobs');
  return (
    u.pathname === '/' ||
    /^\/(?:jobs|emplois|viewjob|m\/jobs)/.test(u.pathname) ||
    u.searchParams.has('jk') ||
    u.searchParams.has('vjk')
  );
}

/**
 * Extract the single job posting shown on the current page.
 * Reads only the DOM already loaded in the tab; makes no network requests.
 */
export function extractJob(doc: Document, pageUrl: string): ExtractOutcome {
  // Sites with their own extractor never use the generic one (it would swallow the whole results
  // list). If no job detail is open, say so instead of guessing.
  const site = detectSite(pageUrl);
  const dedicated = site === 'linkedin' ? linkedinJob : site === 'indeed' ? indeedJob : undefined;
  const postings = findJobPostings(doc);
  const node = postings.length === 1 ? postings[0] : postings.find((p) => postingMatchesPage(p, pageUrl));

  if (dedicated) {
    const partial = dedicated(doc, pageUrl);
    if (partial) return finalize(doc, pageUrl, partial, 'site', 'high');
    // No job open in the page text. A standalone job page may still carry structured data.
    if (!node) return { ok: false, reason: looksLikeJobArea(site, pageUrl) ? 'select-job' : 'no-job' };
  }
  if (postings.length > 1 && !node) return { ok: false, reason: 'multiple' };

  const fallback = heuristicJob(doc);
  if (node) {
    const partial = jobFromJsonLd(node, doc);
    if (!dedicated) {
      // On sites with their own extractor the page text is a results list: never borrow from it.
      partial.title ??= fallback.title;
      partial.company ??= fallback.company;
      partial.description_text ||= fallback.description_text;
    }
    if (site === 'apec') {
      partial.description_text =
        expandApecDescription(mainText(doc), partial.description_text) ?? partial.description_text;
    }
    return finalize(doc, pageUrl, partial, 'json-ld', partial.title && partial.description_text ? 'high' : 'low');
  }
  if (!fallback.looksLikeJob) return { ok: false, reason: 'no-job' };
  return finalize(doc, pageUrl, fallback, 'heuristic', 'low');
}
