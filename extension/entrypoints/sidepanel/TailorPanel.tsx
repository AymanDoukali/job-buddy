import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { send, type Faithfulness, type TailorCv, type TailorEdits } from '../../src/api/protocol';
import { Icon } from '../../src/ui/Icon';
import { Alert, Badge, Button, Collapsible, Spinner, Switch } from '../../src/ui/kit';
import { deliver } from './CvPanel';
import { layoutText, wordDiff } from './cv-format';

type Entry = TailorCv['entries'][number];
type Bullet = Entry['bullets'][number];
type Flag = Bullet['flags'][number];
type Use = Bullet['use'];

const LEVELS: { id: Faithfulness; label: string; hint: string }[] = [
  { id: 'strict', label: 'Strict', hint: 'Only what your facts literally say.' },
  { id: 'balanced', label: 'Balanced', hint: 'Stronger wording allowed; every emphasis is flagged.' },
  { id: 'bold', label: 'Bold', hint: 'Also natural inferences (a FastAPI service → Python), flagged.' },
  { id: 'stretch', label: 'Stretch', hint: 'As bold, plus suggestions for you to confirm (never put on the CV).' },
];
const FLAG_TONE = { emphasis: 'accent', inference: 'warn', addition: 'bad' } as const;

type Pending = {
  entries: Record<string, boolean>;
  bullets: Record<string, { entry: string; included?: boolean; use?: Use }>;
  profil?: Use;
  skills?: Use;
};
const empty = (): Pending => ({ entries: {}, bullets: {} });

function toEdits(p: Pending): TailorEdits {
  const byEntry = new Map<string, TailorEdits['entries'][number]>();
  const entry = (id: string) => byEntry.get(id) ?? byEntry.set(id, { id, bullets: [] }).get(id)!;
  for (const [id, included] of Object.entries(p.entries)) entry(id).included = included;
  for (const [id, b] of Object.entries(p.bullets)) entry(b.entry).bullets!.push({ id, included: b.included, use: b.use });
  return { entries: [...byEntry.values()], profil: p.profil ?? null, skills: p.skills ?? null };
}

const countOf = (p: Pending) =>
  Object.keys(p.entries).length + Object.keys(p.bullets).length + (p.profil ? 1 : 0) + (p.skills ? 1 : 0);

/** The text with each flagged span highlighted (its kind and the auditor's reason as a tooltip). */
function Marked({ text, flags }: { text: string; flags: Flag[] }) {
  const spans = flags
    .map((f) => ({ f, at: f.span ? text.indexOf(f.span) : -1 }))
    .filter((s) => s.at >= 0)
    .sort((a, b) => a.at - b.at);
  const out: ReactNode[] = [];
  let pos = 0;
  for (const { f, at } of spans) {
    if (at < pos) continue; // overlapping spans: keep the first
    out.push(text.slice(pos, at));
    out.push(
      <mark key={at} className={`flag flag-${f.kind}`} title={`${f.kind}${f.why ? `: ${f.why}` : ''}`}>
        {f.span}
      </mark>,
    );
    pos = at + f.span.length;
  }
  out.push(text.slice(pos));
  return <>{out}</>;
}

function Flags({ flags }: { flags: Flag[] }) {
  return (
    <>
      {flags.map((f, i) => (
        <Badge key={i} tone={FLAG_TONE[f.kind]} title={f.why || undefined}>
          {f.kind}
          {f.declared ? '' : ' · found by the checker'}
        </Badge>
      ))}
    </>
  );
}

function UseSwitch({ use, onUse, canTailor }: { use: Use; onUse: (u: Use) => void; canTailor: boolean }) {
  if (!canTailor) return null;
  return (
    <span className="mini-seg" role="group" aria-label="Wording">
      {(['tailored', 'original'] as Use[]).map((u) => (
        <button key={u} type="button" aria-pressed={u === use} onClick={() => onUse(u)}>
          {u === 'tailored' ? 'Rewrite' : 'Your wording'}
        </button>
      ))}
    </span>
  );
}

