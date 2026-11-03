import { detectSite } from '../extractors';
import { autofillItem } from '../api/storage';
import { SITE_LABELS, siteAllowed } from '../apply/settings';
import type { FillItem, FillResult } from '../apply/fill';
import type { FrameScan, ScanResponse, ScanResult } from '../apply/types';

const NO_ACCESS =
  'Cannot read this page yet. Click the Job Buddy toolbar icon while on the application form, then scan again (browser pages and the Web Store are off limits).';
const MAX_FRAMES = 6;

const isScan = (r: unknown): r is ScanResult =>
  typeof r === 'object' && r !== null && Array.isArray((r as ScanResult).fields) && 'signals' in r;

async function inject(tabId: number, allFrames: boolean) {
  return browser.scripting.executeScript({ target: { tabId, allFrames }, files: ['/apply.js'] });
}

/**
 * Read the application form(s) of a tab. Only on the user's click, only if autofill is allowed for the
 * site (checked BEFORE anything is injected), and it only reads.
 */
export async function scanTab(tabId: number): Promise<ScanResponse> {
  let url: string | undefined;
  try {
    url = (await browser.tabs.get(tabId)).url; // only visible once the toolbar click granted access
  } catch {
    /* the tab is gone */
  }
  if (!url || !/^https?:/.test(url)) return { ok: false, code: 'no-access', message: NO_ACCESS };

  const site = detectSite(url);
  if (!siteAllowed(await autofillItem.getValue(), site)) {
    return { ok: false, code: 'off', site, message: `Autofill is off for ${SITE_LABELS[site]}.` };
  }

  let results: Awaited<ReturnType<typeof inject>>;
  try {
    results = await inject(tabId, true);
  } catch {
    // Frames of other sites can make the all-frames call fail: the page itself may still be readable.
    try {
      results = await inject(tabId, false);
    } catch {
      return { ok: false, code: 'no-access', message: NO_ACCESS };
    }
  }

  const frames: FrameScan[] = results
    .filter((r) => isScan(r.result))
    .map((r) => ({ frameId: r.frameId ?? 0, scan: r.result as ScanResult }))
    // Keep the main page always (it carries the "embedded form" hint) and any frame with fields.
    .filter((f) => f.frameId === 0 || f.scan.fields.length > 0)
    .slice(0, MAX_FRAMES);
  return { ok: true, frames };
}

type FillReply = { ok: true; results: FillResult[] } | { ok: false; message: string };

const GONE = 'The page is no longer reachable. Reload the form, click the toolbar icon, and scan again.';

/** Write the user's accepted values into one frame (user clicked "Fill" after reviewing them). */
export async function fillFrame(tabId: number, frameId: number, items: FillItem[]): Promise<FillReply> {
  try {
    const reply = await browser.tabs.sendMessage(tabId, { type: 'jb-fill', items }, { frameId });
    return reply?.ok ? { ok: true, results: reply.results as FillResult[] } : { ok: false, message: GONE };
  } catch {
    return { ok: false, message: GONE };
  }
}

/** Put back what the last fill changed in one frame. */
export async function undoFrame(
  tabId: number,
  frameId: number,
): Promise<{ ok: true; restored: number } | { ok: false; message: string }> {
  try {
    const reply = await browser.tabs.sendMessage(tabId, { type: 'jb-undo' }, { frameId });
    return reply?.ok ? { ok: true, restored: Number(reply.restored) || 0 } : { ok: false, message: GONE };
  } catch {
    return { ok: false, message: GONE };
  }
}

/** Outline one field in the page (or clear the outline with `id = null`). Never fails the panel. */
export async function highlightField(tabId: number, frameId: number, id: string | null): Promise<void> {
  try {
    await browser.tabs.sendMessage(tabId, id ? { type: 'jb-highlight', id } : { type: 'jb-clear' }, { frameId });
  } catch {
    /* the page navigated or the script is gone: nothing to highlight */
  }
}
