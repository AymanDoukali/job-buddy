import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { beforeEach, describe, expect, it } from 'vitest';
import { accepts, fillField, sizeLimitBytes, undoAll, type FillItem, type UndoEntry } from '../src/apply/fill';
import { scanForm } from '../src/apply/scan';
import type { ScannedField } from '../src/apply/types';

function load(name: string) {
  const html = readFileSync(join(import.meta.dirname, 'fixtures', 'forms', name), 'utf8');
  document.documentElement.innerHTML = html;
  return scanForm(document, 'https://careers.example.com/apply');
}

/** Fill one field of the loaded page by its label. */
async function fillBy(page: ReturnType<typeof load>, label: string, item: Omit<FillItem, 'id'>, undo: UndoEntry[] = []) {
  const field = page.result.fields.find((f) => f.label === label);
  if (!field) throw new Error(`no field "${label}"`);
  return fillField(field, page.elements.get(field.id), { id: field.id, ...item }, undo);
}

describe('text fields', () => {
  let page: ReturnType<typeof load>;
  beforeEach(() => {
    page = load('french-generic.html');
  });

  it('writes the value, fires the events a user would, and reads it back', async () => {
    const input = document.getElementById('p') as HTMLInputElement;
    const events: string[] = [];
    for (const type of ['input', 'change', 'blur', 'focusout']) input.addEventListener(type, () => events.push(type));
    const res = await fillBy(page, 'Prénom', { value: 'Camille' });
    expect(res.status).toBe('filled');
    expect(input.value).toBe('Camille');
    expect(events).toEqual(['input', 'change', 'blur', 'focusout']);
  });

  it('goes through the prototype setter, as frameworks that track values need', async () => {
    const input = document.getElementById('p') as HTMLInputElement;
    let instanceSetterCalls = 0;
    // React replaces the instance's value property to notice programmatic writes; ours must bypass it.
    Object.defineProperty(input, 'value', {
      configurable: true,
      get: () => Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.get!.call(input),
      set: () => {
        instanceSetterCalls++;
      },
    });
    await fillBy(page, 'Prénom', { value: 'Camille' });
    expect(instanceSetterCalls).toBe(0);
    expect(input.value).toBe('Camille');
  });

  it('leaves a field that already holds text alone, unless the user chose to overwrite it', async () => {
    const input = document.getElementById('pre') as HTMLInputElement;
    const keep = await fillBy(page, 'Prétentions salariales (brut annuel)', { value: '50000' });
    expect(keep.status).toBe('unchanged');
    expect(input.value).toBe('45000');
    const over = await fillBy(page, 'Prétentions salariales (brut annuel)', { value: '50000', overwrite: true });
    expect(over.status).toBe('filled');
    expect(input.value).toBe('50000');
  });

  it('does not write a value longer than the field accepts', async () => {
    const lm = document.getElementById('lm') as HTMLTextAreaElement;
    const res = await fillBy(page, 'Lettre de motivation', { value: 'x'.repeat(2001) });
    expect(res.status).toBe('failed');
    expect(res.detail).toContain('2000');
    expect(lm.value).toBe('');
  });

  it('reports when the page does not keep the value', async () => {
    const input = document.getElementById('v') as HTMLInputElement;
    input.addEventListener('input', () => {
      input.value = 'FORCED';
    });
    const res = await fillBy(page, 'Ville', { value: 'Paris' });
    expect(res.status).toBe('failed');
    expect(res.detail).toContain('FORCED');
  });

  it('accepts a page that only reformats the value (case, spaces, punctuation)', async () => {
    const input = document.getElementById('t') as HTMLInputElement;
    input.addEventListener('input', () => {
      input.value = input.value.replace(/\D/g, '').replace(/(\d{2})(?=\d)/g, '$1 ');
    });
    const res = await fillBy(page, 'Téléphone portable', { value: '06 00 00 00 00' });
    expect(res.status).toBe('filled');
  });

  it('refuses nothing-to-write, skipped and read-only fields', async () => {
    expect((await fillBy(page, 'Prénom', { value: '' })).status).toBe('refused');
    const nss = await fillBy(page, 'Numéro de sécurité sociale', { value: '1 23' });
    expect(nss.status).toBe('refused');
    expect((document.getElementById('nss') as HTMLInputElement).value).toBe('');
    const ro = await fillBy(page, 'Lecture seule', { value: 'y' });
    expect(ro.status).toBe('refused');
    expect((document.getElementById('ro') as HTMLInputElement).value).toBe('x');
  });

  it('never fills a file input', async () => {
    const res = await fillBy(page, 'CV (PDF)', { value: 'cv.pdf' });
    expect(res.status).toBe('refused');
  });

  it('says so when the field is gone', async () => {
    const field = page.result.fields[1]!;
    const res = await fillField(field, [], { id: field.id, value: 'x' }, []);
    expect(res.status).toBe('missing');
    expect((await fillField(undefined, undefined, { id: 'zz', value: 'x' }, [])).status).toBe('missing');
  });

  it('never fills a password field even if asked', async () => {
    const t = load('teamtailor-like.html');
    const res = await fillBy(t, 'Password', { value: 'hunter2' });
    expect(res.status).toBe('refused');
    expect((document.getElementById('pw') as HTMLInputElement).value).toBe('');
  });
});

