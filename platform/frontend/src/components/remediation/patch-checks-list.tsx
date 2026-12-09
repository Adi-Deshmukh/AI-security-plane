import type { ReactNode } from "react";

import { SeverityBadge } from "@/components/findings/severity";
import type { PatchCheckOut } from "@/lib/api/remediations";

import { CheckResultBadge } from "./remediation-status-badge";

const CHECK_LABELS: Record<string, string> = {
  patch_guards: "Patch guards",
  originating_rule: "Originating rule re-run",
  new_findings: "New findings introduced",
};

function checkDetail(check: PatchCheckOut): ReactNode {
  switch (check.name) {
    case "patch_guards":
      return "Path, size, apply and content guards passed.";
    case "originating_rule": {
      if (check.result === "not_applicable") {
        return "This finding came from the AI scanner, so there is no deterministic rule to re-run.";
      }
      const rule = <span className="font-mono">{check.rule_id ?? "unknown"}</span>;
      const line = check.line ?? "?";
      return check.result === "failed" ? (
        <>
          Rule {rule} still matches near line {line}.
        </>
      ) : (
        <>
          Rule {rule} no longer matches near line {line}.
        </>
      );
    }
    case "new_findings": {
      const count = check.new_findings.length;
      return count === 0 ? "No new findings." : `${count} new finding(s) in the patched file.`;
    }
    default:
      return null;
  }
}

export function PatchChecksList({
  checks,
  thresholdSeverity,
}: {
  checks: PatchCheckOut[];
  thresholdSeverity: string | null;
}) {
  const showsThreshold =
    thresholdSeverity !== null && checks.some((check) => check.name === "new_findings");
  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-xs font-semibold text-muted-foreground">Patch checks</h3>
      <p className="text-xs text-muted-foreground">
        Static re-scan of the patched file. No repository code was executed.
      </p>
      <ul className="divide-y rounded-md border">
        {checks.map((check, index) => {
          const detail = checkDetail(check);
          return (
            <li key={`${check.name}-${index}`} className="flex flex-col gap-1 px-4 py-2">
              <div className="flex flex-wrap items-center gap-2">
                <CheckResultBadge result={check.result} />
                <span className="text-sm font-semibold">
                  {CHECK_LABELS[check.name] ?? check.name}
                </span>
              </div>
              {detail !== null && <p className="text-xs text-muted-foreground">{detail}</p>}

              {check.name === "new_findings" && check.new_findings.length > 0 && (
                <ul className="flex flex-col gap-1">
                  {check.new_findings.map((finding, i) => (
                    <li key={`${finding.rule_id}-${i}`} className="flex items-center gap-2 text-xs">
                      <SeverityBadge severity={finding.severity} />
                      <span className="font-mono">{finding.rule_id}</span>
                      <span className="text-muted-foreground">line {finding.line}</span>
                    </li>
                  ))}
                </ul>
              )}
            </li>
          );
        })}
      </ul>
      {showsThreshold && (
        <p className="text-xs text-muted-foreground">
          Fails when a new finding is {thresholdSeverity} or higher.
        </p>
      )}
    </section>
  );
}
