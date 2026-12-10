import { Marquee } from "@/components/site/motion/marquee";
import { cn } from "@/lib/utils";

type Tone = "ink" | "finding" | "passed" | "neutral";

/** Example log of one remediation, in the graph's own node vocabulary */
const LOG: { sha: string; message: string; tone: Tone }[] = [
  { sha: "4e1c09a", message: "scan: 3 findings in octocat/web-store", tone: "ink" },
  { sha: "4e1c09a", message: "finding: SQL injection at checkout.ts:142", tone: "finding" },
  { sha: "a1b2c3d", message: "propose: bind email as a query parameter", tone: "ink" },
  { sha: "a1b2c3d", message: "scope guard passed", tone: "passed" },
  { sha: "a1b2c3d", message: "static re-scan passed", tone: "passed" },
  { sha: "a1b2c3d", message: "test execution not applicable", tone: "neutral" },
  { sha: "c4d5e6f", message: "pull request #128 opened for review", tone: "ink" },
  { sha: "5d2c9e0", message: "head verified, waiting for your merge", tone: "neutral" },
];

const TONE: Record<Tone, string> = {
  ink: "bg-[var(--ink-950)]",
  finding: "bg-[var(--status-error)]",
  passed: "bg-[var(--status-ok)]",
  neutral: "border-[1.5px] border-[var(--ink-400)]",
};

export function LogTicker({ className }: { className?: string }) {
  return (
    <div className={cn("relative border-t bg-[var(--ink-50)]", className)}>
      <Marquee label="Example remediation log" speed={36}>
        <ul className="flex items-center">
          {LOG.map((entry) => (
            <li
              key={`${entry.sha}-${entry.message}`}
              className="flex h-12 items-center gap-2.5 pr-10 text-sm whitespace-nowrap"
            >
              <span className={cn("size-2 shrink-0 rounded-full", TONE[entry.tone])} />
              <span className="site-data text-xs text-muted-foreground">{entry.sha}</span>
              <span>{entry.message}</span>
            </li>
          ))}
        </ul>
      </Marquee>
    </div>
  );
}
