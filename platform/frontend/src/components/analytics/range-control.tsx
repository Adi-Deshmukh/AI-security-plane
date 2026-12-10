import { Button } from "@/components/ui/button";
import { ANALYTICS_DAYS, type AnalyticsDays } from "@/lib/api/analytics";

/** Segmented 30/90/180-day selector. */
export function RangeControl({
  value,
  onChange,
}: {
  value: AnalyticsDays;
  onChange: (days: AnalyticsDays) => void;
}) {
  return (
    <div
      role="group"
      aria-label="Time range"
      className="flex items-center gap-1"
    >
      {ANALYTICS_DAYS.map((days) => {
        const active = days === value;
        return (
          <Button
            key={days}
            type="button"
            variant={active ? "default" : "outline"}
            size="sm"
            aria-pressed={active}
            className="h-7 text-xs"
            onClick={() => onChange(days)}
          >
            {`${days} days`}
          </Button>
        );
      })}
    </div>
  );
}
