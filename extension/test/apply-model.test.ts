import { describe, expect, it } from 'vitest';
import type { Proposal } from '../src/api/protocol';
import {
  answersToSave,
  buildItems,
  countWillFill,
  hasAnswer,
  initialEdit,
  initialEdits,
  missingRequired,
  neededFiles,
  usesOriginalCv,
  rememberable,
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
  it('ticks every proposed answer, but not empty rows or fields that already hold a value', () => {
    const r = rows(
      [
        field({ id: 'f0' }),
        field({ id: 'f1' }),
        field({ id: 'f2' }),
        field({ id: 'f3', has_value: true }),
        field({ id: 'f4' }),
        field({ id: 'f5', kind: 'textarea' }),
      ],
      [
        proposal({ id: '0:f0' }),
        proposal({ id: '0:f1', status: 'review' }),
        proposal({ id: '0:f2', status: 'needs_input', value: null }),
        proposal({ id: '0:f3' }),
        proposal({ id: '0:f4', status: 'review', value: '' }),
        proposal({ id: '0:f5', status: 'review', value: 'A short draft', source: 'AI draft', ai: 'draft' }),
      ],
    );
    const edits = initialEdits(r);
    expect(r.map((x) => edits[x.key]!.accepted)).toEqual([true, true, false, false, false, true]);
  });

  it('never ticks a consent box for the user', () => {
    const r = rows([field({ id: 'f0', kind: 'checkbox' })], [proposal({ id: '0:f0', status: 'user_only', value: null, consent: true })]);
    expect(initialEdit(r[0]!).accepted).toBe(false);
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
    expect(willFill(r, { accepted: true, value: 'Camille', values: [], checked: false, remember: false })).toBe(true);
    expect(willFill(r, { accepted: false, value: 'Camille', values: [], checked: false, remember: false })).toBe(false);
    expect(willFill(r, { accepted: true, value: '  ', values: [], checked: false, remember: false })).toBe(false);
  });

  it('reads the answer from the right place for each kind', () => {
    const group = rows([field({ kind: 'checkbox-group' })], [])[0]!;
    expect(hasAnswer(group, { accepted: true, value: '', values: ['A'], checked: false, remember: false })).toBe(true);
    expect(hasAnswer(group, { accepted: true, value: 'x', values: [], checked: false, remember: false })).toBe(false);
    const box = rows([field({ kind: 'checkbox' })], [])[0]!;
    expect(hasAnswer(box, { accepted: true, value: '', values: [], checked: true, remember: false })).toBe(true);
    expect(hasAnswer(box, { accepted: true, value: '', values: [], checked: false, remember: false })).toBe(false);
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
      r.map((x) => [x.key, { accepted: true, value: 'v', values: ['A', 'B'], checked: true, remember: false }]),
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
    const edits = { '0:f0': { accepted: true, value: '4242', values: [], checked: false, remember: false } };
    expect(buildItems(r, edits).size).toBe(0);
  });
});

describe('uploading the tailored CV', () => {
  const cvRow = (patch: Partial<Proposal> = {}) =>
    rows([field({ id: 'f0', kind: 'file', label: 'Votre CV' })], [proposal({ id: '0:f0', key: 'documents.resume', value: 'CV-Acme.pdf', draft_id: 7, cv_kind: 'tailored', ...patch })])[0]!;

  it('is writable only when there is a CV to attach, and is pre-accepted when it is fresh', () => {
    expect(writable(cvRow())).toBe(true);
    expect(initialEdit(cvRow()).accepted).toBe(true);
    expect(initialEdit(cvRow({ status: 'review' })).accepted).toBe(false);
    const none = rows([field({ id: 'f0', kind: 'file' })], [proposal({ id: '0:f0', status: 'needs_input', value: null })])[0]!;
    expect(writable(none)).toBe(false);
  });

  it('asks for the right file and attaches it under the name the plan chose', () => {
    const r = [cvRow()];
    const edits = initialEdits(r);
    expect(neededFiles(r, edits)).toEqual([{ ref: 'draft:7', draftId: 7, name: 'CV-Acme.pdf', kind: 'tailored' }]);
    const file = { name: 'CV-Acme.pdf', mime: 'application/pdf', base64: 'AAAA' };
    expect(buildItems(r, edits, new Map([['draft:7', file]])).get(0)).toEqual([{ id: 'f0', overwrite: false, file }]);
    // PDF could not be fetched: nothing to attach, nothing sent
    expect(buildItems(r, edits, new Map()).size).toBe(0);
    expect(usesOriginalCv(r, edits)).toBe(false);
  });

  it('does not ask for a CV the user did not tick', () => {
    const r = [cvRow({ status: 'review' })];
    expect(neededFiles(r, initialEdits(r))).toEqual([]);
  });

  it('falls back to the original CV and says so', () => {
    const r = [cvRow({ cv_kind: 'master', draft_id: null, value: 'CV-Camille-Dupont.pdf', source: 'master CV' })];
    const edits = initialEdits(r);
    expect(writable(r[0]!)).toBe(true);
    expect(edits['0:f0']!.accepted).toBe(true);
    expect(neededFiles(r, edits)).toEqual([{ ref: 'master', draftId: null, name: 'CV-Camille-Dupont.pdf', kind: 'master' }]);
    expect(usesOriginalCv(r, edits)).toBe(true);
    const file = { name: 'CV-Camille-Dupont.pdf', mime: 'application/pdf', base64: 'AAAA' };
    expect(buildItems(r, edits, new Map([['master', file]])).get(0)).toEqual([{ id: 'f0', overwrite: false, file }]);
  });

  it('does not announce the original CV when its row is not ticked', () => {
    const r = [cvRow({ cv_kind: 'master', draft_id: null, status: 'review' })];
    expect(usesOriginalCv(r, initialEdits(r))).toBe(false);
  });
});

