import type { FrameScan, ScannedField } from './types';

/**
 * Pages whose address says "this is the application form" (jobs.lever.co/x/id/apply, /candidature,
 * /postuler...). Analysing them as a job would save a thin duplicate of the posting, so the toolbar
 * click only opens the panel there. A posting and its form on one page (Greenhouse) are not matched.
 */
const APPLY_PATH = /(^|\/)(apply|applynow|application|applications|job-application|candidature|candidater|postuler)(\/|$)/i;

export function looksLikeApplicationUrl(url: string): boolean {
  try {
    return APPLY_PATH.test(new URL(url).pathname);
  } catch {
    return false;
  }
}

/** One scanned field as the server's FormField (id tagged with its frame; options as labels). */
export function toFormField(frameId: number, f: ScannedField) {
  return {
    id: `${frameId}:${f.id}`,
    kind: f.kind,
    label: f.label,
    hint: f.hint,
    name: f.name,
    element_id: f.element_id,
    autocomplete: f.autocomplete,
    placeholder: f.placeholder,
    section: f.section,
    input_type: f.input_type,
    required: f.required,
    has_value: f.has_value,
    maxlength: f.maxlength,
    fingerprint: f.fingerprint,
    options: f.options.map((o) => o.label),
    skip: f.skip,
  };
}

/** The scanned fields of every frame. */
export function toFormFields(frames: FrameScan[]) {
  return frames.flatMap(({ frameId, scan }) => scan.fields.map((f) => toFormField(frameId, f)));
}
