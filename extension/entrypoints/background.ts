import type { Analysis, AIStatus, JobOut, PingOut, ProfileOut, ProfileResult, Request } from '../src/api/protocol';
import { analysisItem, tokenItem } from '../src/api/storage';
import { analyzeTab } from '../src/background/analyze';
import { formatFailure } from '../src/background/errors';
import { api, checkStatus } from '../src/background/server';

async function profileCall(path: string, init?: RequestInit): Promise<ProfileResult> {
  const res = await api<ProfileOut>(path, init);
  return res.ok ? { ok: true, data: res.data } : { ok: false, message: formatFailure(res) };
}

async function handle(req: Request) {
  switch (req.type) {
    case 'status':
      return checkStatus();
    case 'pair':
      await tokenItem.setValue(req.token.trim());
      return checkStatus();
    case 'unpair':
      await tokenItem.removeValue();
      return { ok: true };
    case 'analyze':
      return analyzeTab(req.tabId);
    case 'dump':
      try {
        const [result] = await browser.scripting.executeScript({
          target: { tabId: req.tabId },
          files: ['/dump.js'],
        });
        return { ok: true, text: String(result?.result ?? '') };
      } catch {
        return { ok: false, message: 'Cannot read this page. Click the Job Buddy toolbar icon on it first.' };
      }
    case 'profile:get':
      return profileCall('/profile');
    case 'profile:save':
      return profileCall('/profile', { method: 'PUT', body: JSON.stringify(req.profile) });
    case 'ai:status': {
      const res = await api<AIStatus>('/ai/status');
      return res.ok ? { ok: true, data: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'ai:ping': {
      // Two real model calls: allow far longer than a local request.
      const res = await api<PingOut>('/ai/ping', { method: 'POST' }, 40_000);
      return res.ok ? { ok: true, data: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'jobs:list': {
      const res = await api<JobOut[]>('/jobs?limit=20');
      return res.ok ? { ok: true, jobs: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'jobs:delete': {
      const res = await api<void>(`/jobs/${req.id}`, { method: 'DELETE' });
      return res.ok ? { ok: true } : { ok: false, message: formatFailure(res) };
    }
  }
}

/** Last resort: a bug in a handler must still produce an answer of the right shape, never a hang. */
function failsafe(req: Request, e: unknown) {
  console.error('Job Buddy background error:', e);
  const message = 'Unexpected error in the extension. Reload it at chrome://extensions and try again.';
  switch (req.type) {
    case 'status':
    case 'pair':
      return { server: 'down', auth: 'none' };
    case 'analyze':
      return { tabId: req.tabId, at: Date.now(), state: 'error', code: 'server-error', message } satisfies Analysis;
    case 'unpair':
      return { ok: true };
    default:
      return { ok: false, message };
  }
}

export default defineBackground(() => {
  // Clicking the toolbar icon is the user's explicit "look at this tab" gesture: it grants
  // `activeTab` for that tab only, opens the panel and analyses the page.
  browser.action.onClicked.addListener((tab) => {
    if (tab.id == null) return;
    // sidePanel.open must be called synchronously inside the user gesture.
    browser.sidePanel.open({ tabId: tab.id }).catch(console.error);
    analyzeTab(tab.id).catch(console.error);
  });

  // A page load invalidates the previous analysis of that tab.
  browser.tabs.onUpdated.addListener(async (tabId, info) => {
    if (info.status !== 'loading') return;
    const current = await analysisItem.getValue();
    if (current?.tabId === tabId) await analysisItem.removeValue();
  });

  browser.runtime.onMessage.addListener((req: Request, _sender, sendResponse) => {
    handle(req)
      .catch((e) => failsafe(req, e))
      .then(sendResponse);
    return true; // keep the channel open for the async response
  });
});
