import type { ReactNode } from "react";
import { Logo } from "./Logo";

/** The frame of the screens before signing in. */
export function Entrance({ children }: { children: ReactNode }) {
  return (
    <main className="mx-auto flex min-h-screen w-full max-w-content flex-col justify-center gap-6 px-gutter py-8 lg:w-1/3">
      <h1>
        <Logo variant="stacked" className="mx-auto h-auto w-1/2 dark-hidden" />
        <Logo variant="stacked" tone="reversed" className="mx-auto h-auto w-1/2 light-hidden" decorative />
      </h1>
      {children}
    </main>
  );
}
