import type { Analysis } from '../../src/api/protocol';
import { Alert, Button, Empty } from '../../src/ui/kit';
import { JobCard } from './JobCard';

type Props = {
  tabId: number | null;
  /** The analysis of the tab in front of the user, if any. */
  analysis: Analysis | null;
  busy: boolean;
  onAnalyze: () => void;
  onScored: () => void;
};

function Result({ analysis, onScored }: { analysis: Analysis; onScored: () => void }) {
  switch (analysis.state) {
    case 'saved':
      return <JobCard job={analysis.job} created={analysis.created} onScored={onScored} />;
    case 'no-job':
      return (
        <Alert tone="warn">
          {analysis.reason === 'multiple'
            ? 'This page lists several jobs. Open one job posting on its own page, then analyze again.'
            : analysis.reason === 'select-job'
              ? 'No job is open. Click a job in the list so its details show on the right, then analyze again.'
              : 'No job posting found on this page.'}
        </Alert>
      );
    case 'error':
      return <Alert tone="error">{analysis.message}</Alert>;
  }
}

export function JobTab({ tabId, analysis, busy, onAnalyze, onScored }: Props) {
  return (
    <div className="stack" aria-live="polite">
      <div className="card analyze">
        <Button variant="primary" size="lg" block icon="search" busy={busy} disabled={tabId == null} onClick={onAnalyze}>
          {busy ? 'Analyzing…' : 'Analyze this page'}
        </Button>
        <p className="hint">Reads only the page in front of you, on your click, and saves it to your local server.</p>
      </div>
      {analysis ? (
        <Result analysis={analysis} onScored={onScored} />
      ) : (
        <Empty icon="briefcase" title="No job analyzed yet">
          Open a job posting in this tab, then click Analyze. You can then score it against your profile and tailor your CV.
        </Empty>
      )}
    </div>
  );
}
