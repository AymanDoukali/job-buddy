import type { ReactNode } from 'react';

export function Field({
  label,
  value,
  onChange,
  type = 'text',
  placeholder,
  wide,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  type?: 'text' | 'month' | 'number' | 'email' | 'url';
  placeholder?: string;
  wide?: boolean;
}) {
  return (
    <label className={wide ? 'field wide' : 'field'}>
      <span>{label}</span>
      <input type={type} value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

export function Area({
  label,
  value,
  onChange,
  rows = 4,
  hint,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  rows?: number;
  hint?: string;
}) {
  return (
    <label className="field wide">
      <span>
        {label}
        {hint && <em> — {hint}</em>}
      </span>
      <textarea rows={rows} value={value} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

/** "Current position" checkbox + month input for an `end` date (null = current). */
export function EndMonth({ value, onChange }: { value: string | null | undefined; onChange: (v: string | null) => void }) {
  return (
    <div className="field">
      <span>End</span>
      <div className="inline">
        <input
          type="month"
          disabled={value == null}
          value={value ?? ''}
          onChange={(e) => onChange(e.target.value || null)}
        />
        <label className="check">
          <input type="checkbox" checked={value == null} onChange={(e) => onChange(e.target.checked ? null : new Date().toISOString().slice(0, 7))} />
          current
        </label>
      </div>
    </div>
  );
}

/** A reorderable list of cards. `render` draws one item's fields. */
export function ListSection<T>({
  title,
  items,
  onChange,
  make,
  label,
  render,
  hint,
}: {
  title: string;
  items: T[];
  onChange: (items: T[]) => void;
  make: () => T;
  label: (item: T) => string;
  render: (item: T, update: (patch: Partial<T>) => void) => ReactNode;
  hint?: string;
}) {
  const move = (i: number, d: -1 | 1) => {
    const next = [...items];
    const j = i + d;
    if (j < 0 || j >= next.length) return;
    [next[i], next[j]] = [next[j]!, next[i]!];
    onChange(next);
  };
  return (
    <details open className="section">
      <summary>
        {title} <span className="count">{items.length}</span>
      </summary>
      {hint && <p className="hint">{hint}</p>}
      {items.map((item, i) => (
        <div className="card" key={(item as { id?: string }).id ?? i}>
          <div className="card-head">
            <strong>{label(item) || `(untitled ${title.toLowerCase()})`}</strong>
            <span className="actions">
              <button type="button" onClick={() => move(i, -1)} disabled={i === 0} aria-label="Move up">↑</button>
              <button type="button" onClick={() => move(i, 1)} disabled={i === items.length - 1} aria-label="Move down">↓</button>
              <button
                type="button"
                onClick={() => onChange(items.filter((_, k) => k !== i))}
                aria-label="Remove"
              >
                ✕
              </button>
            </span>
          </div>
          <div className="grid">
            {render(item, (patch) => onChange(items.map((x, k) => (k === i ? { ...x, ...patch } : x))))}
          </div>
        </div>
      ))}
      <button type="button" className="add" onClick={() => onChange([...items, make()])}>
        + Add
      </button>
    </details>
  );
}
