import { useCallback, useEffect, useState } from 'react';
import { send, type Analysis, type ServerStatus } from '../../src/api/protocol';
import { analysisItem } from '../../src/api/storage';
import { JobCard } from './JobCard';
import { AiConnection } from './AiConnection';
import { Debug } from './Debug';
import { SavedJobs } from './SavedJobs';

const POLL_MS = 5000;

function describe(s: ServerStatus | null): { tone: 'ok' | 'warn' | 'bad' | 'idle'; text: string } {
  if (!s) return { tone: 'idle', text: 'Checking…' };
  if (s.server === 'down') return { tone: 'bad', text: 'Server not reachable' };
  if (s.auth === 'ok') return { tone: 'ok', text: `Server connected (v${s.version})` };
  if (s.auth === 'invalid') return { tone: 'warn', text: 'Server is up, but the token was rejected' };
  if (s.auth === 'error') return { tone: 'bad', text: 'Server is up but returned an error' };
  return { tone: 'warn', text: 'Server is up, not paired yet' };
}

async function activeTabId(): Promise<number | null> {
  const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
  return tab?.id ?? null;
}

function useActiveTab() {
  const [tabId, setTabId] = useState<number | null>(null);
  useEffect(() => {
    const update = () => activeTabId().then(setTabId);
    update();
    browser.tabs.onActivated.addListener(update);
    return () => browser.tabs.onActivated.removeListener(update);
  }, []);
  return tabId;
}

function useAnalysis(): Analysis | null {
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  useEffect(() => {
    analysisItem.getValue().then(setAnalysis);
    return analysisItem.watch(setAnalysis);
  }, []);
  return analysis;
}

function Result({ analysis, onScored }: { analysis: Analysis; onScored: () => void }) {
  switch (analysis.state) {
    case 'saved':
      return <JobCard job={analysis.job} created={analysis.created} onScored={onScored} />;
    case 'no-job':
      return (
        <p className="warn-box">
          {analysis.reason === 'multiple'
            ? 'This page lists several jobs. Open one job posting on its own page, then analyze again.'
            : analysis.reason === 'select-job'
              ? 'No job is open. Click a job in the list so its details show on the right, then analyze again.'
              : 'No job posting found on this page.'}
        </p>
      );
    case 'error':
      return <p className="warn-box">{analysis.message}</p>;
  }
}

export function App() {
  const [status, setStatus] = useState<ServerStatus | null>(null);
  const [token, setToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [scoredAt, setScoredAt] = useState(0); // bumps when a job is scored, to refresh the list
  const tabId = useActiveTab();
  const analysis = useAnalysis();

  const refresh = useCallback(async () => setStatus(await send({ type: 'status' })), []);

  useEffect(() => {
    refresh();
    const id = setInterval(refresh, POLL_MS);
    return () => clearInterval(id);
  }, [refresh]);

  const pair = async () => {
    setBusy(true);
    setStatus(await send({ type: 'pair', token }));
    setToken('');
    setBusy(false);
  };

  const unpair = async () => {
    await send({ type: 'unpair' });
    await refresh();
  };

  const analyze = async () => {
    if (tabId == null) return;
    setBusy(true);
    await send({ type: 'analyze', tabId });
    setBusy(false);
  };

  const { tone, text } = describe(status);
  const showPairing = status?.server === 'up' && (status.auth === 'none' || status.auth === 'invalid');
  const paired = status?.auth === 'ok';
  const shown = analysis && analysis.tabId === tabId ? analysis : null;

  return (
    <main>
      <h1>Job Buddy</h1>
      <p className={`status ${tone}`} role="status">
        <span className="dot" /> {text}
      </p>

      {status?.auth === 'error' && status.problem && <p className="warn-box">{status.problem}</p>}

      {status?.server === 'down' && (
        <p className="hint">
          Start the server: <code>cd server &amp;&amp; uv run python -m app</code>
        </p>
      )}

      {showPairing && (
        <section>
          <label htmlFor="token">Pairing token</label>
          <p className="hint">
            Printed by the server at startup, also in <code>data/token.txt</code>.
          </p>
          <input
            id="token"
            type="password"
            autoComplete="off"
            value={token}
            onChange={(e) => setToken(e.target.value)}
          />
          <button onClick={pair} disabled={busy || !token.trim()}>
            Pair
          </button>
        </section>
      )}

      {paired && (
        <>
          <section>
            <button onClick={analyze} disabled={busy || tabId == null}>
              {busy ? 'Analyzing…' : 'Analyze this page'}
            </button>
            <p className="hint">
              Reads only the page in front of you, on your click, and saves it to your local server.
            </p>
            {shown && <Result analysis={shown} onScored={() => setScoredAt(Date.now())} />}
          </section>
          <button className="secondary" onClick={() => browser.runtime.openOptionsPage()}>
            Edit profile
          </button>
          <SavedJobs refreshKey={`${analysis?.at ?? 0}-${scoredAt}`} onScored={() => setScoredAt(Date.now())} />
          <AiConnection />
          <Debug tabId={tabId} />
          <button className="secondary" onClick={unpair}>
            Unpair
          </button>
        </>
      )}
    </main>
  );
}
