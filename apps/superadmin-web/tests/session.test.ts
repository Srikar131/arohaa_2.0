import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createSession, passwordMatches, sessionIsValid, SESSION_HOURS, signInConfigured } from "@/lib/session";

const SECRET = "s".repeat(64);

beforeEach(() => {
  vi.stubEnv("CONSOLE_SESSION_SECRET", SECRET);
  vi.stubEnv("CONSOLE_PASSWORD", "correct horse battery");
});

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("the console session", () => {
  it("accepts its own cookie until it expires", async () => {
    const now = 1_800_000_000_000;
    const cookie = await createSession(now);
    expect(await sessionIsValid(cookie, now + 1000)).toBe(true);
    expect(await sessionIsValid(cookie, now + SESSION_HOURS * 3600 * 1000 + 1)).toBe(false);
  });

  it("refuses a cookie with a later expiry and the old signature", async () => {
    const now = 1_800_000_000_000;
    const [expires, signature] = (await createSession(now)).split(".");
    expect(await sessionIsValid(`${Number(expires) + 86_400_000}.${signature}`, now)).toBe(false);
  });

  it("refuses a cookie signed with another key, and anything malformed", async () => {
    const cookie = await createSession();
    vi.stubEnv("CONSOLE_SESSION_SECRET", "t".repeat(64));
    expect(await sessionIsValid(cookie)).toBe(false);
    for (const value of [undefined, "", "abc", "1.2.3", `${Date.now() + 1000}.`, "notanumber.abcdef"]) {
      expect(await sessionIsValid(value)).toBe(false);
    }
  });

  it("matches only the configured password", async () => {
    expect(await passwordMatches("correct horse battery")).toBe(true);
    expect(await passwordMatches("correct horse batterx")).toBe(false);
    expect(await passwordMatches("")).toBe(false);
  });

  it("cannot sign anyone in without a password or with a short signing key", async () => {
    vi.stubEnv("CONSOLE_PASSWORD", "");
    expect(signInConfigured()).toBe(false);
    expect(await passwordMatches("")).toBe(false);
    vi.stubEnv("CONSOLE_PASSWORD", "x");
    vi.stubEnv("CONSOLE_SESSION_SECRET", "short");
    expect(signInConfigured()).toBe(false);
    expect(await passwordMatches("x")).toBe(false);
    expect(await sessionIsValid("9999999999999.abc")).toBe(false);
    await expect(createSession()).rejects.toThrow();
  });
});
