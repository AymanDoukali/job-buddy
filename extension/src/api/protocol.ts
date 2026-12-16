import type { FillItem, FillResult } from '../apply/fill';
import type { ScanResponse } from '../apply/types';
import type { components } from './schema';

export type JobOut = components['schemas']['JobOut'];
export type JobUpdate = components['schemas']['JobUpdate'];
export type ProfileOut = components['schemas']['ProfileOut'];
export type AIStatus = components['schemas']['AIStatus'];
export type PingOut = components['schemas']['PingOut'];
export type Profile = components['schemas']['Profile'];
export type MatchOut = components['schemas']['MatchOut'];
export type MatchSummary = components['schemas']['MatchSummary'];
export type CvDraft = components['schemas']['CvDraft'];
export type CvEdits = components['schemas']['CvEdits'];
export type TailorCv = components['schemas']['TailorCv'];
export type TailorEdits = components['schemas']['TailorEdits'];
export type LetterOut = components['schemas']['LetterOut'];
export type LetterEdits = components['schemas']['LetterEdits'];
export type MasterInfo = components['schemas']['MasterInfo'];

export type FormField = components['schemas']['FormField'];
export type Proposal = components['schemas']['Proposal'];
export type AnswerIn = components['schemas']['AnswerIn'];
export type AnswerOut = components['schemas']['AnswerOut'];

export type ProfileResult = { ok: true; data: ProfileOut } | { ok: false; message: string };

export type ServerStatus = {
  server: 'down' | 'up';
  /** none: not paired; invalid: the server refused the token (401); error: the server is up but failing. */
  auth: 'none' | 'invalid' | 'ok' | 'error';
  version?: string;
  /** What is wrong and what to do, when auth is 'error'. */
  problem?: string;
};

/** Result of analysing the page in a tab. Stored per tab and shown in the side panel. */
export type Analysis = { tabId: number; at: number } & (
  | { state: 'saved'; job: JobOut; created: boolean }
  | { state: 'no-job'; reason: 'no-job' | 'multiple' | 'select-job' }
  | { state: 'error'; code: 'not-paired' | 'no-access' | 'server-down' | 'server-error'; message: string }
);

/** Messages from extension pages (side panel) to the background service worker. */
export type Request =
  | { type: 'status' }
  | { type: 'pair'; token: string }
  | { type: 'unpair' }
  | { type: 'analyze'; tabId: number }
  | { type: 'dump'; tabId: number }
  | { type: 'profile:get' }
  | { type: 'profile:save'; profile: Profile }
  | { type: 'profile:add-skill'; skill: string }
  | { type: 'ai:status' }
  | { type: 'ai:ping' }
  | { type: 'jobs:list' }
  | { type: 'jobs:update'; id: number; job: JobUpdate }
  | { type: 'jobs:delete'; id: number }
  | { type: 'match:get'; jobId: number }
  | { type: 'match:run'; jobId: number; force?: boolean }
  | { type: 'matches:list' }
  | { type: 'cv:get'; jobId: number }
  | { type: 'cv:create'; jobId: number; force?: boolean }
  | { type: 'cv:update'; draftId: number; edits: CvEdits }
  | { type: 'cv:file'; draftId: number; kind: 'pdf' | 'tex' }
  | { type: 'tailor:get'; jobId: number }
  | { type: 'tailor:create'; jobId: number; force?: boolean }
  | { type: 'tailor:update'; draftId: number; edits: TailorEdits }
  | { type: 'letter:get'; jobId: number }
  | { type: 'letter:write'; jobId: number; force?: boolean }
  | { type: 'letter:update'; jobId: number; edits: LetterEdits }
  | { type: 'letter:file'; jobId: number; kind: 'docx' | 'pdf' }
  | { type: 'master:get' }
  | { type: 'master:file' }
  | { type: 'master:put'; tex?: string; filename?: string; assets?: Record<string, string> }
  | { type: 'apply:scan'; tabId: number }
  | { type: 'apply:highlight'; tabId: number; frameId: number; id: string | null }
  | { type: 'apply:plan'; jobId: number; fields: FormField[] }
  | { type: 'apply:fill'; tabId: number; frameId: number; items: FillItem[] }
  | { type: 'apply:undo'; tabId: number; frameId: number }
  | { type: 'apply:draft'; jobId: number; field: FormField; regenerate?: boolean }
  | { type: 'answers:list' }
  | { type: 'answers:save'; answers: AnswerIn[] }
  | { type: 'answers:delete'; id: number };

