"use client";

import { Copy } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";

export interface DiffRow {
  kind: "add" | "del" | "ctx" | "hunk" | "nonewline";
  oldNo: number | null;
  newNo: number | null;
  text: string;
}

export interface ParsedDiff {
  path: string;
  added: number;
  removed: number;
  rows: DiffRow[];
}

const HUNK_RE = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/;

function headerPath(line: string): string | null {
  if (!line.startsWith("+++ ")) return null;
  const raw = line.slice(4).trim();
  if (raw === "/dev/null") return null;
  return raw.startsWith("b/") ? raw.slice(2) : raw;
}

/**
 * Line classifier for the platform-built unified diff. Returns null when the text is not a
 * unified diff, so the caller can fall back to plain text instead of hiding content.
 */
export function parseUnifiedDiff(text: string): ParsedDiff | null {
  const lines = text.split("\n");
  if (lines.length > 0 && lines[lines.length - 1] === "") lines.pop();
  if (lines.length < 2 || !lines[0].startsWith("--- ")) return null;
  const path = headerPath(lines[1]);
  if (path === null) return null;

  const rows: DiffRow[] = [];
  let added = 0;
  let removed = 0;
  let oldNo = 0;
  let newNo = 0;
  let sawHunk = false;

  for (const line of lines.slice(2)) {
    const hunk = HUNK_RE.exec(line);
    if (hunk) {
      sawHunk = true;
      oldNo = Number(hunk[1]);
      newNo = Number(hunk[2]);
      rows.push({ kind: "hunk", oldNo: null, newNo: null, text: line });
      continue;
    }
    if (line.startsWith("\\")) {
      rows.push({ kind: "nonewline", oldNo: null, newNo: null, text: line });
      continue;
    }
    if (line.startsWith("+")) {
      rows.push({ kind: "add", oldNo: null, newNo, text: line.slice(1) });
      added += 1;
      newNo += 1;
      continue;
    }
    if (line.startsWith("-")) {
      rows.push({ kind: "del", oldNo, newNo: null, text: line.slice(1) });
      removed += 1;
      oldNo += 1;
      continue;
    }
    rows.push({
      kind: "ctx",
      oldNo,
      newNo,
      text: line.startsWith(" ") ? line.slice(1) : line,
    });
    oldNo += 1;
    newNo += 1;
  }

  if (!sawHunk) return null;
  return { path, added, removed, rows };
}

const ADD_TINT = { backgroundColor: "color-mix(in oklch, var(--status-ok) 10%, transparent)" };
const DEL_TINT = { backgroundColor: "color-mix(in oklch, var(--status-error) 10%, transparent)" };

function DiffLine({ row }: { row: DiffRow }) {
  if (row.kind === "hunk") {
    return (
      <div className="bg-muted px-2 font-mono text-xs leading-5 whitespace-pre text-muted-foreground">
        {row.text}
      </div>
    );
  }
  if (row.kind === "nonewline") {
    return (
      <div className="px-2 font-mono text-xs leading-5 whitespace-pre text-muted-foreground">
        {row.text}
      </div>
    );
  }
  const sign = row.kind === "add" ? "+" : row.kind === "del" ? "-" : " ";
  const srLabel = row.kind === "add" ? "Added line:" : row.kind === "del" ? "Removed line:" : null;
  return (
    <div
      className="grid grid-cols-[48px_48px_16px_1fr] font-mono text-xs leading-5"
      style={row.kind === "add" ? ADD_TINT : row.kind === "del" ? DEL_TINT : undefined}
    >
      <span
        aria-hidden="true"
        className="pr-2 text-right tabular-nums text-muted-foreground select-none"
      >
        {row.oldNo ?? ""}
      </span>
      <span
        aria-hidden="true"
        className="pr-2 text-right tabular-nums text-muted-foreground select-none"
      >
        {row.newNo ?? ""}
      </span>
      <span aria-hidden="true" className="text-center select-none">
        {sign}
      </span>
      <span className="whitespace-pre">
        {srLabel !== null && <span className="sr-only">{srLabel}</span>}
        {row.text}
      </span>
    </div>
  );
}

export function UnifiedDiff({ diff, path }: { diff: string; path: string }) {
  const parsed = parseUnifiedDiff(diff);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(diff);
      toast.success("Diff copied.");
    } catch {
      toast.error("Couldn't copy the diff.");
    }
  };

  return (
    <div
      className="max-h-120 overflow-auto rounded-md border"
      tabIndex={0}
      aria-label={`Proposed diff for ${path}`}
    >
      <div className="flex items-center justify-between gap-2 border-b bg-muted/40 px-4 py-2">
        <span className="font-mono text-xs break-all">{path}</span>
        <div className="flex shrink-0 items-center gap-2">
          {parsed !== null && (
            <span className="font-mono text-xs tabular-nums text-muted-foreground">
              +{parsed.added} −{parsed.removed}
            </span>
          )}
          <Tooltip>
            <TooltipTrigger
              render={
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  className="size-8"
                  aria-label="Copy diff"
                  onClick={() => void copy()}
                />
              }
            >
              <Copy aria-hidden="true" className="size-4" />
            </TooltipTrigger>
            <TooltipContent>Copy diff</TooltipContent>
          </Tooltip>
        </div>
      </div>
      {parsed === null ? (
        <div className="flex flex-col gap-1 px-2 py-1">
          <p className="text-xs text-muted-foreground">Diff shown as plain text.</p>
          {diff.split("\n").map((line, index) => (
            <div key={index} className="font-mono text-xs leading-5 whitespace-pre">
              {line}
            </div>
          ))}
        </div>
      ) : (
        parsed.rows.map((row, index) => <DiffLine key={index} row={row} />)
      )}
    </div>
  );
}
