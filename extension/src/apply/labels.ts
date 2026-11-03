import { clean, clip } from './text';

const CONTROLS = 'input, select, textarea, button, [role=combobox], [role=listbox]';
const MAX_LABEL = 300;

/** Remove "*", "(required)", "(obligatoire)"... and say whether the label marked the field required. */
export function stripMarkers(raw: string): { text: string; required: boolean } {
  let text = clean(raw);
  let required = false;
  // "*" and its look-alikes (Lever uses "✱"), "(required)", "(obligatoire)".
  const markers = /\s*([*✱✲∗⁎]|\((required|obligatoire|requis)\)|\b(required|obligatoire)\b)\s*$/i;
  const leading = /^\s*[*✱✲∗⁎]\s*/;
  for (let guard = 0; guard < 3; guard++) {
    const next = text.replace(markers, '').replace(leading, '');
    if (next === text) break;
    required = true;
    text = next;
  }
  text = text.replace(/\s*\((optional|optionnel|facultatif)\)\s*$/i, '');
  return { text: clip(clean(text), MAX_LABEL), required };
}

type Root = Document | ShadowRoot;
const rootOf = (el: Element): Root => el.getRootNode() as Root;

function textOf(node: Element | null): string {
  return node ? clean(node.textContent) : '';
}

/** Text of an element without the form controls inside it (a label that wraps its own input). */
function ownText(el: Element): string {
  const copy = el.cloneNode(true) as Element;
  copy.querySelectorAll('select, textarea, input, button, script, style, svg').forEach((n) => n.remove());
  return clean(copy.textContent);
}

function hasControl(el: Element): boolean {
  return el.matches(CONTROLS) || el.querySelector(CONTROLS) !== null;
}

function byIds(el: Element, ids: string | null): string {
  if (!ids) return '';
  const root = rootOf(el);
  return clean(
    ids
      .split(/\s+/)
      .map((id) => textOf(root.getElementById(id)))
      .join(' '),
  );
}

function labelsFor(el: Element): Element[] {
  const id = el.getAttribute('id');
  if (!id) return [];
  return [...rootOf(el).querySelectorAll('label[for]')].filter((l) => l.getAttribute('for') === id);
}

/**
 * The question text found just before a control: the closest preceding block of text that is not
 * itself (or does not contain) another control. This is how Lever and most custom forms label things.
 */
export function nearestQuestionText(start: Element): string {
  let node: Element | null = start;
  for (let depth = 0; node && depth < 5; depth++) {
    let sib = node.previousElementSibling;
    while (sib) {
      if (hasControl(sib)) break; // crossed into the previous question
      if (/^H[1-6]$/.test(sib.tagName)) {
        sib = sib.previousElementSibling; // a section title, not the question
        continue;
      }
      const t = ownText(sib);
      if (t && t.length <= 400) return t;
      sib = sib.previousElementSibling;
    }
    node = node.parentElement;
    if (!node || node.matches('form, body, main')) break;
  }
  return '';
}

/** The help text that goes with a control (aria-describedby), short. */
function hintOf(el: Element): string {
  return clip(byIds(el, el.getAttribute('aria-describedby')), 200);
}

export type LabelInfo = { label: string; hint: string; required: boolean };

/**
 * The visible question for one control, in order of reliability: aria-labelledby, label[for],
 * a wrapping label, aria-label, the text before it, the placeholder.
 */
export function labelOf(el: Element): LabelInfo {
  const found =
    byIds(el, el.getAttribute('aria-labelledby')) ||
    labelsFor(el)
      .map(ownText)
      .join(' ')
      .trim() ||
    ((): string => {
      const wrap = el.closest('label');
      return wrap ? ownText(wrap) : '';
    })() ||
    clean(el.getAttribute('aria-label')) ||
    nearestQuestionText(el) ||
    clean(el.getAttribute('placeholder')) ||
    clean(el.getAttribute('title'));
  const { text, required } = stripMarkers(found);
  // Descriptions are not the label, but a "*" there still marks the field required.
  return { label: text, hint: hintOf(el), required };
}

/** The label of one option of a radio/checkbox group ("Yes", "French (FRA)"). */
export function optionLabel(el: Element): string {
  const own =
    labelsFor(el)
      .map(ownText)
      .join(' ')
      .trim() ||
    ((): string => {
      const wrap = el.closest('label');
      return wrap ? ownText(wrap) : '';
    })() ||
    clean(el.getAttribute('aria-label')) ||
    // <input> followed by its text, with no <label> at all
    clean(el.nextSibling?.textContent) ||
    textOf(el.nextElementSibling);
  return clip(stripMarkers(own).text || clean(el.getAttribute('value')), MAX_LABEL);
}

/** The question shared by a radio/checkbox group: its fieldset legend, ARIA group label, or text before the options. */
export function groupLabel(members: Element[]): LabelInfo {
  const first = members[0]!;
  const group = first.closest('fieldset, [role=radiogroup], [role=group]');
  let found = '';
  if (group) {
    found =
      byIds(group, group.getAttribute('aria-labelledby')) ||
      clean(group.getAttribute('aria-label')) ||
      textOf([...group.children].find((c) => c.tagName === 'LEGEND') ?? null);
  }
  if (!found) {
    // The question is before the option rows; walk up from the first option's own row.
    found = nearestQuestionText(first.closest('label') ?? first);
  }
  const { text, required } = stripMarkers(found);
  return { label: text, hint: group ? hintOf(group) : '', required };
}

/** The closest heading above a control ("Contact", "Questions"), for grouping in the panel. */
export function sectionOf(el: Element, headings: Element[]): string {
  let best = '';
  for (const h of headings) {
    if (h.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING) best = textOf(h);
    else break;
  }
  return clip(best, 80);
}
