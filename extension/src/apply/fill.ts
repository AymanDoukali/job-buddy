import { optionLabel } from './labels';
import { clean, fold } from './text';
import type { ScannedField } from './types';

/**
 * Writing the user's validated values into the page. Rules that never bend:
 * - only fields the user accepted in the panel, only with the value the panel sent;
 * - never a password/hidden/button control, never a field Job Buddy marked as skipped; a file input only
 *   receives the tailored CV the user chose to attach;
 * - a field that already holds text is left alone unless the user explicitly chose to overwrite it;
 * - the only elements ever clicked are the radio/checkbox/option controls of a field being filled
 *   (a click is how a radio or checkbox changes its value); never a button, link or submit;
 * - nothing is typed key by key or disguised: values are set and the usual input/change events fire.
 */

/** A file the user chose to attach (their tailored CV), as the background fetched it from the local server. */
export type FillFile = { name: string; mime: string; base64: string };

export type FillItem = {
  id: string;
  /** The file for an upload field. */
  file?: FillFile;
  /** Text, or the option's text for a select/radio/combobox. */
  value?: string | null;
  /** Option texts to tick in a checkbox group. */
  values?: string[];
  /** A lone checkbox. */
  checked?: boolean | null;
  /** The user ticked a field that was already filled. */
  overwrite?: boolean;
};

export type FillStatus = 'filled' | 'unchanged' | 'failed' | 'missing' | 'unsupported' | 'refused';
export type FillResult = { id: string; status: FillStatus; detail: string };
export type UndoEntry = { id: string; restore: () => void };

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/** Same text ignoring case, accents, spaces and punctuation (a phone mask or a capitalised option). */
const loose = (s: string) => fold(s).replace(/ /g, '');

const result = (id: string, status: FillStatus, detail = ''): FillResult => ({ id, status, detail });

type Valued = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

/** Set `value` through the prototype's setter so frameworks that track the value (React) see the change. */
function setNative(el: Valued, value: string) {
  const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value')?.set;
  if (setter) setter.call(el, value);
  else el.value = value;
}

function fire(el: Element, ...types: string[]) {
  for (const type of types) {
    el.dispatchEvent(new Event(type, { bubbles: true }));
  }
}

/** The events a user's typing and leaving the field would produce. */
function announce(el: Element) {
  fire(el, 'input', 'change');
  el.dispatchEvent(new Event('blur'));
  fire(el, 'focusout');
}

const BLOCKED_TYPES = new Set(['password', 'hidden', 'file', 'submit', 'button', 'reset', 'image']);

/** Why a control must not be written to, or null. A file input is only open to a file the user chose to attach. */
export function refusal(field: ScannedField, el: Element, allowFile = false): string | null {
  if (field.skip) return `never filled (${field.skip})`;
  if (!el.isConnected) return 'the field is no longer on the page';
  const type = (el.getAttribute('type') ?? '').toLowerCase();
  if (type === 'file' && allowFile && field.kind === 'file') {
    // accepted below, by fillFile
  } else if (el.tagName === 'INPUT' && BLOCKED_TYPES.has(type)) return `${type} fields are never filled`;
  if (el.tagName === 'BUTTON') return 'buttons are never touched';
  if ((el as HTMLInputElement).disabled || (el as HTMLInputElement).readOnly) return 'the field is disabled';
  return null;
}

function hasText(el: Valued): boolean {
  return clean(el.value) !== '';
}

async function fillText(field: ScannedField, el: HTMLInputElement | HTMLTextAreaElement, item: FillItem, undo: UndoEntry[]) {
  const text = item.value ?? '';
  if (!text) return result(item.id, 'refused', 'nothing to write');
  if (hasText(el) && !item.overwrite) return result(item.id, 'unchanged', 'already filled');
  if (field.maxlength && text.length > field.maxlength) {
    return result(item.id, 'failed', `longer than the field's ${field.maxlength} characters`);
  }
  const before = el.value;
  undo.push({
    id: item.id,
    restore: () => {
      setNative(el, before);
      announce(el);
    },
  });
  el.focus?.();
  setNative(el, text);
  announce(el);
  await wait(40); // a framework may re-render and put its own value back
  if (loose(el.value) === loose(text)) return result(item.id, 'filled');
  return result(item.id, 'failed', clean(el.value) ? `the page shows “${clean(el.value)}” instead` : 'the page did not keep the value');
}

async function fillSelect(field: ScannedField, el: HTMLSelectElement, item: FillItem, undo: UndoEntry[]) {
  const wanted = item.value ?? '';
  const option = [...el.options].find((o) => o.value === wanted || fold(clean(o.textContent)) === fold(wanted));
  if (!option) return result(item.id, 'failed', `no option “${wanted}” in the list`);
  if (el.value !== '' && !item.overwrite && !el.multiple) return result(item.id, 'unchanged', 'already filled');
  const before = el.value;
  undo.push({
    id: item.id,
    restore: () => {
      setNative(el, before);
      announce(el);
    },
  });
  setNative(el, option.value);
  announce(el);
  await wait(40);
  const shown = el.selectedOptions[0];
  return shown && fold(clean(shown.textContent)) === fold(clean(option.textContent))
    ? result(item.id, 'filled')
    : result(item.id, 'failed', 'the page did not keep the choice');
}

