import type { JobOut, Request } from '../src/api/protocol';
import { analysisItem, tokenItem } from '../src/api/storage';
import { analyzeTab } from '../src/background/analyze';
import { api, checkStatus } from '../src/background/server';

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
    case 'jobs:list': {
      const res = await api<JobOut[]>('/jobs?limit=20');
      return res.ok ? { ok: true, jobs: res.data } : { ok: false };
    }
    case 'jobs:delete': {
      const res = await api<void>(`/jobs/${req.id}`, { method: 'DELETE' });
      return { ok: res.ok };
    }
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
    handle(req).then(sendResponse);
    return true; // keep the channel open for the async response
  });
});
