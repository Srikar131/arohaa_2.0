import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import { googleLoginLookup, linkGoogleAccount } from "@/lib/customer-api";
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
  const errParam = url.searchParams.get("error");
  if (errParam) {
    return NextResponse.redirect(`${origin}/login?error=${encodeURIComponent(`Google sign-in cancelled (${errParam}).`)}`);
  }

  const code = url.searchParams.get("code")?.trim() || "";
  const state = url.searchParams.get("state")?.trim() || "";
  const jar = await cookies();
  const signedState = jar.get(GOOGLE_OAUTH_STATE_COOKIE)?.value;
  const expectedState = verifySignedValue(signedState);
  jar.delete(GOOGLE_OAUTH_STATE_COOKIE);

  if (!code || !state || !expectedState || state !== expectedState) {
    return NextResponse.redirect(`${origin}/login?error=${encodeURIComponent("Google sign-in state expired. Please try again.")}`);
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
      return NextResponse.redirect(
        `${origin}/login?error=${encodeURIComponent(
          "An account with this email already exists. Sign in with your password first, then click Continue with Google to link it.",
        )}`,
      );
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
    const message = err instanceof Error ? err.message : "Google sign-in failed.";
    return NextResponse.redirect(`${origin}/login?error=${encodeURIComponent(message)}`);
  }
}
