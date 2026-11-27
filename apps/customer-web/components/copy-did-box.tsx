"use client";

import { useState } from "react";

export function CopyDidBox({ didNumber }: { didNumber: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(didNumber);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div
      className="card"
      style={{
        marginBottom: 0,
        background: "var(--surface-alt, #f8fafc)",
        display: "flex",
        justifyContent: "space-between",
        alignItems: "center",
        flexWrap: "wrap",
        gap: 12,
      }}
    >
      <div>
        <div className="muted" style={{ fontSize: 12 }}>
          Your Arohha Ingress Forwarding DID (Hyderabad / India)
        </div>
        <div className="mono" style={{ fontSize: 18, fontWeight: 700, marginTop: 2 }}>
          {didNumber}
        </div>
      </div>
      <button type="button" className="btn" onClick={handleCopy}>
        {copied ? "Copied!" : "Copy Forwarding Number"}
      </button>
    </div>
  );
}
