import { storage } from '#imports';
import type { Analysis } from './protocol';

/** Pairing token for the local server. Read only by the background worker; never exposed to content scripts. */
export const tokenItem = storage.defineItem<string>('local:serverToken', { fallback: '' });

/** Latest analysis (one at a time; the panel only shows it for the tab it belongs to). */
export const analysisItem = storage.defineItem<Analysis | null>('session:analysis', { fallback: null });

export const SERVER_URL = 'http://127.0.0.1:8765';
