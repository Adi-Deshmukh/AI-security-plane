import { Loader2 } from "lucide-react";
import type { FormEventHandler, ReactNode } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";

/** One independently-saving settings card (anchor id, h2 title, one form, primary in footer). */
export function SettingsCard({
  id,
  title,
  description,
  onSubmit,
  footer,
  children,
}: {
  id: string;
  title: string;
  description: string;
  onSubmit: FormEventHandler<HTMLFormElement>;
  footer: ReactNode;
  children: ReactNode;
}) {
  const titleId = `${id}-title`;
  return (
    <Card id={id} className="scroll-mt-16" aria-labelledby={titleId} role="region">
      <CardHeader>
        <CardTitle>
          <h2 id={titleId} className="text-base leading-6 font-semibold">
            {title}
          </h2>
        </CardTitle>
        <CardDescription className="leading-5">{description}</CardDescription>
      </CardHeader>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4">
        <CardContent className="flex flex-col gap-4">{children}</CardContent>
        <CardFooter>{footer}</CardFooter>
      </form>
    </Card>
  );
}

export function SubmitButton({ pending, children }: { pending: boolean; children: ReactNode }) {
  return (
    <Button type="submit" disabled={pending}>
      {pending ? (
        <>
          <Loader2 aria-hidden="true" className="size-4 animate-spin motion-reduce:animate-none" />
          Saving…
        </>
      ) : (
        children
      )}
    </Button>
  );
}

/** Destructive 12px message under a field; link it with aria-describedby. */
export function FieldMessage({ id, children }: { id: string; children: ReactNode }) {
  if (!children) return null;
  return (
    <p id={id} className="text-xs leading-4 text-destructive">
      {children}
    </p>
  );
}

export function FieldHelp({ id, children }: { id: string; children: ReactNode }) {
  return (
    <p id={id} className="text-xs leading-4 text-muted-foreground">
      {children}
    </p>
  );
}

/** Non-field error at the top of a card. Toasts are never the only error channel. */
export function FormAlert({ message, requestId }: { message: string | null; requestId?: string | null }) {
  if (!message) return null;
  return (
    <Alert variant="destructive">
      <AlertDescription className="flex flex-col gap-1">
        <span>{message}</span>
        {requestId ? <span className="font-mono text-xs leading-4">Request {requestId}</span> : null}
      </AlertDescription>
    </Alert>
  );
}

/** Joins the ids of the help/error elements that exist, for aria-describedby. */
export function describedBy(...ids: Array<string | false | null | undefined>): string | undefined {
  const present = ids.filter((id): id is string => typeof id === "string" && id.length > 0);
  return present.length > 0 ? present.join(" ") : undefined;
}
