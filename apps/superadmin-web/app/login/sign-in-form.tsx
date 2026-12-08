"use client";

import { WarningCircle } from "@phosphor-icons/react";
import { useActionState } from "react";

import { ArohhaMark } from "@/components/brand";

import { signIn, type SignInState } from "./actions";

const START: SignInState = { error: null };

export function SignInForm({ next }: { next: string }) {
  const [state, action, pending] = useActionState(signIn, START);
  return (
    <form action={action}>
      <div className="signin-brand">
        <ArohhaMark size={32} />
        <div className="brand-text">
          <strong>arohha</strong>
          <span>Control Room</span>
        </div>
      </div>
      <div>
        <h1>Sign in</h1>
        <p className="muted">Use the operator password for this server.</p>
      </div>
      <input type="hidden" name="next" value={next} />
      <div className="field">
        <label htmlFor="password">Password</label>
        <input
          id="password"
          name="password"
          type="password"
          className="input"
          autoComplete="current-password"
          autoFocus
          required
          aria-describedby={state.error ? "sign-in-error" : undefined}
        />
      </div>
      {state.error ? (
        <p className="notice" id="sign-in-error" role="alert">
          <WarningCircle size={16} weight="bold" />
          {state.error}
        </p>
      ) : null}
      <button className="btn btn-primary btn-large" type="submit" disabled={pending} aria-busy={pending || undefined}>
        {pending ? "Signing in..." : "Sign in"}
      </button>
    </form>
  );
}
