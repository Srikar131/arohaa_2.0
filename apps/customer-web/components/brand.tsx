/**
 * The Arohha mark: a peak whose left face climbs in four even steps (the aaroh, the ascending
 * scale of Indian classical music) and whose right face falls in one clean line. It sits on a
 * turmeric tile. Geometry is fixed so the mark reads the same at 16 px and at 64 px.
 */
export function ArohhaMark({ size = 28, title }: { size?: number; title?: string }) {
  return (
    <svg
      className="brand-mark"
      width={size}
      height={size}
      viewBox="0 0 32 32"
      role={title ? "img" : undefined}
      aria-label={title}
      aria-hidden={title ? undefined : true}
      focusable="false"
    >
      <rect width="32" height="32" rx="8" fill="var(--brand-tile, #f2b01e)" />
      <path d="M6 25V20.5H10V16H14V11.5H18V7L27 25Z" fill="var(--brand-ink, #16181d)" />
    </svg>
  );
}

export function ArohhaLogo({ size = 28, caption }: { size?: number; caption?: string }) {
  return (
    <span className="brand-lockup">
      <ArohhaMark size={size} />
      <span className="brand-text">
        <span className="brand-word">arohha</span>
        {caption ? <span className="brand-caption">{caption}</span> : null}
      </span>
    </span>
  );
}
