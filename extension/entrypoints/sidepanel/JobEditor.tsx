import { useState } from 'react';
import { send, type JobOut } from '../../src/api/protocol';
import { PERIOD_OPTIONS, REMOTE_OPTIONS, fromForm, sameForm, toForm, type JobForm } from '../../src/jobs/edit';
import { Alert, Button } from '../../src/ui/kit';

type Props = {
  job: JobOut;
  onSaved: (job: JobOut) => void;
  onCancel: () => void;
};

function Text({
  label,
  value,
  onChange,
  placeholder,
  wide,
  inputMode,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  wide?: boolean;
  inputMode?: 'decimal';
}) {
  return (
    <label className={wide ? 'field wide' : 'field'}>
      <span>{label}</span>
      <input value={value} placeholder={placeholder} inputMode={inputMode} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

/** Correct a wrong extraction: every field the extractors fill, plus the description. */
export function JobEditor({ job, onSaved, onCancel }: Props) {
  const initial = toForm(job);
  const [form, setForm] = useState<JobForm>(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const set = <K extends keyof JobForm>(key: K, value: JobForm[K]) => setForm((f) => ({ ...f, [key]: value }));
  const changed = !sameForm(form, initial);

  const save = async () => {
    const parsed = fromForm(form);
    if (!parsed.ok) return setError(parsed.error);
    setBusy(true);
    setError('');
    const res = await send({ type: 'jobs:update', id: job.id, job: parsed.update });
    setBusy(false);
    if (res.ok) onSaved(res.job);
    else setError(res.message);
  };

  return (
    <form
      className="stack-sm job-editor"
      onSubmit={(e) => {
        e.preventDefault();
        save();
      }}
    >
      <Text wide label="Title" value={form.title} onChange={(v) => set('title', v)} />
      <Text label="Company" value={form.company} onChange={(v) => set('company', v)} />
      <Text label="Location" value={form.location} onChange={(v) => set('location', v)} />
      <div className="two">
        <label className="field">
          <span>Work mode</span>
          <select value={form.remote_mode} onChange={(e) => set('remote_mode', e.target.value as JobForm['remote_mode'])}>
            {REMOTE_OPTIONS.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <Text label="Contract" placeholder="CDI, CDD, stage…" value={form.employment_type} onChange={(v) => set('employment_type', v)} />
      </div>
      <div className="salary-row">
        <Text label="Salary min" inputMode="decimal" value={form.salary_min} onChange={(v) => set('salary_min', v)} />
        <Text label="Salary max" inputMode="decimal" value={form.salary_max} onChange={(v) => set('salary_max', v)} />
        <Text label="Currency" placeholder="EUR" value={form.salary_currency} onChange={(v) => set('salary_currency', v)} />
        <label className="field">
          <span>Per</span>
          <select value={form.salary_period} onChange={(e) => set('salary_period', e.target.value as JobForm['salary_period'])}>
            {PERIOD_OPTIONS.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="two">
        <Text label="Posted" placeholder="YYYY-MM-DD" value={form.posted_at} onChange={(v) => set('posted_at', v)} />
        <Text label="Language" placeholder="fr, en" value={form.language} onChange={(v) => set('language', v)} />
      </div>
      <Text wide label="Apply link" value={form.apply_url} onChange={(v) => set('apply_url', v)} />
      <label className="field wide">
        <span>Description</span>
        <textarea rows={14} value={form.description_text} onChange={(e) => set('description_text', e.target.value)} />
      </label>

      <Alert tone="info">
        Saving makes this job&apos;s score and tailored CV out of date: score and tailor again afterwards. Analysing the
        same page again will not overwrite your corrections.
      </Alert>
      {error && <Alert tone="error">{error}</Alert>}
      <div className="row">
        <Button type="submit" variant="primary" busy={busy} disabled={!changed} className="grow">
          Save changes
        </Button>
        <Button disabled={busy} onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
