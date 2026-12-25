/** The only place that shows the logo (B1). The files come from brand/logo. */
export function Logo({ variant = "horizontal", tone = "default", decorative = false, className = "" }: {
  variant?: "horizontal" | "stacked" | "mark";
  tone?: "default" | "reversed" | "mono";
  /** True when the name is written next to it (B3). */
  decorative?: boolean;
  className?: string;
}) {
  const name = variant === "mark" ? "archivah-mark" : `archivah-logo-${variant}`;
  const suffix = tone === "default" ? "" : tone === "reversed" ? "-reversed" : "-mono-black";
  return (
    <img src={`/brand/${name}${suffix}.svg`} alt={decorative ? "" : "أرشيفه"} aria-hidden={decorative || undefined}
      className={className} />
  );
}
