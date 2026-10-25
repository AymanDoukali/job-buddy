/**
 * Every way a call to the local server can fail, told apart, with a message that says what is
 * wrong and (when there is something to do) what to do. Pure functions: no browser APIs.
 *
 * The server answers errors with {detail, error, source, upstream_status, retryable, hint}, where
 * `source` says who failed: "server" (our API: pairing token, validation, a bug, AI not
 * configured...) or "ai" (the AI provider or its models: key rejected, rate limit, unreachable,
 * unusable output). Anything else (a proxy page, an empty body) is handled from the HTTP status.
 */

export type FailureSource = 'server' | 'ai';

export type FailureCause =
  | 'not-paired' // no token stored in the extension
  | 'unauthorized' // the server refused our pairing token (401)
  | 'down' // nothing is listening (connection refused)
  | 'timeout' // connected, but no answer in time
  | 'http'; // the server answered with an error

export type ApiFailure = {
  ok: false;
  error: FailureCause;
  status?: number;
  /** The server's error kind: auth, rate-limit, network, bad-response, not-configured, validation, ... */
  kind?: string;
  /** Who failed. Meaningful together with `kind`: "auth" from "ai" is a rejected Eden AI key. */
  source?: FailureSource;
  /** The AI provider's own HTTP status (e.g. 401, 429), when it gave one. Not our status. */
  upstreamStatus?: number;
  detail?: string;
  hint?: string | null;
  retryable?: boolean;
};

export type Described = { message: string; hint?: string; retryable: boolean; source: FailureSource };

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null;

/** Build a failure from an HTTP error response (status + parsed JSON body, if any). */
export function failureFromResponse(status: number, body: unknown): ApiFailure {
  const source: FailureSource | undefined =
    isObj(body) && (body.source === 'ai' || body.source === 'server') ? body.source : undefined;
  // A 401 is OUR server refusing the pairing token, unless the body says the AI provider said it.
  const ours401 = status === 401 && source !== 'ai';
  const f: ApiFailure = { ok: false, error: ours401 ? 'unauthorized' : 'http', status };
  if (source) f.source = source;
  if (isObj(body) && typeof body.upstream_status === 'number') f.upstreamStatus = body.upstream_status;
  if (isObj(body) && typeof body.error === 'string') {
    f.kind = body.error;
    if (typeof body.detail === 'string') f.detail = body.detail;
    if (typeof body.hint === 'string') f.hint = body.hint;
    if (typeof body.retryable === 'boolean') f.retryable = body.retryable;
  }
  return f;
}

export function describeFailure(f: ApiFailure): Described {
  switch (f.error) {
    case 'not-paired':
      return {
        message: 'This extension is not paired with the server yet.',
        hint: 'Open the Job Buddy panel and paste the token printed by the server.',
        retryable: false,
        source: 'server',
      };
    case 'unauthorized':
      return {
        message: 'The server rejected the pairing token.',
        hint: 'Unpair, then pair again with the token in data/token.txt.',
        retryable: false,
        source: 'server',
      };
    case 'down':
      return {
        message: 'The local server is not running.',
        hint: 'Start it with: cd server && uv run python -m app',
        retryable: true,
        source: 'server',
      };
    case 'timeout':
      return {
        message: 'The server did not answer in time.',
        hint: 'Try again. If it keeps happening, look at the server window for errors.',
        retryable: true,
        source: 'server',
      };
    case 'http':
      return f.source === 'ai' ? describeAi(f) : describeServer(f);
  }
}

/** The AI provider or its models failed. Our server is fine: say so, and what to do. */
function describeAi(f: ApiFailure): Described {
  const retryable = f.retryable ?? (f.kind === 'auth' ? false : true);
  return {
    message: f.detail ?? 'The AI provider returned an error.',
    hint: f.hint ?? 'Try again shortly.',
    retryable,
    source: 'ai',
  };
}

/** Kinds where trying again cannot help: the user (or the config) has to change something. */
const NEVER_RETRY = new Set(['not-configured', 'validation', 'not-found', 'forbidden', 'unauthorized', 'bad-request']);

/** Our own server failed (or answered without the error envelope). */
function describeServer(f: ApiFailure): Described {
  const status = f.status ?? 0;
  const retryable = f.retryable ?? (f.kind && NEVER_RETRY.has(f.kind) ? false : status === 429 || status >= 500);
  const hint = f.hint ?? undefined;

  if (f.kind && f.detail) {
    switch (f.kind) {
      case 'validation':
        return { message: `The server rejected the data: ${f.detail}`, hint, retryable: false, source: 'server' };
      case 'internal':
        return {
          message: 'The server hit an unexpected error.',
          hint: hint ?? 'Look at the server window for details.',
          retryable,
          source: 'server',
        };
      default:
        // not-configured, not-found, database-busy, forbidden...: the server's wording is specific.
        return { message: f.detail, hint, retryable, source: 'server' };
    }
  }

  // No error envelope (a proxy page, an empty body): fall back to the status code.
  if (status === 413) return { message: 'The data is too large for the server.', retryable: false, source: 'server' };
  if (status === 429) {
    return { message: 'The server is busy: too many requests.', hint: 'Wait a moment and try again.', retryable: true, source: 'server' };
  }
  if (status >= 500) {
    return {
      message: `The server returned an error (HTTP ${status}).`,
      hint: 'Look at the server window for details.',
      retryable: true,
      source: 'server',
    };
  }
  return {
    message: `Unexpected answer from the server (HTTP ${status}).`,
    hint: 'Look at the server window for details.',
    retryable: false,
    source: 'server',
  };
}

/** Message and hint as one string, prefixed when the AI provider (not our server) is at fault. */
export function formatFailure(f: ApiFailure): string {
  const d = describeFailure(f);
  const text = d.hint ? `${d.message} ${d.hint}` : d.message;
  return d.source === 'ai' ? `AI provider error: ${text}` : text;
}