describe('choices', () => {
  it('chooses a select option by its text', async () => {
    const page = load('french-generic.html');
    const res = await fillBy(page, 'Pays de résidence', { value: 'France' });
    expect(res.status).toBe('filled');
    expect((document.getElementById('pays') as HTMLSelectElement).value).toBe('FR');
  });

  it('fails clearly when the option does not exist', async () => {
    const page = load('french-generic.html');
    const res = await fillBy(page, 'Pays de résidence', { value: 'Atlantis' });
    expect(res.status).toBe('failed');
    expect((document.getElementById('pays') as HTMLSelectElement).value).toBe('');
  });

  it('picks a radio by its label, and does not change an answered group', async () => {
    const page = load('teamtailor-like.html');
    const res = await fillBy(page, 'Are you willing to relocate?', { value: 'Yes' });
    expect(res.status).toBe('filled');
    expect((document.getElementById('b1t') as HTMLInputElement).checked).toBe(true);
    const again = await fillBy(page, 'Are you willing to relocate?', { value: 'No' });
    expect(again.status).toBe('unchanged');
    expect((document.getElementById('b1t') as HTMLInputElement).checked).toBe(true);
  });

  it('sets exactly the wanted boxes of a checkbox group', async () => {
    const page = load('teamtailor-like.html');
    const res = await fillBy(page, 'Which languages do you speak?', { values: ['French', 'English'] });
    expect(res.status).toBe('filled');
    const boxes = [...document.querySelectorAll<HTMLInputElement>('input[name$="[choices][]"]')];
    expect(boxes.map((b) => b.checked)).toEqual([true, true, false]);
  });

  it('ticks a consent box only when told to', async () => {
    const page = load('teamtailor-like.html');
    const label = 'I accept the privacy policy and the processing of my personal data';
    expect((await fillBy(page, label, { checked: null })).status).toBe('refused');
    expect((document.querySelector('input[name="candidate[consent_given]"]') as HTMLInputElement).checked).toBe(false);
    expect((await fillBy(page, label, { checked: true })).status).toBe('filled');
    expect((document.querySelector('input[name="candidate[consent_given]"]') as HTMLInputElement).checked).toBe(true);
  });
});

describe('custom dropdowns (react-select style)', () => {
  function dropdown(optionTexts: string[], open = true) {
    document.documentElement.innerHTML = `<form>
      <label id="l" for="c">Country</label>
      <div class="select__control"><span class="select__single-value"></span>
        <input id="c" role="combobox" aria-haspopup="true" aria-autocomplete="list" aria-labelledby="l" aria-controls="menu" type="text">
      </div>
      <div id="menu" role="listbox"></div>
      <input type="text" name="x" aria-label="Other">
    </form>`;
    const input = document.getElementById('c') as HTMLInputElement;
    const menu = document.getElementById('menu')!;
    input.addEventListener('input', () => {
      if (!open) return;
      menu.innerHTML = optionTexts.map((t) => `<div role="option">${t}</div>`).join('');
      menu.querySelectorAll('[role=option]').forEach((o) =>
        o.addEventListener('click', () => {
          document.querySelector('.select__single-value')!.textContent = o.textContent;
        }),
      );
    });
    return scanForm(document, 'https://careers.example.com/apply');
  }

  it('types, picks the one matching option, and confirms what the control shows', async () => {
    const page = dropdown(['Belgium', 'France', 'Germany']);
    const res = await fillBy(page, 'Country', { value: 'France' });
    expect(res.status).toBe('filled');
  });

  it('fails instead of choosing when the option is missing or the list never opens', async () => {
    expect((await fillBy(dropdown(['Belgium']), 'Country', { value: 'France' })).status).toBe('failed');
    expect((await fillBy(dropdown([], false), 'Country', { value: 'France' })).status).toBe('failed');
  });

  it('refuses an ambiguous choice', async () => {
    const page = dropdown(['Guinea', 'Papua New Guinea', 'Equatorial Guinea']);
    expect((await fillBy(page, 'Country', { value: 'Guinea' })).status).toBe('filled'); // one exact match
    const vague = dropdown(['South Korea', 'North Korea']);
    expect((await fillBy(vague, 'Country', { value: 'Korea' })).status).toBe('failed');
  });
});

