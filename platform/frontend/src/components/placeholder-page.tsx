import { FolderGit2, ShieldAlert, Workflow } from "lucide-react";

import { Card, CardContent } from "@/components/ui/card";

import { PageHeader } from "./page-header";

const ICONS = { Repositories: FolderGit2, Findings: ShieldAlert, Pipelines: Workflow } as const;

export interface PlaceholderPageProps {
  title: keyof typeof ICONS;
  description: string;
  heading: string;
  body: string;
  phase: number;
}

/** Honest placeholder: states the feature is not implemented and which phase delivers it. */
export function PlaceholderPage({ title, description, heading, body, phase }: PlaceholderPageProps) {
  const Icon = ICONS[title];
  return (
    <div className="mx-auto w-full max-w-7xl">
      <PageHeader title={title} description={description} />
      <Card>
        <CardContent className="flex flex-col items-center gap-2 py-12 text-center">
          <Icon aria-hidden="true" className="size-6 text-muted-foreground" />
          <h2 className="text-base leading-6 font-semibold">{heading}</h2>
          <p className="max-w-md text-sm leading-5 text-muted-foreground">{body}</p>
          <span className="text-xs leading-4 text-muted-foreground">Planned for Phase {phase}</span>
        </CardContent>
      </Card>
    </div>
  );
}
