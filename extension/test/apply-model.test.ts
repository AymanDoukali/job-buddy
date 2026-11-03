import { describe, expect, it } from 'vitest';
import type { Proposal } from '../src/api/protocol';
import {
  buildItems,
  countWillFill,
  hasAnswer,
  initialEdit,
  initialEdits,
  rowsOf,
  summarize,
  willFill,
  writable,
} from '../src/apply/model';
import type { FrameScan, ScannedField } from '../src/apply/types';

const field = (patch: Partial<ScannedField>): ScannedField => ({
  id: 'f0',
  kind: 'text',
  input_type: 'text',
  label: 'Prénom',
  hint: '',
  name: '',
  element_id: '',
  autocomplete: '',
  placeholder: '',
  section: '',
  required: false,
  multiple: false,
  maxlength: null,
  accept: '',
  options: [],
  has_value: false,
  skip: null,
  fingerprint: 'x',
  ...patch,
});

const proposal = (patch: Partial<Proposal>): Proposal => ({
  id: '0:f0',
  key: 'identity.first_name',
  status: 'ready',
  value: 'Camille',
  confidence: 0.9,
  source: 'identity.full_name',
  note: '',
  sensitive: false,
  consent: false,
  ...patch,
});

const frames = (fields: ScannedField[]): FrameScan[] => [
  {
    frameId: 0,
    scan: {
      page: 'https://x.example.fr/apply',
      title: '',
      site: 'other',
      fields,
      signals: { captcha: false, tracksTyping: false, embedded: [], otherForms: 0 },
    },
  },
];

const rows = (fields: ScannedField[], proposals: Proposal[]) => rowsOf(frames(fields), proposals);

describe('initial edits', () => {
  it('pre-accepts confident profile answers and nothing else', () => {
    const r = rows(
      [field({ id: 'f0' }), field({ id: 'f1' }), field({ id: 'f2' }), field({ id: 'f3', has_value: true })],
      [
        proposal({ id: '0:f0' }),
        proposal({ id: '0:f1', status: 'review' }),
        proposal({ id: '0:f2', status: 'needs_input', value: null }),
        proposal({ id: '0:f3' }),
      ],
    );
    const edits = initialEdits(r);
    expect(r.map((x) => edits[x.key]!.accepted)).toEqual([true, false, false, false]);
  });

  it('never accepts skipped, unsupported or file fields', () => {
    const r = rows(
      [field({ id: 'f0', skip: 'password' }), field({ id: 'f1', kind: 'file' }), field({ id: 'f2' })],
      [proposal({ id: '0:f0', status: 'skipped' }), proposal({ id: '0:f1', status: 'unsupported' }), proposal({ id: '0:f2', status: 'unsupported' })],
    );
    expect(r.map(writable)).toEqual([false, false, false]);
    expect(r.every((x) => !initialEdit(x).accepted)).toBe(true);
  });

  it('works without any proposal (the server was unreachable)', () => {
    const r = rows([field({})], []);
    expect(initialEdit(r[0]!).accepted).toBe(false);
    expect(countWillFill(r, initialEdits(r))).toBe(0);
  });
});

describe('what will be filled', () => {
  it('needs both the user\'s tick and an answer', () => {
    const r = rows([field({})], [proposal({})])[0]!;
    expect(willFill(r, { accepted: true, value: 'Camille', values: [], checked: false })).toBe(true);
    expect(willFill(r, { accepted: false, value: 'Camille', values: [], checked: false })).toBe(false);
    expect(willFill(r, { accepted: true, value: '  ', values: [], checked: false })).toBe(false);
  });

  it('reads the answer from the right place for each kind', () => {
    const group = rows([field({ kind: 'checkbox-group' })], [])[0]!;
    expect(hasAnswer(group, { accepted: true, value: '', values: ['A'], checked: false })).toBe(true);
    expect(hasAnswer(group, { accepted: true, value: 'x', values: [], checked: false })).toBe(false);
    const box = rows([field({ kind: 'checkbox' })], [])[0]!;
    expect(hasAnswer(box, { accepted: true, value: '', values: [], checked: true })).toBe(true);
    expect(hasAnswer(box, { accepted: true, value: '', values: [], checked: false })).toBe(false);
  });

  it('builds the requests per frame, with overwrite only for fields that were already filled', () => {
    const f = [
      field({ id: 'f0' }),
      field({ id: 'f1', kind: 'checkbox-group' }),
      field({ id: 'f2', kind: 'checkbox' }),
      field({ id: 'f3', has_value: true }),
      field({ id: 'f4' }),
    ];
    const r = rows(f, []);
    const edits = Object.fromEntries(
      r.map((x) => [x.key, { accepted: true, value: 'v', values: ['A', 'B'], checked: true }]),
    );
    edits['0:f4']!.accepted = false;
    const items = buildItems(r, edits).get(0)!;
    expect(items).toEqual([
      { id: 'f0', overwrite: false, value: 'v' },
      { id: 'f1', overwrite: false, values: ['A', 'B'] },
      { id: 'f2', overwrite: false, checked: true },
      { id: 'f3', overwrite: true, value: 'v' },
    ]);
  });

  it('never sends a skipped field, even if the user ticked it', () => {
    const r = rows([field({ id: 'f0', skip: 'payment' })], [proposal({ id: '0:f0', status: 'skipped' })]);
    const edits = { '0:f0': { accepted: true, value: '4242', values: [], checked: false } };
    expect(buildItems(r, edits).size).toBe(0);
  });
});

describe('summarize', () => {
  it('says what happened in one line', () => {
    expect(
      summarize([
        { id: 'a', status: 'filled', detail: '' },
        { id: 'b', status: 'filled', detail: '' },
        { id: 'c', status: 'unchanged', detail: '' },
        { id: 'd', status: 'failed', detail: '' },
      ]),
    ).toBe('2 filled, 1 left as they were, 1 could not be set');
    expect(summarize([])).toBe('nothing to fill');
  });
});
