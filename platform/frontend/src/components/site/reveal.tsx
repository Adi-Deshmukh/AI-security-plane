import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * Single load entrance for hero content: fade + 12px rise, once.
 * Pure CSS (site-tokens.css), so it runs without JavaScript and the resting
 * state is fully visible under reduced-motion or no-animation conditions.
 */
export function Reveal({
  children,
  delayMs = 0,
  className,
}: {
  children: ReactNode;
  delayMs?: number;
  className?: string;
}) {
  return (
    <div className={cn("site-enter", className)} style={{ animationDelay: `${delayMs}ms` }}>
      {children}
    </div>
  );
}
