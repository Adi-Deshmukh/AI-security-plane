import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

const KEYWORDS = new Set([
  "def",
  "return",
  "if",
  "elif",
  "else",
  "for",
  "while",
  "import",
  "from",
  "class",
  "pass",
  "raise",
  "None",
  "True",
  "False",
  "and",
  "or",
  "not",
  "in",
  "as",
  "with",
  "try",
  "except",
  "lambda",
]);

const COLORS = {
  plain: "#e6edf3",
  keyword: "#ff7b72",
  string: "#a5d6ff",
  function: "#d2a8ff",
  number: "#79c0ff",
  comment: "#8b949e",
} as const;

function tokenize(line: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let i = 0;
  let key = 0;
  const push = (text: string, color?: string, italic = false) => {
    nodes.push(
      <span
        key={`${keyPrefix}-${key}`}
        className={italic ? "italic" : undefined}
        style={color ? { color } : undefined}
      >
        {text}
      </span>,
    );
    key += 1;
  };

  while (i < line.length) {
    const rest = line.slice(i);
    if (rest.startsWith("#")) {
      push(rest, COLORS.comment, true);
      break;
    }
    const stringMatch = rest.match(/^(?:f?"(?:[^"\\]|\\.)*"|f?'(?:[^'\\]|\\.)*')/);
    if (stringMatch) {
      push(stringMatch[0], COLORS.string);
      i += stringMatch[0].length;
      continue;
    }
    const wordMatch = rest.match(/^[A-Za-z_][A-Za-z0-9_]*/);
    if (wordMatch) {
      const word = wordMatch[0];
      const after = rest.slice(word.length).match(/^\s*\(/);
      if (KEYWORDS.has(word)) push(word, COLORS.keyword);
      else if (after) push(word, COLORS.function);
      else push(word, COLORS.plain);
      i += word.length;
      continue;
    }
    const numberMatch = rest.match(/^\d+(?:\.\d+)?/);
    if (numberMatch) {
      push(numberMatch[0], COLORS.number);
      i += numberMatch[0].length;
      continue;
    }
    push(rest[0]!, COLORS.plain);
    i += 1;
  }
  return nodes;
}

export function HighlightedLine({ line, lineKey }: { line: string; lineKey: string }) {
  if (line === "") return <span>{"\u00A0"}</span>;
  return <>{tokenize(line, lineKey)}</>;
}

export function CodeLines({
  lines,
  highlightLine,
  className,
}: {
  lines: string[];
  /** 1-based line to mark as the vulnerable line */
  highlightLine?: number | null;
  className?: string;
}) {
  return (
    <div className={cn("font-mono text-xs leading-6", className)}>
      {lines.map((line, index) => {
        const lineNo = index + 1;
        const highlighted = highlightLine === lineNo;
        return (
          <div
            key={lineNo}
            className={cn(
              "flex min-w-max",
              highlighted &&
                "bg-[color-mix(in_oklch,var(--destructive)_14%,transparent)] shadow-[inset_2px_0_0_var(--destructive)]",
            )}
          >
            <span
              aria-hidden="true"
              className="w-10 shrink-0 pr-3 text-right text-muted-foreground/70 tabular-nums select-none"
            >
              {lineNo}
            </span>
            <span className="whitespace-pre" style={{ color: COLORS.plain }}>
              <HighlightedLine line={line} lineKey={`l${lineNo}`} />
            </span>
          </div>
        );
      })}
    </div>
  );
}
