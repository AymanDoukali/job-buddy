import type { ThemeChoice } from '../api/storage';
import { Icon, type IconName } from './Icon';
import { nextTheme, useTheme } from './theme';

const META: Record<ThemeChoice, { icon: IconName; label: string }> = {
  system: { icon: 'monitor', label: 'Match system' },
  light: { icon: 'sun', label: 'Light' },
  dark: { icon: 'moon', label: 'Dark' },
};

/** One button that cycles system -> light -> dark. The icon shows the current choice. */
export function ThemeSwitch() {
  const [choice, setChoice] = useTheme();
  const next = nextTheme(choice);
  return (
    <button
      type="button"
      className="btn btn-ghost btn-icon btn-sm"
      onClick={() => setChoice(next)}
      title={`Theme: ${META[choice].label}. Click for ${META[next].label}.`}
      aria-label={`Theme: ${META[choice].label}. Switch to ${META[next].label}.`}
    >
      <Icon name={META[choice].icon} />
    </button>
  );
}
