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
import { Icon, type IconName } from '../../src/ui/Icon';
import { Alert, Button, Spinner } from '../../src/ui/kit';
import { Area, EndMonth, Field, ListSection, Section, dateRange } from './fields';
import { MasterCv } from './MasterCv';

const MODES = ['onsite', 'hybrid', 'remote'] as const;
const MODE_LABEL = { onsite: 'On site', hybrid: 'Hybrid', remote: 'Remote' };

const NAV: { id: string; label: string; icon: IconName }[] = [
  { id: 'master-cv', label: 'Master CV', icon: 'file' },
  { id: 'identity', label: 'Identity', icon: 'user' },
  { id: 'experience', label: 'Experience', icon: 'briefcase' },
  { id: 'projects', label: 'Projects', icon: 'target' },
  { id: 'education', label: 'Education', icon: 'graduation' },
  { id: 'skills', label: 'Skills', icon: 'wrench' },
  { id: 'languages', label: 'Languages', icon: 'link' },
  { id: 'certifications', label: 'Certifications', icon: 'check' },
  { id: 'preferences', label: 'Preferences', icon: 'sliders' },
];

type Toast = { tone: 'success' | 'error'; text: string };

/** The id of the section being read: the first one whose top is above the fold. */
function useActiveSection(ready: boolean): string {
  const [active, setActive] = useState(NAV[0]!.id);
  useEffect(() => {
    if (!ready) return;
    const visible = new Set<string>();
    const obs = new IntersectionObserver(
      (entries) => {
        for (const e of entries) (e.isIntersecting ? visible.add(e.target.id) : visible.delete(e.target.id));
        const first = NAV.find((n) => visible.has(n.id));
        if (first) setActive(first.id);
      },
      { rootMargin: '-80px 0px -55% 0px' },
    );
    for (const n of NAV) {
      const el = document.getElementById(n.id);
      if (el) obs.observe(el);
    }
    return () => obs.disconnect();
  }, [ready]);
  return active;
}

