import type { KeyboardEvent, ReactNode } from 'react';
import { Icon, type IconName } from './Icon';

export type TabItem<T extends string> = { id: T; label: string; icon?: IconName; count?: number };

/** Accessible tab list (arrow keys, Home/End). `variant="segmented"` is the pill style for sub-tabs. */
export function Tabs<T extends string>({
  items,
  value,
  onChange,
  variant = 'bar',
  label,
  idPrefix,
}: {
  items: TabItem<T>[];
  value: T;
  onChange: (id: T) => void;
  variant?: 'bar' | 'segmented';
  label: string;
  idPrefix: string;
}): ReactNode {
  const onKey = (e: KeyboardEvent) => {
    const i = items.findIndex((t) => t.id === value);
    const next =
      e.key === 'ArrowRight' ? i + 1 : e.key === 'ArrowLeft' ? i - 1 : e.key === 'Home' ? 0 : e.key === 'End' ? items.length - 1 : -1;
    if (next < 0) return;
    e.preventDefault();
    const t = items[(next + items.length) % items.length]!;
    onChange(t.id);
    document.getElementById(`${idPrefix}-tab-${t.id}`)?.focus();
  };
  return (
    <div className={variant === 'segmented' ? 'segmented' : 'tabs'} role="tablist" aria-label={label} onKeyDown={onKey}>
      {items.map((t) => (
        <button
          key={t.id}
          id={`${idPrefix}-tab-${t.id}`}
          role="tab"
          type="button"
          className="tab"
          aria-selected={t.id === value}
          aria-controls={`${idPrefix}-panel`}
          tabIndex={t.id === value ? 0 : -1}
          onClick={() => onChange(t.id)}
        >
          {t.icon && <Icon name={t.icon} size={15} />}
          {t.label}
          {t.count != null && t.count > 0 && <span className="badge badge-accent">{t.count}</span>}
        </button>
      ))}
    </div>
  );
}

/** Wrapper that wires a tab panel to the tab list above. */
export function TabPanel({ idPrefix, active, children }: { idPrefix: string; active: string; children: ReactNode }) {
  return (
    <div id={`${idPrefix}-panel`} role="tabpanel" aria-labelledby={`${idPrefix}-tab-${active}`}>
      {children}
    </div>
  );
}
