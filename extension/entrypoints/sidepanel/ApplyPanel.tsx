import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { send, type JobOut, type Proposal } from '../../src/api/protocol';
import { autofillItem } from '../../src/api/storage';
import type { FillResult } from '../../src/apply/fill';
import { formatScans } from '../../src/apply/format';
import {
  buildItems,
  countWillFill,
  hasAnswer,
  initialEdits,
  isConsent,
  rowsOf,
  summarize,
  writable,
  type Edit,
  type Row,
} from '../../src/apply/model';
import { toFormFields } from '../../src/apply/page';
import { SITE_LABELS, withSite } from '../../src/apply/settings';
import type { FrameScan } from '../../src/apply/types';
import type { Site } from '../../src/extractors/types';
import { Alert, Badge, Button, Empty } from '../../src/ui/kit';
import { safeHref } from './format';
import { useActiveTab } from './useActiveTab';

type View =
  | { kind: 'idle' }
  | { kind: 'busy' }
  | { kind: 'off'; site: Site; message: string }
  | { kind: 'error'; message: string }
  | { kind: 'scanned'; frames: FrameScan[]; rows: Row[]; planError: string };

const SKIP_TEXT: Record<string, string> = {
  password: 'password',
  otp: 'one-time code',
  payment: 'payment',
  'identity-number': 'ID number',
  captcha: 'captcha',
  disabled: 'disabled',
  readonly: 'read-only',
};

const OUTCOME: Record<string, { tone: 'ok' | 'warn' | 'bad' | 'neutral'; text: string }> = {
  filled: { tone: 'ok', text: 'filled' },
  unchanged: { tone: 'neutral', text: 'left as it was' },
  failed: { tone: 'bad', text: 'not set' },
  missing: { tone: 'bad', text: 'not found' },
  refused: { tone: 'bad', text: 'not allowed' },
  unsupported: { tone: 'neutral', text: 'do it yourself' },
};

function StatusBadges({ proposal }: { proposal?: Proposal }) {
  if (!proposal) return null;
  if (proposal.skip) return <Badge tone="bad">never filled: {SKIP_TEXT[proposal.skip] ?? proposal.skip}</Badge>;
  switch (proposal.status) {
    case 'ready':
      return <Badge tone="ok">from your profile</Badge>;
    case 'review':
      return <Badge tone="warn">check this</Badge>;
    case 'user_only':
      return <Badge tone="warn">you tick it</Badge>;
    case 'unsupported':
      return <Badge>do it yourself</Badge>;
    case 'needs_input':
      return <Badge tone={proposal.sensitive ? 'warn' : 'neutral'}>{proposal.sensitive ? 'you decide' : 'your input'}</Badge>;
    default:
      return null;
  }
}

function Control({ row, edit, set }: { row: Row; edit: Edit; set: (patch: Partial<Edit>) => void }) {
  const f = row.field;
  const label = f.label || 'field';
  if (isConsent(row) || f.kind === 'checkbox') {
    return (
      <label className="check">
        <input type="checkbox" checked={edit.checked} onChange={(e) => set({ checked: e.target.checked, accepted: e.target.checked })} />
        Tick this box for me
      </label>
    );
  }
  if (f.kind === 'checkbox-group') {
    return (
      <div className="check-group">
        {f.options.map((o) => (
          <label key={o.label} className="check">
            <input
              type="checkbox"
              checked={edit.values.includes(o.label)}
              onChange={(e) => {
                const values = e.target.checked ? [...edit.values, o.label] : edit.values.filter((v) => v !== o.label);
                set({ values, accepted: values.length > 0 });
              }}
            />
            {o.label}
          </label>
        ))}
      </div>
    );
  }
  if ((f.kind === 'select' || f.kind === 'radio' || f.kind === 'combobox') && f.options.length > 0) {
    return (
      <select aria-label={label} value={edit.value} onChange={(e) => set({ value: e.target.value, accepted: e.target.value !== '' })}>
        <option value="">Choose…</option>
        {f.options.map((o) => (
          <option key={o.label} value={o.label}>
            {o.label}
          </option>
        ))}
      </select>
    );
  }
  if (f.kind === 'textarea') {
    return (
      <textarea aria-label={label} rows={3} value={edit.value} onChange={(e) => set({ value: e.target.value, accepted: e.target.value.trim() !== '' })} />
    );
  }
  return (
    <input
      aria-label={label}
      type={f.kind === 'number' ? 'number' : 'text'}
      value={edit.value}
      onChange={(e) => set({ value: e.target.value, accepted: e.target.value.trim() !== '' })}
    />
  );
}