export type ResponseMap = {
  status: ServerStatus;
  pair: ServerStatus;
  unpair: { ok: true };
  analyze: Analysis;
  dump: { ok: true; text: string } | { ok: false; message: string };
  'profile:get': ProfileResult;
  'profile:save': ProfileResult;
  /** added is false when the skill was already in the profile. */
  'profile:add-skill': { ok: true; added: boolean; version: number } | { ok: false; message: string };
  'ai:status': { ok: true; data: AIStatus } | { ok: false; message: string };
  'ai:ping': { ok: true; data: PingOut } | { ok: false; message: string };
  'jobs:list': { ok: true; jobs: JobOut[] } | { ok: false; message: string };
  'jobs:update': { ok: true; job: JobOut } | { ok: false; message: string };
  'jobs:delete': { ok: true } | { ok: false; message: string };
  /** match is null when the job has not been scored yet. */
  'match:get': { ok: true; match: MatchOut | null } | { ok: false; message: string };
  'match:run': { ok: true; match: MatchOut } | { ok: false; message: string };
  'matches:list': { ok: true; matches: MatchSummary[] } | { ok: false; message: string };
  /** draft is null when no CV was tailored for this job yet. */
  'cv:get': { ok: true; draft: CvDraft | null } | { ok: false; message: string };
  'cv:create': { ok: true; draft: CvDraft } | { ok: false; message: string };
  'cv:update': { ok: true; draft: CvDraft } | { ok: false; message: string };
  /** The file as base64 (a service worker cannot make a blob URL); the panel turns it into one. */
  'cv:file': { ok: true; base64: string; mime: string; filename: string } | { ok: false; message: string };
  /** The new engine (app/tailor). draft is null when this job has none yet. */
  'tailor:get': { ok: true; draft: TailorCv | null } | { ok: false; message: string };
  'tailor:create': { ok: true; draft: TailorCv } | { ok: false; message: string };
  'tailor:update': { ok: true; draft: TailorCv } | { ok: false; message: string };
  /** letter is null when no letter was written for this job yet. */
  'letter:get': { ok: true; letter: LetterOut | null } | { ok: false; message: string };
  'letter:write': { ok: true; letter: LetterOut } | { ok: false; message: string };
  'letter:update': { ok: true; letter: LetterOut } | { ok: false; message: string };
  'letter:file': { ok: true; base64: string; mime: string; filename: string } | { ok: false; message: string };
  'master:get': { ok: true; info: MasterInfo } | { ok: false; message: string };
  /** The original (master) CV as a PDF, base64. */
  'master:file': { ok: true; base64: string; mime: string; filename: string } | { ok: false; message: string };
  'master:put': { ok: true; info: MasterInfo } | { ok: false; message: string };
  'apply:scan': ScanResponse;
  'apply:highlight': { ok: true };
  'apply:plan': { ok: true; proposals: Proposal[]; profileVersion: number } | { ok: false; message: string };
  'apply:fill': { ok: true; results: FillResult[] } | { ok: false; message: string };
  'apply:undo': { ok: true; restored: number } | { ok: false; message: string };
  /** The AI's answer to one question, as a proposal for the user to review. */
  'apply:draft': { ok: true; proposal: Proposal } | { ok: false; message: string };
  'answers:list': { ok: true; answers: AnswerOut[] } | { ok: false; message: string };
  'answers:save': { ok: true; saved: number } | { ok: false; message: string };
  'answers:delete': { ok: true } | { ok: false; message: string };
};

export function send<T extends Request>(req: T): Promise<ResponseMap[T['type']]> {
  return browser.runtime.sendMessage(req);
}
