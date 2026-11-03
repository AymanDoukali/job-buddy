import { detectSite } from '../extractors';
import { groupLabel, labelOf, optionLabel, sectionOf } from './labels';
import { skipReason } from './safety';
import { clean, clip, fold, hash } from './text';
import type { EmbeddedForm, FieldKind, FieldOption, ScanResult, ScanSignals, ScannedField } from './types';

/** Cookie banners and consent managers: their checkboxes are not part of the application. */
const COOKIE_AREA =
  '[id*="cookie" i], [class*="cookie" i], [aria-label*="cookie" i], #onetrust-consent-sdk, #CybotCookiebotDialog, #didomi-host, .axeptio_mount, #tarteaucitronRoot, [id*="consent" i][role=dialog], [class*="gdpr-banner" i]';

const NOT_FIELDS = new Set(['hidden', 'submit', 'button', 'reset', 'image', 'search', 'range', 'color']);
/** Often visually hidden behind a styled label: judged by their surroundings, not by themselves. */
const STYLED = new Set(['file', 'checkbox', 'radio']);

const TRACKING_NAME = /keystroke|keypress|paste|pointer|mouse|typing|form[_-]?metrics|device[_-]?signals/i;
const CAPTCHA = '.g-recaptcha, .h-captcha, .cf-turnstile, [data-sitekey], iframe[src*="recaptcha" i], iframe[src*="hcaptcha" i], iframe[src*="turnstile" i], input[name*="captcha" i]';

/** Applicant-tracking and career-site hosts whose forms are often embedded in a company page. */
const ATS_HOSTS =
  /(^|\.)(greenhouse\.io|lever\.co|myworkdayjobs\.com|workable\.com|smartrecruiters\.com|recruitee\.com|teamtailor\.com|ashbyhq\.com|bamboohr\.com|icims\.com|taleo\.net|jobvite\.com|personio\.(de|com)|breezy\.hr|welcomekit\.co|welcometothejungle\.com|hellowork\.com|talentsoft\.com|flatchr\.io|jobaffinity\.fr|digitalrecruiters\.com|beetween\.com|pinpointhq\.com|successfactors\.(eu|com)|oraclecloud\.com)$/i;
const APPLY_HINT = /apply|career|jobs?\b|recruit|candidat|postul|emploi/i;

type Root = Document | ShadowRoot;

export type ScanOutput = { result: ScanResult; elements: Map<string, Element[]> };

/** querySelectorAll that also looks inside open shadow roots. */
function deepAll(root: ParentNode, selector: string): Element[] {
  const out = [...root.querySelectorAll(selector)];
  for (const host of root.querySelectorAll('*')) {
    const shadow = (host as Element).shadowRoot;
    if (shadow) out.push(...deepAll(shadow, selector));
  }
  return out;
}

function inputType(el: Element): string {
  const tag = el.tagName.toLowerCase();
  return tag === 'input' ? (el.getAttribute('type') ?? 'text').toLowerCase() : tag;
}

/** Is this element (or what it contributes) hidden by display:none / visibility:hidden, inline or computed? */
function styledHidden(el: Element): boolean {
  const inline = (el as HTMLElement).style;
  if (inline?.display === 'none' || inline?.visibility === 'hidden') return true;
  try {
    const computed = el.ownerDocument.defaultView?.getComputedStyle(el);
    return computed?.display === 'none' || computed?.visibility === 'hidden';
  } catch {
    return false;
  }
}

/**
 * Visible for the user: no `hidden`, aria-hidden or display:none on the way up. A COLLAPSED `<details>`
 * ("Pour personnaliser votre message, cliquez ici") does not count as hidden: its fields are real and
 * can be filled before it is opened, whereas a step or tab hidden with display:none is not scanned.
 * (`checkVisibility()` would say "hidden" for a closed details, so it is not used.)
 */
function ancestorsVisible(el: Element): boolean {
  for (let n = el.parentElement; n; n = n.parentElement) {
    if (n.hasAttribute('hidden') || n.getAttribute('aria-hidden') === 'true') return false;
    if (styledHidden(n)) return false;
  }
  return true;
}

