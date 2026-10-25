import { describe, expect, it } from 'vitest';
import { bytesToBase64, kindOf, masterSummary, readPicked } from '../src/cv/master-files';

const info = {
  source: 'uploaded' as const,
  filename: 'cv_master.tex',
  experiences: 3,
  projects: 2,
  photo_file: 'me.png',
  photo_present: true,
  compiles: true,
  pages: 1,
  free_pt: 2.54,
};

describe('master files', () => {
  it('sorts files by what they are', () => {
    expect(kindOf('cv_master.TEX')).toBe('tex');
    expect(kindOf('me.PNG')).toBe('asset');
    expect(kindOf('me.jpeg')).toBe('asset');
    expect(kindOf('notes.docx')).toBe('other');
  });

  it('encodes bytes as base64, also for large inputs', () => {
    expect(bytesToBase64(new Uint8Array([104, 105]))).toBe('aGk=');
    expect(bytesToBase64(new Uint8Array(100_000).fill(65)).length).toBe(133_336);
  });

  it('reads the tex untouched and the photo as base64, and says what it skipped', async () => {
    const tex = '\\documentclass{article}\r\nline two\r\n';
    const picked = await readPicked([
      new File([tex], 'cv_master.tex'),
      new File([new Uint8Array([104, 105])], 'me.png'),
      new File(['x'], 'other.tex'),
      new File(['x'], 'cv.docx'),
    ]);
    expect(picked.tex).toEqual({ name: 'cv_master.tex', text: tex });
    expect(picked.assets).toEqual({ 'me.png': 'aGk=' });
    expect(picked.skipped).toEqual(['other.tex (only one .tex)', 'cv.docx (not a .tex, png, jpg or pdf)']);
  });

  it('summarises what the server found', () => {
    expect(masterSummary(info)).toBe('cv_master.tex · 3 experiences · 2 projects · photo me.png · compiles: 1 page, 2.5 pt free');
    expect(masterSummary({ ...info, photo_present: false, compiles: null })).toContain('photo me.png MISSING');
    expect(masterSummary({ ...info, source: 'none' })).toBe('No master CV yet.');
  });
});
