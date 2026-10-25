import { mainText } from './heuristic';
import { parseSalary } from './salary';
import type { JobIn } from './types';

/**
 * Indeed (French UI; English labels are best-effort).
 *
 * Works on the text of the page, anchored on labels that stay put, because class names change:
 *
 *   <recommended / results list...>        <- ignored (other jobs!)
 *   Job title
 *   Company
 *   Location
 *   De 43 000 € à 51 000 € par an          (optional)
 *   Continuer pour postuler                (button)
 *   Détails du poste        |  Job details
 *   salary / benefits / contract chips
 *   Description du poste    |  Full job description
 *   <description>
 *
 * Only the job whose "Détails du poste" block is on screen is read; the list is never data.
 */

const clean = (s: string) => s.replace(/\s+/g, ' ').trim();
const fold = (s: string) => clean(s).replace(/[’‘`]/g, "'");

const DETAILS = /^(?:d[ée]tails du poste|job details)$/i;
const DESCRIPTION = /^(?:description du poste|full job description)$/i;
const END = /^(?:offres similaires|emplois similaires|autres offres|similar jobs|more jobs)/i;

const BUTTON =
  /^(?:continuer pour postuler|postuler(?: maintenant| sur le site de l'entreprise)?|candidature simplifi[ée]e|apply now|apply on company site)$/i;
const CONTRACT =
  /^(?:cdi|cdd|int[ée]rim|stage|alternance|apprentissage|freelance|ind[ée]pendant|temps plein|temps partiel|full-time|part-time|contract|temporary|internship)$/i;

/** `jk` (job key) identifies the posting; `vjk` is the one open in the split view. */
export function indeedJobKey(pageUrl: string): string | undefined {
  try {
    const q = new URL(pageUrl).searchParams;
    return q.get('vjk') ?? q.get('jk') ?? undefined;
  } catch {
    return undefined;
  }
}

export function parseIndeedText(text: string): Partial<JobIn> | null {
  const raw = text.split('\n');
  const lines = raw.map(fold);

  const details = lines.findIndex((l) => DETAILS.test(l));
  if (details < 0) return null;

  // Header, read upwards from the "Détails du poste" label: [button] [salary] location company title.
  const isNoise = (l: string) => BUTTON.test(l) || CONTRACT.test(l) || /[€$£]/.test(l);
  const header: number[] = [];
  for (let i = details - 1; i >= 0 && header.length < 3; i--) {
    if (!lines[i] || (header.length === 0 && isNoise(lines[i]!))) continue;
    header.push(i);
  }
  if (header.length < 3) return null;
  const [locationAt, companyAt, titleAt] = header as [number, number, number];
  if (/^annonce$/i.test(lines[titleAt]!)) return null;

  // Description: after the last of the consecutive "Description du poste" headings.
  let d = lines.findIndex((l, i) => i > details && DESCRIPTION.test(l));
  if (d < 0) return null;
  for (let i = d + 1; i < lines.length && (!lines[i] || DESCRIPTION.test(lines[i]!)); i++) {
    if (lines[i]) d = i; // the heading is repeated (section title + sub-title)
  }
  let end = lines.findIndex((l, i) => i > d && END.test(l));
  if (end < 0) end = lines.length;
  const description = raw
    .slice(d + 1, end)
    .join('\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
  if (!description) return null;

  const out: Partial<JobIn> = {
    title: clean(raw[titleAt]!),
    company: clean(raw[companyAt]!),
    location: clean(raw[locationAt]!),
    description_text: description,
  };

  // Chips between the label and the description: salary, benefits, contract.
  for (const line of lines.slice(details + 1, d)) {
    if (CONTRACT.test(line)) out.employment_type ??= line;
    else if (/[€$£]/.test(line) && out.salary_min == null) Object.assign(out, parseSalary(line) ?? {});
  }
  // Salary can also be in the header when the chips block omits it.
  if (out.salary_min == null) {
    for (const line of lines.slice(titleAt, details)) {
      if (/[€$£]/.test(line)) {
        Object.assign(out, parseSalary(line) ?? {});
        break;
      }
    }
  }
  return out;
}

export function indeedJob(doc: Document, pageUrl: string): Partial<JobIn> | null {
  const parsed = parseIndeedText(mainText(doc));
  if (!parsed) return null;
  const key = indeedJobKey(pageUrl);
  // The list/search URL carries the whole query; the job key alone identifies the posting.
  if (key) parsed.canonical_url = `${new URL(pageUrl).origin}/viewjob?jk=${key}`;
  return parsed;
}
