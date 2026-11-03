import { describe, expect, it } from 'vitest';
import { formatScans } from '../src/apply/format';
import { looksLikeApplicationUrl, toFormField, toFormFields } from '../src/apply/page';
import type { FrameScan, ScannedField } from '../src/apply/types';

describe('looksLikeApplicationUrl', () => {
  it.each([
    'https://jobs.lever.co/acme/123/apply',
    'https://acme.wd3.myworkdayjobs.com/en-US/careers/job/Paris/Engineer_R1/apply',
    'https://recrutement.example.fr/candidature',
    'https://example.fr/offre/123/postuler/',
    'https://example.com/jobs/123/application',
  ])('%s is an application form', (url) => {
    expect(looksLikeApplicationUrl(url)).toBe(true);
  });

  it.each([
    'https://job-boards.greenhouse.io/acme/jobs/123', // the posting and its form share one page
    'https://www.welcometothejungle.com/fr/companies/acme/jobs/engineer',
    'https://example.com/applying-for-jobs-tips',
    'https://example.com/careers?apply=1',
    'not a url',
  ])('%s is not', (url) => {
    expect(looksLikeApplicationUrl(url)).toBe(false);
  });
});

const field = (patch: Partial<ScannedField>): ScannedField => ({
  id: 'f0',
  kind: 'text',
  input_type: 'text',
  label: 'Prénom',
  hint: '',
  name: 'prenom',
  element_id: '',
  autocomplete: '',
  placeholder: '',
  section: 'Vos informations',
  required: true,
  multiple: false,
  maxlength: null,
  accept: '',
  options: [],
  has_value: false,
  skip: null,
  fingerprint: 'abc',
  ...patch,
});

const frames = (fields: ScannedField[]): FrameScan[] => [
  {
    frameId: 3,
    scan: {
      page: 'https://x.example.fr/apply',
      title: 'Postuler',
      site: 'other',
      fields,
      signals: { captcha: false, tracksTyping: true, embedded: [], otherForms: 1 },
    },
  },
];

describe('toFormFields', () => {
  it('tags ids with the frame and sends option labels only', () => {
    const out = toFormFields(frames([field({ kind: 'select', options: [{ value: 'FR', label: 'France' }] })]));
    expect(out[0]).toMatchObject({ id: '3:f0', kind: 'select', options: ['France'], required: true });
  });

  it('sends the fingerprint (it keys saved answers) but never a value or element', () => {
    const out = toFormFields(frames([field({})]));
    expect(out[0]!.fingerprint).toBe('abc');
    const keys = Object.keys(out[0]!);
    for (const forbidden of ['value', 'values', 'element', 'elements', 'accept', 'multiple']) {
      expect(keys).not.toContain(forbidden);
    }
  });
});

describe('toFormField', () => {
  it('is one field of toFormFields, with its frame in the id', () => {
    const f = field({ id: 'f4', label: 'Pourquoi nous rejoindre ?', kind: 'textarea', maxlength: 500 });
    const one = toFormField(2, f);
    expect(one).toEqual(toFormFields(frames([f]).map((x) => ({ ...x, frameId: 2 })))[0]);
    expect(one).toMatchObject({ id: '2:f4', kind: 'textarea', maxlength: 500, label: 'Pourquoi nous rejoindre ?' });
  });
});

describe('formatScans', () => {
  it('lists labels, flags and the guess, never values', () => {
    const text = formatScans(
      frames([field({ has_value: true }), field({ id: 'f1', label: 'Mot de passe', skip: 'password', input_type: 'password' })]),
      { '3:f0': 'identity.first_name' },
    );
    expect(text).toContain('frame 3: https://x.example.fr/apply');
    expect(text).toContain('#f0 [text] required prefilled "Prénom"');
    expect(text).toContain('guess=identity.first_name');
    expect(text).toContain('SKIP:password');
    expect(text).toContain('tracksTyping=true');
  });

  it('truncates long option lists', () => {
    const options = Array.from({ length: 30 }, (_, i) => ({ value: String(i), label: `Country ${i}` }));
    const text = formatScans(frames([field({ kind: 'select', options })]));
    expect(text).toContain('options (30)');
    expect(text).toContain('| ...');
    expect(text).not.toContain('Country 29');
  });

  it('says so when a frame has no fields', () => {
    expect(formatScans(frames([]))).toContain('(no fields)');
  });
});
