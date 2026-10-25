import type { ExtractOutcome } from '../extractors';
import type { Analysis, JobOut } from '../api/protocol';
import { analysisItem } from '../api/storage';
import { api } from './server';

type Saved = { job: JobOut; created: boolean };

/**
 * Analyse the page in `tabId`: read the job from the DOM the user is viewing, then save it locally.
 * Only runs from a user action (toolbar click or the panel's Analyze button), on the one tab given.
 */
export async function analyzeTab(tabId: number): Promise<Analysis> {
  const at = Date.now();
  const done = async (a: Omit<Analysis, 'tabId' | 'at'> & Record<string, unknown>) => {
    const analysis = { ...a, tabId, at } as Analysis;
    await analysisItem.setValue(analysis);
    return analysis;
  };

  let outcome: ExtractOutcome | undefined;
  try {
    const [result] = await browser.scripting.executeScript({
      target: { tabId },
      files: ['/extract.js'],
    });
    outcome = result?.result as ExtractOutcome | undefined;
  } catch {
    return done({
      state: 'error',
      code: 'no-access',
      message:
        'Cannot read this page. Click the Job Buddy toolbar icon while on the job page (browser pages and the Web Store are off limits).',
    });
  }
  if (!outcome) return done({ state: 'error', code: 'no-access', message: 'The page returned nothing.' });
  if (!outcome.ok) return done({ state: 'no-job', reason: outcome.reason });

  const res = await api<Saved>('/jobs', { method: 'POST', body: JSON.stringify(outcome.job) });
  if (res.ok) return done({ state: 'saved', job: res.data.job, created: res.data.created });
  if (res.error === 'not-paired' || res.error === 'unauthorized') {
    return done({ state: 'error', code: 'not-paired', message: 'Pair the extension with the server first.' });
  }
  if (res.error === 'down') {
    return done({ state: 'error', code: 'server-down', message: 'The local server is not running.' });
  }
  return done({ state: 'error', code: 'server-error', message: `The server refused the job (HTTP ${res.status}).` });
}
