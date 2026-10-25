import { useEffect, useRef, useState } from 'react';
import { send, type MasterInfo } from '../../src/api/protocol';
import { masterSummary, readPicked } from '../../src/cv/master-files';

/** Import the LaTeX master CV (and its photo) that CV tailoring starts from. Independent of Save. */
export function MasterCv() {
  const [info, setInfo] = useState<MasterInfo | null>(null);
  const [msg, setMsg] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    send({ type: 'master:get' }).then((res) => (res.ok ? setInfo(res.info) : setMsg({ tone: 'bad', text: res.message })));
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
      return setMsg({ tone: 'bad', text: `Nothing to import: ${picked.skipped.join(', ')}.` });
    }
    const res = await send({
      type: 'master:put',
      tex: picked.tex?.text,
      filename: picked.tex?.name,
      assets: picked.assets,
    });
    setBusy(false);
    if (!res.ok) return setMsg({ tone: 'bad', text: res.message });
    setInfo(res.info);
    const skipped = picked.skipped.length ? ` Skipped: ${picked.skipped.join(', ')}.` : '';
    setMsg({ tone: 'ok', text: `Imported.${skipped}` });
  };

  return (
    <details open className="section">
      <summary>Master CV (LaTeX)</summary>
      <p className="hint">
        The CV that tailoring starts from. Import your <code>.tex</code> (with its <code>\cvexperience</code> and{' '}
        <code>\cvproject</code> entries) and its photo, picked together or one at a time. The file stays on this
        computer, is test-compiled before it replaces the previous one, and its layout is never changed. Importing a new
        one makes earlier tailored CVs stale. This is separate from the profile: no need to Save.
      </p>
      <div className="inline">
        <button type="button" onClick={() => input.current?.click()} disabled={busy}>
          {busy ? 'Checking…' : info && info.source !== 'none' ? 'Replace master…' : 'Import master…'}
        </button>
        <input
          ref={input}
          type="file"
          multiple
          accept=".tex,.png,.jpg,.jpeg,.pdf"
          hidden
          onChange={(e) => pick(e.target.files)}
        />
      </div>
      {info && <p className="hint">{masterSummary(info)}</p>}
      {info?.source === 'config' && (
        <p className="hint">Using the path set in server/config.yaml. Import a file here to replace it.</p>
      )}
      {info?.warnings.map((w) => (
        <p key={w} className="msg bad">
          {w}
        </p>
      ))}
      {msg && (
        <p className={`msg ${msg.tone}`} role="status">
          {msg.text}
        </p>
      )}
    </details>
  );
}
