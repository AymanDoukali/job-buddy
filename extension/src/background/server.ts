import type { ServerStatus } from '../api/protocol';
import { SERVER_URL, tokenItem } from '../api/storage';

const TIMEOUT_MS = 3000;

async function get(path: string, token?: string): Promise<Response> {
  return fetch(`${SERVER_URL}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
}

export async function checkStatus(): Promise<ServerStatus> {
  let version: string | undefined;
  try {
    const health = await get('/health');
    if (!health.ok) return { server: 'down', auth: 'none' };
    version = (await health.json()).version;
  } catch {
    return { server: 'down', auth: 'none' };
  }

  const token = await tokenItem.getValue();
  if (!token) return { server: 'up', auth: 'none', version };
  try {
    const res = await get('/auth/check', token);
    return { server: 'up', auth: res.ok ? 'ok' : 'invalid', version };
  } catch {
    return { server: 'down', auth: 'none' };
  }
}
