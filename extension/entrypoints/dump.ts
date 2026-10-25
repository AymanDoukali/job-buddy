import { mainText } from '../src/extractors/heuristic';
import { findJobPostings } from '../src/extractors/jsonld';

/**
 * Debug aid, run only when the user clicks "Copy page text" in the panel: returns the text the
 * extractors work on, so a misbehaving site can be diagnosed from one paste. Nothing is sent
 * anywhere; the panel puts it on the clipboard.
 */
export default defineUnlistedScript(() => {
  const types = findJobPostings(document).length;
  return [
    `URL: ${location.origin}${location.pathname}`,
    `Title: ${document.title}`,
    `JSON-LD JobPosting nodes: ${types}`,
    '----- page text -----',
    mainText(document),
  ].join('\n');
});
