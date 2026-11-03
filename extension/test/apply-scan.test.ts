import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { Window } from 'happy-dom';
import { describe, expect, it } from 'vitest';
import { scanForm } from '../src/apply/scan';
import { skipReason } from '../src/apply/safety';
import { DEFAULT_SETTINGS, aiDraftsOn, siteAllowed, withSite } from '../src/apply/settings';
import { stripMarkers } from '../src/apply/labels';
import { hash } from '../src/apply/text';
import type { ScannedField } from '../src/apply/types';

// A page that embeds an iframe must not make happy-dom try to load it.
const win = new Window({ settings: { disableIframePageLoading: true } });

function scan(name: string, url = 'https://careers.example.com/jobs/1/apply?utm=x#top') {
  const html = readFileSync(join(import.meta.dirname, 'fixtures', 'forms', name), 'utf8');
  const doc = new win.DOMParser().parseFromString(html, 'text/html') as unknown as Document;
  return scanForm(doc, url);
}

const by = (fields: ScannedField[], label: string) => {
  const f = fields.find((x) => x.label === label);
  if (!f) throw new Error(`no field "${label}" in: ${fields.map((x) => x.label).join(' | ')}`);
  return f;
};

describe('stripMarkers', () => {
  it('removes required markers and says the label was marked', () => {
    expect(stripMarkers('Email *')).toEqual({ text: 'Email', required: true });
    expect(stripMarkers('Prénom (obligatoire)')).toEqual({ text: 'Prénom', required: true });
    expect(stripMarkers('Phone (optional)')).toEqual({ text: 'Phone', required: false });
    expect(stripMarkers('Full name ✱'.replace('✱', '*'))).toEqual({ text: 'Full name', required: true });
  });
});

describe('Greenhouse-like form', () => {
  const { result } = scan('greenhouse-like.html', 'https://job-boards.greenhouse.io/example/jobs/1');
  const f = result.fields;

  it('finds the questions, in order, with clean labels', () => {
    expect(f.map((x) => x.label)).toEqual([
      'First Name',
      'Last Name',
      'Email',
      'Phone',
      'Resume/CV',
      'Cover Letter',
      'What is your current country of residence?',
      'LinkedIn Profile',
      "What's the name you'd prefer us to use throughout the interview process?",
      'Will you now or in the future require sponsorship for a visa?',
      'Gender',
    ]);
    expect(result.site).toBe('greenhouse');
    expect(result.page).toBe('https://job-boards.greenhouse.io/example/jobs/1');
  });

  it('reads types, required flags and options', () => {
    expect(by(f, 'First Name')).toMatchObject({ kind: 'text', required: true, maxlength: 255, element_id: 'first_name' });
    expect(by(f, 'Phone')).toMatchObject({ kind: 'tel', required: false });
    expect(by(f, 'Resume/CV')).toMatchObject({ kind: 'file', required: true, accept: '.pdf,.doc,.docx,.txt,.rtf' });
    expect(by(f, 'Will you now or in the future require sponsorship for a visa?')).toMatchObject({
      kind: 'select',
      required: true,
      options: [
        { value: '1', label: 'Yes' },
        { value: '2', label: 'No' },
      ],
    });
  });

  it('treats the react-select input as a combobox and ignores its hidden required mirror', () => {
    const country = by(f, 'What is your current country of residence?');
    expect(country.kind).toBe('combobox');
    expect(f.filter((x) => x.label === '')).toHaveLength(0);
    expect(f).toHaveLength(11);
  });

  it('keeps visually hidden file inputs', () => {
    expect(f.filter((x) => x.kind === 'file')).toHaveLength(2);
  });

  it('groups fields under the heading above them', () => {
    expect(by(f, 'First Name').section).toBe('Apply for this job');
    expect(by(f, 'Gender').section).toBe('Voluntary self-identification');
  });
});

describe('Lever-like form', () => {
  const { result } = scan('lever-like.html', 'https://jobs.lever.co/example/abc/apply');
  const f = result.fields;

  it('reads the question text that sits next to opaque names', () => {
    expect(by(f, 'Full name')).toMatchObject({ kind: 'text', name: 'name', required: true });
    expect(by(f, 'Current location').name).toBe('location');
    expect(by(f, 'LinkedIn URL').name).toBe('urls[LinkedIn]');
    expect(by(f, 'Resume/CV').kind).toBe('file');
  });

  it('makes one field of a radio group, with the question and its options', () => {
    const q = by(f, 'Are you legally authorized to work in the EU?');
    expect(q.kind).toBe('radio');
    expect(q.required).toBe(true);
    expect(q.options.map((o) => o.label)).toEqual(['Yes', 'No']);
  });

  it('makes one field of a checkbox group', () => {
    const q = by(f, 'Which languages do you speak fluently?');
    expect(q.kind).toBe('checkbox-group');
    expect(q.options.map((o) => o.label)).toEqual(['English (ENG)', 'French (FRA)', 'Other']);
  });

  it('reads selects and the comments textarea (placeholder as the label)', () => {
    expect(by(f, 'How did you hear about this opportunity?').options.map((o) => o.value)).toEqual(['LinkedIn', 'Other']);
    expect(by(f, 'Add a cover letter or anything else you want to share.').kind).toBe('textarea');
  });

  it('never lists hidden inputs, and reports the captcha', () => {
    expect(f.some((x) => x.name === 'accountId' || x.name === 'selectedLocation')).toBe(false);
    expect(result.signals.captcha).toBe(true);
  });
});

