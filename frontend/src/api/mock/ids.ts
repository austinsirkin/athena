/** Public ids in the same format as the backend: type letter + 10 Crockford base32 chars. */
const ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";

export type IdPrefix = "C" | "U" | "P" | "T" | "G" | "A";

export function newPublicId(prefix: IdPrefix): string {
  const bytes = new Uint8Array(10);
  crypto.getRandomValues(bytes);
  let out: string = prefix;
  for (const byte of bytes) out += ALPHABET[byte % 32];
  return out;
}
