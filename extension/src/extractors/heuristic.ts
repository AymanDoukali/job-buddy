import { nodeToText } from './html';
import type { JobIn } from './types';

const JOB_WORDS = [
  /responsibilit/i, /requirements?\b/i, /qualifications?\b/i, /we are looking/i, /you will\b/i,
  /your profile/i, /what you.ll/i, /apply (now|for)/i, /job description/i, /salary/i, /benefits/i,
  /full[- ]time|part[- ]time/i, /years of experience/i, /missions?\b/i, /profil recherch/i,
  /postuler/i, /exp[ée]rience/i, /vous serez/i, /avantages/i, /r[ée]mun[ée]ration/i,
  /\b(cdi|cdd|stage|alternance)\b/i,
];

const meta = (doc: Document, name: string): string | undefined => {
  const el = doc.querySelector(`meta[property="${name}"], meta[name="${name}"]`);
  return el?.getAttribute('content')?.trim() || undefined;
};

/** Strip chrome (nav, footer, forms...) from a clone and return the page's main text. */
export function mainText(doc: Document): string {
  const root =
    doc.querySelector('[itemprop="description"]') ??
    doc.querySelector('main') ??
    doc.querySelector('[role="main"]') ??
    doc.querySelector('article') ??
    doc.body;
  const clone = root.cloneNode(true) as Element;
  clone
    .querySelectorAll('nav, header, footer, aside, form, button, [role="navigation"], [aria-hidden="true"]')
    .forEach((n) => n.remove());
  return nodeToText(clone);
}

export type Heuristic = Partial<JobIn> & { looksLikeJob: boolean };

/** Generic fallback for pages without JSON-LD. Always low confidence. */
export function heuristicJob(doc: Document): Heuristic {
  const text = mainText(doc);
  const title = doc.querySelector('h1')?.textContent?.trim() || meta(doc, 'og:title') || doc.title.trim();
  const hits = JOB_WORDS.filter((re) => re.test(text)).length;
  return {
    title: title || undefined,
    company: meta(doc, 'og:site_name'),
    description_text: text,
    looksLikeJob: Boolean(title) && text.length >= 300 && hits >= 3,
  };
}
