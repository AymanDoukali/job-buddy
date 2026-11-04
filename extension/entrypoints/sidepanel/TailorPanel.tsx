import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { send, type TailorCv, type TailorEdits } from '../../src/api/protocol';
import { Icon } from '../../src/ui/Icon';
import { Alert, Badge, Button, Collapsible, Spinner, Switch } from '../../src/ui/kit';
import { deliver } from './CvPanel';
import { layoutText, wordDiff } from './cv-format';

type Entry = TailorCv['entries'][number];
type Use = Entry['use'];

type Pending = {
  entries: Record<string, { included?: boolean; use?: Use }>;
  bullets: Record<string, { entry: string; included: boolean }>;
  profil?: Use;
  skills?: Use;
};
const empty = (): Pending => ({ entries: {}, bullets: {} });

function toEdits(p: Pending): TailorEdits {
  const byEntry = new Map<string, TailorEdits['entries'][number]>();
  const entry = (id: string) => byEntry.get(id) ?? byEntry.set(id, { id, bullets: [] }).get(id)!;
  for (const [id, e] of Object.entries(p.entries)) Object.assign(entry(id), e);
  for (const [id, b] of Object.entries(p.bullets)) entry(b.entry).bullets!.push({ id, included: b.included });
  return { entries: [...byEntry.values()], profil: p.profil ?? null, skills: p.skills ?? null };
}

const countOf = (p: Pending) =>
  Object.keys(p.entries).length + Object.keys(p.bullets).length + (p.profil ? 1 : 0) + (p.skills ? 1 : 0);

/** Everything the user should read before sending the CV: the writer's own list, and figures that are nowhere in the data. */
function pointsToCheck(d: TailorCv): string[] {
  const out = [...d.to_check];
  for (const e of d.entries) {
    for (const b of e.bullets) {
      if (b.figures.length) out.push(`${e.title}: ${b.figures.join(', ')} is not in your data — “${b.text}”`);
    }
  }
  if (d.profil?.figures.length) out.push(`Profil: ${d.profil.figures.join(', ')} is not in your data`);
  if (d.skills?.outside.length) out.push(`Skills not in your profile: ${d.skills.outside.join(', ')}`);
  return out;
}

function UseSwitch({ use, onUse }: { use: Use; onUse: (u: Use) => void }) {
  return (
    <span className="mini-seg" role="group" aria-label="Version">
      {(['tailored', 'master'] as Use[]).map((u) => (
        <button key={u} type="button" aria-pressed={u === use} onClick={() => onUse(u)}>
          {u === 'tailored' ? 'Tailored' : 'Your master'}
        </button>
      ))}
    </span>
  );
}

function Section(props: { title: string; icon: 'user' | 'wrench' | 'briefcase' | 'target'; sub?: string; right?: ReactNode; off?: boolean; children: ReactNode }) {
  return (
    <div className={`cv-entry${props.off ? ' off' : ''}`}>
      <div className="cv-entry-head">
        <span className="entry-icon" aria-hidden="true">
          <Icon name={props.icon} size={14} />
        </span>
        <div className="grow">
          <strong>{props.title}</strong>
          {props.sub && <div className="hint">{props.sub}</div>}
        </div>
        {props.right}
      </div>
      {props.children}
    </div>
  );
}

