import type { ServerStatus } from '../api/protocol';
import { SERVER_URL, tokenItem } from '../api/storage';
import { failureFromResponse, formatFailure, type ApiFailure } from './errors';

const TIMEOUT_MS = 3000;

export type ApiResult<T> = { ok: true; data: T } | ApiFailure;

const isTimeout = (e: unknown) => e instanceof DOMException && e.name === 'TimeoutError';

/** Authenticated call to the local server. The token never leaves the background worker. */
export async function api<T>(
  path: string,
  init: RequestInit = {},
  timeoutMs = TIMEOUT_MS,
  as: 'json' | 'bytes' = 'json',
): Promise<ApiResult<T>> {
  const token = await tokenItem.getValue();
  if (!token) return { ok: false, error: 'not-paired' };

  let res: Response;
  try {
    res = await fetch(`${SERVER_URL}${path}`, {
      ...init,
      headers: {
        ...(init.body ? { 'Content-Type': 'application/json' } : {}),
        Authorization: `Bearer ${token}`,
      },
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (e) {
    // A refused connection (nothing listening) and a slow answer need different advice.
    return { ok: false, error: isTimeout(e) ? 'timeout' : 'down' };
  }

  if (!res.ok) {
    let body: unknown;
    try {
      body = await res.json();
    } catch {
      /* not JSON (e.g. a proxy page): the status alone is classified */
    }
    return failureFromResponse(res.status, body);
  }
  if (res.status === 204) return { ok: true, data: undefined as T };
  try {
    return { ok: true, data: (as === 'bytes' ? await res.arrayBuffer() : await res.json()) as T };
  } catch {
    return { ok: false, error: 'http', status: res.status, kind: 'bad-response', detail: 'The server sent an unreadable answer.' };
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

  if (!(await tokenItem.getValue())) return { server: 'up', auth: 'none', version };
  const res = await api<unknown>('/auth/check');
  if (res.ok) return { server: 'up', auth: 'ok', version };
  switch (res.error) {
    case 'unauthorized':
      return { server: 'up', auth: 'invalid', version }; // only a 401 means the token is wrong
    case 'not-paired':
      return { server: 'up', auth: 'none', version };
    case 'down':
    case 'timeout':
      return { server: 'down', auth: 'none' };
    case 'http':
      // The server is up and the token was not refused: this is a server problem, not a pairing one.
      return { server: 'up', auth: 'error', version, problem: formatFailure(res) };
  }
}