describe('attaching the tailored CV', () => {
  const pdf = { name: 'CV-Acme.pdf', mime: 'application/pdf', base64: btoa('%PDF-1.4 fake') };

  it('puts the file in the input and tells the page', async () => {
    const page = load('french-generic.html');
    const input = document.getElementById('cv') as HTMLInputElement;
    const events: string[] = [];
    input.addEventListener('change', () => events.push('change'));
    const res = await fillBy(page, 'CV (PDF)', { file: pdf });
    expect(res.detail).toBe('');
    expect(res.status).toBe('filled');
    expect(input.files?.[0]?.name).toBe('CV-Acme.pdf');
    expect(input.files?.[0]?.type).toBe('application/pdf');
    expect(await input.files![0]!.text()).toBe('%PDF-1.4 fake');
    expect(events).toEqual(['change']);
  });

  it('only fills an upload field when a file was given', async () => {
    const page = load('french-generic.html');
    const res = await fillBy(page, 'CV (PDF)', { value: 'x' });
    expect(res.status).toBe('refused');
    expect((document.getElementById('cv') as HTMLInputElement).files?.length ?? 0).toBe(0);
  });

  it('never puts a file into a non-upload field, even if one is sent', async () => {
    const page = load('french-generic.html');
    const res = await fillBy(page, 'Prénom', { file: pdf });
    expect(res.status).not.toBe('filled');
    expect((document.getElementById('p') as HTMLInputElement).value).toBe('');
  });

  it('respects the accept list of the field', async () => {
    const page = load('french-generic.html');
    const res = await fillBy(page, 'CV (PDF)', { file: { ...pdf, name: 'cv.docx', mime: 'application/msword' } });
    expect(res.status).toBe('failed');
    expect(res.detail).toContain('.pdf');
  });

  it('keeps an already attached file unless told to overwrite', async () => {
    const page = load('french-generic.html');
    await fillBy(page, 'CV (PDF)', { file: pdf });
    const again = await fillBy(page, 'CV (PDF)', { file: { ...pdf, name: 'other.pdf' } });
    expect(again.status).toBe('unchanged');
    const over = await fillBy(page, 'CV (PDF)', { file: { ...pdf, name: 'other.pdf' }, overwrite: true });
    expect(over.status).toBe('filled');
  });

  it('can be undone', async () => {
    const page = load('french-generic.html');
    const undo: UndoEntry[] = [];
    await fillBy(page, 'CV (PDF)', { file: pdf }, undo);
    undoAll(undo);
    expect((document.getElementById('cv') as HTMLInputElement).files?.length ?? 0).toBe(0);
  });
});

describe('file size limits written on the form', () => {
  it.each([
    ['Votre CV - Format : PDF, doc, jpg, png | max : 2 Mo', 2 * 1024 ** 2],
    ['Upload your resume (up to 5 MB)', 5 * 1024 ** 2],
    ['Taille maximale : 500 Ko', 500 * 1024],
    ['Maximum file size 1,5 MB', 1.5 * 1024 ** 2],
    ['Resume/CV', null],
    ['Format PDF', null],
  ])('%j -> %s', (text, bytes) => {
    expect(sizeLimitBytes(text)).toBe(bytes);
  });

  it('refuses a file over the limit named in the label, with the sizes in the message', async () => {
    const page = load('collapsed-sections.html');
    const big = { name: 'CV.pdf', mime: 'application/pdf', base64: btoa('x'.repeat(2.5 * 1024 ** 2)) };
    const res = await fillBy(page, 'Votre CV - Format : PDF, doc, jpg, png | max : 2 Mo', { file: big });
    expect(res.status).toBe('failed');
    expect(res.detail).toContain('2.5 MB');
    expect(res.detail).toContain('2.0 MB');
    expect((document.getElementById('cv') as HTMLInputElement).files?.length ?? 0).toBe(0);
  });

  it('accepts a file under the limit', async () => {
    const page = load('collapsed-sections.html');
    const small = { name: 'CV.pdf', mime: 'application/pdf', base64: btoa('%PDF small') };
    const res = await fillBy(page, 'Votre CV - Format : PDF, doc, jpg, png | max : 2 Mo', { file: small });
    expect(res.status).toBe('filled');
  });
});

describe('a field in a collapsed section', () => {
  it('can be filled before the section is opened', async () => {
    const page = load('collapsed-sections.html');
    const res = await fillBy(page, 'Pour personnaliser votre message au recruteur cliquez ici !', { value: 'Bonjour' });
    expect(res.status).toBe('filled');
    expect((document.getElementById('msg') as HTMLTextAreaElement).value).toBe('Bonjour');
  });
});

describe('accept lists', () => {
  const file = { name: 'CV.pdf', mime: 'application/pdf' };
  it.each([
    ['', true],
    ['.pdf', true],
    ['.PDF, .doc', true],
    ['application/pdf', true],
    ['application/*', true],
    ['.doc,.docx', false],
    ['image/*', false],
    ['image/png,.jpg', false],
  ])('%j -> %s', (accept, ok) => {
    expect(accepts(accept, file)).toBe(ok);
  });
});

