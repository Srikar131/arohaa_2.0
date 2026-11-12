/**
 * The Control Room's sign-in. One operator password (CONSOLE_PASSWORD) and a signed cookie.
 *
 * The cookie holds only its expiry time and an HMAC of it, keyed with CONSOLE_SESSION_SECRET.
 * Everything here uses Web Crypto, so the same code runs in the middleware and on the server.
 * Per-person accounts arrive with the gateway's login routes.
 */

export const SESSION_COOKIE = "arohha_console";
export const SESSION_HOURS = 12;

const encoder = new TextEncoder();

function secret(): string | null {
  const value = process.env.CONSOLE_SESSION_SECRET?.trim();
  return value && value.length >= 32 ? value : null;
}

async function sign(key: string, message: string): Promise<string> {
  const cryptoKey = await crypto.subtle.importKey(
    "raw",
    encoder.encode(key),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const signature = await crypto.subtle.sign("HMAC", cryptoKey, encoder.encode(message));
  return Array.from(new Uint8Array(signature), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function sameText(left: string, right: string): boolean {
  if (left.length !== right.length) return false;
  let difference = 0;
  for (let index = 0; index < left.length; index += 1) {
    difference |= left.charCodeAt(index) ^ right.charCodeAt(index);
  }
  return difference === 0;
}

/** True when sign-in can work at all: both the password and the signing key are configured. */
export function signInConfigured(): boolean {
  return secret() !== null && Boolean(process.env.CONSOLE_PASSWORD?.trim());
}

export async function passwordMatches(given: string): Promise<boolean> {
  const key = secret();
  const expected = process.env.CONSOLE_PASSWORD?.trim();
  if (!key || !expected) return false;
  // Both sides are hashed first, so the comparison never depends on the password's length.
  return sameText(await sign(key, `password:${given}`), await sign(key, `password:${expected}`));
}

export async function createSession(now: number = Date.now()): Promise<string> {
  const key = secret();
  if (!key) throw new Error("CONSOLE_SESSION_SECRET is not set");
  const expires = String(now + SESSION_HOURS * 3600 * 1000);
  return `${expires}.${await sign(key, `session:${expires}`)}`;
}

export async function sessionIsValid(value: string | undefined, now: number = Date.now()): Promise<boolean> {
  const key = secret();
  if (!key || !value) return false;
  const [expires, signature, ...rest] = value.split(".");
  if (!expires || !signature || rest.length > 0 || !/^\d+$/.test(expires)) return false;
  if (Number(expires) <= now) return false;
  return sameText(signature, await sign(key, `session:${expires}`));
}