/** Tailor the master CV to a job with the new engine: one writing call, one fact-check, flags you can review. */
export function TailorPanel({ jobId, fileName }: { jobId: number; fileName: string }) {
  const [draft, setDraft] = useState<TailorCv | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [level, setLevel] = useState<Faithfulness>('balanced');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState<Pending>(empty());

  const show = (d: TailorCv) => {
    setDraft(d);
    setLevel(d.level);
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
    setBusy('Tailoring… the AI reads the posting and writes, a second call fact-checks, then LaTeX lays it out.');
    setError('');
    const res = await send({ type: 'tailor:create', jobId, level, force });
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

  const setBullet = (e: Entry, b: Bullet, change: { included?: boolean; use?: Use }) =>
    setPending((p) => ({ ...p, bullets: { ...p.bullets, [b.id]: { ...p.bullets[b.id], entry: e.id, ...change } } }));

  if (!loaded) {
    return (
      <p className="row hint">
        <Spinner /> Loading…
      </p>
    );
  }

  const levelPicker = (
    <div className="stack-sm">
      <span className="mini-seg" role="group" aria-label="Faithfulness level">
        {LEVELS.map((l) => (
          <button key={l.id} type="button" aria-pressed={l.id === level} onClick={() => setLevel(l.id)}>
            {l.label}
          </button>
        ))}
      </span>
      <p className="hint">{LEVELS.find((l) => l.id === level)?.hint}</p>
    </div>
  );
  const changes = countOf(pending);
  const fits = draft?.layout.fits ?? false;
  const flagged = draft ? Object.entries(draft.flag_counts).filter(([, n]) => n > 0) : [];
  const differentLevel = !!draft && level !== draft.level;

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
              Keeps your master CV&apos;s layout and page count. The AI reads the posting, then chooses, orders and rewrites
              your experiences, projects, Profil and skills. A second call checks every rewrite against your facts; what
              goes beyond them is flagged, and what the level does not allow goes back to your wording. Your name, email and
              phone are never sent.
            </p>
          </div>
          {levelPicker}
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
          <div className="row">
            <Badge tone="accent">Level: {draft.level}</Badge>
            {draft.audited ? <Badge tone="ok">Fact-checked</Badge> : <Badge tone="warn">Not fact-checked</Badge>}
            {flagged.length === 0 ? (
              <Badge tone="ok">Nothing beyond your facts</Badge>
            ) : (
              flagged.map(([kind, n]) => (
                <Badge key={kind} tone={FLAG_TONE[kind as Flag['kind']]}>
                  {n} {kind}
                  {n === 1 ? '' : 's'} on this CV
                </Badge>
              ))
            )}
          </div>

          <Collapsible title="How the AI read the job">
            <div className="stack-sm">
              <p>{draft.analysis.company_summary}</p>
              <p className="hint">
                Target: <strong>{draft.analysis.target_title}</strong> · tone: {draft.analysis.tone}
              </p>
              {draft.analysis.positioning && <p className="hint">{draft.analysis.positioning}</p>}
              {draft.analysis.themes.length > 0 && (
                <ul className="points">
                  {draft.analysis.themes.map((t) => (
                    <li key={t}>{t}</li>
                  ))}
                </ul>
              )}
              <div className="row">
                {draft.keywords.map((k) => (
                  <Badge
                    key={k.term}
                    tone={k.in_cv ? 'ok' : k.must ? 'bad' : 'neutral'}
                    title={`${k.must ? 'Must-have' : 'Nice to have'} · ${k.in_cv ? 'on this CV' : 'not on this CV'}${
                      k.in_master ? ' · already on your master' : ''
                    }`}
                  >
                    {k.in_cv ? '✓ ' : ''}
                    {k.term}
                    {k.in_cv && !k.in_master ? ' (new)' : ''}
                  </Badge>
                ))}
              </div>
            </div>
          </Collapsible>

          {draft.profil && (
            <SectionCard
              title="Profil"
              icon="user"
              use={pending.profil ?? draft.profil.use}
              canTailor={!!draft.profil.text && draft.profil.problems.length === 0}
              onUse={(u) => setPending((p) => ({ ...p, profil: u }))}
              flags={draft.profil.flags}
              problems={draft.profil.problems}
              refused={draft.profil.problems.length ? draft.profil.text : null}
            >
              <p>
                {(pending.profil ?? draft.profil.use) === 'tailored' && draft.profil.text ? (
                  <Marked text={draft.profil.text} flags={draft.profil.flags} />
                ) : (
                  draft.profil.original
                )}
              </p>
            </SectionCard>
          )}

          {draft.entries.map((e) => (
            <div key={e.id} className={`cv-entry${(pending.entries[e.id] ?? e.included) ? '' : ' off'}`}>
              <div className="cv-entry-head">
                <span className="entry-icon" aria-hidden="true">
                  <Icon name={e.kind === 'project' ? 'target' : 'briefcase'} size={14} />
                </span>
                <div className="grow">
                  <strong>{e.title}</strong>
                  {e.subtitle && <div className="hint">{e.subtitle}</div>}
                </div>
                {e.kind === 'project' && (
                  <Switch
                    checked={pending.entries[e.id] ?? e.included}
                    onChange={(v) => setPending((p) => ({ ...p, entries: { ...p.entries, [e.id]: v } }))}
                    label={`Include project ${e.title}`}
                  />
                )}
              </div>
              <ul className="cv-bullets">
                {e.bullets.map((b) => (
                  <BulletView
                    key={b.id}
                    bullet={b}
                    included={pending.bullets[b.id]?.included ?? (e.included && b.included)}
                    use={pending.bullets[b.id]?.use ?? b.use}
                    onToggle={(v) => setBullet(e, b, { included: v })}
                    onUse={(u) => setBullet(e, b, { use: u })}
                  />
                ))}
              </ul>
            </div>
          ))}

          {draft.skills && (
            <SectionCard
              title="Skills"
              icon="wrench"
              use={pending.skills ?? draft.skills.use}
              canTailor={!!draft.skills.tailored}
              onUse={(u) => setPending((p) => ({ ...p, skills: u }))}
              flags={draft.skills.flags}
              problems={draft.skills.problems}
              refused={null}
            >
              <ul className="points">
                {((pending.skills ?? draft.skills.use) === 'tailored' && draft.skills.tailored
                  ? draft.skills.tailored
                  : draft.skills.original
                ).map((c) => (
                  <li key={c.label}>
                    <strong>{c.label}:</strong> {c.items.join(' · ')}
                  </li>
                ))}
              </ul>
            </SectionCard>
          )}

          {draft.suggestions.length > 0 && (
            <Collapsible title={`To confirm: ${draft.suggestions.length} thing(s) that would help, if true`} defaultOpen>
              <p className="hint">Not on the CV. If one is true, add it to your profile and tailor again.</p>
              <ul className="points">
                {draft.suggestions.map((s) => (
                  <li key={s.suggested_claim}>
                    <strong>{s.suggested_claim}</strong>
                    <div className="hint">{s.reason}</div>
                  </li>
                ))}
              </ul>
            </Collapsible>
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
              </>
            )}
          </div>
          {changes > 0 && <p className="hint">Apply your changes to rebuild the CV before opening it.</p>}

          <Collapsible title="Tailor again" plain>
            {levelPicker}
            <Button icon="refresh" busy={!!busy} onClick={() => tailor(!differentLevel)}>
              {differentLevel ? `Tailor at level “${level}”` : 'Tailor again (new AI run)'}
            </Button>
          </Collapsible>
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

function SectionCard(props: {
  title: string;
  icon: 'user' | 'wrench';
  use: Use;
  canTailor: boolean;
  onUse: (u: Use) => void;
  flags: Flag[];
  problems: string[];
  refused: string | null | undefined;
  children: ReactNode;
}) {
  return (
    <div className="cv-entry">
      <div className="cv-entry-head">
        <span className="entry-icon" aria-hidden="true">
          <Icon name={props.icon} size={14} />
        </span>
        <strong className="grow">{props.title}</strong>
        <UseSwitch use={props.use} onUse={props.onUse} canTailor={props.canTailor} />
      </div>
      {props.children}
      {props.use === 'tailored' && props.flags.length > 0 && (
        <div className="row">
          <Flags flags={props.flags} />
        </div>
      )}
      {props.problems.length > 0 && (
        <Collapsible title={<span className="bad-text">Not kept, or left out</span>} plain>
          <ul className="points">
            {props.problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
          {props.refused && <div className="quote">Refused: “{props.refused}”</div>}
        </Collapsible>
      )}
    </div>
  );
}

function BulletView(props: {
  bullet: Bullet;
  included: boolean;
  use: Use;
  onToggle: (v: boolean) => void;
  onUse: (u: Use) => void;
}) {
  const { bullet: b, included, use } = props;
  const refused = b.problems.length > 0;
  const changed = b.text !== b.original;
  return (
    <li className={`cv-bullet-item${included ? '' : ' off'}`}>
      <div className="cv-bullet">
        <Switch checked={included} onChange={props.onToggle} label="Keep this bullet" />
        <span className="grow">{use === 'tailored' ? <Marked text={b.text} flags={b.flags} /> : b.original}</span>
      </div>
      <div className="cv-meta">
        {refused ? (
          <Badge tone="bad">Rewrite not kept · your wording</Badge>
        ) : changed ? (
          <Badge tone="ok">{b.audited ? 'Rewritten · checked' : 'Rewritten · not checked'}</Badge>
        ) : (
          <Badge>Your wording</Badge>
        )}
        {use === 'tailored' && <Flags flags={b.flags} />}
        <UseSwitch use={use} onUse={props.onUse} canTailor={!refused && changed} />
        <span className="hint">priority {b.priority}</span>
      </div>
      {refused && (
        <Collapsible title={<span className="bad-text">Why the rewrite was not kept</span>} plain>
          <ul className="points">
            {b.problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
          <div className="quote">Refused: “{b.text}”</div>
        </Collapsible>
      )}
      {!refused && changed && (
        <Collapsible title="What changed" plain>
          <p className="diff">
            {wordDiff(b.original, b.text).map((part, i) => (
              <span key={i} className={`diff-${part.kind}`}>
                {part.text}{' '}
              </span>
            ))}
          </p>
          {b.reason && <div className="hint">Why: {b.reason}</div>}
          <div className="hint">From: {b.source_texts.join(' / ')}</div>
        </Collapsible>
      )}
    </li>
  );
}