describe('Teamtailor-like form', () => {
  const { result } = scan('teamtailor-like.html', 'https://career.example.teamtailor.com/jobs/1/applications/new');
  const f = result.fields;

  it('ignores the cookie banner that lives in the same page', () => {
    expect(f.some((x) => /necessary|analytics|marketing/i.test(x.label))).toBe(false);
  });

  it('reads autocomplete tokens and bracketed names', () => {
    expect(by(f, 'First name')).toMatchObject({ autocomplete: 'given-name', name: 'candidate[first_name]', required: true });
    expect(by(f, 'Email')).toMatchObject({ kind: 'email', autocomplete: 'email' });
  });

  it('reads yes/no radios labelled by sibling labels, and a number question', () => {
    const q = by(f, 'Are you willing to relocate?');
    expect(q).toMatchObject({ kind: 'radio' });
    expect(q.options.map((o) => o.label)).toEqual(['Yes', 'No']);
    expect(by(f, 'How many years of B2B SaaS Experience do you have?').kind).toBe('number');
    expect(by(f, 'Which languages do you speak?').options.map((o) => o.label)).toEqual(['French', 'English', 'German']);
  });

  it('flags the password field as never filled', () => {
    expect(by(f, 'Password').skip).toBe('password');
  });

  it('lists consent checkboxes with their full text', () => {
    const consent = f.filter((x) => x.kind === 'checkbox');
    expect(consent.map((x) => x.label)).toEqual([
      'I accept the privacy policy and the processing of my personal data',
      'Keep my data for future job opportunities',
    ]);
  });

  it('notices that the form tracks typing', () => {
    expect(result.signals.tracksTyping).toBe(true);
  });
});

describe('French generic form', () => {
  const { result } = scan('french-generic.html', 'https://recrutement.example.fr/candidature');
  const f = result.fields;

  it('picks the application form and leaves the search box and the newsletter out', () => {
    expect(f.some((x) => x.name === 'q' || x.name === 'nl')).toBe(false);
    expect(result.signals.otherForms).toBe(1);
    expect(f.map((x) => x.name)).toEqual([
      'civ',
      'prenom',
      'nom',
      'email',
      'tel',
      'dob',
      'ville',
      'pays',
      'nss',
      'ro',
      'cv',
      'lm',
      'pretentions',
      'rgpd',
    ]);
  });

  it('takes the fieldset legend as the question of a radio group', () => {
    expect(by(f, 'Civilité')).toMatchObject({ kind: 'radio', required: true });
  });

  it('reads accented labels and date fields', () => {
    expect(by(f, 'Prénom')).toMatchObject({ kind: 'text', required: true });
    expect(by(f, 'Date de naissance').kind).toBe('date');
    expect(by(f, 'Téléphone portable').kind).toBe('tel');
  });

  it('skips identity numbers and read-only fields, and drops fields hidden by display:none', () => {
    expect(by(f, 'Numéro de sécurité sociale').skip).toBe('identity-number');
    expect(by(f, 'Lecture seule').skip).toBe('readonly');
    expect(f.some((x) => x.name === 'secret')).toBe(false);
  });

  it('reports a filled field without reading its value', () => {
    expect(by(f, 'Prétentions salariales (brut annuel)').has_value).toBe(true);
    expect(by(f, 'Prénom').has_value).toBe(false);
    expect(JSON.stringify(result)).not.toContain('45000');
  });

  it('reads the textarea limit', () => {
    expect(by(f, 'Lettre de motivation')).toMatchObject({ kind: 'textarea', maxlength: 2000 });
  });
});

describe('collapsed sections', () => {
  const { result } = scan('collapsed-sections.html', 'https://recrutement.example.fr/offre/1');
  const f = result.fields;

  it('scans a field inside a closed <details> (the optional recruiter message)', () => {
    const msg = f.find((x) => x.name === 'message');
    expect(msg).toBeDefined();
    expect(msg).toMatchObject({ kind: 'textarea', label: 'Pour personnaliser votre message au recruteur cliquez ici !' });
  });

  it('still leaves out a step hidden with display:none', () => {
    expect(f.some((x) => x.name === 'later')).toBe(false);
  });

  it('reads the placeholder-labelled contact fields and the CV upload with its size limit in the label', () => {
    expect(f.map((x) => x.name)).toEqual(['prenom', 'nom', 'email', 'tel', 'cv', 'message']);
    expect(by(f, 'Votre CV - Format : PDF, doc, jpg, png | max : 2 Mo')).toMatchObject({ kind: 'file', required: true });
  });
});