function selfVisible(el: Element): boolean {
  return !styledHidden(el);
}

function eligible(el: Element): boolean {
  const type = inputType(el);
  if (el.tagName === 'INPUT' && NOT_FIELDS.has(type)) return false;
  if (el.closest(COOKIE_AREA) || el.closest('[role=search]')) return false;
  const styled = STYLED.has(type);
  if (el.getAttribute('aria-hidden') === 'true' && !styled) return false;
  if (!ancestorsVisible(el)) return false;
  return styled || selfVisible(el);
}

function isCombobox(el: Element): boolean {
  const popup = el.getAttribute('aria-haspopup');
  return (
    el.getAttribute('role') === 'combobox' ||
    popup === 'listbox' ||
    el.getAttribute('aria-autocomplete') === 'list' ||
    /select__input|react-select/.test(el.getAttribute('class') ?? '')
  );
}

function kindOf(el: Element): FieldKind {
  const type = inputType(el);
  if (type === 'select') return 'select';
  if (type === 'textarea') return 'textarea';
  if (type === 'file') return 'file';
  if (type === 'checkbox') return 'checkbox';
  if (type === 'radio') return 'radio';
  if (type === 'email' || type === 'tel' || type === 'url' || type === 'number') return type;
  if (['date', 'datetime-local', 'month', 'week', 'time'].includes(type)) return 'date';
  return isCombobox(el) ? 'combobox' : 'text';
}

function isDisabled(el: Element): boolean {
  try {
    return el.matches(':disabled');
  } catch {
    return (el as HTMLInputElement).disabled === true;
  }
}

function maxLength(el: Element): number | null {
  const n = Number(el.getAttribute('maxlength'));
  return Number.isFinite(n) && n > 0 ? n : null;
}

function selectOptions(el: HTMLSelectElement): FieldOption[] {
  return [...el.options]
    .filter((o) => o.value !== '' && !o.disabled)
    .slice(0, 400)
    .map((o) => ({ value: o.value, label: clip(clean(o.textContent), 200) }));
}

function hasValue(members: Element[], kind: FieldKind): boolean {
  const first = members[0]! as HTMLInputElement;
  switch (kind) {
    case 'checkbox':
    case 'checkbox-group':
    case 'radio':
      return members.some((m) => (m as HTMLInputElement).checked);
    case 'file':
      return (first.files?.length ?? 0) > 0;
    case 'select':
      return (first as unknown as HTMLSelectElement).value !== '';
    default:
      return clean(first.value) !== '';
  }
}

function describe(id: string, members: Element[], headings: Element[]): ScannedField {
  const first = members[0]!;
  const type = inputType(first);
  let kind = kindOf(first);
  const group = (kind === 'radio' || kind === 'checkbox') && members.length > 1;
  if (group && kind === 'checkbox') kind = 'checkbox-group';

  const info = kind === 'radio' || kind === 'checkbox-group' ? groupLabel(members) : labelOf(first);
  let options: FieldOption[] = [];
  if (kind === 'select') options = selectOptions(first as HTMLSelectElement);
  else if (kind === 'radio' || kind === 'checkbox-group') {
    options = members.map((m) => ({ value: (m as HTMLInputElement).value, label: optionLabel(m) }));
  }

  const name = clip(first.getAttribute('name') ?? '', 300);
  const elementId =
    clip(first.getAttribute('data-automation-id') ?? first.getAttribute('id') ?? '', 300);
  const autocomplete = clean(first.getAttribute('autocomplete'));
  const placeholder = clip(clean(first.getAttribute('placeholder')), 300);
  const skip = skipReason({
    inputType: type,
    autocomplete,
    name,
    id: elementId,
    label: info.label,
    placeholder,
    disabled: members.every(isDisabled),
    readOnly: members.every((m) => (m as HTMLInputElement).readOnly === true),
  });

  return {
    id,
    kind,
    input_type: type === 'select' || type === 'textarea' ? '' : type,
    label: info.label,
    hint: info.hint,
    name,
    element_id: elementId,
    autocomplete: autocomplete === 'off' || autocomplete === 'on' ? '' : autocomplete,
    placeholder,
    section: sectionOf(first, headings),
    required: info.required || members.some((m) => (m as HTMLInputElement).required || m.getAttribute('aria-required') === 'true'),
    multiple: type === 'select' && (first as HTMLSelectElement).multiple === true,
    maxlength: maxLength(first),
    accept: clip(first.getAttribute('accept') ?? '', 200),
    options,
    has_value: hasValue(members, kind),
    skip,
    fingerprint: hash(`${fold(info.label)}|${kind}|${options.map((o) => fold(o.label)).sort().join(',')}`),
  };
}

