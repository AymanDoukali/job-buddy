import type {
  Analysis,
  AIStatus,
  CvDraft,
  JobOut,
  MasterInfo,
  MatchOut,
  MatchSummary,
  PingOut,
  ProfileOut,
  Proposal,
  ProfileResult,
  Request,
  LetterOut,
  TailorCv,
} from '../src/api/protocol';
import type { components } from '../src/api/schema';
import { normalizeProfile, withSkill } from '../src/profile/model';
import { analysisItem, tokenItem } from '../src/api/storage';
import { looksLikeApplicationUrl } from '../src/apply/page';
import { analyzeTab } from '../src/background/analyze';
import { fillFrame, highlightField, scanTab, undoFrame } from '../src/background/apply';
import { formatFailure } from '../src/background/errors';
import { api, checkStatus } from '../src/background/server';

type PlanOut = components['schemas']['PlanOut'];
type AnswerOut = components['schemas']['AnswerOut'];

const MATCH_TIMEOUT_MS = 120_000;
const DRAFT_TIMEOUT_MS = 240_000;
// The whole pipeline: about ten strong-model calls (some in parallel), a review round and several
// LaTeX builds.
const CV_TIMEOUT_MS = 600_000;
const CV_EDIT_TIMEOUT_MS = 90_000;

