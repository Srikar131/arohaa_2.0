"use client";

import { CheckCircle, WarningCircle } from "@phosphor-icons/react";
import Link from "next/link";
import { useActionState } from "react";

import { PasswordInput } from "@/components/password-input";
import { SubmitButton } from "@/components/submit-button";

export type RegisterField =
  | "business_name"
  | "legal_name"
  | "owner_name"
  | "owner_mobile_e164"
  | "email"
  | "industry_vertical";

/** What the server hands back when sign-up fails: the reason, and what was typed (never the password). */
export interface RegisterState {
  error?: string;
  duplicate?: boolean;
  values?: Partial<Record<RegisterField, string>>;
}

export function RegisterForm({
  mode,
  action,
  verticals,
  googleEmail,
  defaultOwnerName,
}: {
  mode: "email" | "google";
  action: (prev: RegisterState, form: FormData) => Promise<RegisterState>;
  verticals: ReadonlyArray<{ key: string; label: string }>;
  googleEmail?: string;
  defaultOwnerName?: string;
}) {
  const [state, formAction] = useActionState(action, {});
  const v = state.values ?? {};

  return (
    <form action={formAction} className="stack" style={{ gap: 14 }}>
      {mode === "google" && googleEmail ? (
        <p className="notice" data-tone="ok">
          <CheckCircle size={18} weight="fill" aria-hidden />
          <span>
            Signed in with Google as <strong>{googleEmail}</strong>
          </span>
        </p>
      ) : null}

      {state.error ? (
        <p className="notice" data-tone="bad" role="alert">
          <WarningCircle size={18} weight="fill" aria-hidden />
          <span>
            {state.error}
            {state.duplicate ? (
              <>
                {" "}
                <Link href="/login">Sign in instead</Link>
              </>
            ) : null}
          </span>
        </p>
      ) : null}

      <label className="field">
        <span>Business name</span>
        <input
          className="input"
          name="business_name"
          defaultValue={v.business_name}
          placeholder="Smile Dental Clinic"
          required
          minLength={2}
          maxLength={120}
          autoComplete="organization"
        />
        <span className="field-hint">Your employee says this name on every call.</span>
      </label>

      <label className="field">
        <span>Your name</span>
        <input
          className="input"
          name="owner_name"
          defaultValue={v.owner_name ?? defaultOwnerName}
          required
          minLength={2}
          maxLength={120}
          autoComplete="name"
        />
      </label>

      <label className="field">
        <span>Your mobile number</span>
        <input
          className="input"
          type="tel"
          inputMode="tel"
          name="owner_mobile_e164"
          defaultValue={v.owner_mobile_e164}
          placeholder="98765 43210"
          required
          minLength={10}
          maxLength={20}
          autoComplete="tel"
        />
        <span className="field-hint">An Indian mobile. Practice calls can ring it.</span>
      </label>

      {mode === "email" ? (
        <label className="field">
          <span>Email</span>
          <input
            className="input"
            type="email"
            inputMode="email"
            name="email"
            defaultValue={v.email}
            placeholder="you@yourbusiness.in"
            required
            maxLength={255}
            autoComplete="email"
          />
          <span className="field-hint">You sign in with this.</span>
        </label>
      ) : null}

      <label className="field">
        <span>Type of business</span>
        {/* React sets a select's default only when it mounts, so the key remounts it with the returned choice. */}
        <select
          key={v.industry_vertical ?? "GENERAL"}
          className="select"
          name="industry_vertical"
          defaultValue={v.industry_vertical ?? "GENERAL"}
        >
          {verticals.map((vertical) => (
            <option key={vertical.key} value={vertical.key}>
              {vertical.label}
            </option>
          ))}
        </select>
      </label>

      {mode === "email" ? (
        <PasswordInput
          name="password"
          label="Password"
          autoComplete="new-password"
          minLength={8}
          hint="At least 8 characters."
        />
      ) : null}

      <details className="disclosure" open={Boolean(v.legal_name) || undefined}>
        <summary>
          <span>
            My registered business name is different{" "}
            <span className="faint" style={{ fontWeight: 400 }}>
              Optional
            </span>
          </span>
        </summary>
        <div className="disclosure-body">
          <label className="field">
            <span>Registered business name</span>
            <input
              className="input"
              name="legal_name"
              defaultValue={v.legal_name}
              placeholder="Smile Dental Care Pvt Ltd"
              maxLength={200}
            />
          </label>
        </div>
      </details>

      <SubmitButton className="btn btn-primary btn-lg btn-block" pendingLabel="Creating your account...">
        Create account
      </SubmitButton>
    </form>
  );
}
