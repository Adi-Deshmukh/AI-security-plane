import { Marquee } from "@/components/site/motion/marquee";
import { cn } from "@/lib/utils";

/** Where the product sits: the tools around it, in the order a fix meets them */
const ROUTE: { label: string; yours: boolean }[] = [
  { label: "Your repository", yours: true },
  { label: "git push", yours: false },
  { label: "GitHub Actions", yours: false },
  { label: "Incremental scan", yours: false },
  { label: "Finding with evidence", yours: false },
  { label: "Your LLM provider", yours: true },
  { label: "Proposal", yours: false },
  { label: "Verdicts", yours: false },
  { label: "Pull request", yours: false },
  { label: "Your merge", yours: true },
];

export function FitStrip() {
  return (
    <section aria-labelledby="fit-heading" className="border-b py-20 lg:py-24">
      <div className="mx-auto flex w-full max-w-7xl flex-col gap-3 px-4 pb-12 sm:px-6 md:flex-row md:items-end md:justify-between">
        <h2
          id="fit-heading"
          className="max-w-xl text-2xl leading-8 font-medium tracking-[-0.02em] text-balance"
        >
          It sits between your repository and your merge button
        </h2>
        <p className="max-w-sm text-[15px] leading-6 text-muted-foreground">
          The three stops in ink are yours. Everything between them is deterministic platform code.
        </p>
      </div>
      <Marquee label="Where AI Security Plane fits" speed={52} reverse>
        <ol className="flex items-center">
          {ROUTE.map((stop) => (
            <li key={stop.label} className="flex items-center whitespace-nowrap">
              <span
                className={cn(
                  "text-5xl leading-none font-medium tracking-[-0.035em] sm:text-7xl",
                  stop.yours ? "text-[var(--ink-950)]" : "text-[var(--ink-400)]",
                )}
              >
                {stop.label}
              </span>
              <span
                aria-hidden="true"
                className="mx-8 inline-block h-0.5 w-16 bg-[var(--ink-300)] sm:mx-10 sm:w-24"
              />
            </li>
          ))}
        </ol>
      </Marquee>
    </section>
  );
}