/** Tailor the master CV to a job: one AI call writes it from all your profile data; you review and choose. */
export function TailorPanel({ jobId, fileName }: { jobId: number; fileName: string }) {
  const [draft, setDraft] = useState<TailorCv | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState<Pending>(empty());

  const show = (d: TailorCv) => {
    setDraft(d);
    setPending(empty());
  };

  const load = useCallback(async () => {
    const res = await send({ type: 'tailor:get', jobId });
    if (res.ok && res.draft) show(res.draft);
    else if (!res.ok) setError(res.message);
    setLoaded(true);
  }, [jobId]);

  useEffect(() => {
    setDraft(null);
    setError('');
    setPending(empty());
    setLoaded(false);
    load();
  }, [load]);

  const tailor = async (force: boolean) => {
    setBusy('Tailoring… the AI writes the CV from your data, then LaTeX lays it out (under a minute).');
    setError('');
    const res = await send({ type: 'tailor:create', jobId, force });
    if (res.ok) show(res.draft);
    else setError(res.message);
    setBusy('');
  };

  const apply = async () => {
    if (!draft) return;
    setBusy('Rebuilding the CV…');
    setError('');
    const res = await send({ type: 'tailor:update', draftId: draft.id, edits: toEdits(pending) });
    if (res.ok) show(res.draft);
    else setError(res.message);
    setBusy('');
  };

  const download = async (kind: 'pdf' | 'tex') => {
    if (!draft) return;
    const res = await send({ type: 'cv:file', draftId: draft.id, kind });
    if (res.ok) deliver(res, `${fileName}.${kind}`, kind === 'pdf');
    else setError(res.message);
  };

  const setEntry = (e: Entry, change: { included?: boolean; use?: Use }) =>
    setPending((p) => ({ ...p, entries: { ...p.entries, [e.id]: { ...p.entries[e.id], ...change } } }));

  if (!loaded) {
    return (
      <p className="row hint">
        <Spinner /> Loading…
      </p>
    );
  }

  const changes = countOf(pending);
  const fits = draft?.layout.fits ?? false;
  const checks = draft ? pointsToCheck(draft) : [];
  const profilUse = draft?.profil ? (pending.profil ?? draft.profil.use) : 'master';
  const skillsUse = draft?.skills ? (pending.skills ?? draft.skills.use) : 'master';

  return (
    <section className="stack cv" aria-live="polite">
      {!draft && (
        <>
          <div className="empty">
            <span className="icon-wrap">
              <Icon name="scissors" size={22} />
            </span>
            <strong>Tailor your CV to this job</strong>
            <p className="hint">
              The AI reads the posting and all your profile data, picks what fits and rewrites your experiences, projects,
              Profil and skills, keeping your master CV&apos;s layout and length. It lists anything it stretched for you to
              check. Your name, email and phone are never sent.
            </p>
          </div>
          <Button variant="primary" block icon="sparkles" busy={!!busy} onClick={() => tailor(false)}>
            {busy ? 'Tailoring…' : 'Tailor my CV for this job'}
          </Button>
        </>
      )}

      {draft && (
        <>
          {draft.stale && (
            <Alert tone="warn">The job, your profile or your master CV changed since this was made. Tailor again to refresh it.</Alert>
          )}
          <Alert tone={fits ? 'success' : 'error'}>{layoutText(draft.layout)}</Alert>
          {draft.layout.warnings.map((w) => (
            <Alert key={w} tone="warn">
              {w}
            </Alert>
          ))}

          {checks.length > 0 ? (
            <Alert tone="warn">
              <strong>Points to check before you send it</strong>
              <ul className="points">
                {checks.map((c) => (
                  <li key={c}>{c}</li>
                ))}
              </ul>
            </Alert>
          ) : (
            <Badge tone="ok">Nothing flagged: the writer reports staying within your data</Badge>
          )}

          {draft.profil && (
            <Section title="Profil" icon="user" right={<UseSwitch use={profilUse} onUse={(u) => setPending((p) => ({ ...p, profil: u }))} />}>
              <p>{profilUse === 'tailored' && draft.profil.text ? draft.profil.text : draft.profil.master}</p>
              {draft.profil.text && (
                <Collapsible title="What changed vs your master" plain>
                  <p className="diff">
                    {wordDiff(draft.profil.master, draft.profil.text).map((part, i) => (
                      <span key={i} className={`diff-${part.kind}`}>
                        {part.text}{' '}
                      </span>
                    ))}
                  </p>
                </Collapsible>
              )}
            </Section>
          )}

          {draft.entries.map((e) => {
            const use = pending.entries[e.id]?.use ?? e.use;
            const included = pending.entries[e.id]?.included ?? e.included;
            const project = e.kind === 'project';
            return (
              <Section
                key={e.id}
                title={e.title}
                sub={project ? e.stack.join(' · ') : e.subtitle}
                icon={project ? 'target' : 'briefcase'}
                off={!included}
                right={
                  project ? (
                    <Switch checked={included} onChange={(v) => setEntry(e, { included: v })} label={`Include project ${e.title}`} />
                  ) : e.bullets.length > 0 ? (
                    <UseSwitch use={use} onUse={(u) => setEntry(e, { use: u })} />
                  ) : null
                }
              >
                {use === 'master' ? (
                  <ul className="cv-bullets">
                    {e.master_bullets.map((b) => (
                      <li key={b} className="cv-bullet-item">
                        {b}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <ul className="cv-bullets">
                    {e.bullets.map((b) => {
                      const on = pending.bullets[b.id]?.included ?? b.included;
                      return (
                        <li key={b.id} className={`cv-bullet-item${on ? '' : ' off'}`}>
                          <div className="cv-bullet">
                            <Switch
                              checked={on}
                              onChange={(v) =>
                                setPending((p) => ({ ...p, bullets: { ...p.bullets, [b.id]: { entry: e.id, included: v } } }))
                              }
                              label="Keep this bullet"
                            />
                            <span className="grow">{b.text}</span>
                          </div>
                          {b.figures.length > 0 && (
                            <div className="cv-meta">
                              <Badge tone="warn">Not in your data: {b.figures.join(', ')}</Badge>
                            </div>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}
                {use === 'tailored' && e.master_bullets.length > 0 && (
                  <Collapsible title="Your master's version" plain>
                    <ul className="points">
                      {e.master_bullets.map((b) => (
                        <li key={b}>{b}</li>
                      ))}
                    </ul>
                  </Collapsible>
                )}
              </Section>
            );
          })}

          {draft.skills && (
            <Section
              title="Skills"
              icon="wrench"
              right={draft.skills.tailored ? <UseSwitch use={skillsUse} onUse={(u) => setPending((p) => ({ ...p, skills: u }))} /> : null}
            >
              <ul className="points">
                {(skillsUse === 'tailored' && draft.skills.tailored ? draft.skills.tailored : draft.skills.master).map((c) => (
                  <li key={c.label}>
                    <strong>{c.label}:</strong> {c.items.join(' · ')}
                  </li>
                ))}
              </ul>
            </Section>
          )}

          {draft.notes.length > 0 && (
            <Collapsible title="Notes from the tailoring" plain>
              {draft.notes.map((n) => (
                <p key={n} className="hint">
                  {n}
                </p>
              ))}
            </Collapsible>
          )}

          <div className="action-bar">
            {changes > 0 ? (
              <>
                <Button variant="primary" busy={!!busy} onClick={apply} className="grow">
                  Apply {changes} change{changes === 1 ? '' : 's'}
                </Button>
                <Button disabled={!!busy} onClick={() => setPending(empty())}>
                  Undo
                </Button>
              </>
            ) : (
              <>
                <Button variant="primary" icon="file" disabled={!!busy || !fits} onClick={() => download('pdf')} className="grow">
                  Open PDF
                </Button>
                <Button icon="download" disabled={!!busy} onClick={() => download('tex')}>
                  .tex
                </Button>
                <Button iconOnly icon="refresh" label="Tailor again" busy={!!busy} onClick={() => tailor(true)} />
              </>
            )}
          </div>
          {changes > 0 && <p className="hint">Apply your changes to rebuild the CV before opening it.</p>}
        </>
      )}

      {busy && (
        <p className="hint row">
          <Spinner /> {busy}
        </p>
      )}
      {error && <Alert tone="error">{error}</Alert>}
    </section>
  );
}
