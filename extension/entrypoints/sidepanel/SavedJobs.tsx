import { useCallback, useEffect, useState } from 'react';
import { send, type JobOut, type MatchSummary } from '../../src/api/protocol';
import { MatchPanel } from './MatchPanel';
import { CvPanel } from './CvPanel';
import { cvFileName } from './cv-format';

type Props = {
  /** Changes whenever a new analysis lands or a job is scored. */
  refreshKey: string;
  onScored: () => void;
};

/** Recently saved jobs with their score; open one to see the full match or to score it. */
export function SavedJobs({ refreshKey, onScored }: Props) {
  const [jobs, setJobs] = useState<JobOut[] | null>(null);
  const [scores, setScores] = useState<Record<number, MatchSummary>>({});
  const [open, setOpen] = useState<number | null>(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    const [list, matches] = await Promise.all([send({ type: 'jobs:list' }), send({ type: 'matches:list' })]);
    setJobs(list.ok ? list.jobs : null);
    setScores(matches.ok ? Object.fromEntries(matches.matches.map((m) => [m.job_id, m])) : {});
    setError(!list.ok ? list.message : !matches.ok ? matches.message : '');
  }, []);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  const remove = async (id: number) => {
    const res = await send({ type: 'jobs:delete', id });
    if (!res.ok) setError(res.message);
    else {
      if (open === id) setOpen(null);
      await load();
    }
  };

  if (!jobs) return error ? <p className="warn-box">{error}</p> : null;
  return (
    <section>
      <h2>Saved jobs ({jobs.length})</h2>
      {error && <p className="warn-box">{error}</p>}
      {jobs.length === 0 && <p className="hint">Nothing yet. Open a job page and click Analyze.</p>}
      <ul className="jobs">
        {jobs.map((j) => {
          const score = scores[j.id];
          return (
            <li key={j.id} className="job-row">
              <div className="job-line">
                {score ? (
                  <span
                    className={`score-badge small ${score.verdict}`}
                    title={score.stale ? 'Out of date: score again' : score.verdict}
                  >
                    {score.score}
                    {score.stale && '*'}
                  </span>
                ) : (
                  <span className="score-badge small none" title="Not scored yet">
                    –
                  </span>
                )}
                <button
                  className="link"
                  aria-expanded={open === j.id}
                  onClick={() => setOpen(open === j.id ? null : j.id)}
                >
                  <strong>{j.title}</strong>
                  <span className="hint">
                    {[j.company, j.site, new Date(j.updated_at).toLocaleDateString()].filter(Boolean).join(' · ')}
                  </span>
                </button>
                <button className="secondary" onClick={() => remove(j.id)} aria-label={`Delete ${j.title}`}>
                  ✕
                </button>
              </div>
              {open === j.id && (
                <>
                  <MatchPanel jobId={j.id} onScored={onScored} />
                  <CvPanel jobId={j.id} fileName={cvFileName(j)} />
                </>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
