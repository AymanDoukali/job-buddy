import { useEffect, useMemo, useRef, useState } from 'react';
import { send } from '../../src/api/protocol';
import {
  csvToList,
  linesToList,
  listToCsv,
  listToLines,
  newId,
  normalizeProfile,
  type Profile,
} from '../../src/profile/model';
import { Area, EndMonth, Field, ListSection } from './fields';

const MODES = ['onsite', 'hybrid', 'remote'] as const;
const MODE_LABEL = { onsite: 'On site', hybrid: 'Hybrid', remote: 'Remote' };

export function App() {
  const [draft, setDraft] = useState<Profile | null>(null);
  const [saved, setSaved] = useState('');
  const [version, setVersion] = useState(0);
  const [msg, setMsg] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);

  useEffect(() => {
    send({ type: 'profile:get' }).then((res) => {
      if (!res.ok) return setMsg({ tone: 'bad', text: res.message });
      const p = normalizeProfile(res.data.profile);
      setDraft(p);
      setSaved(JSON.stringify(p));
      setVersion(res.data.version);
    });
  }, []);

  const dirty = useMemo(() => draft != null && JSON.stringify(draft) !== saved, [draft, saved]);

  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => dirty && e.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  if (!draft) {
    return (
      <main>
        <h1>Profile</h1>
        {msg ? <p className="msg bad">{msg.text}</p> : <p>Loading…</p>}
      </main>
    );
  }
  const set = (patch: Partial<Profile>) => setDraft({ ...draft, ...patch });
  const ident = draft.identity;
  const prefs = draft.preferences;

  const save = async () => {
    setBusy(true);
    const res = await send({ type: 'profile:save', profile: normalizeProfile(draft) });
    setBusy(false);
    if (!res.ok) return setMsg({ tone: 'bad', text: res.message });
    const p = normalizeProfile(res.data.profile);
    setDraft(p);
    setSaved(JSON.stringify(p));
    setVersion(res.data.version);
    setMsg({ tone: 'ok', text: `Saved (version ${res.data.version}).` });
  };

  const exportJson = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(draft, null, 2)], { type: 'application/json' }));
    const a = Object.assign(document.createElement('a'), { href: url, download: 'job-buddy-profile.json' });
    a.click();
    URL.revokeObjectURL(url);
  };

  const importJson = async (f: File | undefined) => {
    if (!f) return;
    try {
      setDraft(normalizeProfile(JSON.parse(await f.text())));
      setMsg({ tone: 'ok', text: 'Imported. Review the fields, then Save.' });
    } catch (e) {
      setMsg({ tone: 'bad', text: `Could not import: ${e instanceof Error ? e.message : 'invalid JSON'}` });
    }
    if (file.current) file.current.value = '';
  };

  return (
    <main>
      <header className="bar">
        <h1>
          Profile <span className="ver">{version ? `version ${version}` : 'not saved yet'}</span>
        </h1>
        <div className="bar-actions">
          {dirty && <span className="dirty">Unsaved changes</span>}
          <button type="button" onClick={() => file.current?.click()}>Import JSON</button>
          <button type="button" onClick={exportJson}>Export JSON</button>
          <button type="button" className="primary" onClick={save} disabled={busy || !dirty}>
            {busy ? 'Saving…' : 'Save'}
          </button>
          <input ref={file} type="file" accept="application/json,.json" hidden onChange={(e) => importJson(e.target.files?.[0])} />
        </div>
      </header>
      {msg && <p className={`msg ${msg.tone}`} role="status">{msg.text}</p>}
      <p className="hint">
        This is your single source of truth: job matching and CV tailoring only ever use what is here. Tailored CVs
        can reorder and reword it, never add to it.
      </p>

      <details open className="section">
        <summary>Identity</summary>
        <div className="grid">
          <Field label="Full name" value={ident.full_name} onChange={(v) => set({ identity: { ...ident, full_name: v } })} />
          <Field label="Email" type="email" value={ident.email} onChange={(v) => set({ identity: { ...ident, email: v } })} />
          <Field label="Phone" value={ident.phone} onChange={(v) => set({ identity: { ...ident, phone: v } })} />
          <Field label="Location" value={ident.location} onChange={(v) => set({ identity: { ...ident, location: v } })} />
        </div>
        <ListSection
          title="Links"
          items={ident.links}
          onChange={(links) => set({ identity: { ...ident, links } })}
          make={() => ({ label: '', url: '' })}
          label={(l) => l.label}
          render={(l, up) => (
            <>
              <Field label="Label" value={l.label} placeholder="LinkedIn, GitHub, site…" onChange={(v) => up({ label: v })} />
              <Field label="URL" type="url" value={l.url} onChange={(v) => up({ url: v })} />
            </>
          )}
        />
        <Area label="Summary" value={draft.summary} onChange={(v) => set({ summary: v })} rows={4} />
      </details>

      <ListSection
        title="Experience"
        hint="Most recent first. One bullet per line."
        items={draft.experiences}
        onChange={(experiences) => set({ experiences })}
        make={() => ({ id: newId(), company: '', title: '', location: '', start: null, end: null, bullets: [], skills: [] })}
        label={(e) => [e.title, e.company].filter(Boolean).join(' · ')}
        render={(e, up) => (
          <>
            <Field label="Title" value={e.title} onChange={(v) => up({ title: v })} />
            <Field label="Company" value={e.company} onChange={(v) => up({ company: v })} />
            <Field label="Location" value={e.location} onChange={(v) => up({ location: v })} />
            <Field label="Start" type="month" value={e.start ?? ''} onChange={(v) => up({ start: v || null })} />
            <EndMonth value={e.end} onChange={(v) => up({ end: v })} />
            <Area label="Bullets" hint="one per line" value={listToLines(e.bullets)} onChange={(v) => up({ bullets: linesToList(v) })} rows={6} />
            <Field wide label="Skills used" placeholder="Python, Airflow, …" value={listToCsv(e.skills)} onChange={(v) => up({ skills: csvToList(v) })} />
          </>
        )}
      />

      <ListSection
        title="Projects"
        items={draft.projects}
        onChange={(projects) => set({ projects })}
        make={() => ({ id: newId(), name: '', url: '', description: '', start: null, end: null, bullets: [], skills: [] })}
        label={(p) => p.name}
        render={(p, up) => (
          <>
            <Field label="Name" value={p.name} onChange={(v) => up({ name: v })} />
            <Field label="URL" type="url" value={p.url} onChange={(v) => up({ url: v })} />
            <Field label="Start" type="month" value={p.start ?? ''} onChange={(v) => up({ start: v || null })} />
            <EndMonth value={p.end} onChange={(v) => up({ end: v })} />
            <Area label="Description" value={p.description} onChange={(v) => up({ description: v })} rows={2} />
            <Area label="Bullets" hint="one per line" value={listToLines(p.bullets)} onChange={(v) => up({ bullets: linesToList(v) })} rows={5} />
            <Field wide label="Skills used" value={listToCsv(p.skills)} onChange={(v) => up({ skills: csvToList(v) })} />
          </>
        )}
      />

      <ListSection
        title="Education"
        items={draft.education}
        onChange={(education) => set({ education })}
        make={() => ({ id: newId(), school: '', degree: '', field: '', location: '', start: null, end: null, notes: '' })}
        label={(e) => [e.degree, e.school].filter(Boolean).join(' · ')}
        render={(e, up) => (
          <>
            <Field label="School" value={e.school} onChange={(v) => up({ school: v })} />
            <Field label="Degree" value={e.degree} onChange={(v) => up({ degree: v })} />
            <Field label="Field" value={e.field} onChange={(v) => up({ field: v })} />
            <Field label="Location" value={e.location} onChange={(v) => up({ location: v })} />
            <Field label="Start" type="month" value={e.start ?? ''} onChange={(v) => up({ start: v || null })} />
            <Field label="End" type="month" value={e.end ?? ''} onChange={(v) => up({ end: v || null })} />
            <Area label="Notes" value={e.notes} onChange={(v) => up({ notes: v })} rows={2} />
          </>
        )}
      />

      <ListSection
        title="Skills"
        hint="Group them the way you want them shown on the CV."
        items={draft.skills}
        onChange={(skills) => set({ skills })}
        make={() => ({ id: newId(), name: '', items: [] })}
        label={(g) => g.name}
        render={(g, up) => (
          <>
            <Field label="Group" placeholder="Languages, Cloud, …" value={g.name} onChange={(v) => up({ name: v })} />
            <Field wide label="Skills" placeholder="Python, SQL, …" value={listToCsv(g.items)} onChange={(v) => up({ items: csvToList(v) })} />
          </>
        )}
      />

      <ListSection
        title="Languages"
        items={draft.languages}
        onChange={(languages) => set({ languages })}
        make={() => ({ name: '', level: '' })}
        label={(l) => [l.name, l.level].filter(Boolean).join(' · ')}
        render={(l, up) => (
          <>
            <Field label="Language" value={l.name} onChange={(v) => up({ name: v })} />
            <Field label="Level" placeholder="Natif, C1, courant…" value={l.level} onChange={(v) => up({ level: v })} />
          </>
        )}
      />

      <ListSection
        title="Certifications"
        items={draft.certifications}
        onChange={(certifications) => set({ certifications })}
        make={() => ({ id: newId(), name: '', issuer: '', date: null })}
        label={(c) => c.name}
        render={(c, up) => (
          <>
            <Field label="Name" value={c.name} onChange={(v) => up({ name: v })} />
            <Field label="Issuer" value={c.issuer} onChange={(v) => up({ issuer: v })} />
            <Field label="Date" type="month" value={c.date ?? ''} onChange={(v) => up({ date: v || null })} />
          </>
        )}
      />

      <details open className="section">
        <summary>Job preferences</summary>
        <p className="hint">Used to score and filter jobs. Lists: one item per line.</p>
        <div className="grid">
          <Area label="Target job titles" value={listToLines(prefs.target_titles)} onChange={(v) => set({ preferences: { ...prefs, target_titles: linesToList(v) } })} rows={3} />
          <Area label="Locations" value={listToLines(prefs.locations)} onChange={(v) => set({ preferences: { ...prefs, locations: linesToList(v) } })} rows={3} />
          <div className="field">
            <span>Work mode</span>
            <div className="inline">
              {MODES.map((m) => (
                <label className="check" key={m}>
                  <input
                    type="checkbox"
                    checked={prefs.remote_modes?.includes(m) ?? false}
                    onChange={(e) =>
                      set({
                        preferences: {
                          ...prefs,
                          remote_modes: e.target.checked
                            ? [...(prefs.remote_modes ?? []), m]
                            : (prefs.remote_modes ?? []).filter((x) => x !== m),
                        },
                      })
                    }
                  />
                  {MODE_LABEL[m]}
                </label>
              ))}
            </div>
          </div>
          <Field label="Contract types" placeholder="CDI, CDD, Freelance…" value={listToCsv(prefs.contract_types)} onChange={(v) => set({ preferences: { ...prefs, contract_types: csvToList(v) } })} />
          <Field label="Minimum salary" type="number" value={prefs.min_salary == null ? '' : String(prefs.min_salary)} onChange={(v) => set({ preferences: { ...prefs, min_salary: v === '' ? null : Number(v) } })} />
          <Field label="Currency" value={prefs.salary_currency ?? 'EUR'} onChange={(v) => set({ preferences: { ...prefs, salary_currency: v } })} />
          <label className="field">
            <span>Per</span>
            <select value={prefs.salary_period ?? 'year'} onChange={(e) => set({ preferences: { ...prefs, salary_period: e.target.value as 'hour' | 'day' | 'month' | 'year' } })}>
              <option value="year">year</option>
              <option value="month">month</option>
              <option value="day">day</option>
              <option value="hour">hour</option>
            </select>
          </label>
          <Field label="Work authorization" placeholder="e.g. EU citizen" value={prefs.work_authorization ?? ''} onChange={(v) => set({ preferences: { ...prefs, work_authorization: v } })} />
          <Field label="Notice period" value={prefs.notice_period ?? ''} onChange={(v) => set({ preferences: { ...prefs, notice_period: v } })} />
          <Area label="Deal-breakers" hint="one per line, e.g. 'on-site 5 days', 'consulting firm'" value={listToLines(prefs.deal_breakers)} onChange={(v) => set({ preferences: { ...prefs, deal_breakers: linesToList(v) } })} rows={3} />
        </div>
      </details>
    </main>
  );
}