/** Checking or unchecking goes through a click: that is how a checkbox or radio changes and tells the page. */
function setChecked(el: HTMLInputElement, on: boolean) {
  if (el.checked !== on) el.click();
}

async function fillRadio(members: Element[], item: FillItem, undo: UndoEntry[]) {
  const wanted = item.value ?? '';
  const radios = members as HTMLInputElement[];
  const target = radios.find((r) => fold(optionLabel(r)) === fold(wanted) || r.value === wanted);
  if (!target) return result(item.id, 'failed', `no option “${wanted}”`);
  if (radios.some((r) => r.checked) && !item.overwrite) return result(item.id, 'unchanged', 'already answered');
  const before = radios.find((r) => r.checked);
  undo.push({
    id: item.id,
    restore: () => {
      if (before) return setChecked(before, true);
      for (const r of radios) {
        if (!r.checked) continue;
        r.checked = false; // a radio cannot be unchecked by clicking it
        fire(r, 'input', 'change');
      }
    },
  });
  setChecked(target, true);
  await wait(40);
  return target.checked ? result(item.id, 'filled') : result(item.id, 'failed', 'the page did not keep the choice');
}

async function fillCheckboxes(members: Element[], item: FillItem, undo: UndoEntry[]) {
  const boxes = members as HTMLInputElement[];
  const wanted = (item.values ?? []).map(fold);
  const before = boxes.map((b) => b.checked);
  if (before.some(Boolean) && !item.overwrite) return result(item.id, 'unchanged', 'already answered');
  undo.push({ id: item.id, restore: () => boxes.forEach((b, i) => setChecked(b, before[i]!)) });
  for (const box of boxes) setChecked(box, wanted.includes(fold(optionLabel(box))));
  await wait(40);
  const ok = boxes.every((b) => b.checked === wanted.includes(fold(optionLabel(b))));
  return ok ? result(item.id, 'filled') : result(item.id, 'failed', 'the page did not keep every box');
}

async function fillCheckbox(el: HTMLInputElement, item: FillItem, undo: UndoEntry[]) {
  if (item.checked == null) return result(item.id, 'refused', 'nothing to tick');
  if (el.checked === item.checked) return result(item.id, 'unchanged', 'already in that state');
  const before = el.checked;
  undo.push({ id: item.id, restore: () => setChecked(el, before) });
  setChecked(el, item.checked);
  await wait(40);
  return el.checked === item.checked ? result(item.id, 'filled') : result(item.id, 'failed', 'the page did not keep it');
}

const MAX_FILE_BYTES = 15 * 1024 * 1024;

/** Does an `accept` attribute (".pdf,.doc", "application/pdf", "image/*") allow this file? Empty = anything. */
export function accepts(accept: string, file: { name: string; mime: string }): boolean {
  const tokens = accept
    .toLowerCase()
    .split(',')
    .map((t) => t.trim())
    .filter(Boolean);
  if (tokens.length === 0) return true;
  const name = file.name.toLowerCase();
  const mime = file.mime.toLowerCase();
  return tokens.some((t) =>
    t.startsWith('.') ? name.endsWith(t) : t.endsWith('/*') ? mime.startsWith(t.slice(0, -1)) : t === mime,
  );
}

const UNIT = { ko: 1024, kb: 1024, mo: 1024 ** 2, mb: 1024 ** 2, go: 1024 ** 3, gb: 1024 ** 3 } as const;

