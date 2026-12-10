import { GRAPH_NODES, type GraphNode } from "./graph-data";

/**
 * Static drawing of the commit graph at its final state, used under reduced
 * motion or when WebGL is unavailable. Same nodes, same vocabulary: solid for
 * what happened, hollow for what did not run and for the merge that waits.
 */

const W = 1000;
const MAIN_Y = 90;
const FIX_Y = 210;
const xFor = (n: GraphNode) => 60 + ((n.x + 8.4) / 18) * 880;

const FILL: Record<GraphNode["kind"], string> = {
  commit: "var(--ink-800)",
  finding: "var(--status-error)",
  proposal: "var(--ink-950)",
  passed: "var(--status-ok)",
  neutral: "none",
  merge: "none",
};

export function GraphFallback() {
  const fix = GRAPH_NODES.filter((n) => n.lane === "fix");
  const fork = GRAPH_NODES.find((n) => n.kind === "finding");
  const merge = GRAPH_NODES.find((n) => n.kind === "merge");
  if (!fork || !merge || fix.length === 0) return null;
  const firstX = xFor(fix[0] as GraphNode);
  const lastX = xFor(fix[fix.length - 1] as GraphNode);

  return (
    <svg
      viewBox={`0 0 ${W} 330`}
      className="h-auto w-full"
      role="img"
      aria-label="Commit graph: a finding branches off main, passes its checks, and merges only at your click"
    >
      <line x1="0" y1={MAIN_Y} x2={W} y2={MAIN_Y} stroke="var(--ink-800)" strokeWidth="3" />
      <path
        d={`M ${xFor(fork)} ${MAIN_Y} C ${xFor(fork) + 70} ${MAIN_Y}, ${firstX - 70} ${FIX_Y}, ${firstX} ${FIX_Y} L ${lastX} ${FIX_Y} C ${lastX + 60} ${FIX_Y}, ${xFor(merge) - 60} ${MAIN_Y}, ${xFor(merge)} ${MAIN_Y}`}
        fill="none"
        stroke="var(--ink-950)"
        strokeWidth="3.5"
      />
      {GRAPH_NODES.map((n) => {
        const cx = xFor(n);
        const cy = n.lane === "fix" ? FIX_Y : MAIN_Y;
        const hollow = n.kind === "neutral" || n.kind === "merge";
        const below = n.lane === "fix";
        // Fix-lane nodes sit close together: stagger their labels in two rows.
        const stagger = below && fix.indexOf(n) % 2 === 1 ? 44 : 0;
        return (
          <g key={n.id}>
            <circle
              cx={cx}
              cy={cy}
              r={n.kind === "merge" ? 13 : 10}
              fill={hollow ? "var(--ink-50)" : FILL[n.kind]}
              stroke={hollow ? (n.kind === "merge" ? "var(--ink-950)" : "var(--ink-400)") : "none"}
              strokeWidth="4"
            />
            <text
              x={cx}
              y={below ? cy + 36 + stagger : cy - 50}
              textAnchor="middle"
              fontSize="15"
              fontWeight="500"
              fill="var(--ink-950)"
            >
              {n.title}
            </text>
            <text
              x={cx}
              y={below ? cy + 56 + stagger : cy - 30}
              textAnchor="middle"
              fontSize="13"
              fill="var(--muted-foreground)"
            >
              {n.meta}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
