import { fold } from './text';
import type { SkipReason } from './types';

/**
 * Controls that must never be filled, whatever the page or the profile says: credentials, one-time
 * codes, payment details, identity-document numbers, captchas. The server applies the same rules
 * again (app/apply/classify.py): keep the two lists in step.
 */
const PATTERNS: [SkipReason, RegExp][] = [
  ['password', /\b(password|mot de passe|mdp|passcode)\b|\bpwd\b/],
  [
    'otp',
    /\botp\b|one time (code|password)|verification code|code de (verification|confirmation)|code sms|security code|code de securite/,
  ],
  [
    'payment',
    /\b(card number|numero de carte|credit card|debit card|carte (bancaire|de credit|bleue)|cvv|cvc|iban|bic|swift|rib|expiry date|expiration date|date d expiration)\b|cardnumber|creditcard|ccnumber/,
  ],
  [
    'identity-number',
    /\b(social security|securite sociale|ssn|nir|insee|passport|passeport|national id|id card|identity card|carte d identite|carte nationale d identite|cni|tax id|numero fiscal|siret|siren|driver s licen[sc]e|permis de conduire)\b|numero (de )?(secu|permis|titre de sejour)|passport number/,
  ],
  ['captcha', /captcha|turnstile/],
];

const AUTOCOMPLETE: Record<string, SkipReason> = {
  'current-password': 'password',
  'new-password': 'password',
  'one-time-code': 'otp',
};

export type SafetyInput = {
  inputType: string;
  autocomplete: string;
  name: string;
  id: string;
  label: string;
  placeholder: string;
  disabled: boolean;
  readOnly: boolean;
};

/** Lowercase letters and digits only: `cardNumber` and `card_number` become comparable. */
const squash = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, '');

export function skipReason(i: SafetyInput): SkipReason | null {
  if (i.inputType === 'password') return 'password';
  for (const token of i.autocomplete.toLowerCase().split(/\s+/)) {
    if (AUTOCOMPLETE[token]) return AUTOCOMPLETE[token];
    if (token.startsWith('cc-')) return 'payment';
  }
  const text = [i.label, i.placeholder, i.name, i.id].map(fold).join(' ') + ' ' + squash(i.name) + ' ' + squash(i.id);
  for (const [reason, re] of PATTERNS) if (re.test(text)) return reason;
  if (i.disabled) return 'disabled';
  if (i.readOnly) return 'readonly';
  return null;
}
