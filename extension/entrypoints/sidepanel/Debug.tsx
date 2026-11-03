import { useState } from 'react';
import { send } from '../../src/api/protocol';
import { formatScans } from '../../src/apply/format';
import { Button } from '../../src/ui/kit';

/** Copies the page text the extractors see, for bug reports. Only on click, only to the clipboard. */
export function Debug({ tabId }: { tabId: number | null }) {
  const [msg, setMsg] = useState('');
  const [text, setText] = useState('');
  const [formMsg, setFormMsg] = useState('');
  const [formText, setFormText] = useState('');

  const copy = async () => {
    if (tabId == null) return;
    setMsg('');
    const res = await send({ type: 'dump', tabId });
    if (!res.ok) return setMsg(res.message);
    setText(res.text);
    try {
      await navigator.clipboard.writeText(res.text);
      setMsg(`Copied ${res.text.length.toLocaleString()} characters.`);
    } catch {
      setMsg('Could not use the clipboard: select the text below and copy it.');
    }
  };

  const copyForm = async () => {
    if (tabId == null) return;
    setFormMsg('');
    const res = await send({ type: 'apply:scan', tabId });
    if (!res.ok) return setFormMsg(res.message);
    const out = formatScans(res.frames);
    setFormText(out);
    try {
      await navigator.clipboard.writeText(out);
      setFormMsg(`Copied the structure of ${res.frames.reduce((n, f) => n + f.scan.fields.length, 0)} fields.`);
    } catch {
      setFormMsg('Could not use the clipboard: select the text below and copy it.');
    }
  };

  return (
    <div className="stack-sm">
      <h3>Form structure for bug reports</h3>
      <Button size="sm" icon="clipboard" onClick={copyForm} disabled={tabId == null} className="self-start">
        Copy form structure
      </Button>
      <p className="hint">
        Copies the labels, types and options of the application form on this tab, never the values typed in it. Use it
        when a form is read wrongly.
      </p>
      {formMsg && (
        <p className="hint" role="status">
          {formMsg}
        </p>
      )}
      {formText && <textarea readOnly value={formText} rows={6} onFocus={(e) => e.currentTarget.select()} />}
      <h3>Page text for bug reports</h3>
      <Button size="sm" icon="copy" onClick={copy} disabled={tabId == null} className="self-start">
        Copy page text
      </Button>
      <p className="hint">
        Copies the text Job Buddy reads on this tab, to share when extraction is wrong. It can contain personal details
        (your name, connections): check it before sharing.
      </p>
      {msg && (
        <p className="hint" role="status">
          {msg}
        </p>
      )}
      {text && <textarea readOnly value={text} rows={6} onFocus={(e) => e.currentTarget.select()} />}
    </div>
  );
}
