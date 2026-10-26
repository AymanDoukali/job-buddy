import { useState } from 'react';
import { send } from '../../src/api/protocol';
import { Button } from '../../src/ui/kit';

/** Copies the page text the extractors see, for bug reports. Only on click, only to the clipboard. */
export function Debug({ tabId }: { tabId: number | null }) {
  const [msg, setMsg] = useState('');
  const [text, setText] = useState('');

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

  return (
    <div className="stack-sm">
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
