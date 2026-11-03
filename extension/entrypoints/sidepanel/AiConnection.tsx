import { useEffect, useState } from 'react';
import { send, type AIStatus, type PingOut } from '../../src/api/protocol';
import { Icon } from '../../src/ui/Icon';
import { Alert, Button } from '../../src/ui/kit';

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

  if (!status) return error ? <Alert tone="error">{error}</Alert> : null;
  const rows: [string, string | null | undefined, PingOut['chat'] | undefined][] = [
    ['Chat', status.chat_model, ping?.chat],
    ['Embeddings', status.embedding_model, ping?.embedding],
    // CV tailoring models (set in config.yaml) appear once the test has run; one row per model.
    ...(ping?.cv ?? []).map(
      (p): [string, string, PingOut['chat']] => [`CV ${p.role ?? 'model'}`, p.model, p],
    ),
  ];

  return (
    <section className="card stack-sm">
      <h3 className="card-title">
        <Icon name="sparkles" size={15} /> AI connection
      </h3>
      {!status.configured && <Alert tone="warn">{status.reason ?? 'AI is not configured.'}</Alert>}
      <ul className="models">
        {rows.map(([label, model, result]) => (
          <li key={label}>
            <span className="hint">{label}</span>
            <code className="truncate">{model ?? '-'}</code>
            {result && (
              <span className={result.ok ? 'ok-text' : 'bad-text'}>
                {result.ok ? `✓ ${result.latency_ms} ms · ${result.detail}` : `✗ ${result.detail}`}
              </span>
            )}
          </li>
        ))}
      </ul>
      <Button size="sm" busy={busy} disabled={!status.configured} onClick={test} className="self-start">
        {busy ? 'Testing…' : 'Test AI connection'}
      </Button>
      <p className="hint">
        Sends one word to each model (including the CV tailoring models from config.yaml); no personal data.
      </p>
      {rows.map(
        ([label, , result]) =>
          result &&
          !result.ok &&
          result.hint && (
            <Alert tone="warn" key={label}>
              <strong>
                {label} ({result.source === 'server' ? 'our setup' : 'AI provider'}):
              </strong>{' '}
              {result.detail} {result.hint}
            </Alert>
          ),
      )}
      {error && <Alert tone="error">{error}</Alert>}
    </section>
  );
}
