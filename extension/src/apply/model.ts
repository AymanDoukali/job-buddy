import type { AnswerIn, Proposal } from '../api/protocol';
import type { FillFile, FillItem } from './fill';
import type { FrameScan, ScannedField } from './types';

/** One question of the form with what Job Buddy proposes for it. */
export type Row = { key: string; frameId: number; field: ScannedField; proposal?: Proposal };

/** What the user has decided for a row: tick to include it, edit the value freely. */
export type Edit = { accepted: boolean; value: string; values: string[]; checked: boolean; remember: boolean };

export const rowKey = (frameId: number, id: string) => `${frameId}:${id}`;

export function rowsOf(frames: FrameScan[], proposals: Proposal[]): Row[] {
  const byId = new Map(proposals.map((p) => [p.id, p]));
  return frames.flatMap(({ frameId, scan }) =>
    scan.fields.map((field) => ({
      key: rowKey(frameId, field.id),
      frameId,
      field,
      proposal: byId.get(rowKey(frameId, field.id)),
    })),
  );
}

/** Rows Job Buddy can write to at all: never password/payment/ID..., a file only when it has a CV to attach. */
export function writable(row: Row): boolean {
  const status = row.proposal?.status;
  if (row.field.skip || status === 'skipped' || status === 'unsupported') return false;
  if (row.field.kind === 'file') return row.proposal?.cv_kind != null;
  return true;
}

export const isConsent = (row: Row) => row.proposal?.consent === true;
export const isFile = (row: Row) => row.field.kind === 'file';

/**
 * The starting point: every proposed answer is ticked, so one click fills the lot (the "check this" and
 * "AI draft" badges still tell the user what to read first). Left unticked: a field that already holds
 * something (never overwritten unless the user says so), a CV that is out of date, and rows with nothing to
 * write. Consent boxes are never ticked for the user.
 */
export function initialEdit(row: Row): Edit {
  const p = row.proposal;
  const edit: Edit = {
    accepted: false,
    value: p?.value ?? '',
    values: p?.values ?? [],
    checked: p?.checked ?? false,
    remember: false,
  };
  const proposed = p?.status === 'ready' || (p?.status === 'review' && !isFile(row));
  edit.accepted = proposed && writable(row) && !row.field.has_value && hasAnswer(row, { ...edit, accepted: true });
  return edit;
}

export function initialEdits(rows: Row[]): Record<string, Edit> {
  return Object.fromEntries(rows.map((r) => [r.key, initialEdit(r)]));
}

/**
 * Can this answer be remembered for next time? Only answers the user gives or corrects: questions with
 * no profile answer (including every sensitive one) and answers already saved. Values that come from the
 * profile are not copied into the saved answers (the profile stays the source of truth).
 */
export function rememberable(row: Row): boolean {
  if (!writable(row) || isConsent(row) || isFile(row) || row.field.kind === 'checkbox') return false;
  const p = row.proposal;
  return !!p && (p.status === 'needs_input' || p.sensitive || p.source === 'saved answer');
}

/** Is there something to write for this row? (A ticked row with an empty value writes nothing.) */
export function hasAnswer(row: Row, edit: Edit): boolean {
  if (!writable(row)) return false;
  switch (row.field.kind) {
    case 'file':
      return true;
    case 'checkbox-group':
      return edit.values.length > 0;
    case 'checkbox':
      return edit.checked;
    default:
      return edit.value.trim() !== '';
  }
}

export function willFill(row: Row, edit: Edit | undefined): boolean {
  return !!edit && edit.accepted && hasAnswer(row, edit);
}

/**
 * Required questions that will still be empty after the fill: the user is told before sending, so a form is
 * never submitted with a gap they did not know about. Fields Job Buddy never touches (a password) or that
 * already hold a value are not counted.
 */
export function missingRequired(rows: Row[], edits: Record<string, Edit>): Row[] {
  return rows.filter((r) => r.field.required && !r.field.skip && !r.field.has_value && !willFill(r, edits[r.key]));
}

export function countWillFill(rows: Row[], edits: Record<string, Edit>): number {
  return rows.filter((r) => willFill(r, edits[r.key])).length;
}

/** A CV to fetch before filling: the job's tailored PDF (draft) or the original one (master). */
export type CvNeed = { ref: string; draftId: number | null; name: string; kind: 'tailored' | 'master' };

export const cvRef = (p: Proposal) => (p.cv_kind === 'master' ? 'master' : `draft:${p.draft_id}`);

/** The CV files to fetch (one per distinct CV) for the upload fields the user ticked. */
export function neededFiles(rows: Row[], edits: Record<string, Edit>): CvNeed[] {
  const out = new Map<string, CvNeed>();
  for (const r of rows) {
    const p = r.proposal;
    if (!isFile(r) || !p?.cv_kind || !willFill(r, edits[r.key])) continue;
    out.set(cvRef(p), { ref: cvRef(p), draftId: p.draft_id ?? null, name: p.value ?? 'CV.pdf', kind: p.cv_kind });
  }
  return [...out.values()];
}

/** Is the ORIGINAL CV (not a tailored one) among the files about to be attached? The user is told. */
export function usesOriginalCv(rows: Row[], edits: Record<string, Edit>): boolean {
  return neededFiles(rows, edits).some((n) => n.kind === 'master');
}

/** The requests for the page, per frame, for the rows the user accepted. */
export function buildItems(
  rows: Row[],
  edits: Record<string, Edit>,
  files: Map<string, FillFile> = new Map(),
): Map<number, FillItem[]> {
  const out = new Map<number, FillItem[]>();
  for (const row of rows) {
    const edit = edits[row.key];
    if (!willFill(row, edit) || !edit) continue;
    const item: FillItem = { id: row.field.id, overwrite: row.field.has_value };
    if (isFile(row)) {
      const file = files.get(cvRef(row.proposal!));
      if (!file) continue; // the PDF could not be fetched: nothing to attach
      item.file = file;
    } else if (row.field.kind === 'checkbox-group') item.values = edit.values;
    else if (row.field.kind === 'checkbox') item.checked = edit.checked;
    else item.value = edit.value;
    out.set(row.frameId, [...(out.get(row.frameId) ?? []), item]);
  }
  return out;
}

/** The answers to remember: ticked "remember", rememberable, and actually written into the page. */
export function answersToSave(rows: Row[], edits: Record<string, Edit>, filled: Set<string>): AnswerIn[] {
  const out: AnswerIn[] = [];
  for (const row of rows) {
    const edit = edits[row.key];
    if (!edit?.remember || !rememberable(row) || !filled.has(row.key) || !row.field.fingerprint) continue;
    out.push({
      fingerprint: row.field.fingerprint,
      topic: row.proposal?.key ?? 'unknown',
      label: row.field.label,
      value: row.field.kind === 'checkbox-group' ? null : edit.value,
      values: row.field.kind === 'checkbox-group' ? edit.values : [],
    });
  }
  return out;
}

export type FillOutcome = { id: string; status: string; detail: string };

/** "12 filled, 1 could not be set": the one line after a fill. */
export function summarize(results: FillOutcome[]): string {
  const n = (s: string) => results.filter((r) => r.status === s).length;
  const parts = [
    n('filled') && `${n('filled')} filled`,
    n('unchanged') && `${n('unchanged')} left as they were`,
    n('failed') + n('missing') + n('refused') && `${n('failed') + n('missing') + n('refused')} could not be set`,
  ].filter(Boolean);
  return parts.length ? parts.join(', ') : 'nothing to fill';
}
