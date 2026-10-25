/**
 * APEC publishes schema.org JSON-LD, but its `description` is only part of the posting (intro and
 * missions: no "Profil recherché", no "Environnement technique") and its paragraphs are glued
 * together ("aériennes.Sa plateforme", "MissionsTraiter..."). The page itself has the full,
 * structured text under the "Descriptif du poste" heading.
 *
 * So: metadata still comes from the JSON-LD; the description is taken from the page, anchored on
 * that heading, and accepted only if it starts with the JSON-LD text (so we can never swap in an
 * unrelated block). Otherwise the JSON-LD description is kept.
 */

const HEADING = /^(?:descriptif du poste|description du poste)$/i;
// Page chrome that follows the description. Unknown ends are also covered by the trailing-short-line trim.
const END =
  /^(?:postuler.*|sauvegarder.*|partager.*|offres? similaires?|les offres similaires|d'autres offres.*|signaler.*|[àa] propos.*|l'entreprise|informations? (?:sur|de) l'entreprise|retour.*|vous aimerez aussi.*)$/i;

/** Letters and digits only, so spacing, apostrophes and punctuation differences don't matter. */
const squash = (s: string) => s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');

export function expandApecDescription(pageText: string, jsonLdText: string | undefined): string | undefined {
  if (!jsonLdText) return undefined;
  const raw = pageText.split('\n');
  const lines = raw.map((l) => l.replace(/\s+/g, ' ').replace(/[’‘]/g, "'").trim());

  const start = lines.findIndex((l) => HEADING.test(l));
  if (start < 0) return undefined;
  let end = lines.findIndex((l, i) => i > start && END.test(l));
  if (end < 0) end = lines.length;

  const body = raw.slice(start + 1, end);
  while (body.length && body[body.length - 1]!.trim().length < 20) body.pop();
  const text = body.join('\n').replace(/\n{3,}/g, '\n\n').trim();

  const page = squash(text);
  const ld = squash(jsonLdText);
  if (ld.length < 40) return undefined;
  if (!page.includes(ld.slice(0, 80))) return undefined; // not the same posting text
  if (page.length < ld.length * 0.9) return undefined; // never lose content
  if (text.length > Math.max(8_000, jsonLdText.length * 5)) return undefined; // runaway capture
  return text;
}
