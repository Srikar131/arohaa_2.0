"use client";

import { WarningCircle } from "@phosphor-icons/react";
import { useActionState } from "react";

import { signIn, type SignInState } from "./actions";

const START: SignInState = { error: null };

export function SignInForm({ next }: { next: string }) {
  const [state, action, pending] = useActionState(signIn, START);
  return (
    <form action={action}>
      <div>
        <h1>Arohha Control Room</h1>
        <p className="muted">Sign in with the operator password.</p>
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
      <button className="btn btn-primary btn-large" type="submit" disabled={pending}>
        {pending ? "Signing in" : "Sign in"}
      </button>
    </form>
  );
}