function signalsOf(doc: Document, pageUrl: string, all: Element[], groups: number): ScanSignals {
  const origin = new URL(pageUrl).origin;
  const embedded: EmbeddedForm[] = [];
  for (const frame of doc.querySelectorAll('iframe[src]')) {
    try {
      const src = new URL(frame.getAttribute('src')!, pageUrl);
      if (!/^https?:$/.test(src.protocol) || src.origin === origin) continue;
      const known = ATS_HOSTS.test(src.hostname);
      const text = `${src.pathname} ${frame.getAttribute('title') ?? ''} ${frame.id}`;
      if (!known && !APPLY_HINT.test(text)) continue;
      if (/recaptcha|hcaptcha|turnstile|googletagmanager|doubleclick/.test(src.hostname + src.pathname)) continue;
      embedded.push({ src: clip(src.href, 1000), host: src.hostname, known });
    } catch {
      /* a malformed src is not a form */
    }
    if (embedded.length >= 5) break;
  }
  return {
    captcha: doc.querySelector(CAPTCHA) !== null,
    tracksTyping: all.some((el) => TRACKING_NAME.test(`${el.getAttribute('name') ?? ''} ${el.getAttribute('id') ?? ''}`)),
    embedded,
    otherForms: Math.max(0, groups - 1),
  };
}

/**
 * Read the application form of the page: its fields, what each one is, and what must not be touched.
 * Reads only the DOM already loaded; never writes to it, never reads the values typed in fields
 * (only whether one is filled), never clicks.
 */
export function scanForm(doc: Document, pageUrl: string): ScanOutput {
  const all = deepAll(doc, 'input, select, textarea');
  const controls = all.filter(eligible);

  // The application is the form (or dialog) with the most controls; search boxes, newsletter and
  // login forms elsewhere on the page are left out.
  const groups = new Map<Node, Element[]>();
  for (const el of controls) {
    const scope: Node = el.closest('form, [role=dialog], dialog') ?? (el.getRootNode() as Root);
    groups.set(scope, [...(groups.get(scope) ?? []), el]);
  }
  let best: Element[] = [];
  for (const members of groups.values()) if (members.length > best.length) best = members;

  const headings = deepAll(doc, 'h1, h2, h3, h4, [role=heading]');
  const fields: ScannedField[] = [];
  const elements = new Map<string, Element[]>();
  const seen = new Set<Element>();
  for (const el of best) {
    if (seen.has(el)) continue;
    let members = [el];
    const type = inputType(el);
    const name = el.getAttribute('name');
    if ((type === 'radio' || type === 'checkbox') && name) {
      members = best.filter((o) => inputType(o) === type && o.getAttribute('name') === name);
    }
    members.forEach((m) => seen.add(m));
    const id = `f${fields.length}`;
    fields.push(describe(id, members, headings));
    elements.set(id, members);
  }

  const url = new URL(pageUrl);
  return {
    result: {
      page: url.origin + url.pathname,
      title: clip(clean(doc.title), 150),
      site: detectSite(pageUrl),
      fields,
      signals: signalsOf(doc, pageUrl, all, groups.size),
    },
    elements,
  };
}
