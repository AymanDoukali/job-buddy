import { mainText } from './heuristic';
import { parseRelativeDate } from './infer';
import { parseSalary } from './salary';
import type { JobIn } from './types';

/**
 * LinkedIn (French and English UI).
 *
 * LinkedIn's class names are obfuscated and change often, and its pages carry no JSON-LD when you
 * are logged in, so this works on the *text* of the page, anchored on labels that are stable:
 *
 *   <list of results...>                       <- ignored (other jobs!)
 *   Company
 *   Job title
 *   Location · il y a 1 semaine · 69 personnes ont cliqué sur Postuler
 *   Sur site / Temps plein / salary chips
 *   ...
 *   À propos de l'offre d'emploi   |   About the job
 *   <description>
 *   <Premium upsell> | À propos de l'entreprise | About the company
 *
 * Only the detail pane of the job currently open is used. The results list is never read as data.
 */

const clean = (s: string) => s.replace(/\s+/g, ' ').trim();
/** For matching only: curly apostrophes folded to straight ones. Saved values keep the original. */
const norm = (s: string) => clean(s).replace(/[’‘`]/g, "'");

const ABOUT_JOB = /^(?:à propos de l'offre(?: d'emploi)?|about the job)$/i;
const END_OF_DESCRIPTION = [
  /^des recherches d'emploi plus rapides/i,
  /^à propos de l'entreprise$/i,
  /^about the company$/i,
  /^faster job searches/i,
];

const REMOTE_CHIPS: Record<string, NonNullable<JobIn['remote_mode']>> = {
  'sur site': 'onsite',
  'on-site': 'onsite',
  hybride: 'hybrid',
  hybrid: 'hybrid',
  'à distance': 'remote',
  remote: 'remote',
};
const EMPLOYMENT_CHIP =
  /^(?:temps plein|temps partiel|contrat|temporaire|stage|b[ée]n[ée]volat|ind[ée]pendant|freelance|full-time|part-time|contract|temporary|internship|volunteer)$/i;

/** `/jobs/view/4300000001/`, `/jobs/view/some-title-at-acme-4300000001` or `?currentJobId=...`. */
export function linkedinJobId(pageUrl: string): string | undefined {
  try {
    const u = new URL(pageUrl);
    return (
      /\/jobs\/view\/(?:[^/?#]*-)?(\d{6,})/.exec(u.pathname)?.[1] ??
      u.searchParams.get('currentJobId') ??
      undefined
    );
  } catch {
    return undefined;
  }
}

/** Pure text -> fields. `null` when no job detail is open on the page. */
export function parseLinkedInText(text: string, now: Date = new Date()): Partial<JobIn> | null {
  const raw = text.split('\n');
  const lines = raw.map(norm);
  const shown = raw.map(clean);

  const about = lines.findIndex((l) => ABOUT_JOB.test(l));
  if (about < 0) return null;

  let end = lines.findIndex((l, i) => i > about && END_OF_DESCRIPTION.some((re) => re.test(l)));
  if (end < 0) end = lines.length;
  const description = raw
    .slice(about + 1, end)
    .join('\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
  if (!description) return null;

  // Top card: the last "location · posted · applicants" line above the label.
  let meta = -1;
  for (let i = about - 1; i >= 0; i--) {
    if (lines[i]!.includes('·') && /(il y a|\bago\b)/i.test(lines[i]!)) {
      meta = i;
      break;
    }
  }
  if (meta < 0) return null;

  const above = (from: number) => {
    for (let i = from - 1; i >= 0; i--) if (lines[i]) return i;
    return -1;
  };
  const titleAt = above(meta);
  const companyAt = titleAt >= 0 ? above(titleAt) : -1;
  if (titleAt < 0) return null;

  const [location] = shown[meta]!.split(' · ');
  const out: Partial<JobIn> = {
    title: shown[titleAt],
    company: companyAt >= 0 ? shown[companyAt] : undefined,
    location: location || undefined,
    posted_at: parseRelativeDate(lines[meta]!, now),
    description_text: description,
  };

  // Chips between the meta line and the description: work mode, contract, salary.
  for (const line of lines.slice(meta + 1, about)) {
    const remote = REMOTE_CHIPS[line.toLowerCase()];
    if (remote) out.remote_mode = remote;
    else if (EMPLOYMENT_CHIP.test(line)) out.employment_type = shown[lines.indexOf(line, meta + 1)];
    else if (/[€$£]/.test(line) && out.salary_min == null) Object.assign(out, parseSalary(line) ?? {});
  }
  return out;
}

export function linkedinJob(doc: Document, pageUrl: string, now?: Date): Partial<JobIn> | null {
  const parsed = parseLinkedInText(mainText(doc), now);
  if (!parsed) return null;
  const id = linkedinJobId(pageUrl);
  // Search pages carry the whole query in the URL; the job id alone identifies the posting.
  if (id) parsed.canonical_url = `https://www.linkedin.com/jobs/view/${id}/`;
  return parsed;
}
