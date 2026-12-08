"use client";

import { Eye, EyeSlash, Sparkle } from "@phosphor-icons/react";
import { useId, useState } from "react";

import { CopyButton } from "@/components/copy-button";

function randomSecret() {
  const bytes = new Uint8Array(24);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

/**
 * A secret input with show, generate and copy, so owners do not have to invent a strong one.
 * Pass `value` and `onValueChange` to control it from a parent; leave `name` out to keep it out of form posts.
 */
export function SecretField({
  name,
  label,
  hint,
  required,
  minLength,
  value: controlledValue,
  onValueChange,
}: {
  name?: string;
  label: string;
  hint?: string;
  required?: boolean;
  minLength?: number;
  value?: string;
  onValueChange?: (next: string) => void;
}) {
  const inputId = useId();
  const [ownValue, setOwnValue] = useState("");
  const [visible, setVisible] = useState(false);
  const value = controlledValue ?? ownValue;

  const setValue = (next: string) => {
    if (controlledValue === undefined) setOwnValue(next);
    onValueChange?.(next);
  };

  return (
    <div className="field">
      <label htmlFor={inputId}>{label}</label>
      <div className="cluster" style={{ gap: 6, flexWrap: "nowrap" }}>
        <input
          id={inputId}
          className="input mono"
          name={name}
          type={visible ? "text" : "password"}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          required={required}
          minLength={minLength}
          autoComplete="off"
          spellCheck={false}
          style={{ flex: 1, minWidth: 0 }}
        />
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => setVisible((v) => !v)}
          aria-label={
            visible
              ? `Hide ${label.toLowerCase()}`
              : `Show ${label.toLowerCase()}`
          }
          aria-pressed={visible}
        >
          {visible ? (
            <EyeSlash size={14} aria-hidden />
          ) : (
            <Eye size={14} aria-hidden />
          )}
        </button>
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => {
            setValue(randomSecret());
            setVisible(true);
          }}
        >
          <Sparkle size={14} aria-hidden /> Generate
        </button>
        {value ? (
          <CopyButton text={value} ariaLabel={`Copy ${label.toLowerCase()}`} />
        ) : null}
      </div>
      {hint ? <span className="field-hint">{hint}</span> : null}
    </div>
  );
}