describe('page with an embedded form', () => {
  const { result } = scan('embedded-iframe.html', 'https://careers.example.com/data-engineer');

  it('points to the embedded application form and ignores captcha/analytics frames', () => {
    expect(result.signals.embedded).toHaveLength(1);
    expect(result.signals.embedded[0]).toMatchObject({ host: 'job-boards.greenhouse.io', known: true });
    expect(result.signals.embedded[0]!.src).toContain('token=123');
  });
});

describe('scan output', () => {
  it('has no query string or fragment in the page address', () => {
    const { result } = scan('french-generic.html', 'https://x.example.fr/p?token=secret#frag');
    expect(result.page).toBe('https://x.example.fr/p');
  });

  it('keeps a registry that maps each field id to its elements', () => {
    const { result, elements } = scan('lever-like.html');
    const radio = result.fields.find((x) => x.kind === 'radio')!;
    expect(elements.get(radio.id)).toHaveLength(2);
  });

  it('gives the same question the same fingerprint', () => {
    const a = scan('greenhouse-like.html').result.fields[0]!;
    const b = scan('greenhouse-like.html').result.fields[0]!;
    expect(a.fingerprint).toBe(b.fingerprint);
    expect(a.fingerprint).not.toBe(scan('greenhouse-like.html').result.fields[1]!.fingerprint);
    expect(hash('x')).toMatch(/^[0-9a-f]{8}$/);
  });

  it('returns no fields (not an error) on a page without a form', () => {
    const doc = new DOMParser().parseFromString('<main><p>No form here</p></main>', 'text/html');
    expect(scanForm(doc, 'https://example.com/').result.fields).toEqual([]);
  });
});

describe('skipReason', () => {
  const base = { inputType: 'text', autocomplete: '', name: '', id: '', label: '', placeholder: '', disabled: false, readOnly: false };
  it.each([
    [{ inputType: 'password' }, 'password'],
    [{ autocomplete: 'current-password' }, 'password'],
    [{ autocomplete: 'one-time-code' }, 'otp'],
    [{ autocomplete: 'cc-number' }, 'payment'],
    [{ label: 'Numéro de carte bancaire' }, 'payment'],
    [{ name: 'cardNumber' }, 'payment'],
    [{ label: 'IBAN' }, 'payment'],
    [{ label: 'Numéro de sécurité sociale' }, 'identity-number'],
    [{ label: 'Passport number' }, 'identity-number'],
    [{ name: 'h-captcha-response' }, 'captcha'],
    [{ disabled: true }, 'disabled'],
  ])('%j -> %s', (patch, reason) => {
    expect(skipReason({ ...base, ...patch })).toBe(reason);
  });

  it('lets ordinary fields through', () => {
    for (const label of ['Email', 'Prénom', 'Date de naissance', 'Salary expectation', 'Public profile']) {
      expect(skipReason({ ...base, label })).toBeNull();
    }
  });
});

describe('autofill settings', () => {
  it('is on for career sites and off for LinkedIn and Indeed until the user says otherwise', () => {
    expect(siteAllowed(DEFAULT_SETTINGS, 'greenhouse')).toBe(true);
    expect(siteAllowed(DEFAULT_SETTINGS, 'other')).toBe(true);
    expect(siteAllowed(DEFAULT_SETTINGS, 'linkedin')).toBe(false);
    expect(siteAllowed(DEFAULT_SETTINGS, 'indeed')).toBe(false);
  });

  it('lets the user switch a site on or off, and the master switch overrides everything', () => {
    const on = withSite(DEFAULT_SETTINGS, 'linkedin', true);
    expect(siteAllowed(on, 'linkedin')).toBe(true);
    const off = withSite(DEFAULT_SETTINGS, 'lever', false);
    expect(siteAllowed(off, 'lever')).toBe(false);
    expect(siteAllowed({ ...on, enabled: false }, 'linkedin')).toBe(false);
  });

  it('does not store a site that is back at its default', () => {
    const on = withSite(DEFAULT_SETTINGS, 'linkedin', true);
    expect(withSite(on, 'linkedin', false).sites).toEqual({});
  });
});

describe('AI drafts setting', () => {
  it('is on by default, and for settings saved before it existed', () => {
    expect(aiDraftsOn(DEFAULT_SETTINGS)).toBe(true);
    expect(aiDraftsOn({ enabled: true, sites: {} })).toBe(true);
  });

  it('can be turned off, and the choice survives switching a site', () => {
    const off = { ...DEFAULT_SETTINGS, aiDrafts: false };
    expect(aiDraftsOn(off)).toBe(false);
    expect(aiDraftsOn(withSite(off, 'linkedin', true))).toBe(false);
  });
});
