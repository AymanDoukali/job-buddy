import type { FrameScan, ScannedField } from './types';

const MAX_OPTIONS = 12;

function line(f: ScannedField, guess?: string): string {
  const flags = [f.required ? 'required' : '', f.has_value ? 'prefilled' : '', f.skip ? `SKIP:${f.skip}` : '']
    .filter(Boolean)
    .join(' ');
  const attrs = [
    f.name && `name=${f.name}`,
    f.element_id && `id=${f.element_id}`,
    f.autocomplete && `autocomplete=${f.autocomplete}`,
    f.maxlength && `maxlength=${f.maxlength}`,
    f.section && `section="${f.section}"`,
    guess && `guess=${guess}`,
  ]
    .filter(Boolean)
    .join(' ');
  const head = `#${f.id} [${f.kind}]${flags ? ` ${flags}` : ''} "${f.label}"`;
  const options = f.options.length
    ? `\n     options (${f.options.length}): ${f.options
        .slice(0, MAX_OPTIONS)
        .map((o) => o.label)
        .join(' | ')}${f.options.length > MAX_OPTIONS ? ' | ...' : ''}`
    : '';
  return `${head}${attrs ? `  ${attrs}` : ''}${options}`;
}

/**
 * The form's structure as text, for bug reports when a site is read wrongly. It holds labels, types,
 * names and option texts, never values typed in the fields.
 */
export function formatScans(scans: FrameScan[], guesses: Record<string, string> = {}): string {
  const out = ['Job Buddy form structure (labels and types only, no values)'];
  for (const { frameId, scan } of scans) {
    out.push(
      '',
      `--- frame ${frameId}: ${scan.page} (${scan.site}) "${scan.title}"`,
      `signals: captcha=${scan.signals.captcha} tracksTyping=${scan.signals.tracksTyping} otherForms=${scan.signals.otherForms} embedded=${
        scan.signals.embedded.map((e) => e.host).join(',') || 'none'
      }`,
    );
    for (const f of scan.fields) out.push(line(f, guesses[`${frameId}:${f.id}`]));
    if (scan.fields.length === 0) out.push('(no fields)');
  }
  return out.join('\n');
}
