import type { Site } from '../extractors/types';

export type FieldKind =
  | 'text'
  | 'email'
  | 'tel'
  | 'url'
  | 'number'
  | 'date'
  | 'textarea'
  | 'select'
  | 'combobox'
  | 'radio'
  | 'checkbox'
  | 'checkbox-group'
  | 'file';

/** Why a control is listed but never touched. */
export type SkipReason = 'password' | 'otp' | 'payment' | 'identity-number' | 'captcha' | 'disabled' | 'readonly';

export type FieldOption = { value: string; label: string };

/** One question on the form. Values typed in the page are NOT read: only `has_value`. */
export type ScannedField = {
  /** Unique within one frame's scan ("f0", "f1"...). */
  id: string;
  kind: FieldKind;
  /** The raw `type` attribute of the input ('' for select/textarea). */
  input_type: string;
  label: string;
  hint: string;
  name: string;
  element_id: string;
  autocomplete: string;
  placeholder: string;
  section: string;
  required: boolean;
  multiple: boolean;
  maxlength: number | null;
  accept: string;
  options: FieldOption[];
  has_value: boolean;
  skip: SkipReason | null;
  /** Same question => same fingerprint, on any page (used to remember answers). */
  fingerprint: string;
};

/** An application form embedded from another site: its fields cannot be read from this page. */
export type EmbeddedForm = { src: string; host: string; known: boolean };

export type ScanSignals = {
  /** A captcha is on the page. It is never touched. */
  captcha: boolean;
  /** The form measures typing/pasting/pointer movement: programmatic filling looks different. */
  tracksTyping: boolean;
  embedded: EmbeddedForm[];
  /** Other forms on the page that were ignored (search, newsletter, login...). */
  otherForms: number;
};

export type ScanResult = {
  /** origin + path only (no query string, no fragment). */
  page: string;
  title: string;
  site: Site;
  fields: ScannedField[];
  signals: ScanSignals;
};

/** One frame's scan, tagged with the frame it came from. */
export type FrameScan = { frameId: number; scan: ScanResult };

/** Answer to the panel's "scan this form" request. */
export type ScanResponse =
  | { ok: true; frames: FrameScan[] }
  | {
      ok: false;
      /** off: the user turned autofill off for this site; no-access: no permission for this tab yet. */
      code: 'off' | 'no-access';
      message: string;
      site?: Site;
    };
