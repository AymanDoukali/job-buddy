/** Messages sent from extension pages (side panel, ...) to the background service worker. */
export type ServerStatus = {
  server: 'down' | 'up';
  auth: 'none' | 'invalid' | 'ok';
  version?: string;
};

export type Request = { type: 'status' } | { type: 'pair'; token: string } | { type: 'unpair' };

export type Response<T extends Request['type']> = T extends 'unpair' ? { ok: true } : ServerStatus;

export function send<T extends Request>(req: T): Promise<Response<T['type']>> {
  return browser.runtime.sendMessage(req);
}
