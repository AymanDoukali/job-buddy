import type { components } from '../api/schema';

/**
 * The generated API types mark every field with a server-side default as optional. In the editor
 * every field is always present (see normalizeProfile), so derive the complete shape once here.
 */
type Complete<T> = T extends readonly (infer U)[]
  ? Complete<U>[]
  : T extends object
    ? { [K in keyof T]-?: Complete<T[K]> }
    : T;

export type Profile = Complete<components['schemas']['Profile']>;
export type Experience = Profile['experiences'][number];
export type Project = Profile['projects'][number];
export type Education = Profile['education'][number];
export type SkillGroup = Profile['skills'][number];
export type Language = Profile['languages'][number];
export type Certification = Profile['certifications'][number];
export type Preferences = Profile['preferences'];

/** Stable id for list items; CV blocks and tailoring refer to these later. */
export const newId = (): string => crypto.randomUUID().slice(0, 8);

export function emptyProfile(): Profile {
  return normalizeProfile({});
}

// --- tolerant readers: imports may come from hand edits or other tools -------------------------
const isObj = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v);
const str = (v: unknown): string => (typeof v === 'string' ? v.trim() : '');
const strs = (v: unknown): string[] =>
  Array.isArray(v) ? v.map(str).filter(Boolean) : [];
const objs = (v: unknown): Record<string, unknown>[] => (Array.isArray(v) ? v.filter(isObj) : []);

/** "2022-03" stays, "2022-3" is padded, anything else becomes null (unknown / current). */
export function month(v: unknown): string | null {
  const m = /^(\d{4})-(\d{1,2})$/.exec(str(v));
  if (!m) return null;
  const mm = Number(m[2]);
  return mm >= 1 && mm <= 12 ? `${m[1]}-${String(mm).padStart(2, '0')}` : null;
}

const id = (v: unknown): string => str(v) || newId();

/** Any JSON object -> a complete, valid Profile (unknown keys dropped, defaults filled). */
export function normalizeProfile(raw: unknown): Profile {
  if (!isObj(raw)) throw new Error('Expected a JSON object');
  const ident = isObj(raw.identity) ? raw.identity : {};
  const prefs = isObj(raw.preferences) ? raw.preferences : {};
  const modes = strs(prefs.remote_modes).filter((m): m is 'onsite' | 'hybrid' | 'remote' =>
    ['onsite', 'hybrid', 'remote'].includes(m),
  );
  const period = str(prefs.salary_period);
  const minSalary = Number(prefs.min_salary);

  return {
    summary: str(raw.summary),
    identity: {
      full_name: str(ident.full_name),
      email: str(ident.email),
      phone: str(ident.phone),
      location: str(ident.location),
      links: objs(ident.links).map((l) => ({ label: str(l.label), url: str(l.url) })),
    },
    experiences: objs(raw.experiences).map((e) => ({
      id: id(e.id),
      company: str(e.company),
      title: str(e.title),
      location: str(e.location),
      start: month(e.start),
      end: month(e.end),
      bullets: strs(e.bullets),
      skills: strs(e.skills),
    })),
    projects: objs(raw.projects).map((p) => ({
      id: id(p.id),
      name: str(p.name),
      url: str(p.url),
      description: str(p.description),
      start: month(p.start),
      end: month(p.end),
      bullets: strs(p.bullets),
      skills: strs(p.skills),
    })),
    education: objs(raw.education).map((e) => ({
      id: id(e.id),
      school: str(e.school),
      degree: str(e.degree),
      field: str(e.field),
      location: str(e.location),
      start: month(e.start),
      end: month(e.end),
      notes: str(e.notes),
    })),
    skills: objs(raw.skills).map((g) => ({ id: id(g.id), name: str(g.name), items: strs(g.items) })),
    languages: objs(raw.languages).map((l) => ({ name: str(l.name), level: str(l.level) })),
    certifications: objs(raw.certifications).map((c) => ({
      id: id(c.id),
      name: str(c.name),
      issuer: str(c.issuer),
      date: month(c.date),
    })),
    preferences: {
      target_titles: strs(prefs.target_titles),
      locations: strs(prefs.locations),
      remote_modes: modes,
      contract_types: strs(prefs.contract_types),
      min_salary: Number.isFinite(minSalary) && minSalary > 0 ? minSalary : null,
      salary_currency: str(prefs.salary_currency) || 'EUR',
      salary_period: (['hour', 'day', 'month', 'year'] as const).find((p) => p === period) ?? 'year',
      deal_breakers: strs(prefs.deal_breakers),
      notice_period: str(prefs.notice_period),
    },
  };
}

// --- text <-> list helpers for the editor's textareas -------------------------------------------
export const linesToList = (text: string): string[] =>
  text.split('\n').map((l) => l.trim()).filter(Boolean);
export const listToLines = (list: string[] | undefined): string => (list ?? []).join('\n');
/** "Python, SQL; Docker" -> ["Python","SQL","Docker"] (commas, semicolons or new lines). */
export const csvToList = (text: string): string[] =>
  text.split(/[,;\n]/).map((s) => s.trim()).filter(Boolean);
export const listToCsv = (list: string[] | undefined): string => (list ?? []).join(', ');

// --- adding a skill from a job match ------------------------------------------------------------
/** Skills added with the "+" button in a job match go here; the user can move them in the editor. */
export const ADDED_SKILLS_GROUP = { id: 'added-from-matches', name: 'Added from job matches' };

const foldSkill = (s: string): string =>
  s
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/\s+/g, ' ')
    .trim();

/** True when the skill is already listed in any group or in an experience/project (ignoring case and accents). */
export function hasSkill(profile: Profile, skill: string): boolean {
  const wanted = foldSkill(skill);
  const all = [
    ...profile.skills.flatMap((g) => g.items),
    ...profile.experiences.flatMap((e) => e.skills),
    ...profile.projects.flatMap((p) => p.skills),
  ];
  return all.some((s) => foldSkill(s) === wanted);
}

/** A copy of the profile with the skill added to the "Added from job matches" group (made if missing). */
export function withSkill(profile: Profile, skill: string): Profile {
  const name = skill.trim();
  if (!name || hasSkill(profile, name)) return profile;
  const exists = profile.skills.some((g) => g.id === ADDED_SKILLS_GROUP.id);
  const skills = exists
    ? profile.skills.map((g) => (g.id === ADDED_SKILLS_GROUP.id ? { ...g, items: [...g.items, name] } : g))
    : [...profile.skills, { ...ADDED_SKILLS_GROUP, items: [name] }];
  return { ...profile, skills };
}
