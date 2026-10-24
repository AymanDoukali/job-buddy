import { storage } from '#imports';

/** Pairing token for the local server. Read only by the background worker; never exposed to content scripts. */
export const tokenItem = storage.defineItem<string>('local:serverToken', { fallback: '' });

export const SERVER_URL = 'http://127.0.0.1:8765';
