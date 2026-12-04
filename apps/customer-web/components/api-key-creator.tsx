"use client";

import { Key, Plus, WarningCircle } from "@phosphor-icons/react";
import { useActionState } from "react";
import { useFormStatus } from "react-dom";

import { CopyButton } from "@/components/copy-button";

export interface ApiKeyState {
  key?: string;
  name?: string;
  error?: string;
}

function CreateButton() {
  const { pending } = useFormStatus();
  return (
    <button className="btn btn-primary btn-sm" type="submit" disabled={pending}>
      <Plus size={14} weight="bold" aria-hidden />
      {pending ? "Creating..." : "Create key"}
    </button>
  );
}

/** Creates an API key and shows the full key once, since the gateway never returns it again. */
export function ApiKeyCreator({
  action,
}: {
  action: (prev: ApiKeyState, form: FormData) => Promise<ApiKeyState>;
}) {
  const [state, formAction] = useActionState(action, {});

  return (
    <div className="stack-sm">
      {state.key ? (
        <div
          className="inset stack-sm"
          role="status"
          style={{ borderColor: "var(--accent)" }}
        >
          <strong
            style={{
              fontSize: 13.5,
              display: "flex",
              alignItems: "center",
              gap: 6,
            }}
          >
            <Key size={15} weight="fill" aria-hidden /> Copy the{" "}
            {state.name ? `"${state.name}"` : "new"} key now
          </strong>
          <span className="muted" style={{ fontSize: 12.5 }}>
            It is shown only this once. Keep it somewhere safe, such as a
            password manager.
          </span>
          <code
            className="mono"
            style={{
              wordBreak: "break-all",
              padding: "8px 10px",
              display: "block",
            }}
          >
            {state.key}
          </code>
          <div>
            <CopyButton text={state.key} label="Copy key" />
          </div>
        </div>
      ) : null}
      {state.error ? (
        <p
          className="text-bad"
          role="alert"
          style={{ margin: 0, fontSize: 12.5, display: "flex", gap: 6 }}
        >
          <WarningCircle size={15} weight="fill" aria-hidden />
          {state.error}
        </p>
      ) : null}
      <form
        action={formAction}
        className="cluster"
        style={{ gap: 6, flexWrap: "nowrap" }}
      >
        <label className="visually-hidden" htmlFor="api-key-name">
          Key name
        </label>
        <input
          id="api-key-name"
          className="input"
          name="name"
          placeholder="Name it, e.g. Website form"
          required
          maxLength={80}
          style={{ flex: 1, minWidth: 0 }}
        />
        <CreateButton />
      </form>
    </div>
  );
}
