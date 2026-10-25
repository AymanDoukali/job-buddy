import type { JobOut } from '../../src/api/protocol';
import { formatSalary } from './format';
import { MatchPanel } from './MatchPanel';
import { CvPanel } from './CvPanel';
import { cvFileName } from './cv-format';

export function JobCard({ job, created, onScored }: { job: JobOut; created: boolean; onScored?: () => void }) {
  const salary = formatSalary(job);
  const rows: [string, string | null | undefined][] = [
    ['Company', job.company],
    ['Location', job.location],
    ['Remote', job.remote_mode],
    ['Contract', job.employment_type],
    ['Salary', salary],
    ['Posted', job.posted_at?.slice(0, 10)],
    ['Site', job.site],
  ];

  return (
    <article className="card">
      <p className="saved">{created ? 'Saved ✓' : 'Already saved — updated ✓'}</p>
      <h2>{job.title}</h2>
      {job.confidence === 'low' && (
        <p className="warn-box">
          Low confidence ({job.extractor}): this page has no structured job data. Please check the
          fields below.
        </p>
      )}
      <dl>
        {rows
          .filter(([, v]) => v)
          .map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
      </dl>
      <MatchPanel jobId={job.id} onScored={onScored} />
      <CvPanel jobId={job.id} fileName={cvFileName(job)} />
      <details>
        <summary>Description ({job.description_text.length.toLocaleString()} chars)</summary>
        <pre>{job.description_text}</pre>
      </details>
      <p className="hint">
        Extracted with <code>{job.extractor}</code>
      </p>
    </article>
  );
}
