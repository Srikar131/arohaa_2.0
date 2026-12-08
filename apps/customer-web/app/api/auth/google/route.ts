import crypto from "node:crypto";
import { NextResponse } from "next/server";

import {
  buildGoogleAuthUrl,
  GOOGLE_OAUTH_STATE_COOKIE,
  googleRedirectUri,
  isGoogleOAuthConfigured,
  requestOrigin,
  signValue,
} from "@/lib/google-oauth";

export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<Response> {
  const origin = requestOrigin(request);
  if (!isGoogleOAuthConfigured()) {
    // The owner sees a plain message; whoever runs the server sees what to set.
    console.warn("Google sign-in needs GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET set on customer-web.");
    return NextResponse.redirect(`${origin}/login?error=google_unavailable`);
  }

  const state = crypto.randomBytes(24).toString("base64url");
  const redirectUri = googleRedirectUri(origin);
  const authUrl = buildGoogleAuthUrl({ state, redirectUri });

  const response = NextResponse.redirect(authUrl);
  response.cookies.set(GOOGLE_OAUTH_STATE_COOKIE, signValue(state), {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.CUSTOMER_COOKIE_SECURE === "true",
    path: "/",
    maxAge: 600,
  });
  return response;
}