describe('undo', () => {
  it('puts back the previous values, most recent first', async () => {
    const page = load('french-generic.html');
    const undo: UndoEntry[] = [];
    await fillBy(page, 'Prénom', { value: 'Camille' }, undo);
    await fillBy(page, 'Pays de résidence', { value: 'France' }, undo);
    await fillBy(page, 'Prétentions salariales (brut annuel)', { value: '60000', overwrite: true }, undo);
    expect(undoAll(undo)).toBe(3);
    expect((document.getElementById('p') as HTMLInputElement).value).toBe('');
    expect((document.getElementById('pays') as HTMLSelectElement).value).toBe('');
    expect((document.getElementById('pre') as HTMLInputElement).value).toBe('45000');
    expect(undo).toHaveLength(0);
  });

  it('unticks what a fill ticked', async () => {
    const page = load('teamtailor-like.html');
    const undo: UndoEntry[] = [];
    await fillBy(page, 'Which languages do you speak?', { values: ['French'] }, undo);
    await fillBy(page, 'Are you willing to relocate?', { value: 'Yes' }, undo);
    undoAll(undo);
    expect([...document.querySelectorAll<HTMLInputElement>('input[name$="[choices][]"]')].some((b) => b.checked)).toBe(false);
    expect((document.getElementById('b1t') as HTMLInputElement).checked).toBe(false);
  });
});

describe('what filling never does', () => {
  it('never clicks a button or submits the form, whatever is filled', async () => {
    const page = load('french-generic.html');
    let clicks = 0;
    let submits = 0;
    document.querySelectorAll('button').forEach((b) => b.addEventListener('click', () => clicks++));
    document.querySelectorAll('form').forEach((f) => f.addEventListener('submit', () => submits++));
    const items: [ScannedField, Omit<FillItem, 'id'>][] = page.result.fields.map((f) => [f, { value: 'Test', checked: true }]);
    const undo: UndoEntry[] = [];
    for (const [field, item] of items) await fillField(field, page.elements.get(field.id), { id: field.id, ...item }, undo);
    expect(clicks).toBe(0);
    expect(submits).toBe(0);
  });

  it('does not touch fields it was not asked about', async () => {
    const page = load('french-generic.html');
    await fillBy(page, 'Prénom', { value: 'Camille' });
    expect((document.getElementById('n') as HTMLInputElement).value).toBe('');
    expect((document.getElementById('e') as HTMLInputElement).value).toBe('');
  });
});

// Every form fixture: ask Job Buddy to fill EVERYTHING (as a buggy panel or a hostile profile might) and
// check that what must never change, does not.
const FIXTURES = readdirSync(join(import.meta.dirname, 'fixtures', 'forms')).filter(
  (f) => f.endsWith('.html') && !f.startsWith('embedded'),
);

describe.each(FIXTURES)('safety invariants on %s', (name) => {
  const state = (el: Element) => {
    const e = el as HTMLInputElement;
    return `${e.value}|${e.checked}|${e.files?.length ?? 0}`;
  };

  it('never changes a skipped, hidden, password or button control, never clicks or submits', async () => {
    const page = load(name);
    const untouchable: Element[] = [
      ...document.querySelectorAll('input[type=hidden], input[type=password], input[type=submit], input[type=button], input[type=reset]'),
      ...page.result.fields.filter((f) => f.skip).flatMap((f) => page.elements.get(f.id) ?? []),
    ];
    const before = untouchable.map(state);

    let clicks = 0;
    let submits = 0;
    document.querySelectorAll('button, [role=button], a[href]').forEach((b) => b.addEventListener('click', () => clicks++));
    document.querySelectorAll('form').forEach((f) => f.addEventListener('submit', () => submits++));

    const pdf = { name: 'CV.pdf', mime: 'application/pdf', base64: btoa('%PDF junk') };
    const undo: UndoEntry[] = [];
    for (const field of page.result.fields) {
      const item = {
        id: field.id,
        value: field.options[0]?.label ?? 'junk',
        values: field.options.map((o) => o.label),
        checked: true,
        file: pdf,
        overwrite: true,
      };
      await fillField(field, page.elements.get(field.id), item, undo);
    }

    expect(untouchable.map(state)).toEqual(before);
    expect(clicks).toBe(0);
    expect(submits).toBe(0);
  });

  it('refuses every field it scanned as skipped', async () => {
    const page = load(name);
    for (const field of page.result.fields.filter((f) => f.skip)) {
      const res = await fillField(field, page.elements.get(field.id), { id: field.id, value: 'x', file: undefined }, []);
      expect(res.status).toBe('refused');
    }
  });
});
