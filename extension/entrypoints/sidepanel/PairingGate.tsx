import { useState } from 'react';
import type { ServerStatus } from '../../src/api/protocol';
import { Icon } from '../../src/ui/Icon';
import { Alert, Button, Spinner } from '../../src/ui/kit';

const START_COMMAND = 'cd server && uv run python -m app';

type Props = {
  status: ServerStatus | null;
  text: string;
  token: string;
  setToken: (t: string) => void;
  busy: boolean;
  onPair: () => void;
};

/** What the panel shows until the server is reachable and paired: one clear next step. */
export function PairingGate({ status, text, token, setToken, busy, onPair }: Props) {
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(START_COMMAND);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      /* clipboard blocked: the command is visible and can be selected by hand */
    }
  };

  if (!status) {
    return (
      <div className="card gate">
        <p className="row hint">
          <Spinner /> Looking for the Job Buddy server…
        </p>
      </div>
    );
  }

  if (status.server === 'down') {
    return (
      <div className="card gate stack">
        <div className="gate-icon bad">
          <Icon name="plug" size={22} />
        </div>
        <div>
          <h2>Can&apos;t reach the server</h2>
          <p className="hint">Job Buddy keeps your jobs and profile on your own computer. Start the local server:</p>
        </div>
        <div className="command">
          <code>{START_COMMAND}</code>
          <Button size="sm" variant="ghost" icon={copied ? 'check' : 'copy'} onClick={copy}>
            {copied ? 'Copied' : 'Copy'}
          </Button>
        </div>
        <p className="hint row">
          <Spinner /> Checking again every few seconds. This page connects by itself once it is running.
        </p>
      </div>
    );
  }

  if (status.auth === 'error') {
    return (
      <div className="stack">
        <Alert tone="error">
          <strong>{text}.</strong> {status.problem}
        </Alert>
      </div>
    );
  }

  return (
    <form
      className="card gate stack"
      onSubmit={(e) => {
        e.preventDefault();
        if (token.trim()) onPair();
      }}
    >
      <div className="gate-icon">
        <Icon name="link" size={22} />
      </div>
      <div>
        <h2>Pair with your server</h2>
        <p className="hint">
          One-time step. Paste the token printed when the server starts, or found in <code>data/token.txt</code>.
        </p>
      </div>
      {status.auth === 'invalid' && <Alert tone="warn">That token was rejected. Paste the current one.</Alert>}
      <label className="field">
        <span>Pairing token</span>
        <input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} />
      </label>
      <Button type="submit" variant="primary" busy={busy} disabled={!token.trim()} block>
        Pair
      </Button>
    </form>
  );
}
