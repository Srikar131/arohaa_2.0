"use client";

import { Check, Copy } from "@phosphor-icons/react";
import { useState } from "react";

/** One-tap copy for URLs, keys and code. Falls back to a hint when the browser blocks the clipboard. */
export function CopyButton({
  text,
  label = "Copy",
  copiedLabel = "Copied",
  size = "sm",
  ariaLabel,
}: {
  text: string;
  label?: string;
  copiedLabel?: string;
  size?: "sm" | "md";
  ariaLabel?: string;
}) {
  const [state, setState] = useState<"idle" | "copied" | "blocked">("idle");

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setState("copied");
      setTimeout(() => setState("idle"), 1800);
    } catch {
      setState("blocked");
    }
  };

  return (
    <button
      type="button"
      className={`btn${size === "sm" ? " btn-sm" : ""}`}
      onClick={copy}
      aria-label={ariaLabel}
      title={
        state === "blocked"
          ? "Copy is blocked in this browser. Select the text and copy it by hand."
          : undefined
      }
    >
      {state === "copied" ? (
        <Check size={14} weight="bold" aria-hidden />
      ) : (
        <Copy size={14} aria-hidden />
      )}
      <span aria-live="polite">
        {state === "copied"
          ? copiedLabel
          : state === "blocked"
            ? "Copy blocked"
            : label}
      </span>
    </button>
  );
}
