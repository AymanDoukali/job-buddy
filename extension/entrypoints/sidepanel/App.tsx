import { useCallback, useEffect, useState } from 'react';
import { send, type Analysis, type ServerStatus } from '../../src/api/protocol';
import { analysisItem } from '../../src/api/storage';
import { Icon } from '../../src/ui/Icon';
import { TabPanel, Tabs, type TabItem } from '../../src/ui/Tabs';
import { PairingGate } from './PairingGate';
import { JobTab } from './JobTab';
import { SavedJobs } from './SavedJobs';
import { SettingsTab } from './SettingsTab';

const POLL_MS = 5000;
const TAB_KEY = 'job-buddy:tab';

type TabId = 'job' | 'saved' | 'settings';

export type Tone = 'ok' | 'warn' | 'bad' | 'idle';

export function describe(s: ServerStatus | null): { tone: Tone; text: string; short: string } {
  if (!s) return { tone: 'idle', text: 'Checking…', short: 'Checking' };
  if (s.server === 'down') return { tone: 'bad', text: 'Server not reachable', short: 'Offline' };
  if (s.auth === 'ok') return { tone: 'ok', text: `Server connected (v${s.version})`, short: 'Connected' };
  if (s.auth === 'invalid') return { tone: 'warn', text: 'Server is up, but the token was rejected', short: 'Token rejected' };
  if (s.auth === 'error') return { tone: 'bad', text: 'Server is up but returned an error', short: 'Server error' };
  return { tone: 'warn', text: 'Server is up, not paired yet', short: 'Not paired' };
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

/** The selected tab survives a panel reload within the session; storage can be blocked, so never rely on it. */
function useStoredTab(): [TabId, (t: TabId) => void] {
  const [tab, setTab] = useState<TabId>(() => {
    try {
      const v = sessionStorage.getItem(TAB_KEY);
      return v === 'saved' || v === 'settings' ? v : 'job';
    } catch {
      return 'job';
    }
  });
  const choose = (t: TabId) => {
    setTab(t);
    try {
      sessionStorage.setItem(TAB_KEY, t);
    } catch {
      /* private window or blocked storage: the tab just is not remembered */
    }
  };
  return [tab, choose];
}

export function App() {
  const [status, setStatus] = useState<ServerStatus | null>(null);
  const [token, setToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [scoredAt, setScoredAt] = useState(0); // bumps when a job is scored, to refresh the list
  const [savedCount, setSavedCount] = useState(0);
  const [tab, setTab] = useStoredTab();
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

  const { tone, text, short } = describe(status);
  const paired = status?.auth === 'ok';
  const shown = analysis && analysis.tabId === tabId ? analysis : null;
  const onScored = () => setScoredAt(Date.now());

  const tabs: TabItem<TabId>[] = [
    { id: 'job', label: 'Job', icon: 'briefcase' },
    { id: 'saved', label: 'Saved', icon: 'bookmark', count: savedCount },
    { id: 'settings', label: 'Settings', icon: 'sliders' },
  ];

  return (
    <div className="app">
      <div className="app-top">
        <header className="app-header">
          <img className="logo" src="/icon/48.png" alt="" width={28} height={28} />
          <h1>Job Buddy</h1>
          <span className={`pill ${tone}`} role="status" title={text}>
            <span className="dot" />
            {short}
          </span>
        </header>
        {paired && <Tabs items={tabs} value={tab} onChange={setTab} label="Job Buddy sections" idPrefix="main" />}
      </div>

      {!paired ? (
        <main className="app-body">
          <PairingGate status={status} text={text} token={token} setToken={setToken} busy={busy} onPair={pair} />
        </main>
      ) : (
        <>
          <main className="app-body">
            <TabPanel idPrefix="main" active={tab}>
              {/* All three stay mounted (hidden) so a search, an open job or unsaved CV choices survive a tab switch. */}
              <div hidden={tab !== 'job'}>
                <JobTab tabId={tabId} analysis={shown} busy={busy} onAnalyze={analyze} onScored={onScored} />
              </div>
              <div hidden={tab !== 'saved'}>
                <SavedJobs
                  refreshKey={`${analysis?.at ?? 0}-${scoredAt}`}
                  onScored={onScored}
                  onCount={setSavedCount}
                  goToJob={() => setTab('job')}
                />
              </div>
              <div hidden={tab !== 'settings'}>
                <SettingsTab status={status} tone={tone} text={text} tabId={tabId} onUnpair={unpair} />
              </div>
            </TabPanel>
          </main>
        </>
      )}
    </div>
  );
}
