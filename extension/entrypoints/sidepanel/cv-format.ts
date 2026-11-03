import type { CvDraft, CvEdits, JobOut } from '../../src/api/protocol';

type Layout = CvDraft['layout'];
type Bullet = CvDraft['entries'][number]['bullets'][number];

export type DiffPart = { text: string; kind: 'same' | 'add' | 'del' };

/** Word-level diff (longest common subsequence): what the rewrite kept, removed and added. */
export function wordDiff(before: string, after: string): DiffPart[] {
  const a = before.split(/\s+/).filter(Boolean);
  const b = after.split(/\s+/).filter(Boolean);
  // lcs[i][j] = length of the longest common subsequence of a[i..] and b[j..]
  const lcs = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      lcs[i]![j] = a[i] === b[j] ? lcs[i + 1]![j + 1]! + 1 : Math.max(lcs[i + 1]![j]!, lcs[i]![j + 1]!);
    }
  }
  const parts: DiffPart[] = [];
  const push = (kind: DiffPart['kind'], word: string) => {
    const last = parts[parts.length - 1];
    if (last && last.kind === kind) last.text += ` ${word}`;
    else parts.push({ text: word, kind });
  };
  let i = 0;
  let j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      push('same', a[i]!);
      i++;
      j++;
    } else if (j < b.length && (i === a.length || lcs[i]![j + 1]! >= lcs[i + 1]![j]!)) {
      push('add', b[j]!);
      j++;
    } else {
      push('del', a[i]!);
      i++;
    }
  }
  return parts;
}

export const VERIFICATION_LABEL: Record<Bullet['verification'], string> = {
  unchanged: 'Your wording',
  verified: 'Reworded · checked',
  rejected: 'Rewrite refused · your wording kept',
};

/** The text that ends up on the CV for a bullet, given what the user has toggled. */
export function shownText(b: Bullet, use: Bullet['use']): string {
  if (use === 'short') return b.short ?? b.original;
  return use === 'tailored' ? b.tailored : b.original;
}

export const USE_LABEL: Record<Bullet['use'], string> = {
  original: 'Your wording',
  tailored: 'Rewrite',
  short: 'One line',
};

/** The wordings the user may switch a bullet to: a refused rewrite or one-liner is never offered. */
export function availableUses(b: Bullet): Bullet['use'][] {
  const uses: Bullet['use'][] = ['original'];
  if (b.verification === 'verified') uses.push('tailored');
  if (b.short && b.short_verification === 'verified') uses.push('short');
  return uses;
}

/** One line on whether the CV still looks like the master. */
export function layoutText(l: Layout): string {
  const pages = (n: number) => `${n} page${n === 1 ? '' : 's'}`;
  if (!l.fits) return `Does not fit the master's layout: ${pages(l.pages)} (master: ${pages(l.master_pages)})`;
  const free = l.free_pt == null ? '' : ` · ${l.free_pt.toFixed(1)} pt free`;
  const master = l.master_free_pt == null ? '' : ` (master: ${l.master_free_pt.toFixed(1)} pt)`;
  return `${pages(l.pages)}, like your master${free}${master}`;
}

export type Pending = {
  entries: Record<string, boolean>;
  bullets: Record<string, { entry: string; included?: boolean; use?: Bullet['use'] }>;
  summary?: Bullet['use'];
  skills?: Bullet['use'];
};

export const emptyPending = (): Pending => ({ entries: {}, bullets: {} });

export function pendingCount(p: Pending): number {
  return Object.keys(p.entries).length + Object.keys(p.bullets).length + (p.summary ? 1 : 0) + (p.skills ? 1 : 0);
}

/** The pending changes in the shape the server takes, grouped by entry. */
export function toEdits(p: Pending): CvEdits {
  const byEntry = new Map<string, { id: string; included?: boolean; bullets: { id: string; included?: boolean; use?: Bullet['use'] }[] }>();
  const entry = (id: string) => {
    let e = byEntry.get(id);
    if (!e) byEntry.set(id, (e = { id, bullets: [] }));
    return e;
  };
  for (const [id, included] of Object.entries(p.entries)) entry(id).included = included;
  for (const [id, change] of Object.entries(p.bullets)) {
    const { entry: owner, ...rest } = change;
    entry(owner).bullets.push({ id, ...rest });
  }
  const edits: CvEdits = { entries: [...byEntry.values()] };
  if (p.summary) edits.summary = { use: p.summary };
  if (p.skills) edits.skills = { use: p.skills };
  return edits;
}

type Summary = NonNullable<CvDraft['summary']>;
type Skills = NonNullable<CvDraft['skills']>;
type Ats = NonNullable<CvDraft['ats']>;
type Requirement = NonNullable<CvDraft['brief']>['requirements'][number];

/** The wordings of the Profil or the Skills block the user may switch to (never a refused one). */
export function sectionUses(s: Summary | Skills): Bullet['use'][] {
  const uses: Bullet['use'][] = ['original'];
  if (s.tailored && s.verification === 'verified') uses.push('tailored');
  if (s.short && s.short_verification === 'verified') uses.push('short');
  return uses;
}

/** The Profil as it reads for a wording. */
export function summaryText(s: Summary, use: Bullet['use']): string {
  return (use === 'tailored' ? s.tailored : use === 'short' ? s.short : null) ?? s.original;
}

/** The Skills block as it reads for a wording: one "Label: a, b" line per column. */
export function skillsLines(k: Skills, use: Bullet['use']): string[] {
  const columns = (use === 'tailored' ? k.tailored : use === 'short' ? k.short : null) ?? k.original;
  return columns.map((c) => `${c.label}: ${c.items.join(', ')}`);
}

/** One line on how many of the posting's must-have keywords the CV words, against the master. */
export function atsLine(a: Ats): string {
  if (a.must_total === 0) return 'The posting names no keyword to look for.';
  return `Must-have keywords worded on the CV: ${a.must_in_cv}/${a.must_total} (your master: ${a.must_in_master}/${a.must_total})`;
}

/** covered: on the CV. missing: your profile can back it but the CV does not word it. gap: it cannot. */
export function atsState(item: Ats['items'][number]): 'covered' | 'missing' | 'gap' {
  if (item.in_cv) return 'covered';
  return item.level === 'none' ? 'gap' : 'missing';
}

export const LEVEL_LABEL: Record<string, string> = {
  demonstrated: 'shown in your experience',
  listed: 'in your skills',
  declared: 'declared only',
  none: 'not in your profile',
  unmapped: 'a proof, not a keyword',
};

export const IMPORTANCE_LABEL: Record<string, string> = {
  must: 'must',
  should: 'expected',
  nice: 'a plus',
};

/** A safe file name for the CV of a job: "CV-Acme-Ingenieur-IA". */
export function cvFileName(job: Pick<JobOut, 'company' | 'title'>): string {
  const base = `${job.company ?? ''} ${job.title}`
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^A-Za-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 60);
  return `CV-${base || 'job'}`;
}
