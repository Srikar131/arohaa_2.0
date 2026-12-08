"use client";

import { WarningCircle } from "@phosphor-icons/react";
import { useActionState } from "react";

import { PasswordInput } from "@/components/password-input";
import { SubmitButton } from "@/components/submit-button";

/** What the server hands back when sign-in fails: the reason, and the email typed (never the password). */
export interface SignInState {
  error?: string;
  email?: string;
}

export function SignInForm({ action }: { action: (prev: SignInState, form: FormData) => Promise<SignInState> }) {
  const [state, formAction] = useActionState(action, {});

  return (
    <form action={formAction} className="stack" style={{ gap: 14 }}>
      {state.error ? (
        <p className="notice" data-tone="bad" role="alert">
          <WarningCircle size={18} weight="fill" aria-hidden />
          <span>{state.error}</span>
        </p>
      ) : null}

      <label className="field">
        <span>Email</span>
        <input
          className="input"
          type="email"
          name="email"
          defaultValue={state.email}
          placeholder="you@yourbusiness.in"
          required
          autoComplete="email"
          inputMode="email"
        />
      </label>
      <PasswordInput name="password" label="Password" autoComplete="current-password" />
      <SubmitButton className="btn btn-primary btn-lg btn-block" pendingLabel="Signing in...">
        Sign in
      </SubmitButton>
    </form>
  );
}
