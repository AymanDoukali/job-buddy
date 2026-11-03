import type { Site } from '../extractors/types';

/**
 * The user decides where autofill may run. Nothing is injected into a page while its site is off.
 * LinkedIn and Indeed start OFF (Job Buddy is read-only there by design); the user can switch them on.
 */
export type AutofillSettings = {
  /** Master switch. */
  enabled: boolean;
  /** Per-site override; a missing site uses its default. */
  sites: Partial<Record<Site, boolean>>;
  /** Let the AI draft answers to open questions after a scan (a missing value counts as on). */
  aiDrafts?: boolean;
};

export const SITE_DEFAULTS: Record<Site, boolean> = {
  linkedin: false,
  indeed: false,
  wttj: true,
  greenhouse: true,
  lever: true,
  workday: true,
  apec: true,
  francetravail: true,
  hellowork: true,
  other: true,
};

export const SITE_LABELS: Record<Site, string> = {
  linkedin: 'LinkedIn',
  indeed: 'Indeed',
  wttj: 'Welcome to the Jungle',
  greenhouse: 'Greenhouse',
  lever: 'Lever',
  workday: 'Workday',
  apec: 'APEC',
  francetravail: 'France Travail',
  hellowork: 'HelloWork',
  other: 'Other sites (company career pages...)',
};

export const DEFAULT_SETTINGS: AutofillSettings = { enabled: true, sites: {}, aiDrafts: true };

export const aiDraftsOn = (settings: AutofillSettings): boolean => settings.aiDrafts !== false;

export function siteAllowed(settings: AutofillSettings, site: Site): boolean {
  if (!settings.enabled) return false;
  return settings.sites[site] ?? SITE_DEFAULTS[site];
}

/** The settings with one site switched on or off (a site back at its default is not stored). */
export function withSite(settings: AutofillSettings, site: Site, on: boolean): AutofillSettings {
  const sites = { ...settings.sites };
  if (on === SITE_DEFAULTS[site]) delete sites[site];
  else sites[site] = on;
  return { ...settings, sites };
}
