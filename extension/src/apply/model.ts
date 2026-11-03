import type { Proposal } from '../api/protocol';
import type { FillItem } from './fill';
import type { FrameScan, ScannedField } from './types';

/** One question of the form with what Job Buddy proposes for it. */
export type Row = { key: string; frameId: number; field: ScannedField; proposal?: Proposal };

/** What the user has decided for a row: tick to include it, edit the value freely. */
export type Edit = { accepted: boolean; value: string; values: string[]; checked: boolean };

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

/** Rows Job Buddy can write to at all (never password/payment/ID..., never files for now). */
export function writable(row: Row): boolean {
  const status = row.proposal?.status;
  return !row.field.skip && row.field.kind !== 'file' && status !== 'skipped' && status !== 'unsupported';
}

export const isConsent = (row: Row) => row.proposal?.consent === true;

/** The starting point: confident profile answers are pre-accepted, everything else waits for the user. */
export function initialEdit(row: Row): Edit {
  const p = row.proposal;
  return {
    accepted: writable(row) && p?.status === 'ready' && !row.field.has_value,
    value: p?.value ?? '',
    values: p?.values ?? [],
    checked: p?.checked ?? false,
  };
}

export function initialEdits(rows: Row[]): Record<string, Edit> {
  return Object.fromEntries(rows.map((r) => [r.key, initialEdit(r)]));
}

/** Is there something to write for this row? (A ticked row with an empty value writes nothing.) */
export function hasAnswer(row: Row, edit: Edit): boolean {
  if (!writable(row)) return false;
  switch (row.field.kind) {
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

export function countWillFill(rows: Row[], edits: Record<string, Edit>): number {
  return rows.filter((r) => willFill(r, edits[r.key])).length;
}

/** The requests for the page, per frame, for the rows the user accepted. */
export function buildItems(rows: Row[], edits: Record<string, Edit>): Map<number, FillItem[]> {
  const out = new Map<number, FillItem[]>();
  for (const row of rows) {
    const edit = edits[row.key];
    if (!willFill(row, edit) || !edit) continue;
    const item: FillItem = { id: row.field.id, overwrite: row.field.has_value };
    if (row.field.kind === 'checkbox-group') item.values = edit.values;
    else if (row.field.kind === 'checkbox') item.checked = edit.checked;
    else item.value = edit.value;
    out.set(row.frameId, [...(out.get(row.frameId) ?? []), item]);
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
