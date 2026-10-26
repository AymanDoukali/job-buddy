import { useRef, useState, type ReactNode } from 'react';
import { Icon, type IconName } from '../../src/ui/Icon';
import { Button } from '../../src/ui/kit';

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

/** "2022-03 → now" for the line under an item's title. */
export function dateRange(start: string | null | undefined, end: string | null | undefined): string {
  if (!start && !end) return '';
  return `${start ?? '?'} → ${end ?? 'now'}`;
}

/** A page section: anchor target for the side nav, with a title, an optional count and hint. */
export function Section({
  id,
  title,
  icon,
  count,
  hint,
  children,
}: {
  id: string;
  title: string;
  icon: IconName;
  count?: number;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <section id={id} className="panel" aria-labelledby={`${id}-title`}>
      <header className="panel-head">
        <span className="panel-icon" aria-hidden="true">
          <Icon name={icon} size={16} />
        </span>
        <h2 id={`${id}-title`}>{title}</h2>
        {count != null && <span className="count">{count}</span>}
      </header>
      {hint && <p className="hint">{hint}</p>}
      {children}
    </section>
  );
}

const CONFIRM_MS = 3000;

function ItemCard({
  title,
  meta,
  open,
  onToggle,
  controls,
  canUp,
  canDown,
  onMove,
  onRemove,
  children,
}: {
  title: string;
  meta?: string;
  /** undefined = always expanded, no toggle (short lists such as links and languages). */
  open?: boolean;
  onToggle: () => void;
  controls: string;
  canUp: boolean;
  canDown: boolean;
  onMove: (d: -1 | 1) => void;
  onRemove: () => void;
  children: ReactNode;
}) {
  const [armed, setArmed] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const remove = () => {
    if (!armed) {
      setArmed(true);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setArmed(false), CONFIRM_MS);
      return;
    }
    clearTimeout(timer.current);
    onRemove();
  };
  const collapsible = open !== undefined;
  const heading = (
    <>
      <strong className="truncate">{title}</strong>
      {meta && <span className="hint truncate">{meta}</span>}
    </>
  );
  return (
    <div className={`item${open === false ? ' collapsed' : ''}`}>
      <div className="item-head">
        {collapsible ? (
          <button type="button" className="item-toggle" aria-expanded={open} aria-controls={controls} onClick={onToggle}>
            <Icon name="chevron" size={16} className="chev" />
            <span className="item-title">{heading}</span>
          </button>
        ) : (
          <span className="item-title static">{heading}</span>
        )}
        <span className="actions">
          <Button variant="ghost" size="sm" iconOnly icon="up" label="Move up" disabled={!canUp} onClick={() => onMove(-1)} />
          <Button variant="ghost" size="sm" iconOnly icon="down" label="Move down" disabled={!canDown} onClick={() => onMove(1)} />
          <Button
            variant="danger"
            size="sm"
            iconOnly={!armed}
            icon="trash"
            label="Remove"
            className={armed ? 'armed' : 'ghost-danger'}
            onClick={remove}
          >
            {armed ? 'Remove?' : null}
          </Button>
        </span>
      </div>
      {open !== false && (
        <div className="grid item-body" id={controls}>
          {children}
        </div>
      )}
    </div>
  );
}

/** A reorderable list of cards. `render` draws one item's fields. Items with an id start collapsed. */
export function ListSection<T>({
  id,
  title,
  noun,
  icon,
  items,
  onChange,
  make,
  label,
  meta,
  render,
  hint,
}: {
  id: string;
  title: string;
  /** Singular for the add button and the empty title: "experience". */
  noun: string;
  icon: IconName;
  items: T[];
  onChange: (items: T[]) => void;
  make: () => T;
  label: (item: T) => string;
  meta?: (item: T) => string;
  render: (item: T, update: (patch: Partial<T>) => void) => ReactNode;
  hint?: string;
}) {
  const keyOf = (item: T, i: number) => (item as { id?: string }).id ?? `#${i}`;
  const collapsible = items.every((it) => (it as { id?: string }).id);
  const [openKeys, setOpenKeys] = useState<Set<string>>(new Set());

  const move = (i: number, d: -1 | 1) => {
    const next = [...items];
    const j = i + d;
    if (j < 0 || j >= next.length) return;
    [next[i], next[j]] = [next[j]!, next[i]!];
    onChange(next);
  };
  const toggle = (key: string) =>
    setOpenKeys((s) => {
      const n = new Set(s);
      if (!n.delete(key)) n.add(key);
      return n;
    });
  const add = () => {
    const item = make();
    const key = (item as { id?: string }).id;
    if (key) setOpenKeys((s) => new Set(s).add(key)); // a new item opens so it can be filled in
    onChange([...items, item]);
  };

  return (
    <Section id={id} title={title} icon={icon} count={items.length} hint={hint}>
      <div className="items">
        {items.length === 0 && <p className="empty-line">No {noun} yet.</p>}
        {items.map((item, i) => {
          const key = keyOf(item, i);
          return (
            <ItemCard
              key={key}
              title={label(item) || `(untitled ${noun})`}
              meta={meta?.(item)}
              open={collapsible ? openKeys.has(key) : undefined}
              onToggle={() => toggle(key)}
              controls={`${id}-item-${i}`}
              canUp={i > 0}
              canDown={i < items.length - 1}
              onMove={(d) => move(i, d)}
              onRemove={() => onChange(items.filter((_, k) => k !== i))}
            >
              {render(item, (patch) => onChange(items.map((x, k) => (k === i ? { ...x, ...patch } : x))))}
            </ItemCard>
          );
        })}
      </div>
      <Button className="add" icon="plus" onClick={add}>
        Add {noun}
      </Button>
    </Section>
  );
}
