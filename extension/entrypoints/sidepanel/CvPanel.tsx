import { useCallback, useEffect, useState } from 'react';
import { send, type CvDraft } from '../../src/api/protocol';
import { Icon } from '../../src/ui/Icon';
import { Alert, Badge, Button, Collapsible, Spinner, Switch } from '../../src/ui/kit';
import { AtsCard, ReviewCard, SectionView, SkillsBody, SummaryBody, Understanding } from './CvInsights';
import {
  USE_LABEL,
  VERIFICATION_LABEL,
  availableUses,
  emptyPending,
  layoutText,
  pendingCount,
  shownText,
  toEdits,
  wordDiff,
  type Pending,
} from './cv-format';

type Entry = CvDraft['entries'][number];
type Bullet = Entry['bullets'][number];

/** Hand a file the background fetched to the user: PDF in a new tab, .tex as a download. */
export function deliver(file: { base64: string; mime: string }, name: string, open: boolean) {
  const bytes = Uint8Array.from(atob(file.base64), (c) => c.charCodeAt(0));
  const url = URL.createObjectURL(new Blob([bytes], { type: file.mime }));
  if (open) {
    window.open(url, '_blank');
  } else {
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    a.click();
  }
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/** Tailor the master CV to a job: AI proposal, checks, the diff, and the choice stays with the user. */
export function CvPanel({ jobId, fileName }: { jobId: number; fileName: string }) {
  const [draft, setDraft] = useState<CvDraft | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState<Pending>(emptyPending());

  const load = useCallback(async () => {
    const res = await send({ type: 'cv:get', jobId });
    if (res.ok) setDraft(res.draft);
    else setError(res.message);
    setLoaded(true);
  }, [jobId]);

  useEffect(() => {
    setDraft(null);
    setError('');
    setPending(emptyPending());
    setLoaded(false);
    load();
  }, [load]);

  const tailor = async (force: boolean) => {
    setBusy(
      'Tailoring… the AI reads the posting, plans, writes and checks each part, then LaTeX lays it out (one to three minutes).',
    );
    setError('');
    const res = await send({ type: 'cv:create', jobId, force });
    if (res.ok) {
      setDraft(res.draft);
      setPending(emptyPending());
    } else setError(res.message);
    setBusy('');
  };

  const apply = async () => {
    if (!draft) return;
    setBusy('Rebuilding the CV…');
    setError('');
    const res = await send({ type: 'cv:update', draftId: draft.id, edits: toEdits(pending) });
    if (res.ok) {
      setDraft(res.draft);
      setPending(emptyPending());
    } else setError(res.message);
    setBusy('');
  };

  const download = async (kind: 'pdf' | 'tex') => {
    if (!draft) return;
    const res = await send({ type: 'cv:file', draftId: draft.id, kind });
    if (res.ok) deliver(res, `${fileName}.${kind}`, kind === 'pdf');
    else setError(res.message);
  };

  const includedOf = (e: Entry) => pending.entries[e.id] ?? e.included;
  const bulletIncluded = (e: Entry, b: Bullet) => pending.bullets[b.id]?.included ?? (e.included && b.included);
  const bulletUse = (b: Bullet) => pending.bullets[b.id]?.use ?? b.use;

  const toggleBullet = (e: Entry, b: Bullet, included: boolean) =>
    setPending((p) => ({ ...p, bullets: { ...p.bullets, [b.id]: { ...p.bullets[b.id], entry: e.id, included } } }));
  const setUse = (e: Entry, b: Bullet, use: Bullet['use']) =>
    setPending((p) => ({ ...p, bullets: { ...p.bullets, [b.id]: { ...p.bullets[b.id], entry: e.id, use } } }));
  const toggleEntry = (e: Entry, included: boolean) =>
    setPending((p) => ({ ...p, entries: { ...p.entries, [e.id]: included } }));
  const setSection = (name: 'summary' | 'skills', use: Bullet['use']) =>
    setPending((p) => ({ ...p, [name]: use }));

  if (!loaded) {
    return (
      <p className="row hint">
        <Spinner /> Loading…
      </p>
    );
  }
  const changes = pendingCount(pending);
  const fits = draft?.layout.fits ?? false;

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
              Keeps your master CV&apos;s layout and page count. The AI reads the posting, then picks and rewords your
              experiences, projects, Profil and skills for it, from your profile, never invented. Every rewrite is
              checked before it can be used. The job text and your profile (without name, email, phone) go to Eden AI.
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
            <Alert tone="warn">
              The job, your profile or your master CV changed since this was made. Tailor again to refresh it.
            </Alert>
          )}
          <Alert tone={fits ? 'success' : 'error'}>{layoutText(draft.layout)}</Alert>
          {draft.layout.warnings.map((w) => (
            <Alert key={w} tone="warn">
              {w}
            </Alert>
          ))}
          <div className="row">
            <Badge tone="accent">{draft.language === 'fr' ? 'French' : 'English'} · the job&apos;s language</Badge>
          </div>
          {draft.notes.length > 0 && (
            <Collapsible title="Notes from the tailoring" plain>
              {draft.notes.map((n) => (
                <p key={n} className="hint">
                  {n}
                </p>
              ))}
            </Collapsible>
          )}

          <Understanding draft={draft} />
          {draft.ats && <AtsCard ats={draft.ats} />}

          {draft.summary && (
            <SectionView
              title="Profil"
              icon="user"
              section={draft.summary}
              use={pending.summary ?? draft.summary.use}
              onUse={(u) => setSection('summary', u)}
            >
              <SummaryBody summary={draft.summary} use={pending.summary ?? draft.summary.use} />
            </SectionView>
          )}

          {draft.entries.map((e) => (
            <EntryView
              key={e.id}
              entry={e}
              included={includedOf(e)}
              onToggleEntry={(v) => toggleEntry(e, v)}
              bulletIncluded={(b) => bulletIncluded(e, b)}
              bulletUse={bulletUse}
              onToggleBullet={(b, v) => toggleBullet(e, b, v)}
              onUse={(b, u) => setUse(e, b, u)}
            />
          ))}

          {draft.skills && (
            <SectionView
              title="Skills"
              icon="wrench"
              section={draft.skills}
              use={pending.skills ?? draft.skills.use}
              onUse={(u) => setSection('skills', u)}
            >
              <SkillsBody skills={draft.skills} use={pending.skills ?? draft.skills.use} />
            </SectionView>
          )}

          {draft.review && <ReviewCard review={draft.review} />}

          <div className="action-bar">
            {changes > 0 ? (
              <>
                <Button variant="primary" busy={!!busy} onClick={apply} className="grow">
                  Apply {changes} change{changes === 1 ? '' : 's'}
                </Button>
                <Button disabled={!!busy} onClick={() => setPending(emptyPending())}>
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

type EntryProps = {
  entry: Entry;
  included: boolean;
  onToggleEntry: (included: boolean) => void;
  bulletIncluded: (b: Bullet) => boolean;
  bulletUse: (b: Bullet) => Bullet['use'];
  onToggleBullet: (b: Bullet, included: boolean) => void;
  onUse: (b: Bullet, use: Bullet['use']) => void;
};

function EntryView({ entry, included, onToggleEntry, bulletIncluded, bulletUse, onToggleBullet, onUse }: EntryProps) {
  const isProject = entry.kind === 'project';
  return (
    <div className={`cv-entry${included ? '' : ' off'}`}>
      <div className="cv-entry-head">
        <span className="entry-icon" aria-hidden="true">
          <Icon name={isProject ? 'target' : 'briefcase'} size={14} />
        </span>
        <div className="grow">
          <strong>{entry.title}</strong>
          {entry.subtitle && <div className="hint">{entry.subtitle}</div>}
          {isProject && entry.stack.length > 0 && <div className="hint">{entry.stack.join(' · ')}</div>}
        </div>
        {isProject && <Switch checked={included} onChange={onToggleEntry} label={`Include project ${entry.title}`} />}
      </div>
      <ul className="cv-bullets">
        {entry.bullets.map((b) => (
          <BulletView
            key={b.id}
            bullet={b}
            included={bulletIncluded(b)}
            use={bulletUse(b)}
            onToggle={(v) => onToggleBullet(b, v)}
            onUse={(u) => onUse(b, u)}
          />
        ))}
      </ul>
    </div>
  );
}

function BulletView(props: {
  bullet: Bullet;
  included: boolean;
  use: Bullet['use'];
  onToggle: (included: boolean) => void;
  onUse: (use: Bullet['use']) => void;
}) {
  const { bullet: b, included, use } = props;
  const refused = b.verification === 'rejected';
  const reworded = b.verification !== 'unchanged' && !refused;
  const uses = availableUses(b);
  return (
    <li className={`cv-bullet-item${included ? '' : ' off'}`}>
      <div className="cv-bullet">
        <Switch checked={included} onChange={props.onToggle} label="Keep this bullet" />
        <span className="grow">{shownText(b, use)}</span>
      </div>
      <div className="cv-meta">
        <Badge tone={refused ? 'bad' : b.verification === 'verified' ? 'ok' : 'neutral'}>{VERIFICATION_LABEL[b.verification]}</Badge>
        {uses.length > 1 && (
          <span className="mini-seg" role="group" aria-label="Wording">
            {uses.map((u) => (
              <button key={u} type="button" aria-pressed={u === use} onClick={() => props.onUse(u)}>
                {USE_LABEL[u]}
              </button>
            ))}
          </span>
        )}
        <span className="hint">priority {b.priority}</span>
      </div>
      {refused && (
        <Collapsible title={<span className="bad-text">Why the rewrite was refused</span>} defaultOpen plain>
          <ul className="points">
            {b.problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
          {b.judge && <div className="hint">AI judge: {b.judge}</div>}
          <div className="quote">Refused: “{b.tailored}”</div>
        </Collapsible>
      )}
      {b.short_verification === 'rejected' && (
        <Collapsible title={<span className="bad-text">Why the one-line version was refused</span>} plain>
          <ul className="points">
            {b.short_problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
          <div className="quote">Refused: “{b.short}”</div>
        </Collapsible>
      )}
      {(reworded || use === 'short') && (
        <Collapsible title="What changed" plain>
          <p className="diff">
            {wordDiff(b.original, use === 'short' ? shownText(b, use) : b.tailored).map((part, i) => (
              <span key={i} className={`diff-${part.kind}`}>
                {part.text}{' '}
              </span>
            ))}
          </p>
          <div className="hint">Made from: {b.source_texts.join(' / ')}</div>
        </Collapsible>
      )}
    </li>
  );
}
