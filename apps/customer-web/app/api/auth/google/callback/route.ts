import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import { CustomerApiError, googleLoginLookup, linkGoogleAccount } from "@/lib/customer-api";
import {
  decodeGooglePendingCookie,
  encodeGooglePendingCookie,
  exchangeGoogleCodeForProfile,
  GOOGLE_OAUTH_STATE_COOKIE,
  GOOGLE_PENDING_COOKIE,
  googleRedirectUri,
  requestOrigin,
  verifySignedValue,
} from "@/lib/google-oauth";
import { getCustomerToken, setCustomerSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<Response> {
  const origin = requestOrigin(request);
  const url = new URL(request.url);
  // The login page shows only the codes it knows; the reasons behind them are logged here.
  const failTo = (code: string) => NextResponse.redirect(`${origin}/login?error=${code}`);
  const errParam = url.searchParams.get("error");
  if (errParam) {
    return failTo(errParam === "access_denied" ? "google_cancelled" : "google_failed");
  }

  const code = url.searchParams.get("code")?.trim() || "";
  const state = url.searchParams.get("state")?.trim() || "";
  const jar = await cookies();
  const signedState = jar.get(GOOGLE_OAUTH_STATE_COOKIE)?.value;
  const expectedState = verifySignedValue(signedState);
  jar.delete(GOOGLE_OAUTH_STATE_COOKIE);

  if (!code || !state || !expectedState || state !== expectedState) {
    return failTo("google_expired");
  }

  try {
    const profile = await exchangeGoogleCodeForProfile({
      code,
      redirectUri: googleRedirectUri(origin),
    });
    if (!profile.sub) {
      throw new Error("Google profile did not include a verified subject identifier.");
    }
    const existingToken = await getCustomerToken();
    if (existingToken) {
      await linkGoogleAccount(profile.sub, profile.email, existingToken);
      return NextResponse.redirect(`${origin}/portal`);
    }
    const lookup = await googleLoginLookup(profile.email, profile.sub, profile.fullName);
    if (lookup.registered && lookup.access_token && lookup.tenant_id) {
      await setCustomerSession(lookup.access_token, lookup.tenant_id);
      return NextResponse.redirect(`${origin}/portal`);
    }
    if (lookup.email_conflict) {
      return failTo("google_email_taken");
    }

    const encoded = encodeGooglePendingCookie(profile);
    if (!decodeGooglePendingCookie(encoded)) {
      throw new Error("Could not prepare Google onboarding session.");
    }
    const response = NextResponse.redirect(`${origin}/register?google=1`);
    response.cookies.set(GOOGLE_PENDING_COOKIE, encoded, {
      httpOnly: true,
      sameSite: "lax",
      secure: process.env.CUSTOMER_COOKIE_SECURE === "true",
      path: "/",
      maxAge: 900,
    });
    return response;
  } catch (err) {
    // Linking answers 409 when the Google account belongs to another sign-in, 403 when the emails differ.
    if (err instanceof CustomerApiError && err.status === 409) return failTo("google_linked_elsewhere");
    if (err instanceof CustomerApiError && err.status === 403) return failTo("google_email_mismatch");
    console.error("Google sign-in failed", err instanceof Error ? err.message : err);
    return failTo("google_failed");
  }
}
