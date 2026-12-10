import Link from "next/link";
import type { ReactNode } from "react";

import { Card } from "@/components/ui/card";

/** A titled analytics card. The title says what the chart shows. */
export function Section({
  title,
  description,
  className,
  children,
}: {
  title: string;
  description?: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <Card className={`gap-4 px-5 py-5 ${className ?? ""}`}>
      <div>
        <h2 className="text-base font-medium">{title}</h2>
        {description ? (
          <p className="text-sm text-muted-foreground">{description}</p>
        ) : null}
      </div>
      {children}
    </Card>
  );
}

/** Honest empty state for scan-dependent sections. */
export function NoScans({ days }: { days: number }) {
  return (
    <div className="rounded-lg border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
      {`No scans in the last ${days} days. Run a scan from `}
      <Link
        href="/repositories"
        className="text-foreground underline underline-offset-4"
      >
        Repositories
      </Link>
      .
    </div>
  );
}
