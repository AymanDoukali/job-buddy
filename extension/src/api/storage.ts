import { storage } from '#imports';
import { DEFAULT_SETTINGS, type AutofillSettings } from '../apply/settings';
import type { Analysis } from './protocol';

/** Pairing token for the local server. Read only by the background worker; never exposed to content scripts. */
export const tokenItem = storage.defineItem<string>('local:serverToken', { fallback: '' });

/** Latest analysis (one at a time; the panel only shows it for the tab it belongs to). */
export const analysisItem = storage.defineItem<Analysis | null>('session:analysis', { fallback: null });

/** Where the user allows autofill (read by the background worker and the panel; stays in this browser). */
export const autofillItem = storage.defineItem<AutofillSettings>('local:autofill', { fallback: DEFAULT_SETTINGS });

/** true = the CV tab uses the legacy tailoring (app/cv) instead of the new engine (app/tailor). */
export const legacyCvItem = storage.defineItem<boolean>('local:legacyCv', { fallback: false });

/** Look of the panel and the options page: follow the OS, or force light or dark. */
export type ThemeChoice = 'system' | 'light' | 'dark';
export const themeItem = storage.defineItem<ThemeChoice>('local:theme', { fallback: 'system' });

/** Set at build time from JOB_BUDDY_PORT (see wxt.config.ts); undefined under vitest. */
declare const __JOB_BUDDY_PORT__: string | undefined;
const PORT = typeof __JOB_BUDDY_PORT__ === 'string' ? __JOB_BUDDY_PORT__ : '8765';

export const SERVER_URL = `http://127.0.0.1:${PORT}`;
