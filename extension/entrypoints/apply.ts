import { fillField, undoAll, type FillItem, type FillResult, type UndoEntry } from '../src/apply/fill';
import { scanForm } from '../src/apply/scan';
import type { ScannedField } from '../src/apply/types';

/**
 * Injected on demand into the tab (and its same-origin frames) when the user clicks "Scan this form"
 * in the panel. It READS the page and returns what it found. It only WRITES after the user has
 * reviewed every value in the panel and clicked "Fill": then it sets the accepted fields (see
 * src/apply/fill.ts for the rules) and can put them back. It never clicks a button, never submits.
 * The hover outline on one field is restored right after.
 */

type Highlight = { el: HTMLElement; outline: string; offset: string };
type State = {
  elements: Map<string, Element[]>;
  fields: Map<string, ScannedField>;
  marked: Highlight[];
  undo: UndoEntry[];
};

const KEY = '__jobBuddyApply';
const scope = globalThis as unknown as Record<string, State | undefined>;

function clear(state: State) {
  for (const h of state.marked) {
    h.el.style.outline = h.outline;
    h.el.style.outlineOffset = h.offset;
  }
  state.marked = [];
}

function highlight(state: State, id: string) {
  clear(state);
  const members = state.elements.get(id);
  if (!members?.length) return false;
  // A radio/checkbox group is outlined as a whole when it has a container, else option by option.
  const container = members.length > 1 ? members[0]!.closest('fieldset, [role=radiogroup], [role=group], li, div') : null;
  const targets = container ? [container] : members;
  for (const t of targets) {
    const el = t as HTMLElement;
    state.marked.push({ el, outline: el.style.outline, offset: el.style.outlineOffset });
    el.style.outline = '3px solid #4f46e5';
    el.style.outlineOffset = '2px';
  }
  (targets[0] as HTMLElement).scrollIntoView({ block: 'center', behavior: 'smooth' });
  return true;
}

async function fill(state: State, items: FillItem[]): Promise<FillResult[]> {
  clear(state);
  state.undo = [];
  const results: FillResult[] = [];
  for (const item of items) {
    results.push(await fillField(state.fields.get(item.id), state.elements.get(item.id), item, state.undo));
  }
  return results;
}

type Message = { type?: string; id?: string; items?: FillItem[] };

export default defineUnlistedScript(() => {
  const { result, elements } = scanForm(document, location.href);
  const fields = new Map(result.fields.map((f) => [f.id, f]));

  let state = scope[KEY];
  if (!state) {
    state = { elements, fields, marked: [], undo: [] };
    scope[KEY] = state;
    // One listener per page, however many times the script is injected.
    browser.runtime.onMessage.addListener((msg: Message, sender, sendResponse) => {
      const current = scope[KEY];
      if (sender.id !== browser.runtime.id || !current) return;
      if (msg?.type === 'jb-highlight' && msg.id) {
        sendResponse({ ok: highlight(current, msg.id) });
      } else if (msg?.type === 'jb-clear') {
        clear(current);
        sendResponse({ ok: true });
      } else if (msg?.type === 'jb-fill' && Array.isArray(msg.items)) {
        fill(current, msg.items).then((results) => sendResponse({ ok: true, results }));
        return true; // answer asynchronously
      } else if (msg?.type === 'jb-undo') {
        sendResponse({ ok: true, restored: undoAll(current.undo) });
      }
    });
  } else {
    clear(state);
    state.elements = elements;
    state.fields = fields;
  }
  return result;
});