describe('remembering answers', () => {
  const ask = (patch: Partial<Proposal> = {}, f: Partial<ScannedField> = {}) =>
    rows(
      [field({ id: 'f0', kind: 'select', label: 'Authorized to work?', fingerprint: 'aa11', options: [{ value: 'y', label: 'Yes' }], ...f })],
      [proposal({ id: '0:f0', key: 'sensitive.work_authorization', status: 'needs_input', value: null, sensitive: true, ...patch })],
    )[0]!;

  it('only offers to remember answers the profile cannot give', () => {
    expect(rememberable(ask())).toBe(true);
    expect(rememberable(ask({ sensitive: false, status: 'ready', source: 'identity.email' }))).toBe(false); // from the profile
    expect(rememberable(ask({ status: 'ready', source: 'saved answer' }))).toBe(true);
    expect(rememberable(ask({ consent: true }))).toBe(false);
    expect(rememberable(ask({}, { kind: 'file' }))).toBe(false);
  });

  it('saves only ticked, written answers, per question', () => {
    const r = [ask()];
    const edits = { '0:f0': { accepted: true, value: 'Yes', values: [], checked: false, remember: true } };
    expect(answersToSave(r, edits, new Set(['0:f0']))).toEqual([
      { fingerprint: 'aa11', topic: 'sensitive.work_authorization', label: 'Authorized to work?', value: 'Yes', values: [] },
    ]);
    expect(answersToSave(r, edits, new Set())).toEqual([]); // not written into the page
    expect(answersToSave(r, { '0:f0': { ...edits['0:f0']!, remember: false } }, new Set(['0:f0']))).toEqual([]);
  });

  it('saves a checkbox group as its list of options', () => {
    const r = [ask({}, { kind: 'checkbox-group' })];
    const edits = { '0:f0': { accepted: true, value: '', values: ['A', 'B'], checked: false, remember: true } };
    expect(answersToSave(r, edits, new Set(['0:f0']))[0]).toMatchObject({ value: null, values: ['A', 'B'] });
  });

  it('cannot save a question without a fingerprint', () => {
    const r = [ask({}, { fingerprint: '' })];
    const edits = { '0:f0': { accepted: true, value: 'Yes', values: [], checked: false, remember: true } };
    expect(answersToSave(r, edits, new Set(['0:f0']))).toEqual([]);
  });
});

describe('required questions left empty', () => {
  it('lists required rows that will not be filled, and only those', () => {
    const r = rows(
      [
        field({ id: 'f0', required: true }), // will be filled
        field({ id: 'f1', required: true, label: 'Nationalité' }), // needs the user
        field({ id: 'f2', required: false, label: 'Optional' }),
        field({ id: 'f3', required: true, has_value: true, label: 'Already there' }),
        field({ id: 'f4', required: true, skip: 'password', label: 'Mot de passe' }),
        field({ id: 'f5', required: true, kind: 'checkbox', label: 'J accepte' }),
      ],
      [
        proposal({ id: '0:f0' }),
        proposal({ id: '0:f1', status: 'needs_input', value: null }),
        proposal({ id: '0:f2', status: 'needs_input', value: null }),
        proposal({ id: '0:f3' }),
        proposal({ id: '0:f4', status: 'skipped' }),
        proposal({ id: '0:f5', status: 'user_only', consent: true, value: null }),
      ],
    );
    const edits = initialEdits(r);
    expect(missingRequired(r, edits).map((x) => x.field.label)).toEqual(['Nationalité', 'J accepte']);
    // once the user answers, it is no longer missing
    edits['0:f1'] = { accepted: true, value: 'Française', values: [], checked: false, remember: false };
    expect(missingRequired(r, edits).map((x) => x.field.label)).toEqual(['J accepte']);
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
