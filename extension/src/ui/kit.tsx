import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { Icon, type IconName } from './Icon';

export function Spinner() {
  return <span className="spinner" aria-hidden="true" />;
}

type ButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'className'> & {
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
  size?: 'sm' | 'md' | 'lg';
  icon?: IconName;
  /** Shows a spinner in place of the icon and disables the button. */
  busy?: boolean;
  block?: boolean;
  /** Icon-only button: `label` becomes its accessible name and tooltip. */
  iconOnly?: boolean;
  label?: string;
  className?: string;
};

export function Button({
  variant = 'secondary',
  size = 'md',
  icon,
  busy,
  block,
  iconOnly,
  label,
  className = '',
  children,
  disabled,
  type = 'button',
  ...rest
}: ButtonProps) {
  const cls = [
    'btn',
    `btn-${variant}`,
    size !== 'md' && `btn-${size}`,
    block && 'btn-block',
    iconOnly && 'btn-icon',
    className,
  ]
    .filter(Boolean)
    .join(' ');
  return (
    <button
      type={type}
      className={cls}
      disabled={disabled || busy}
      aria-label={iconOnly ? label : undefined}
      title={iconOnly ? label : undefined}
      {...rest}
    >
      {busy ? <Spinner /> : icon && <Icon name={icon} size={size === 'sm' ? 14 : 16} />}
      {!iconOnly && children}
    </button>
  );
}

const ALERT_ICON: Record<'info' | 'warn' | 'error' | 'success', IconName> = {
  info: 'info',
  warn: 'alert',
  error: 'alert',
  success: 'check',
};

export function Alert({
  tone = 'info',
  children,
  className = '',
}: {
  tone?: 'info' | 'warn' | 'error' | 'success';
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={`alert alert-${tone} ${className}`.trim()} role={tone === 'error' ? 'alert' : undefined}>
      <Icon name={ALERT_ICON[tone]} size={15} />
      <div>{children}</div>
    </div>
  );
}

export function Badge({
  tone = 'neutral',
  children,
  title,
}: {
  tone?: 'neutral' | 'accent' | 'ok' | 'warn' | 'bad';
  children: ReactNode;
  title?: string;
}) {
  return (
    <span className={`badge${tone === 'neutral' ? '' : ` badge-${tone}`}`} title={title}>
      {children}
    </span>
  );
}

/** A styled <details>; the content stays mounted so lazy children keep their state. */
export function Collapsible({
  title,
  badge,
  defaultOpen,
  plain,
  children,
}: {
  title: ReactNode;
  badge?: ReactNode;
  defaultOpen?: boolean;
  plain?: boolean;
  children: ReactNode;
}) {
  return (
    <details className={`collapsible${plain ? ' plain' : ''}`} open={defaultOpen}>
      <summary>
        {title}
        {badge}
        <Icon name="chevron" size={16} className="chev" />
      </summary>
      <div className="collapsible-body">{children}</div>
    </details>
  );
}

export function Empty({ icon, title, children }: { icon: IconName; title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <span className="icon-wrap">
        <Icon name={icon} size={22} />
      </span>
      <strong>{title}</strong>
      {children && <p className="hint">{children}</p>}
    </div>
  );
}

/** Toggle switch for include/exclude choices; keeps a real checkbox underneath. */
export function Switch({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <span className="switch">
      <input
        type="checkbox"
        role="switch"
        aria-label={label}
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <i />
    </span>
  );
}

export function Progress({ value, tone }: { value: number; tone?: 'ok' | 'warn' | 'bad' }) {
  return (
    <span className={`progress${tone ? ` tone-${tone}` : ''}`} aria-hidden="true">
      <span style={{ width: `${Math.max(0, Math.min(100, value))}%` }} />
    </span>
  );
}
