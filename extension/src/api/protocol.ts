import type { components } from './schema';

export type JobOut = components['schemas']['JobOut'];
export type ProfileOut = components['schemas']['ProfileOut'];
export type AIStatus = components['schemas']['AIStatus'];
export type PingOut = components['schemas']['PingOut'];
export type Profile = components['schemas']['Profile'];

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
  | { type: 'ai:status' }
  | { type: 'ai:ping' }
  | { type: 'jobs:list' }
  | { type: 'jobs:delete'; id: number };

export type ResponseMap = {
  status: ServerStatus;
  pair: ServerStatus;
  unpair: { ok: true };
  analyze: Analysis;
  dump: { ok: true; text: string } | { ok: false; message: string };
  'profile:get': ProfileResult;
  'profile:save': ProfileResult;
  'ai:status': { ok: true; data: AIStatus } | { ok: false; message: string };
  'ai:ping': { ok: true; data: PingOut } | { ok: false; message: string };
  'jobs:list': { ok: true; jobs: JobOut[] } | { ok: false; message: string };
  'jobs:delete': { ok: true } | { ok: false; message: string };
};

export function send<T extends Request>(req: T): Promise<ResponseMap[T['type']]> {
  return browser.runtime.sendMessage(req);
}
