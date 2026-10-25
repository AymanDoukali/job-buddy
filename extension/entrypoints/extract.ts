import { extractJob } from '../src/extractors';

/**
 * Injected on demand (an unlisted script: no manifest content_scripts, no host permissions)
 * into the tab the user clicked on, via `activeTab`. Read-only: parses the DOM that is already
 * loaded and returns the result to the background worker.
 */
export default defineUnlistedScript(() => extractJob(document, location.href));