function FieldRow({
  row,
  edit,
  outcome,
  set,
  onHover,
}: {
  row: Row;
  edit: Edit;
  outcome?: FillResult;
  set: (patch: Partial<Edit>) => void;
  onHover: (frameId: number, id: string | null) => void;
}) {
  const { field, proposal } = row;
  const can = writable(row);
  const consent = isConsent(row) || field.kind === 'checkbox';
  const note = [proposal?.note, proposal?.source && proposal.status !== 'skipped' ? `from ${proposal.source}` : ''].filter(Boolean).join(' · ');
  const out = outcome ? OUTCOME[outcome.status] : undefined;

  return (
    <li
      className={`field-row${can ? '' : ' skipped'}`}
      onMouseEnter={() => onHover(row.frameId, field.id)}
      onMouseLeave={() => onHover(row.frameId, null)}
    >
      <div className="field-head">
        {can && !consent ? (
          <input
            type="checkbox"
            className="accept"
            aria-label={`Fill “${field.label}”`}
            checked={edit.accepted}
            disabled={!hasAnswer(row, { ...edit, accepted: true })}
            onChange={(e) => set({ accepted: e.target.checked })}
          />
        ) : (
          <span className="accept" />
        )}
        <div className="field-label grow">
          <strong>{field.label || <span className="muted">(no label found)</span>}</strong>
          {field.required && (
            <span className="req" title="Required">
              {' '}
              *
            </span>
          )}
        </div>
      </div>
      <div className="row field-meta">
        <StatusBadges proposal={proposal} />
        {field.has_value && <Badge>already filled</Badge>}
        {out && <Badge tone={out.tone}>{out.text}</Badge>}
      </div>
      {can && <Control row={row} edit={edit} set={set} />}
      {(note || outcome?.detail) && <p className="hint field-note">{[outcome?.detail, note].filter(Boolean).join(' · ')}</p>}
    </li>
  );
}

/**
 * Step 7b: read the form, propose a value for each field from the profile, let the user review and edit
 * them, then write the accepted ones into the page. Nothing is submitted: the user presses the site's
 * own button.
 */
export function ApplyPanel({ job }: { job: JobOut }) {
  const tabId = useActiveTab();
  const [view, setView] = useState<View>({ kind: 'idle' });
  const [edits, setEdits] = useState<Record<string, Edit>>({});
  const [outcomes, setOutcomes] = useState<Record<string, FillResult>>({});
  const [filling, setFilling] = useState(false);
  const [message, setMessage] = useState('');
  const [filledFrames, setFilledFrames] = useState<number[]>([]);

  const hover = useCallback(
    (frameId: number, id: string | null) => {
      if (tabId != null) send({ type: 'apply:highlight', tabId, frameId, id });
    },
    [tabId],
  );

  // A different tab or job is a different form.
  useEffect(() => {
    setView({ kind: 'idle' });
    setEdits({});
    setOutcomes({});
    setMessage('');
    setFilledFrames([]);
  }, [tabId, job.id]);
  useEffect(() => () => hover(0, null), [hover]);

  const scan = async () => {
    if (tabId == null) return;
    setView({ kind: 'busy' });
    setOutcomes({});
    setMessage('');
    setFilledFrames([]);
    const res = await send({ type: 'apply:scan', tabId });
    if (!res.ok) {
      setView(res.code === 'off' && res.site ? { kind: 'off', site: res.site, message: res.message } : { kind: 'error', message: res.message });
      return;
    }
    const withFields = res.frames.some((f) => f.scan.fields.length > 0);
    const plan = withFields ? await send({ type: 'apply:plan', jobId: job.id, fields: toFormFields(res.frames) }) : null;
    const rows = rowsOf(res.frames, plan?.ok ? plan.proposals : []);
    setEdits(initialEdits(rows));
    setView({ kind: 'scanned', frames: res.frames, rows, planError: plan && !plan.ok ? plan.message : '' });
  };

  const turnOn = async (site: Site) => {
    await autofillItem.setValue(withSite(await autofillItem.getValue(), site, true));
    await scan();
  };

  const patch = (key: string, p: Partial<Edit>) => setEdits((e) => ({ ...e, [key]: { ...e[key]!, ...p } }));

  const rows = view.kind === 'scanned' ? view.rows : [];
  const toFill = useMemo(() => countWillFill(rows, edits), [rows, edits]);

  const fill = async () => {
    if (tabId == null || view.kind !== 'scanned') return;
    setFilling(true);
    setMessage('');
    const all: FillResult[] = [];
    const next: Record<string, FillResult> = {};
    const frames: number[] = [];
    let failure = '';
    for (const [frameId, items] of buildItems(view.rows, edits)) {
      const res = await send({ type: 'apply:fill', tabId, frameId, items });
      if (!res.ok) {
        failure = res.message;
        continue;
      }
      frames.push(frameId);
      for (const r of res.results) {
        all.push(r);
        next[`${frameId}:${r.id}`] = r;
      }
    }
    setOutcomes(next);
    setFilledFrames(frames);
    setMessage(failure || `${summarize(all)}. Check the form, then press the site's own button to send it.`);
    setFilling(false);
  };

  const undo = async () => {
    if (tabId == null) return;
    let restored = 0;
    for (const frameId of filledFrames) {
      const res = await send({ type: 'apply:undo', tabId, frameId });
      if (res.ok) restored += res.restored;
    }
    setOutcomes({});
    setFilledFrames([]);
    setMessage(`Put back ${restored} field${restored === 1 ? '' : 's'} as they were.`);
  };

  const copy = async (frames: FrameScan[]) => {
    try {
      await navigator.clipboard.writeText(formatScans(frames));
    } catch {
      /* the Debug section in Settings offers a text box as a fallback */
    }
  };

  return (
    <div className="stack-sm">
      <p className="hint">
        Open the application form in this tab, click the Job Buddy toolbar icon on it, then scan. Job Buddy proposes values from your
        profile; you review them, then it fills the page. It never sends the form.
      </p>
      <div className="row">
        <Button variant="primary" icon="search" onClick={scan} busy={view.kind === 'busy'} disabled={tabId == null}>
          {view.kind === 'scanned' ? 'Scan again' : 'Scan this form'}
        </Button>
        {view.kind === 'scanned' && rows.length > 0 && (
          <Button size="sm" icon="copy" onClick={() => copy(view.frames)}>
            Copy structure
          </Button>
        )}
      </div>

      {view.kind === 'off' && (
        <Alert tone="info">
          {view.message} Job Buddy stays read-only there unless you allow it.
          <div className="row" style={{ marginTop: 8 }}>
            <Button size="sm" onClick={() => turnOn(view.site)}>
              Turn on for {SITE_LABELS[view.site]}
            </Button>
          </div>
        </Alert>
      )}
      {view.kind === 'error' && <Alert tone="warn">{view.message}</Alert>}
      {view.kind === 'scanned' && (
        <Result view={view} jobApplyUrl={job.apply_url}>
          {rows.length > 0 && (
            <>
              <ul className="field-list">
                {rows.map((row, i) => (
                  <SectionHeading key={row.key} heading={row.field.section !== rows[i - 1]?.field.section ? row.field.section : ''}>
                    <FieldRow
                      row={row}
                      edit={edits[row.key] ?? { accepted: false, value: '', values: [], checked: false }}
                      outcome={outcomes[row.key]}
                      set={(p) => patch(row.key, p)}
                      onHover={hover}
                    />
                  </SectionHeading>
                ))}
              </ul>
              <div className="action-bar">
                <Button variant="primary" icon="check" onClick={fill} busy={filling} disabled={toFill === 0} className="grow">
                  Fill {toFill} field{toFill === 1 ? '' : 's'}
                </Button>
                {filledFrames.length > 0 && (
                  <Button icon="refresh" onClick={undo}>
                    Undo
                  </Button>
                )}
              </div>
              {message && (
                <p className="hint" role="status">
                  {message}
                </p>
              )}
            </>
          )}
        </Result>
      )}
    </div>
  );
}

