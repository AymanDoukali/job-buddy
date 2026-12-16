import { useCallback, useEffect, useState } from 'react';
import { send, type LetterOut } from '../../src/api/protocol';
import { Alert, Badge, Button, Empty, Spinner } from '../../src/ui/kit';
import { deliver } from './CvPanel';

type Text = { subject: string; unit: string; paragraphs: string[] };

const textOf = (l: LetterOut): Text => ({ subject: l.subject, unit: l.unit, paragraphs: l.paragraphs });
const same = (a: Text, b: Text) =>
  a.subject === b.subject && a.unit === b.unit && a.paragraphs.length === b.paragraphs.length && a.paragraphs.every((p, i) => p === b.paragraphs[i]);

/** The cover letter of a job: the AI writes it from the posting and your profile, you edit it, then download it as Word. */
export function LetterPanel({ jobId }: { jobId: number }) {
  const [letter, setLetter] = useState<LetterOut | null>(null);
  const [text, setText] = useState<Text>({ subject: '', unit: '', paragraphs: [] });
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [copied, setCopied] = useState(false);

  const show = (l: LetterOut) => {
    setLetter(l);
    setText(textOf(l));
  };

  const load = useCallback(async () => {
    const res = await send({ type: 'letter:get', jobId });
    if (res.ok && res.letter) show(res.letter);
    else if (!res.ok) setError(res.message);
    setLoaded(true);
  }, [jobId]);

  useEffect(() => {
    setLetter(null);
    setError('');
    setLoaded(false);
    load();
  }, [load]);

  const changed = !!letter && !same(text, textOf(letter));

  const write = async (force: boolean) => {
    if (force && (changed || letter?.edited) && !window.confirm('Write a new letter? Your edits to this one will be replaced.')) return;
    setBusy('Writing… the AI reads the posting and your profile, then checks the letter (about 30 seconds).');
    setError('');
    const res = await send({ type: 'letter:write', jobId, force });
    if (res.ok) show(res.letter);
    else setError(res.message);
    setBusy('');
  };

  const save = async (): Promise<boolean> => {
    setBusy('Saving…');
    setError('');
    const res = await send({ type: 'letter:update', jobId, edits: text });
    if (res.ok) show(res.letter);
    else setError(res.message);
    setBusy('');
    return res.ok;
  };

  const download = async (kind: 'docx' | 'pdf') => {
    if (!letter || (changed && !(await save()))) return;
    setBusy(kind === 'pdf' ? 'Making the PDF with Word…' : 'Preparing the file…');
    setError('');
    const res = await send({ type: 'letter:file', jobId, kind });
    if (res.ok) deliver(res, letter.filename.replace(/\.docx$/, `.${kind}`), false);
    else setError(res.message);
    setBusy('');
  };

  const copy = async () => {
    await navigator.clipboard.writeText(text.paragraphs.join('\n\n'));
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const setParagraph = (i: number, v: string) => setText((t) => ({ ...t, paragraphs: t.paragraphs.map((p, j) => (j === i ? v : p)) }));

  if (!loaded) {
    return (
      <p className="row hint">
        <Spinner /> Loading…
      </p>
    );
  }

  return (
    <section className="stack" aria-live="polite">
      {!letter && (
        <>
          <Empty icon="mail" title="Write a cover letter for this job">
            The AI reads the posting and your profile and writes a short, sober letter in the posting&apos;s language, using only what your
            profile says. You edit it here, then download it as a PDF or a Word file in the layout of your own model letter. Your name, email and
            phone are never sent: they are added to the file afterwards.
          </Empty>
          <Button variant="primary" block icon="sparkles" busy={!!busy} onClick={() => write(false)}>
            {busy ? 'Writing…' : 'Write the letter'}
          </Button>
        </>
      )}

      {letter && (
        <>
          {letter.stale && (
            <Alert tone="warn">
              The job or your profile changed since this letter was written. Write it again to refresh it (your edits would be replaced).
            </Alert>
          )}
          {!letter.company && (
            <Alert tone="warn">No company name was found for this job: the recipient block will be empty. Fill it with Edit in Overview.</Alert>
          )}
          {letter.to_check.length > 0 ? (
            <Alert tone="warn">
              <strong>Points to check before you send it</strong>
              <ul className="points">
                {letter.to_check.map((c) => (
                  <li key={c}>{c}</li>
                ))}
              </ul>
            </Alert>
          ) : (
            <Badge tone="ok">Nothing flagged: the checks found nothing beyond your profile</Badge>
          )}

          <div className="stack-sm job-editor">
            <label className="field wide">
              <span>Subject</span>
              <input value={text.subject} onChange={(e) => setText((t) => ({ ...t, subject: e.target.value }))} />
            </label>
            <label className="field wide">
              <span>Team or department (optional)</span>
              <input value={text.unit} placeholder="Left empty when the posting does not name one" onChange={(e) => setText((t) => ({ ...t, unit: e.target.value }))} />
            </label>
            {text.paragraphs.map((p, i) => (
              <label className="field wide" key={i}>
                <span>Paragraph {i + 1}</span>
                <textarea rows={Math.max(3, Math.ceil(p.length / 48))} value={p} onChange={(e) => setParagraph(i, e.target.value)} />
              </label>
            ))}
          </div>
          <p className="hint">
            Recipient: {[letter.company, text.unit, letter.city].filter(Boolean).join(' · ') || '—'}. The greeting, closing formula,
            signature, date and your contact details are added to the Word file.
            {letter.sources.length > 0 && <> Based on: {letter.sources.join(', ')}.</>}
          </p>

          <div className="row">
            <Button variant="primary" icon="download" disabled={!!busy} onClick={() => download('pdf')} className="grow">
              Download PDF
            </Button>
            <Button icon="download" disabled={!!busy} onClick={() => download('docx')}>
              Word
            </Button>
            <Button icon="copy" onClick={copy}>
              {copied ? 'Copied' : 'Copy text'}
            </Button>
          </div>
          <div className="row">
            <Button icon="check" disabled={!changed || !!busy} onClick={save}>
              Save edits
            </Button>
            <Button icon="refresh" disabled={!!busy} onClick={() => write(true)}>
              Write again
            </Button>
            {letter.edited && <Badge tone="accent">Edited by you</Badge>}
          </div>
        </>
      )}

      {busy && (
        <p className="row hint">
          <Spinner /> {busy}
        </p>
      )}
      {error && <Alert tone="error">{error}</Alert>}
    </section>
  );
}
