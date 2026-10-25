/** Sorting and reading the files picked for the master CV (the .tex and its photo). */

export type Picked = { tex?: { name: string; text: string }; assets: Record<string, string>; skipped: string[] };

const ASSET_EXT = /\.(png|jpe?g|pdf)$/i;
const MAX_ASSET_BYTES = 8_000_000;

export function kindOf(name: string): 'tex' | 'asset' | 'other' {
  if (/\.tex$/i.test(name)) return 'tex';
  return ASSET_EXT.test(name) ? 'asset' : 'other';
}

/** Bytes -> base64 in chunks (spreading a large array into one call overflows the stack). */
export function bytesToBase64(bytes: Uint8Array): string {
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

/** The .tex as text (line endings untouched) and the other files as base64, by name. */
export async function readPicked(files: File[]): Promise<Picked> {
  const picked: Picked = { assets: {}, skipped: [] };
  for (const f of files) {
    const kind = kindOf(f.name);
    if (kind === 'tex') {
      if (picked.tex) picked.skipped.push(`${f.name} (only one .tex)`);
      else picked.tex = { name: f.name, text: await f.text() };
    } else if (kind === 'asset' && f.size <= MAX_ASSET_BYTES) {
      picked.assets[f.name] = bytesToBase64(new Uint8Array(await f.arrayBuffer()));
    } else {
      picked.skipped.push(kind === 'asset' ? `${f.name} (over 8 MB)` : `${f.name} (not a .tex, png, jpg or pdf)`);
    }
  }
  return picked;
}

/** One line on what the server found in the master. */
export function masterSummary(i: {
  source: 'uploaded' | 'config' | 'none';
  filename: string | null;
  experiences: number;
  projects: number;
  photo_file: string | null;
  photo_present: boolean;
  compiles: boolean | null;
  pages: number | null;
  free_pt: number | null;
}): string {
  if (i.source === 'none') return 'No master CV yet.';
  const parts = [
    `${i.filename}`,
    `${i.experiences} experience${i.experiences === 1 ? '' : 's'}`,
    `${i.projects} project${i.projects === 1 ? '' : 's'}`,
  ];
  if (i.photo_file) parts.push(i.photo_present ? `photo ${i.photo_file}` : `photo ${i.photo_file} MISSING`);
  if (i.compiles) {
    parts.push(`compiles: ${i.pages} page${i.pages === 1 ? '' : 's'}, ${(i.free_pt ?? 0).toFixed(1)} pt free`);
  }
  return parts.join(' · ');
}
