import { describe, expect, it } from 'vitest';
import {
  describeFailure,
  failureFromResponse,
  formatFailure,
  type ApiFailure,
} from '../src/background/errors';

/** What the server sends: {detail, error, source, upstream_status, retryable, hint}. */
const envelope = (error: string, detail: string, extra: Record<string, unknown> = {}) => ({
  detail,
  error,
  source: 'server',
  upstream_status: null,
  retryable: false,
  hint: null,
  ...extra,
});

const http = (status: number, kind: string, detail: string, extra: Partial<ApiFailure> = {}): ApiFailure => ({
  ok: false,
  error: 'http',
  status,
  kind,
  detail,
  source: 'server',
  ...extra,
});
const ai = (status: number, kind: string, detail: string, extra: Partial<ApiFailure> = {}) =>
  http(status, kind, detail, { source: 'ai', ...extra });

describe('failureFromResponse', () => {
  it('reads the server error envelope, including who failed and the provider status', () => {
    const f = failureFromResponse(
      502,
      envelope('auth', 'Eden AI rejected the API key.', {
        source: 'ai',
        upstream_status: 401,
        hint: 'Check EDENAI_API_KEY.',
      }),
    );
    expect(f).toEqual({
      ok: false,
      error: 'http',
      status: 502,
      kind: 'auth',
      source: 'ai',
      upstreamStatus: 401,
      detail: 'Eden AI rejected the API key.',
      hint: 'Check EDENAI_API_KEY.',
      retryable: false,
    });
  });

  it('treats a 401 as our own pairing token being refused', () => {
    expect(failureFromResponse(401, envelope('unauthorized', 'Invalid or missing token')).error).toBe('unauthorized');
    expect(failureFromResponse(401, undefined).error).toBe('unauthorized'); // no body: assume ours
  });

  it('does not take a 401 reported by the AI provider for our pairing token', () => {
    const f = failureFromResponse(401, envelope('auth', 'Eden AI rejected the API key.', { source: 'ai' }));
    expect(f.error).toBe('http');
    expect(describeFailure(f).source).toBe('ai');
  });

  it('copes with bodies that are not the envelope (proxy page, empty, junk)', () => {
    for (const body of [undefined, null, 'Bad Gateway', 42, [], { message: 'x' }]) {
      expect(failureFromResponse(502, body)).toEqual({ ok: false, error: 'http', status: 502 });
    }
  });

  it('ignores an unknown source value', () => {
    expect(failureFromResponse(500, envelope('internal', 'x', { source: 'banana' })).source).toBeUndefined();
  });
});

describe('describeFailure: causes that never reached the server logic', () => {
  it('not paired: says how to pair', () => {
    const d = describeFailure({ ok: false, error: 'not-paired' });
    expect(d.message).toMatch(/not paired/i);
    expect(d.hint).toMatch(/token/);
    expect(d).toMatchObject({ retryable: false, source: 'server' });
  });

  it('rejected token: says to pair again', () => {
    const d = describeFailure({ ok: false, error: 'unauthorized', status: 401 });
    expect(d.message).toMatch(/rejected the pairing token/i);
    expect(d.hint).toMatch(/pair again/i);
  });

  it('server down vs timeout are different problems with different advice', () => {
    const down = describeFailure({ ok: false, error: 'down' });
    const slow = describeFailure({ ok: false, error: 'timeout' });
    expect(down.message).toMatch(/not running/i);
    expect(down.hint).toMatch(/uv run python -m app/);
    expect(slow.message).toMatch(/did not answer in time/i);
    expect(slow.message).not.toEqual(down.message);
    expect(down.retryable && slow.retryable).toBe(true);
  });
});

describe('describeFailure: the AI provider failed', () => {
  it('keeps the provider wording and hint, says it is the AI, and carries retryability', () => {
    const auth = describeFailure(ai(502, 'auth', 'Eden AI rejected the API key.', { hint: 'Check EDENAI_API_KEY.', retryable: false }));
    expect(auth).toEqual({ message: 'Eden AI rejected the API key.', hint: 'Check EDENAI_API_KEY.', retryable: false, source: 'ai' });

    const limited = describeFailure(ai(429, 'rate-limit', 'Eden AI rate limit reached.', { hint: 'Wait a minute.', retryable: true }));
    expect(limited).toMatchObject({ retryable: true, source: 'ai' });

    const net = describeFailure(ai(504, 'network', 'Could not reach Eden AI.', { retryable: true }));
    expect(net).toMatchObject({ message: 'Could not reach Eden AI.', source: 'ai' });
  });

  it('defaults sensibly if the envelope omits retryable: a bad key is final, the rest can be retried', () => {
    expect(describeFailure(ai(502, 'auth', 'x')).retryable).toBe(false);
    for (const kind of ['rate-limit', 'network', 'bad-response', 'http']) {
      expect(describeFailure(ai(502, kind, 'x')).retryable).toBe(true);
    }
  });
});

