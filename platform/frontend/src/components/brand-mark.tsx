import { cn } from "@/lib/utils";

/** The product mark: a main line with a fix branch that forks off and merges back. */
export function BrandMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={cn("size-5 shrink-0", className)}>
      <path d="M5 2v20" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
      <path
        d="M5 6c0 4 12 2 12 6s-12 2-12 6"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
      />
      <circle cx="17" cy="12" r="3" fill="var(--background)" stroke="currentColor" strokeWidth="2" />
    </svg>
  );
}
