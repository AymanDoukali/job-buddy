import { useEffect, useRef, useState } from 'react';
import { send, type MasterInfo } from '../../src/api/protocol';
import { masterSummary, readPicked } from '../../src/cv/master-files';
import { Alert, Button } from '../../src/ui/kit';
import { Section } from './fields';

/** Import the LaTeX master CV (and its photo) that CV tailoring starts from. Independent of Save. */
export function MasterCv() {
  const [info, setInfo] = useState<MasterInfo | null>(null);
  const [msg, setMsg] = useState<{ tone: 'success' | 'error'; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    send({ type: 'master:get' }).then((res) => (res.ok ? setInfo(res.info) : setMsg({ tone: 'error', text: res.message })));
  }, []);

  const pick = async (list: FileList | null) => {
    const files = Array.from(list ?? []);
    if (input.current) input.current.value = '';
    if (!files.length) return;
    setBusy(true);
    setMsg(null);
    const picked = await readPicked(files);
    if (!picked.tex && !Object.keys(picked.assets).length) {
      setBusy(false);
      return setMsg({ tone: 'error', text: `Nothing to import: ${picked.skipped.join(', ')}.` });
    }
    const res = await send({
      type: 'master:put',
      tex: picked.tex?.text,
      filename: picked.tex?.name,
      assets: picked.assets,
    });
    setBusy(false);
    if (!res.ok) return setMsg({ tone: 'error', text: res.message });
    setInfo(res.info);
    const skipped = picked.skipped.length ? ` Skipped: ${picked.skipped.join(', ')}.` : '';
    setMsg({ tone: 'success', text: `Imported.${skipped}` });
  };

  const hasMaster = info != null && info.source !== 'none';
  return (
    <Section
      id="master-cv"
      title="Master CV (LaTeX)"
      icon="file"
      hint="The CV that tailoring starts from. Separate from the profile: no need to Save."
    >
      <div
        className={`dropzone${dragging ? ' dragging' : ''}${hasMaster ? ' has-file' : ''}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          pick(e.dataTransfer.files);
        }}
      >
        <div className="grow">
          <strong>{hasMaster ? 'Master CV imported' : 'Import your master CV'}</strong>
          {info && <p className="hint">{masterSummary(info)}</p>}
          {!hasMaster && <p className="hint">Drop your .tex file and its photo here, or choose them.</p>}
        </div>
        <Button
          variant={hasMaster ? 'secondary' : 'primary'}
          icon="upload"
          busy={busy}
          onClick={() => input.current?.click()}
        >
          {busy ? 'Checking…' : hasMaster ? 'Replace master…' : 'Import master…'}
        </Button>
        <input
          ref={input}
          type="file"
          multiple
          accept=".tex,.png,.jpg,.jpeg,.pdf"
          hidden
          onChange={(e) => pick(e.target.files)}
        />
      </div>
      <p className="hint">
        Import your <code>.tex</code> (with its <code>\cvexperience</code> and <code>\cvproject</code> entries) and its
        photo, picked together or one at a time. The file stays on this computer, is test-compiled before it replaces the
        previous one, and its layout is never changed. Importing a new one makes earlier tailored CVs stale.
      </p>
      {info?.source === 'config' && (
        <p className="hint">Using the path set in server/config.yaml. Import a file here to replace it.</p>
      )}
      {info?.warnings.map((w) => (
        <Alert key={w} tone="warn">
          {w}
        </Alert>
      ))}
      {msg && (
        <div role="status">
          <Alert tone={msg.tone}>{msg.text}</Alert>
        </div>
      )}
    </Section>
  );
}
