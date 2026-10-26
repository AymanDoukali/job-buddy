import type { JobOut } from '../../src/api/protocol';
import { Badge } from '../../src/ui/kit';
import { JobDetail } from './JobDetail';

export function JobCard({ job, created, onScored }: { job: JobOut; created: boolean; onScored?: () => void }) {
  return (
    <article className="card job-card">
      <header className="stack-sm">
        <div className="row">
          <Badge tone="ok">{created ? '✓ Saved' : '✓ Already saved, updated'}</Badge>
          {job.site && <Badge>{job.site}</Badge>}
        </div>
        <h2>{job.title}</h2>
        {(job.company || job.location) && (
          <p className="hint">{[job.company, job.location].filter(Boolean).join(' · ')}</p>
        )}
      </header>
      <JobDetail job={job} onScored={onScored} />
    </article>
  );
}
