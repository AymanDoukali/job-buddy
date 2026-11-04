import { useEffect, useState } from 'react';
import { themeItem, type ThemeChoice } from '../api/storage';

const MIRROR_KEY = 'job-buddy:theme';

export const THEME_ORDER: ThemeChoice[] = ['system', 'light', 'dark'];

function valid(v: unknown): v is ThemeChoice {
  return v === 'system' || v === 'light' || v === 'dark';
}

/** Puts the choice on <html>: `system` removes the attribute so the OS setting applies. */
export function applyTheme(choice: ThemeChoice, root: HTMLElement = document.documentElement): void {
  if (choice === 'system') root.removeAttribute('data-theme');
  else root.setAttribute('data-theme', choice);
}

/** extension storage is async; a copy in localStorage lets the page paint in the right theme at once. */
function mirrored(): ThemeChoice | null {
  try {
    const v = localStorage.getItem(MIRROR_KEY);
    return valid(v) ? v : null;
  } catch {
    return null; // blocked storage: the first paint follows the OS, then the stored choice applies
  }
}

function mirror(choice: ThemeChoice): void {
  try {
    localStorage.setItem(MIRROR_KEY, choice);
  } catch {
    /* not remembered for the first paint; the extension storage still holds it */
  }
}

/** Call once before rendering. Applies the stored choice and keeps every open page in sync with it. */
export function initTheme(): void {
  const first = mirrored();
  if (first) applyTheme(first);
  const sync = (choice: ThemeChoice) => {
    applyTheme(choice);
    mirror(choice);
  };
  themeItem.getValue().then(sync, () => {});
  themeItem.watch(sync);
}

export function nextTheme(choice: ThemeChoice): ThemeChoice {
  return THEME_ORDER[(THEME_ORDER.indexOf(choice) + 1) % THEME_ORDER.length] ?? 'system';
}

export function useTheme(): [ThemeChoice, (c: ThemeChoice) => void] {
  const [choice, setChoice] = useState<ThemeChoice>(() => mirrored() ?? 'system');
  useEffect(() => {
    let live = true;
    themeItem.getValue().then((v) => live && setChoice(v), () => {});
    const stop = themeItem.watch((v) => setChoice(v));
    return () => {
      live = false;
      stop();
    };
  }, []);
  const set = (c: ThemeChoice) => {
    setChoice(c);
    applyTheme(c);
    mirror(c);
    themeItem.setValue(c).catch(() => {});
  };
  return [choice, set];
}