function Result({
  view,
  jobApplyUrl,
  children,
}: {
  view: Extract<View, { kind: 'scanned' }>;
  jobApplyUrl: string | null | undefined;
  children: ReactNode;
}) {
  const top = view.frames.find((f) => f.frameId === 0)?.scan;
  const total = view.rows.length;
  const skipped = view.rows.filter((r) => !writable(r)).length;
  const signals = top?.signals;
  const apply = safeHref(jobApplyUrl);

  return (
    <div className="stack-sm">
      {signals?.embedded.map((e) => {
        const href = safeHref(e.src);
        return (
          <Alert key={e.src} tone="info">
            This page embeds an application form from <strong>{e.host}</strong>, which Job Buddy cannot read from here.
            {href && (
              <>
                {' '}
                <a href={href} target="_blank" rel="noreferrer noopener">
                  Open the form in its own tab
                </a>
                , click the toolbar icon there, and scan again.
              </>
            )}
          </Alert>
        );
      })}
      {signals?.captcha && (
        <Alert tone="info">A captcha is on this page. You will have to solve it yourself: Job Buddy never touches it.</Alert>
      )}
      {signals?.tracksTyping && (
        <Alert tone="warn">
          This form records typing, pasting and mouse movement. Fields filled by Job Buddy will show no typing, and the site may
          treat the application differently. Job Buddy does not imitate typing.
        </Alert>
      )}
      {view.planError && <Alert tone="warn">Fields were read but no values could be proposed: {view.planError}</Alert>}

      {total === 0 ? (
        <Empty icon="clipboard" title="No application form found on this page">
          {signals?.embedded.length ? (
            'The form is embedded from another site (see above).'
          ) : (
            <>
              Open the form itself (the page with the fields to fill), click the toolbar icon, and scan again.
              {apply && (
                <>
                  {' '}
                  This job's apply link:{' '}
                  <a href={apply} target="_blank" rel="noreferrer noopener">
                    open it
                  </a>
                  .
                </>
              )}
            </>
          )}
        </Empty>
      ) : (
        <p className="hint">
          {total} field{total === 1 ? '' : 's'} found, {skipped} Job Buddy will not fill
          {signals && signals.otherForms > 0 ? `; ${signals.otherForms} other form(s) on the page ignored` : ''}. Ticked rows are
          filled; edit any value first. Hover a row to see its field in the page.
        </p>
      )}
      {children}
    </div>
  );
}

function SectionHeading({ heading, children }: { heading: string; children: ReactNode }) {
  return (
    <>
      {heading && <li className="field-section">{heading}</li>}
      {children}
    </>
  );
}
