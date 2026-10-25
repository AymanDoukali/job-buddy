import type { ServerStatus } from '../api/protocol';
import { SERVER_URL, tokenItem } from '../api/storage';

const TIMEOUT_MS = 3000;

export type ApiResult<T> =
  | { ok: true; data: T }
  | { ok: false; error: 'not-paired' | 'unauthorized' | 'down' | 'http'; status?: number };

/** Authenticated call to the local server. The token never leaves the background worker. */
export async function api<T>(path: string, init: RequestInit = {}): Promise<ApiResult<T>> {
  const token = await tokenItem.getValue();
  if (!token) return { ok: false, error: 'not-paired' };
  try {
    const res = await fetch(`${SERVER_URL}${path}`, {
      ...init,
      headers: {
        ...(init.body ? { 'Content-Type': 'application/json' } : {}),
        Authorization: `Bearer ${token}`,
      },
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (res.status === 401) return { ok: false, error: 'unauthorized', status: 401 };
    if (!res.ok) return { ok: false, error: 'http', status: res.status };
    return { ok: true, data: res.status === 204 ? (undefined as T) : await res.json() };
  } catch {
    return { ok: false, error: 'down' };
  }
}

export async function checkStatus(): Promise<ServerStatus> {
  let version: string | undefined;
  try {
    const health = await fetch(`${SERVER_URL}/health`, { signal: AbortSignal.timeout(TIMEOUT_MS) });
    if (!health.ok) return { server: 'down', auth: 'none' };
    version = (await health.json()).version;
  } catch {
    return { server: 'down', auth: 'none' };
  }

  const token = await tokenItem.getValue();
  if (!token) return { server: 'up', auth: 'none', version };
  const res = await api<unknown>('/auth/check');
  if (res.ok) return { server: 'up', auth: 'ok', version };
  return res.error === 'down' ? { server: 'down', auth: 'none' } : { server: 'up', auth: 'invalid', version };
}