export function App() {
  const [draft, setDraft] = useState<Profile | null>(null);
  const [saved, setSaved] = useState('');
  const [version, setVersion] = useState(0);
  const [toast, setToast] = useState<Toast | null>(null);
  const [loadError, setLoadError] = useState('');
  const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const saveRef = useRef<() => void>(() => {});
  const active = useActiveSection(draft != null);

  useEffect(() => {
    send({ type: 'profile:get' }).then((res) => {
      if (!res.ok) return setLoadError(res.message);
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

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault();
        saveRef.current();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    if (toast?.tone !== 'success') return;
    const t = setTimeout(() => setToast(null), 4000);
    return () => clearTimeout(t);
  }, [toast]);

  if (!draft) {
    return (
      <div className="page">
        <main className="loading">
          {loadError ? (
            <Alert tone="error">{loadError}</Alert>
          ) : (
            <p className="row hint">
              <Spinner /> Loading your profile…
            </p>
          )}
        </main>
      </div>
    );
  }
  const set = (patch: Partial<Profile>) => setDraft({ ...draft, ...patch });
  const ident = draft.identity;
  const prefs = draft.preferences;

  const save = async () => {
    if (!dirty || busy) return;
    setBusy(true);
    const res = await send({ type: 'profile:save', profile: normalizeProfile(draft) });
    setBusy(false);
    if (!res.ok) return setToast({ tone: 'error', text: res.message });
    const p = normalizeProfile(res.data.profile);
    setDraft(p);
    setSaved(JSON.stringify(p));
    setVersion(res.data.version);
    setToast({ tone: 'success', text: `Saved (version ${res.data.version}).` });
  };
  saveRef.current = save;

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
      setToast({ tone: 'success', text: 'Imported. Review the fields, then Save.' });
    } catch (e) {
      setToast({ tone: 'error', text: `Could not import: ${e instanceof Error ? e.message : 'invalid JSON'}` });
    }
    if (file.current) file.current.value = '';
  };

  const go = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });

  return (
    <div className="page">
      <header className="topbar">
        <div className="topbar-inner">
          <img className="logo" src="/icon/48.png" alt="" width={28} height={28} />
          <h1>Profile</h1>
          <span className="ver">{version ? `version ${version}` : 'not saved yet'}</span>
          <span className="grow" />
          {dirty && (
            <span className="dirty" role="status">
              <span className="dot" /> Unsaved changes
            </span>
          )}
          <Button size="sm" icon="upload" onClick={() => file.current?.click()}>
            Import
          </Button>
          <Button size="sm" icon="download" onClick={exportJson}>
            Export
          </Button>
          <Button variant="primary" size="sm" busy={busy} disabled={!dirty} onClick={save} title="Ctrl+S">
            {busy ? 'Saving…' : 'Save'}
          </Button>
          <input ref={file} type="file" accept="application/json,.json" hidden onChange={(e) => importJson(e.target.files?.[0])} />
        </div>
        <nav className="chip-nav" aria-label="Sections">
          {NAV.map((n) => (
            <button key={n.id} type="button" aria-current={active === n.id} onClick={() => go(n.id)}>
              {n.label}
            </button>
          ))}
        </nav>
      </header>

      <div className="layout">
        <nav className="side-nav" aria-label="Sections">
          {NAV.map((n) => (
            <button key={n.id} type="button" aria-current={active === n.id} onClick={() => go(n.id)}>
              <Icon name={n.icon} size={15} />
              {n.label}
            </button>
          ))}
        </nav>

        <main className="content">
          <Alert tone="info">
            This is your single source of truth: job matching and CV tailoring only ever use what is here. Tailored CVs can
            reorder and reword it, never add to it.
          </Alert>

          <MasterCv />

          <Section id="identity" title="Identity" icon="user">
            <div className="grid">
              <Field label="Full name" value={ident.full_name} onChange={(v) => set({ identity: { ...ident, full_name: v } })} />
              <Field label="Email" type="email" value={ident.email} onChange={(v) => set({ identity: { ...ident, email: v } })} />
              <Field label="Phone" value={ident.phone} onChange={(v) => set({ identity: { ...ident, phone: v } })} />
              <Field label="Location" value={ident.location} onChange={(v) => set({ identity: { ...ident, location: v } })} />
            </div>
            <Area label="Summary" value={draft.summary} onChange={(v) => set({ summary: v })} rows={4} />
            <p className="hint">Your name, email and phone are never sent to the AI.</p>
          </Section>
          <ListSection
            id="links"
            title="Links"
            noun="link"
            icon="link"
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

          <ListSection
            id="experience"
            title="Experience"
            noun="experience"
            icon="briefcase"
            hint="Most recent first. One bullet per line."
            items={draft.experiences}
            onChange={(experiences) => set({ experiences })}
            make={() => ({ id: newId(), company: '', title: '', location: '', start: null, end: null, bullets: [], skills: [] })}
            label={(e) => [e.title, e.company].filter(Boolean).join(' · ')}
            meta={(e) => dateRange(e.start, e.end)}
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
            id="projects"
            title="Projects"
            noun="project"
            icon="target"
            items={draft.projects}
            onChange={(projects) => set({ projects })}
            make={() => ({ id: newId(), name: '', url: '', description: '', start: null, end: null, bullets: [], skills: [] })}
            label={(p) => p.name}
            meta={(p) => dateRange(p.start, p.end)}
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
            id="education"
            title="Education"
            noun="education"
            icon="graduation"
            items={draft.education}
            onChange={(education) => set({ education })}
            make={() => ({ id: newId(), school: '', degree: '', field: '', location: '', start: null, end: null, notes: '' })}
            label={(e) => [e.degree, e.school].filter(Boolean).join(' · ')}
            meta={(e) => dateRange(e.start, e.end)}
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
            id="skills"
            title="Skills"
            noun="skill group"
            icon="wrench"
            hint="Group them the way you want them shown on the CV."
            items={draft.skills}
            onChange={(skills) => set({ skills })}
            make={() => ({ id: newId(), name: '', items: [] })}
            label={(g) => g.name}
            meta={(g) => g.items.slice(0, 6).join(', ')}
            render={(g, up) => (
              <>
                <Field label="Group" placeholder="Languages, Cloud, …" value={g.name} onChange={(v) => up({ name: v })} />
                <Field wide label="Skills" placeholder="Python, SQL, … (comma separated)" value={listToCsv(g.items)} onChange={(v) => up({ items: csvToList(v) })} />
              </>
            )}
          />

          <ListSection
            id="languages"
            title="Languages"
            noun="language"
            icon="link"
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
            id="certifications"
            title="Certifications"
            noun="certification"
            icon="check"
            items={draft.certifications}
            onChange={(certifications) => set({ certifications })}
            make={() => ({ id: newId(), name: '', issuer: '', date: null })}
            label={(c) => c.name}
            meta={(c) => [c.issuer, c.date].filter(Boolean).join(' · ')}
            render={(c, up) => (
              <>
                <Field label="Name" value={c.name} onChange={(v) => up({ name: v })} />
                <Field label="Issuer" value={c.issuer} onChange={(v) => up({ issuer: v })} />
                <Field label="Date" type="month" value={c.date ?? ''} onChange={(v) => up({ date: v || null })} />
              </>
            )}
          />

          <Section
            id="preferences"
            title="Job preferences"
            icon="sliders"
            hint='All optional: anything left empty means "no constraint". Used to score and filter jobs. Lists: one item per line.'
          >
            <div className="grid">
              <Area label="Target job titles" value={listToLines(prefs.target_titles)} onChange={(v) => set({ preferences: { ...prefs, target_titles: linesToList(v) } })} rows={3} />
              <Area label="Locations" value={listToLines(prefs.locations)} onChange={(v) => set({ preferences: { ...prefs, locations: linesToList(v) } })} rows={3} />
              <div className="field wide">
                <span>Work mode</span>
                <div className="inline">
                  {MODES.map((m) => (
                    <label className="toggle-chip" key={m}>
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
              <Field wide label="Contract types" placeholder="CDI, CDD, Freelance…" value={listToCsv(prefs.contract_types)} onChange={(v) => set({ preferences: { ...prefs, contract_types: csvToList(v) } })} />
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
              <Field label="Notice period" value={prefs.notice_period ?? ''} onChange={(v) => set({ preferences: { ...prefs, notice_period: v } })} />
              <Area label="Deal-breakers" hint="one per line, e.g. 'on-site 5 days', 'consulting firm'" value={listToLines(prefs.deal_breakers)} onChange={(v) => set({ preferences: { ...prefs, deal_breakers: linesToList(v) } })} rows={3} />
            </div>
          </Section>
        </main>
      </div>

      {toast && (
        <div className="toast-host" role="status" aria-live="polite">
          <div className="toast">
            <Alert tone={toast.tone}>
              <span className="toast-line">
                {toast.text}
                <Button variant="ghost" size="sm" iconOnly icon="x" label="Dismiss" onClick={() => setToast(null)} />
              </span>
            </Alert>
          </div>
        </div>
      )}
    </div>
  );
}
