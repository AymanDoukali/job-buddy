import { useCallback, useEffect, useState } from 'react';
import { send, type CvDraft } from '../../src/api/protocol';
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
function deliver(file: { base64: string; mime: string }, name: string, open: boolean) {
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
    setBusy('Tailoring… the AI plans and checks the CV, then LaTeX builds it (about 30–60 seconds).');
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

  if (!loaded) return null;
  const changes = pendingCount(pending);
  const fits = draft?.layout.fits ?? false;

  return (
    <section className="cv">
      <h3>Tailored CV</h3>
      {!draft && (
        <>
          <button onClick={() => tailor(false)} disabled={!!busy}>
            Tailor my CV for this job
          </button>
          <p className="hint">
            Keeps your master CV&apos;s layout and page count. Only experiences and projects change: chosen, ordered, shortened
            and reworded to fit the page from your profile, never invented. The job text and your profile (without name, email, phone) go
            to Eden AI.
          </p>
        </>
      )}

      {draft && (
        <>
          {draft.stale && (
            <p className="warn-box">
              The job, your profile or your master CV changed since this was made. Tailor again to refresh it.
            </p>
          )}
          <p className={fits ? 'ok-text' : 'bad-text'}>
            <strong>{fits ? '✓' : '✗'}</strong> {layoutText(draft.layout)}
          </p>
          {draft.layout.warnings.map((w) => (
            <p key={w} className="warn-box">
              {w}
            </p>
          ))}
          {draft.notes.map((n) => (
            <p key={n} className="hint">
              {n}
            </p>
          ))}
          <p className="hint">Language: {draft.language === 'fr' ? 'French' : 'English'} (the job&apos;s).</p>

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

          <div className="row">
            <button onClick={apply} disabled={!!busy || changes === 0}>
              {changes ? `Apply ${changes} change${changes === 1 ? '' : 's'}` : 'No changes'}
            </button>
            <button className="secondary" onClick={() => setPending(emptyPending())} disabled={!!busy || changes === 0}>
              Undo
            </button>
          </div>
          <div className="row">
            <button onClick={() => download('pdf')} disabled={!!busy || !fits || changes > 0}>
              Open PDF
            </button>
            <button className="secondary" onClick={() => download('tex')} disabled={!!busy || changes > 0}>
              Download .tex
            </button>
            <button className="secondary" onClick={() => tailor(true)} disabled={!!busy}>
              Tailor again
            </button>
          </div>
          {changes > 0 && <p className="hint">Apply your changes to rebuild the CV before opening it.</p>}
        </>
      )}

      {busy && <p className="hint">{busy}</p>}
      {error && <p className="warn-box">{error}</p>}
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
  return (
    <div className={`cv-entry${included ? '' : ' off'}`}>
      <div className="cv-entry-head">
        {entry.kind === 'project' ? (
          <label>
            <input type="checkbox" checked={included} onChange={(ev) => onToggleEntry(ev.target.checked)} />{' '}
            <strong>{entry.title}</strong>
          </label>
        ) : (
          <strong>{entry.title}</strong>
        )}
        {entry.subtitle && <span className="hint"> · {entry.subtitle}</span>}
      </div>
      {entry.kind === 'project' && entry.stack.length > 0 && <div className="hint">{entry.stack.join(' · ')}</div>}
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
    <li className={included ? '' : 'off'}>
      <label className="cv-bullet">
        <input type="checkbox" checked={included} onChange={(ev) => props.onToggle(ev.target.checked)} />
        <span>{shownText(b, use)}</span>
      </label>
      <div className="cv-meta">
        <span className={`tag ${b.verification}`}>{VERIFICATION_LABEL[b.verification]}</span>
        {uses.length > 1 &&
          uses.map((u) => (
            <button key={u} className="link-small" disabled={u === use} onClick={() => props.onUse(u)}>
              {USE_LABEL[u]}
            </button>
          ))}
        <span className="hint">priority {b.priority}</span>
      </div>
      {refused && (
        <details open>
          <summary className="bad-text">Why the rewrite was refused</summary>
          <ul className="points">
            {b.problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
          {b.judge && <div className="hint">AI judge: {b.judge}</div>}
          <div className="quote">Refused: “{b.tailored}”</div>
        </details>
      )}
      {b.short_verification === 'rejected' && (
        <details>
          <summary className="bad-text">Why the one-line version was refused</summary>
          <ul className="points">
            {b.short_problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
          <div className="quote">Refused: “{b.short}”</div>
        </details>
      )}
      {(reworded || use === 'short') && (
        <details>
          <summary>What changed</summary>
          <p className="diff">
            {wordDiff(b.original, use === 'short' ? shownText(b, use) : b.tailored).map((part, i) => (
              <span key={i} className={`diff-${part.kind}`}>
                {part.text}{' '}
              </span>
            ))}
          </p>
          <div className="hint">Made from: {b.source_texts.join(' / ')}</div>
        </details>
      )}
    </li>
  );
}
