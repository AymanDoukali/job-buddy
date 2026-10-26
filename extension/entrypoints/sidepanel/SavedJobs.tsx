import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { send, type JobOut, type MatchSummary } from '../../src/api/protocol';
import { Icon } from '../../src/ui/Icon';
import { Alert, Badge, Button, Empty, Spinner } from '../../src/ui/kit';
import { ScoreRing } from '../../src/ui/ScoreRing';
import { JobDetail } from './JobDetail';
import { postingUrl } from './format';
import { VERDICT_LABEL } from './match-format';

type Props = {
  /** Changes whenever a new analysis lands or a job is scored. */
  refreshKey: string;
  onScored: () => void;
  onCount: (n: number) => void;
  goToJob: () => void;
};

type Sort = 'date' | 'score';

const CONFIRM_MS = 3000;

/** Saved jobs with their score; open one to see the full match or to score it. */
export function SavedJobs({ refreshKey, onScored, onCount, goToJob }: Props) {
  const [jobs, setJobs] = useState<JobOut[] | null>(null);
  const [scores, setScores] = useState<Record<number, MatchSummary>>({});
  const [open, setOpen] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState<Sort>('date');
  const [armed, setArmed] = useState<number | null>(null); // job whose delete awaits a second click
  const armTimer = useRef<ReturnType<typeof setTimeout>>(undefined);

  const load = useCallback(async () => {
    const [list, matches] = await Promise.all([send({ type: 'jobs:list' }), send({ type: 'matches:list' })]);
    setJobs(list.ok ? list.jobs : null);
    onCount(list.ok ? list.jobs.length : 0);
    setScores(matches.ok ? Object.fromEntries(matches.matches.map((m) => [m.job_id, m])) : {});
    setError(!list.ok ? list.message : !matches.ok ? matches.message : '');
  }, [onCount]);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  useEffect(() => () => clearTimeout(armTimer.current), []);

  const remove = async (id: number) => {
    if (armed !== id) {
      setArmed(id);
      clearTimeout(armTimer.current);
      armTimer.current = setTimeout(() => setArmed(null), CONFIRM_MS);
      return;
    }
    setArmed(null);
    const res = await send({ type: 'jobs:delete', id });
    if (!res.ok) setError(res.message);
    else {
      if (open === id) setOpen(null);
      await load();
    }
  };

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = (jobs ?? []).filter(
      (j) => !q || [j.title, j.company, j.site, j.location].some((v) => v?.toLowerCase().includes(q)),
    );
    if (sort === 'score') {
      // unscored jobs go last, then the newest first
      return [...list].sort(
        (a, b) => (scores[b.id]?.score ?? -1) - (scores[a.id]?.score ?? -1) || b.updated_at.localeCompare(a.updated_at),
      );
    }
    return [...list].sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  }, [jobs, scores, query, sort]);

  if (!jobs) {
    return error ? (
      <Alert tone="error">{error}</Alert>
    ) : (
      <p className="row hint">
        <Spinner /> Loading saved jobs…
      </p>
    );
  }

  if (jobs.length === 0) {
    return (
      <div className="stack">
        {error && <Alert tone="error">{error}</Alert>}
        <Empty icon="bookmark" title="Nothing saved yet">
          Open a job posting and click Analyze this page: it lands here with its score.
        </Empty>
        <Button variant="secondary" block icon="briefcase" onClick={goToJob}>
          Go analyze a job
        </Button>
      </div>
    );
  }

  return (
    <div className="stack">
      {error && <Alert tone="error">{error}</Alert>}
      <div className="row toolbar">
        <label className="search grow">
          <Icon name="search" size={15} />
          <input
            type="search"
            placeholder="Search title, company, site…"
            aria-label="Search saved jobs"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <select
          className="sort"
          aria-label="Sort saved jobs"
          value={sort}
          onChange={(e) => setSort(e.target.value as Sort)}
        >
          <option value="date">Newest</option>
          <option value="score">Best score</option>
        </select>
      </div>
      <p className="hint">
        {shown.length === jobs.length ? `${jobs.length} saved job${jobs.length === 1 ? '' : 's'}` : `${shown.length} of ${jobs.length}`}
      </p>

      {shown.length === 0 && <Empty icon="search" title="No match for that search" />}

      <ul className="stack-sm">
        {shown.map((j) => {
          const score = scores[j.id];
          const isOpen = open === j.id;
          return (
            <li key={j.id} className={`card saved-row${isOpen ? ' open' : ''}`}>
              <div className="job-line">
                <ScoreRing
                  size="sm"
                  score={score ? score.score : null}
                  verdict={score ? score.verdict : 'none'}
                  mark={score?.stale ? '*' : undefined}
                  label={score ? `${VERDICT_LABEL[score.verdict]}${score.stale ? ' (out of date: score again)' : ''}` : 'Not scored yet'}
                />
                <button className="link" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : j.id)}>
                  <strong className="truncate">{j.title}</strong>
                  <span className="hint truncate">
                    {[j.company, j.site, new Date(j.updated_at).toLocaleDateString()].filter(Boolean).join(' · ')}
                  </span>
                </button>
                {postingUrl(j) && (
                  <a
                    className="btn btn-ghost btn-sm btn-icon"
                    href={postingUrl(j)!}
                    target="_blank"
                    rel="noreferrer noopener"
                    aria-label={`Open the posting of ${j.title}`}
                    title="Open the original posting"
                  >
                    <Icon name="external" size={14} />
                  </a>
                )}
                <Button
                  variant="danger"
                  size="sm"
                  iconOnly={armed !== j.id}
                  icon="trash"
                  label={`Delete ${j.title}`}
                  className={armed === j.id ? 'armed' : ''}
                  onClick={() => remove(j.id)}
                >
                  {armed === j.id ? 'Delete?' : null}
                </Button>
              </div>
              {score?.stale && !isOpen && <Badge tone="warn">Score out of date</Badge>}
              {isOpen && (
                <div className="saved-detail">
                  <JobDetail job={j} onScored={onScored} />
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