describe('describeFailure: our server failed', () => {
  it('a missing key or config is our setup, even though it concerns the AI', () => {
    const d = describeFailure(http(503, 'not-configured', 'EDENAI_API_KEY is not set.', { hint: 'Set it in server/.env.' }));
    expect(d.source).toBe('server');
    expect(d.message).toMatch(/EDENAI_API_KEY/);
    expect(d.hint).toMatch(/server\/\.env/);
    expect(d.retryable).toBe(false);
  });

  it('validation errors say the data was rejected and are not retryable', () => {
    const d = describeFailure(http(422, 'validation', 'experiences.0.start: String should match pattern'));
    expect(d.message).toMatch(/rejected the data/i);
    expect(d.message).toMatch(/experiences\.0\.start/);
    expect(d.retryable).toBe(false);
  });

  it('internal errors do not repeat server internals and point at the server window', () => {
    const d = describeFailure(http(500, 'internal', 'Internal server error.'));
    expect(d.message).toMatch(/unexpected error/i);
    expect(d.hint).toMatch(/server window/i);
    expect(d).toMatchObject({ retryable: true, source: 'server' });
  });

  it('a busy database is retryable', () => {
    const d = describeFailure(http(503, 'database-busy', 'The database is busy.', { retryable: true, hint: 'Try again in a moment.' }));
    expect(d).toEqual({ message: 'The database is busy.', hint: 'Try again in a moment.', retryable: true, source: 'server' });
  });
});

describe('the same kind name means different things depending on who failed', () => {
  it('"auth" from the AI provider vs the server rejecting the pairing token', () => {
    const aiKey = describeFailure(ai(502, 'auth', 'Eden AI rejected the API key.', { hint: 'Check EDENAI_API_KEY.' }));
    const token = describeFailure(failureFromResponse(401, envelope('unauthorized', 'Invalid or missing token')));
    expect(aiKey.source).toBe('ai');
    expect(token.source).toBe('server');
    expect(aiKey.hint).toMatch(/EDENAI_API_KEY/);
    expect(token.hint).toMatch(/pair again/i);
  });

  it('a rate limit is the provider throttling us, not our server', () => {
    expect(describeFailure(ai(429, 'rate-limit', 'Eden AI rate limit reached.')).source).toBe('ai');
    expect(describeFailure({ ok: false, error: 'http', status: 429 }).source).toBe('server');
  });
});

describe('describeFailure: answers without the error envelope', () => {
  it.each([
    [413, /too large/i, false],
    [429, /too many requests/i, true],
    [500, /HTTP 500/, true],
    [502, /HTTP 502/, true],
    [418, /unexpected answer.*418/i, false],
  ])('HTTP %i', (status, message, retryable) => {
    const d = describeFailure({ ok: false, error: 'http', status });
    expect(d.message).toMatch(message);
    expect(d.retryable).toBe(retryable);
    expect(d.source).toBe('server');
  });
});

describe('formatFailure', () => {
  it('joins message and hint into one string', () => {
    expect(formatFailure({ ok: false, error: 'down' })).toBe(
      'The local server is not running. Start it with: cd server && uv run python -m app',
    );
  });

  it('is just the message when there is no hint', () => {
    expect(formatFailure({ ok: false, error: 'http', status: 413 })).toBe('The data is too large for the server.');
  });

  it('labels failures that came from the AI provider, and only those', () => {
    const fromAi = ai(502, 'rate-limit', 'Eden AI rate limit reached.', { hint: 'Wait a minute.' });
    expect(formatFailure(fromAi)).toBe('AI provider error: Eden AI rate limit reached. Wait a minute.');
    expect(formatFailure(http(500, 'internal', 'Internal server error.'))).not.toMatch(/AI provider/);
    expect(formatFailure(http(503, 'not-configured', 'EDENAI_API_KEY is not set.'))).not.toMatch(/AI provider/);
  });
});
