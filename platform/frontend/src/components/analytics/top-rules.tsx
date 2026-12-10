export interface TopRule {
  rule_id: string;
  rule_name: string;
  count: number;
}

/** Ranked list of rules with the most open findings; thin bars scaled to the top rule. */
export function TopRules({ rules }: { rules: TopRule[] }) {
  const max = Math.max(1, ...rules.map((r) => r.count));
  return (
    <ol className="space-y-3">
      {rules.map((r) => (
        <li key={r.rule_id} className="text-sm">
          <div className="flex items-baseline justify-between gap-3">
            <span className="min-w-0">
              <span className="block truncate" title={r.rule_name}>
                {r.rule_name}
              </span>
              <span className="block font-mono text-xs text-muted-foreground">
                {r.rule_id}
              </span>
            </span>
            <span className="font-mono tabular-nums">{r.count}</span>
          </div>
          <div aria-hidden className="mt-1 h-1 rounded-full bg-muted">
            <div
              className="h-1 rounded-full bg-chart-2"
              style={{ width: `${(r.count / max) * 100}%` }}
            />
          </div>
        </li>
      ))}
    </ol>
  );
}
