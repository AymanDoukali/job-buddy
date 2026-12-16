import { useEffect, useState } from 'react';
import type { JobOut } from '../../src/api/protocol';
import { Icon } from '../../src/ui/Icon';
import { Alert, Badge, Button, Collapsible } from '../../src/ui/kit';
import { TabPanel, Tabs, type TabItem } from '../../src/ui/Tabs';
import { formatSalary, postingUrl, safeHref, shortUrl } from './format';
import { MatchPanel } from './MatchPanel';
import { ApplyPanel } from './ApplyPanel';
import { CvPanel } from './CvPanel';
import { TailorPanel } from './TailorPanel';
import { legacyCvItem } from '../../src/api/storage';
import { cvFileName } from './cv-format';
import { JobEditor } from './JobEditor';
import { LetterPanel } from './LetterPanel';

type Section = 'overview' | 'match' | 'cv' | 'letter' | 'apply';

const SECTIONS: TabItem<Section>[] = [
  { id: 'overview', label: 'Overview', icon: 'file' },
  { id: 'match', label: 'Match', icon: 'target' },
  { id: 'cv', label: 'CV', icon: 'scissors' },
  { id: 'letter', label: 'Letter', icon: 'mail' },
  { id: 'apply', label: 'Apply', icon: 'clipboard' },
];

let nextId = 0;

/** One job, split into Overview / Match / CV / Letter / Apply. Sections mount on first visit and then stay, so work in progress survives. */
export function JobDetail({ job, onScored }: { job: JobOut; onScored?: () => void }) {
  const [section, setSection] = useState<Section>('overview');
  const [editing, setEditing] = useState(false);
  const [visited, setVisited] = useState<Set<Section>>(new Set(['overview']));
  const [prefix] = useState(() => `job${job.id}-${nextId++}`);
  const [legacyCv, setLegacyCv] = useState(false);

  useEffect(() => {
    legacyCvItem.getValue().then(setLegacyCv);
    return legacyCvItem.watch((v) => setLegacyCv(!!v));
  }, []);

  const choose = (s: Section) => {
    setSection(s);
    setVisited((v) => (v.has(s) ? v : new Set(v).add(s)));
  };

  const facts: [string, string | null | undefined, boolean][] = [
    // [label, value, show "Not found" when empty]: a gap here is often what is wrong with the extraction
    ['Company', job.company, true],
    ['Location', job.location, true],
    ['Work mode', job.remote_mode, true],
    ['Contract', job.employment_type, true],
    ['Salary', formatSalary(job), true],
    ['Posted', job.posted_at?.slice(0, 10), false],
    ['Source', job.site, false],
  ];

  const posting = postingUrl(job);
  const apply = safeHref(job.apply_url);
  const links: [string, string][] = [];
  if (posting) links.push(['Original posting', posting]);
  if (apply && apply !== posting) links.push(['Apply link', apply]);

  const saved = () => {
    setEditing(false);
    onScored?.(); // this job's score is now out of date and the lists reload
  };

  return (
    <div className="stack-sm">
      {job.confidence === 'low' && !editing && (
        <Alert tone="warn">
          Low confidence ({job.extractor}): this page has no structured job data. Please check the fields below, and
          correct them with Edit if needed.
        </Alert>
      )}
      <Tabs items={SECTIONS} value={section} onChange={choose} variant="segmented" label="Job sections" idPrefix={prefix} />
      <TabPanel idPrefix={prefix} active={section}>
        <div hidden={section !== 'overview'} className="stack-sm">
          {editing ? (
            <JobEditor job={job} onSaved={saved} onCancel={() => setEditing(false)} />
          ) : (
            <>
              <div className="row">
                {job.user_edited && <Badge tone="accent">Edited by you</Badge>}
                <span className="grow" />
                <Button size="sm" icon="pencil" onClick={() => setEditing(true)}>
                  Edit
                </Button>
              </div>
              <dl className="facts">
                {facts
                  .filter(([, v, always]) => v || always)
                  .map(([k, v]) => (
                    <div key={k}>
                      <dt>{k}</dt>
                      <dd className={v ? '' : 'muted'}>{v || 'Not found'}</dd>
                    </div>
                  ))}
              </dl>
              {links.length > 0 && (
                <ul className="links">
                  {links.map(([label, href]) => (
                    <li key={label}>
                      <a href={href} target="_blank" rel="noreferrer noopener" title={href}>
                        <Icon name="external" size={14} />
                        <span>{label}</span>
                        <span className="hint truncate">{shortUrl(href)}</span>
                      </a>
                    </li>
                  ))}
                </ul>
              )}
              <Collapsible title="Description" badge={<span className="hint">{job.description_text.length.toLocaleString()} chars</span>}>
                <pre className="description">{job.description_text}</pre>
              </Collapsible>
              <p className="hint">
                {job.user_edited ? (
                  <>
                    Extracted with <code>{job.extractor}</code>, then corrected by you.
                  </>
                ) : (
                  <>
                    Extracted with <code>{job.extractor}</code>
                  </>
                )}
              </p>
            </>
          )}
        </div>
        {visited.has('match') && (
          <div hidden={section !== 'match'}>
            <MatchPanel key={job.updated_at} jobId={job.id} onScored={onScored} />
          </div>
        )}
        {visited.has('cv') && (
          <div hidden={section !== 'cv'}>
            {legacyCv ? (
              <CvPanel key={job.updated_at} jobId={job.id} fileName={cvFileName(job)} />
            ) : (
              <TailorPanel key={job.updated_at} jobId={job.id} fileName={cvFileName(job)} />
            )}
          </div>
        )}
        {visited.has('letter') && (
          <div hidden={section !== 'letter'}>
            <LetterPanel key={job.updated_at} jobId={job.id} />
          </div>
        )}
        {visited.has('apply') && (
          <div hidden={section !== 'apply'}>
            <ApplyPanel job={job} />
          </div>
        )}
      </TabPanel>
    </div>
  );
}