/** Bytes -> base64 in chunks (spreading a large array into one call overflows the stack). */
function toBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return btoa(binary);
}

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
    case 'profile:add-skill': {
      // The user's own click adds a skill they say they have; it becomes a new profile version.
      const current = await api<ProfileOut>('/profile');
      if (!current.ok) return { ok: false, message: formatFailure(current) };
      const profile = normalizeProfile(current.data.profile);
      const next = withSkill(profile, req.skill);
      if (next === profile) return { ok: true, added: false, version: current.data.version };
      const saved = await api<ProfileOut>('/profile', { method: 'PUT', body: JSON.stringify(next) });
      return saved.ok
        ? { ok: true, added: true, version: saved.data.version }
        : { ok: false, message: formatFailure(saved) };
    }
    case 'ai:status': {
      const res = await api<AIStatus>('/ai/status');
      return res.ok ? { ok: true, data: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'ai:ping': {
      // Real model calls (chat, embeddings, one structured call per CV model): far longer than a local request.
      const res = await api<PingOut>('/ai/ping', { method: 'POST' }, 120_000);
      return res.ok ? { ok: true, data: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'jobs:list': {
      const res = await api<JobOut[]>('/jobs?limit=20');
      return res.ok ? { ok: true, jobs: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'jobs:update': {
      const res = await api<JobOut>(`/jobs/${req.id}`, { method: 'PUT', body: JSON.stringify(req.job) });
      if (!res.ok) return { ok: false, message: formatFailure(res) };
      // Keep the panel's stored analysis in step, so a reloaded panel shows the corrected job.
      const current = await analysisItem.getValue();
      if (current?.state === 'saved' && current.job.id === res.data.id) {
        await analysisItem.setValue({ ...current, job: res.data });
      }
      return { ok: true, job: res.data };
    }
    case 'jobs:delete': {
      const res = await api<void>(`/jobs/${req.id}`, { method: 'DELETE' });
      return res.ok ? { ok: true } : { ok: false, message: formatFailure(res) };
    }
    case 'match:get': {
      const res = await api<MatchOut>(`/jobs/${req.jobId}/match`);
      if (res.ok) return { ok: true, match: res.data };
      // 404 here means "not scored yet", which is a normal state, not an error.
      if (res.error === 'http' && res.status === 404) return { ok: true, match: null };
      return { ok: false, message: formatFailure(res) };
    }
    case 'match:run': {
      // Embeddings plus two chat calls: far slower than a local request.
      const force = req.force ? '?force=true' : '';
      const res = await api<MatchOut>(`/jobs/${req.jobId}/match${force}`, { method: 'POST' }, MATCH_TIMEOUT_MS);
      return res.ok ? { ok: true, match: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'cv:get': {
      const res = await api<CvDraft>(`/jobs/${req.jobId}/cv`);
      if (res.ok) return { ok: true, draft: res.data };
      if (res.error === 'http' && res.status === 404) return { ok: true, draft: null };
      return { ok: false, message: formatFailure(res) };
    }
    case 'cv:create': {
      const force = req.force ? '?force=true' : '';
      const res = await api<CvDraft>(`/jobs/${req.jobId}/cv${force}`, { method: 'POST' }, CV_TIMEOUT_MS);
      return res.ok ? { ok: true, draft: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'cv:update': {
      const body = JSON.stringify(req.edits);
      const res = await api<CvDraft>(`/cv/${req.draftId}`, { method: 'PUT', body }, CV_EDIT_TIMEOUT_MS);
      return res.ok ? { ok: true, draft: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'tailor:get': {
      const res = await api<TailorCv>(`/jobs/${req.jobId}/tailor`);
      if (res.ok) return { ok: true, draft: res.data };
      if (res.error === 'http' && res.status === 404) return { ok: true, draft: null };
      return { ok: false, message: formatFailure(res) };
    }
    case 'tailor:create': {
      const force = req.force ? '?force=true' : '';
      const res = await api<TailorCv>(`/jobs/${req.jobId}/tailor${force}`, { method: 'POST' }, CV_TIMEOUT_MS);
      return res.ok ? { ok: true, draft: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'tailor:update': {
      const body = JSON.stringify(req.edits);
      const res = await api<TailorCv>(`/tailor/${req.draftId}`, { method: 'PUT', body }, CV_EDIT_TIMEOUT_MS);
      return res.ok ? { ok: true, draft: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'cv:file': {
      const res = await api<ArrayBuffer>(`/cv/${req.draftId}/${req.kind}`, {}, CV_EDIT_TIMEOUT_MS, 'bytes');
      if (!res.ok) return { ok: false, message: formatFailure(res) };
      return {
        ok: true,
        base64: toBase64(res.data),
        mime: req.kind === 'pdf' ? 'application/pdf' : 'application/x-tex',
        filename: `CV-${req.draftId}.${req.kind}`,
      };
    }
    case 'letter:get': {
      const res = await api<LetterOut>(`/jobs/${req.jobId}/letter`);
      if (res.ok) return { ok: true, letter: res.data };
      if (res.error === 'http' && res.status === 404) return { ok: true, letter: null };
      return { ok: false, message: formatFailure(res) };
    }
    case 'letter:write': {
      const force = req.force ? '?force=true' : '';
      const res = await api<LetterOut>(`/jobs/${req.jobId}/letter${force}`, { method: 'POST' }, DRAFT_TIMEOUT_MS);
      return res.ok ? { ok: true, letter: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'letter:update': {
      const body = JSON.stringify(req.edits);
      const res = await api<LetterOut>(`/jobs/${req.jobId}/letter`, { method: 'PUT', body }, CV_EDIT_TIMEOUT_MS);
      return res.ok ? { ok: true, letter: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'letter:file': {
      // The PDF is made by Word on this computer: a few seconds, more the first time.
      const res = await api<ArrayBuffer>(`/jobs/${req.jobId}/letter/${req.kind}`, {}, DRAFT_TIMEOUT_MS, 'bytes');
      if (!res.ok) return { ok: false, message: formatFailure(res) };
      const mime =
        req.kind === 'pdf'
          ? 'application/pdf'
          : 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';
      return { ok: true, base64: toBase64(res.data), mime, filename: `letter.${req.kind}` };
    }
    case 'master:file': {
      // The first call compiles the master (a few seconds); later ones are served from a cache.
      const res = await api<ArrayBuffer>('/cv-master/pdf', {}, CV_EDIT_TIMEOUT_MS, 'bytes');
      if (!res.ok) return { ok: false, message: formatFailure(res) };
      return { ok: true, base64: toBase64(res.data), mime: 'application/pdf', filename: 'CV.pdf' };
    }
    case 'master:get': {
      const res = await api<MasterInfo>('/cv-master');
      return res.ok ? { ok: true, info: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'master:put': {
      const body = JSON.stringify({ tex: req.tex ?? null, filename: req.filename ?? null, assets: req.assets ?? {} });
      const res = await api<MasterInfo>('/cv-master', { method: 'PUT', body }, CV_EDIT_TIMEOUT_MS);
      return res.ok ? { ok: true, info: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'matches:list': {
      const res = await api<MatchSummary[]>('/matches?limit=20');
      return res.ok ? { ok: true, matches: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'apply:scan':
      return scanTab(req.tabId);
    case 'apply:highlight':
      await highlightField(req.tabId, req.frameId, req.id);
      return { ok: true };
    case 'apply:plan': {
      const body = JSON.stringify({ fields: req.fields });
      const res = await api<PlanOut>(`/jobs/${req.jobId}/apply/plan`, { method: 'POST', body });
      return res.ok
        ? { ok: true, proposals: res.data.proposals, profileVersion: res.data.profile_version }
        : { ok: false, message: formatFailure(res) };
    }
    case 'answers:list': {
      const res = await api<AnswerOut[]>('/apply/answers');
      return res.ok ? { ok: true, answers: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'answers:save': {
      const body = JSON.stringify({ answers: req.answers });
      const res = await api<AnswerOut[]>('/apply/answers', { method: 'PUT', body });
      return res.ok ? { ok: true, saved: res.data.length } : { ok: false, message: formatFailure(res) };
    }
    case 'answers:delete': {
      const res = await api<void>(`/apply/answers/${req.id}`, { method: 'DELETE' });
      return res.ok ? { ok: true } : { ok: false, message: formatFailure(res) };
    }
    case 'apply:draft': {
      const body = JSON.stringify({ field: req.field, regenerate: req.regenerate ?? false });
      // A strong model writes, then another call judges: far slower than a local request.
      const res = await api<Proposal>(`/jobs/${req.jobId}/apply/draft`, { method: 'POST', body }, DRAFT_TIMEOUT_MS);
      return res.ok ? { ok: true, proposal: res.data } : { ok: false, message: formatFailure(res) };
    }
    case 'apply:fill':
      return fillFrame(req.tabId, req.frameId, req.items);
    case 'apply:undo':
      return undoFrame(req.tabId, req.frameId);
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
    // On an application form (/apply, /candidature...) there is no job to read: only open the panel
    // (the click still grants access to the form for the Apply tab).
    if (tab.url && looksLikeApplicationUrl(tab.url)) return;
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
