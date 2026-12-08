"use client";

import { Check, Copy } from "@phosphor-icons/react";
import { useState } from "react";

/** The number a business forwards its mobile to, with a one-tap copy. */
export function CopyDidBox({ didNumber, label = "Forward your calls to" }: { didNumber: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(didNumber);
      setCopied(true);
      setFailed(false);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setFailed(true);
    }
  };

  return (
    <div className="inset spread" style={{ alignItems: "center" }}>
      <div style={{ minWidth: 0 }}>
        <div className="faint" style={{ fontSize: 12 }}>
          {label}
        </div>
        <div className="tabular" style={{ fontSize: 22, fontWeight: 650, letterSpacing: "-0.01em", marginTop: 2 }}>
          {didNumber}
        </div>
        {failed ? (
          <div className="text-bad" style={{ fontSize: 12, marginTop: 4 }}>
            Copy is blocked in this browser. Select the number and copy it by hand.
          </div>
        ) : null}
      </div>
      <button type="button" className="btn" onClick={handleCopy} aria-live="polite">
        {copied ? <Check size={16} weight="bold" aria-hidden /> : <Copy size={16} aria-hidden />}
        {copied ? "Copied" : "Copy number"}
      </button>
    </div>
  );
}
