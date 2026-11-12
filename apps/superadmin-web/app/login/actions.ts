"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { createSession, passwordMatches, SESSION_COOKIE, SESSION_HOURS, signInConfigured } from "@/lib/session";

export interface SignInState {
  error: string | null;
}

/** Only a path on this site is followed after sign-in, never another host. */
function safeNext(value: FormDataEntryValue | null): string {
  return typeof value === "string" && value.startsWith("/") && !value.startsWith("//") ? value : "/";
}

export async function signIn(_: SignInState, form: FormData): Promise<SignInState> {
  if (!signInConfigured()) {
    return { error: "Sign-in is not set up on this server. Run infra/mumbai/setup-console.sh." };
  }
  const password = form.get("password");
  if (typeof password !== "string" || !(await passwordMatches(password))) {
    // A wrong guess costs a second, which is enough to make guessing a long password pointless.
    await new Promise((resolve) => setTimeout(resolve, 1000));
    return { error: "That password is not right." };
  }
  const jar = await cookies();
  jar.set(SESSION_COOKIE, await createSession(), {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.CONSOLE_COOKIE_SECURE === "true",
    path: "/",
    maxAge: SESSION_HOURS * 3600,
  });
  redirect(safeNext(form.get("next")));
}

export async function signOut(): Promise<void> {
  (await cookies()).delete(SESSION_COOKIE);
  redirect("/login");
}