/** A size limit written in the label or help text ("max : 2 Mo", "up to 5 MB", "taille maximale 1 Mo"), in bytes. */
export function sizeLimitBytes(text: string): number | null {
  const m = /\b(?:max\w*|up to|jusqu'?à|limit\w*|taille)\b[^\d]{0,15}(\d+(?:[.,]\d+)?)\s*(ko|kb|mo|mb|go|gb)\b/i.exec(text);
  if (!m) return null;
  return Math.round(Number(m[1]!.replace(',', '.')) * UNIT[m[2]!.toLowerCase() as keyof typeof UNIT]);
}

const megabytes = (bytes: number) => `${(bytes / 1024 ** 2).toFixed(bytes < 10 * 1024 ** 2 ? 1 : 0)} MB`;

function decode(base64: string): Uint8Array {
  return Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
}

/** Attach the user's tailored CV to an upload field: build a File and put it in the input's file list. */
async function fillFile(field: ScannedField, el: HTMLInputElement, item: FillItem, undo: UndoEntry[]) {
  const file = item.file;
  if (!file) return result(item.id, 'refused', 'no file to attach');
  if (!accepts(field.accept, file)) {
    return result(item.id, 'failed', `this field does not accept ${file.name.split('.').pop()?.toUpperCase()} files (${field.accept})`);
  }
  if ((el.files?.length ?? 0) > 0 && !item.overwrite) return result(item.id, 'unchanged', 'a file is already attached');
  const bytes = decode(file.base64);
  if (bytes.length === 0 || bytes.length > MAX_FILE_BYTES) return result(item.id, 'failed', 'the file is empty or too large');
  const limit = sizeLimitBytes(`${field.label} ${field.hint} ${field.placeholder}`);
  if (limit !== null && bytes.length > limit) {
    return result(item.id, 'failed', `the file is ${megabytes(bytes.length)}, over this form's limit of ${megabytes(limit)}`);
  }
  const transfer = new DataTransfer();
  transfer.items.add(new File([bytes as BlobPart], file.name, { type: file.mime }));
  undo.push({
    id: item.id,
    restore: () => {
      el.value = '';
      announce(el);
    },
  });
  el.files = transfer.files;
  announce(el);
  await wait(60);
  const kept = el.files?.[0];
  return kept && kept.name === file.name
    ? result(item.id, 'filled')
    : result(item.id, 'failed', 'the page did not keep the file');
}

/** The list of options a combobox opened (ARIA: aria-controls/aria-owns, else a listbox nearby). */
function listboxFor(el: Element): Element | null {
  const root = el.getRootNode() as Document | ShadowRoot;
  const id = el.getAttribute('aria-controls') ?? el.getAttribute('aria-owns');
  const owned = id ? root.getElementById(id) : null;
  return owned ?? root.querySelector('[role=listbox]');
}

async function waitFor<T>(find: () => T | null, ms: number): Promise<T | null> {
  const end = Date.now() + ms;
  for (;;) {
    const found = find();
    if (found || Date.now() > end) return found;
    await wait(40);
  }
}

/**
 * A custom dropdown (react-select on Greenhouse...): type the wanted text, wait for the list, choose the
 * one matching option, then check what the control displays. Best effort: anything unsure is a failure
 * the user sees, never a silent wrong choice. Not undoable.
 */
async function fillCombobox(el: HTMLInputElement, item: FillItem) {
  const wanted = item.value ?? '';
  el.focus?.();
  setNative(el, wanted);
  fire(el, 'input');
  const list = await waitFor(() => {
    const box = listboxFor(el);
    return box && box.querySelector('[role=option]') ? box : null;
  }, 1500);
  const options = list ? [...list.querySelectorAll('[role=option]')] : [];
  const exact = options.filter((o) => fold(clean(o.textContent)) === fold(wanted));
  const loosely = options.filter((o) => fold(clean(o.textContent)).includes(fold(wanted)));
  const match = exact.length === 1 ? exact[0] : exact.length === 0 && loosely.length === 1 ? loosely[0] : undefined;
  if (!match) {
    setNative(el, '');
    fire(el, 'input');
    return result(item.id, 'failed', options.length ? `no single option “${wanted}” in the list` : 'the list did not open');
  }
  match.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
  (match as HTMLElement).click();
  await wait(80);
  const shown = clean(el.closest('[class*=container], [class*=select], [class*=control]')?.textContent ?? el.parentElement?.textContent);
  return fold(shown).includes(fold(wanted))
    ? result(item.id, 'filled', 'cannot be undone automatically')
    : result(item.id, 'failed', 'could not confirm the choice: check it');
}

/** Fill one field with the user's validated value. Never throws: a failure is a result. */
export async function fillField(
  field: ScannedField | undefined,
  members: Element[] | undefined,
  item: FillItem,
  undo: UndoEntry[],
): Promise<FillResult> {
  if (!field || !members?.length) return result(item.id, 'missing', 'the field is no longer on the page');
  try {
    const first = members[0]!;
    const blocked = refusal(field, first, Boolean(item.file));
    if (blocked) return result(item.id, 'refused', blocked);
    switch (field.kind) {
      case 'text':
      case 'email':
      case 'tel':
      case 'url':
      case 'number':
      case 'date':
      case 'textarea':
        return await fillText(field, first as HTMLInputElement, item, undo);
      case 'select':
        return await fillSelect(field, first as HTMLSelectElement, item, undo);
      case 'radio':
        return await fillRadio(members, item, undo);
      case 'checkbox-group':
        return await fillCheckboxes(members, item, undo);
      case 'checkbox':
        return await fillCheckbox(first as HTMLInputElement, item, undo);
      case 'combobox':
        return await fillCombobox(first as HTMLInputElement, item);
      case 'file':
        return await fillFile(field, first as HTMLInputElement, item, undo);
    }
  } catch {
    return result(item.id, 'failed', 'the page refused the change');
  }
}

/** Put back what the last fill changed (most recent first). Returns how many fields were restored. */
export function undoAll(undo: UndoEntry[]): number {
  let n = 0;
  for (const entry of undo.splice(0).reverse()) {
    try {
      entry.restore();
      n++;
    } catch {
      /* the page changed under us: leave that field as it is */
    }
  }
  return n;
}
