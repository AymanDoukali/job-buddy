import { useEffect, useState } from 'react';
import { send, type AIStatus, type PingOut } from '../../src/api/protocol';

/** Shows which AI models are configured and lets the user test them with one tiny real call. */
export function AiConnection() {
  const [status, setStatus] = useState<AIStatus | null>(null);
  const [ping, setPing] = useState<PingOut | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    send({ type: 'ai:status' }).then((r) => (r.ok ? setStatus(r.data) : setError(r.message)));
  }, []);

  const test = async () => {
    setBusy(true);
    setError('');
    setPing(null);
    const res = await send({ type: 'ai:ping' });
    if (res.ok) setPing(res.data);
    else setError(res.message);
    setBusy(false);
  };

  if (!status) return error ? <p className="warn-box">{error}</p> : null;
  const rows: [string, string | null | undefined, PingOut['chat'] | undefined][] = [
    ['Chat', status.chat_model, ping?.chat],
    ['Embeddings', status.embedding_model, ping?.embedding],
  ];

  return (
    <section>
      <h2>AI connection</h2>
      {!status.configured && <p className="warn-box">{status.reason ?? 'AI is not configured.'}</p>}
      <dl>
        {rows.map(([label, model, result]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>
              {model ?? '-'}
              {result && (
                <span className={result.ok ? 'ok-text' : 'bad-text'}>
                  {' '}
                  {result.ok ? `✓ ${result.latency_ms} ms · ${result.detail}` : `✗ ${result.detail}`}
                </span>
              )}
            </dd>
          </div>
        ))}
      </dl>
      <button className="secondary" onClick={test} disabled={busy || !status.configured}>
        {busy ? 'Testing…' : 'Test AI connection'}
      </button>
      <p className="hint">Sends one word to each model; no personal data.</p>
      {rows.map(
        ([label, , result]) =>
          result &&
          !result.ok &&
          result.hint && (
            <p className="warn-box" key={label}>
              <strong>
                {label} ({result.source === 'server' ? 'our setup' : 'AI provider'}):
              </strong>{' '}
              {result.detail} {result.hint}
            </p>
          ),
      )}
      {error && <p className="warn-box">{error}</p>}
    </section>
  );
}
