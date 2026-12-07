/**
 * Client-side checks for the sign-in and sign-up forms. They give fast,
 * friendly feedback only: the server repeats every check and is the
 * authority. Values are sent as JSON and rendered by React (never as HTML),
 * so no input can become markup or SQL on this side.
 */

export const EMAIL_MAX = 254;
export const PASSWORD_MIN = 12;
export const PASSWORD_MAX = 128;
export const NAME_MAX = 150;

// Control characters (C0, DEL) and bidirectional-override characters.
// eslint-disable-next-line no-control-regex
const UNSAFE_CHARS = /[\u0000-\u001F\u007F‪-‮⁦-⁩]/;

// Pragmatic address check: one @, no spaces or brackets, a dotted domain
// with a TLD of 2+ letters. Whether the mailbox works is the server's job.
const EMAIL_RE = /^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.[A-Za-z]{2,63}$/;

export type FormErrors<K extends string> = Partial<Record<K, string>>;

export function normalizeEmail(value: string): string {
  return value.trim();
}

export function validateEmail(raw: string): string | undefined {
  const value = normalizeEmail(raw);
  if (!value) return "Enter your email address.";
  if (value.length > EMAIL_MAX) return `Use at most ${EMAIL_MAX} characters.`;
  if (UNSAFE_CHARS.test(value) || !EMAIL_RE.test(value)) return "Enter a valid email address, like name@example.com.";
  const [local] = value.split("@");
  if (!local || local.length > 64 || local.startsWith(".") || local.endsWith(".") || local.includes(".."))
    return "Enter a valid email address, like name@example.com.";
  return undefined;
}

export function validatePassword(value: string, context: { email?: string; name?: string } = {}): string | undefined {
  if (!value) return "Enter a password.";
  if (value.length < PASSWORD_MIN) return `Use at least ${PASSWORD_MIN} characters.`;
  if (value.length > PASSWORD_MAX) return `Use at most ${PASSWORD_MAX} characters.`;
  if (UNSAFE_CHARS.test(value)) return "Passwords can't contain control characters.";
  if (/^\d+$/.test(value)) return "Use letters as well as numbers.";
  if (new Set(value).size < 4) return "Use a less repetitive password.";
  const lower = value.toLowerCase();
  const local = context.email?.split("@")[0]?.toLowerCase();
  if (local && local.length >= 4 && lower.includes(local)) return "Don't include your email in your password.";
  return undefined;
}

/** For sign-in we only check presence and length: rules may have changed since sign-up. */
export function validateLoginPassword(value: string): string | undefined {
  if (!value) return "Enter your password.";
  if (value.length > PASSWORD_MAX) return `Use at most ${PASSWORD_MAX} characters.`;
  return undefined;
}

export function validateName(raw: string): string | undefined {
  const value = raw.trim();
  if (!value) return "Enter your name.";
  if (value.length > NAME_MAX) return `Use at most ${NAME_MAX} characters.`;
  if (UNSAFE_CHARS.test(value)) return "Names can't contain control characters.";
  if (/[<>]/.test(value)) return "Names can't contain < or >.";
  return undefined;
}

export function hasErrors(errors: Record<string, string | undefined>): boolean {
  return Object.values(errors).some(Boolean);
}
