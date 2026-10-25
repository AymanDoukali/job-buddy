import { useCallback, useEffect, useState } from 'react';
import { send, type JobOut } from '../../src/api/protocol';

/** Recently saved jobs; `refreshKey` changes whenever a new analysis lands. */
export function SavedJobs({ refreshKey }: { refreshKey: number }) {
  const [jobs, setJobs] = useState<JobOut[] | null>(null);

  const load = useCallback(async () => {
    const res = await send({ type: 'jobs:list' });
    setJobs(res.ok ? res.jobs : null);
  }, []);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  const remove = async (id: number) => {
    await send({ type: 'jobs:delete', id });
    await load();
  };

  if (!jobs) return null;
  return (
    <section>
      <h2>Saved jobs ({jobs.length})</h2>
      {jobs.length === 0 && <p className="hint">Nothing yet. Open a job page and click Analyze.</p>}
      <ul className="jobs">
        {jobs.map((j) => (
          <li key={j.id}>
            <div>
              <strong>{j.title}</strong>
              <div className="hint">
                {[j.company, j.site, new Date(j.updated_at).toLocaleDateString()].filter(Boolean).join(' · ')}
              </div>
            </div>
            <button className="secondary" onClick={() => remove(j.id)} aria-label={`Delete ${j.title}`}>
              ✕
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
