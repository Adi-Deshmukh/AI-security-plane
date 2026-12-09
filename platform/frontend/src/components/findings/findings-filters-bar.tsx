"use client";

import { X } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { RepositoryOut } from "@/lib/api/repositories";
import {
  FINDING_STATUSES,
  type FindingFilters,
  type FindingStatus,
  KNOWN_SCANNERS,
  SEVERITIES,
  type Severity,
} from "@/lib/findings-filters";
import { cn } from "@/lib/utils";

import { findingStatusLabel, severityLabel } from "./severity";

function toggleItem<T extends string>(items: readonly T[], value: T): T[] {
  return items.includes(value) ? items.filter((v) => v !== value) : [...items, value];
}

export function FindingsFiltersBar({
  filters,
  repositories,
  onChange,
  onClear,
}: {
  filters: FindingFilters;
  repositories: readonly Pick<RepositoryOut, "id" | "full_name">[];
  onChange: (next: FindingFilters) => void;
  onClear: () => void;
}) {
  const [ruleDraft, setRuleDraft] = useState(filters.ruleId ?? "");

  const repoItems = [
    { value: "", label: "All repositories" },
    ...repositories.map((r) => ({ value: r.id, label: r.full_name })),
  ];
  const scannerItems = [
    { value: "", label: "All scanners" },
    ...KNOWN_SCANNERS.map((s) => ({ value: s, label: s })),
  ];

  const handleRuleApply = () => {
    const cleaned = ruleDraft.trim();
    onChange({ ...filters, ruleId: cleaned || undefined, page: 1 });
  };

  return (
    <div className="flex flex-col gap-4 rounded-lg border bg-card p-4">
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="findings-repo-select" className="text-xs font-semibold">
            Repository
          </Label>
          <Select
            items={repoItems}
            value={filters.repositoryId ?? ""}
            onValueChange={(value) =>
              onChange({ ...filters, repositoryId: value || undefined, page: 1 })
            }
          >
            <SelectTrigger id="findings-repo-select" aria-label="Filter by repository">
              <SelectValue placeholder="All repositories" />
            </SelectTrigger>
            <SelectContent>
              {repoItems.map((opt) => (
                <SelectItem key={opt.value || "__all"} value={opt.value}>
                  {opt.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div className="flex flex-col gap-1.5">
          <Label htmlFor="findings-scanner-select" className="text-xs font-semibold">
            Scanner
          </Label>
          <Select
            items={scannerItems}
            value={filters.scanner ?? ""}
            onValueChange={(value) =>
              onChange({ ...filters, scanner: value || undefined, page: 1 })
            }
          >
            <SelectTrigger id="findings-scanner-select" aria-label="Filter by scanner">
              <SelectValue placeholder="All scanners" />
            </SelectTrigger>
            <SelectContent>
              {scannerItems.map((opt) => (
                <SelectItem key={opt.value || "__all"} value={opt.value}>
                  {opt.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div className="flex flex-col gap-1.5">
          <Label htmlFor="findings-rule-input" className="text-xs font-semibold">
            Rule ID
          </Label>
          <div className="flex gap-2">
            <Input
              id="findings-rule-input"
              aria-label="Filter by rule ID"
              placeholder="e.g. INJ-EVAL-PY"
              className="font-mono text-xs"
              value={ruleDraft}
              onChange={(e) => setRuleDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  handleRuleApply();
                }
              }}
            />
            <Button type="button" variant="outline" size="sm" className="h-9" onClick={handleRuleApply}>
              Apply
            </Button>
          </div>
        </div>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Severity filter">
          <span className="text-xs font-semibold text-muted-foreground">Severity:</span>
          {SEVERITIES.map((sev: Severity) => {
            const active = filters.severities.includes(sev);
            return (
              <Button
                key={sev}
                type="button"
                variant={active ? "secondary" : "outline"}
                size="sm"
                aria-pressed={active}
                className={cn("h-7 text-xs", active && "border-foreground/40 font-semibold")}
                onClick={() =>
                  onChange({
                    ...filters,
                    severities: toggleItem(filters.severities, sev),
                    page: 1,
                  })
                }
              >
                {severityLabel(sev)}
              </Button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Status filter">
          <span className="text-xs font-semibold text-muted-foreground">Status:</span>
          {FINDING_STATUSES.map((st: FindingStatus) => {
            const active = filters.statuses.includes(st);
            return (
              <Button
                key={st}
                type="button"
                variant={active ? "secondary" : "outline"}
                size="sm"
                aria-pressed={active}
                className={cn("h-7 text-xs", active && "border-foreground/40 font-semibold")}
                onClick={() =>
                  onChange({
                    ...filters,
                    statuses: toggleItem(filters.statuses, st),
                    page: 1,
                  })
                }
              >
                {findingStatusLabel(st)}
              </Button>
            );
          })}
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          {filters.newInScan ? (
            <Badge variant="outline" className="gap-1.5 font-normal">
              <span>{`New in scan ${filters.newInScan.slice(0, 8)}`}</span>
              <button
                type="button"
                aria-label="Clear new in scan filter"
                className="rounded hover:bg-muted"
                onClick={() => onChange({ ...filters, newInScan: undefined, page: 1 })}
              >
                <X aria-hidden="true" className="size-3" />
              </button>
            </Badge>
          ) : null}
        </div>
        <Button type="button" variant="ghost" size="sm" className="h-7 text-xs" onClick={onClear}>
          Clear filters
        </Button>
      </div>
    </div>
  );
}
