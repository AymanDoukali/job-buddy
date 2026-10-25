import { htmlToText } from './html';
import type { JobIn } from './types';

type Json = Record<string, unknown>;

const isObj = (v: unknown): v is Json => typeof v === 'object' && v !== null && !Array.isArray(v);
const asArray = <T>(v: T | T[] | undefined | null): T[] => (v == null ? [] : Array.isArray(v) ? v : [v]);
const str = (v: unknown): string | undefined =>
  typeof v === 'string' && v.trim() ? v.trim() : undefined;

function hasType(node: Json, type: string): boolean {
  return asArray(node['@type'] as string | string[]).some((t) => t === type);
}

/** All schema.org JobPosting nodes on the page (handles arrays, @graph, nesting, bad JSON). */
export function findJobPostings(doc: Document): Json[] {
  const found: Json[] = [];
  const visit = (v: unknown, depth: number) => {
    if (depth > 4) return;
    if (Array.isArray(v)) return v.forEach((x) => visit(x, depth + 1));
    if (!isObj(v)) return;
    if (hasType(v, 'JobPosting')) found.push(v);
    visit(v['@graph'], depth + 1);
    visit(v.mainEntity, depth + 1);
    visit(v.itemListElement, depth + 1);
    visit(v.item, depth + 1);
  };
  doc.querySelectorAll('script[type="application/ld+json"]').forEach((s) => {
    try {
      visit(JSON.parse(s.textContent ?? ''), 0);
    } catch {
      /* invalid JSON-LD is common; skip it */
    }
  });
  return found;
}

function nameOf(v: unknown): string | undefined {
  if (typeof v === 'string') return str(v);
  if (isObj(v)) return str(v.name);
  return undefined;
}

function placeLabel(place: unknown): string | undefined {
  if (typeof place === 'string') return str(place);
  if (!isObj(place)) return undefined;
  const addr = place.address;
  if (typeof addr === 'string') return str(addr);
  if (!isObj(addr)) return str(place.name);
  const parts = [addr.addressLocality, addr.addressRegion, addr.addressCountry].map(nameOf);
  const uniq = [...new Set(parts.filter((p): p is string => !!p))];
  return uniq.join(', ') || str(place.name);
}

const PERIOD: Record<string, NonNullable<JobIn['salary_period']>> = {
  HOUR: 'hour', DAY: 'day', WEEK: 'week', MONTH: 'month', YEAR: 'year',
};

const num = (v: unknown): number | null => {
  if (typeof v === 'number') return Number.isFinite(v) ? v : null;
  if (typeof v === 'string') {
    const n = Number(v.replace(/[^\d.]/g, ''));
    return Number.isFinite(n) && n > 0 ? n : null;
  }
  return null;
};

function salaryOf(base: unknown): Pick<JobIn, 'salary_min' | 'salary_max' | 'salary_currency' | 'salary_period'> | null {
  if (!isObj(base)) return null;
  const value = isObj(base.value) ? base.value : { value: base.value };
  const single = num(value.value);
  const min = num(value.minValue) ?? single;
  const max = num(value.maxValue) ?? single;
  if (min == null && max == null) return null;
  const unit = str(value.unitText)?.toUpperCase();
  return {
    salary_min: min ?? max,
    salary_max: max ?? min,
    salary_currency: str(base.currency)?.slice(0, 8) ?? null,
    salary_period: (unit && PERIOD[unit]) || null,
  };
}

/** FULL_TIME -> "Full time"; free-text values like "CDI" are kept as written. */
const prettyType = (t: string) =>
  /^[A-Z]+(_[A-Z]+)*$/.test(t) && t.includes('_')
    ? t.replace(/_/g, ' ').toLowerCase().replace(/^./, (c) => c.toUpperCase())
    : t === t.toUpperCase() && ['CONTRACTOR', 'TEMPORARY', 'INTERN', 'VOLUNTEER', 'OTHER'].includes(t)
      ? t.charAt(0) + t.slice(1).toLowerCase()
      : t;

/** Map one JobPosting node onto our fields. Missing pieces stay undefined. */
export function jobFromJsonLd(node: Json, doc: Document): Partial<JobIn> {
  const html = str(node.description);
  const places = asArray(node.jobLocation as unknown)
    .map(placeLabel)
    .filter((p): p is string => !!p);
  const types = asArray(node.employmentType as string | string[]).map(str).filter((t): t is string => !!t);

  const out: Partial<JobIn> = {
    title: str(node.title) ?? str(node.name),
    company: nameOf(asArray(node.hiringOrganization as unknown)[0]),
    location: [...new Set(places)].slice(0, 3).join('; ') || undefined,
    employment_type: types.map(prettyType).join(', ') || undefined,
    description_html: html,
    description_text: html ? htmlToText(html, doc) : undefined,
    posted_at: str(node.datePosted),
    valid_through: str(node.validThrough),
    language: str(node.inLanguage),
    ...salaryOf(node.baseSalary),
  };
  if (str(node.jobLocationType)?.toUpperCase() === 'TELECOMMUTE') out.remote_mode = 'remote';
  return out;
}

/** Does this posting's own `url`/`identifier` point at the page we are on? */
export function postingMatchesPage(node: Json, pageUrl: string): boolean {
  const u = str(node.url);
  if (!u) return false;
  try {
    const a = new URL(u, pageUrl);
    const b = new URL(pageUrl);
    return a.origin === b.origin && a.pathname.replace(/\/$/, '') === b.pathname.replace(/\/$/, '');
  } catch {
    return false;
  }
}
