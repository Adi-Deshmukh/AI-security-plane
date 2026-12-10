"use client";

import { LoaderCircle } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { BrandMark } from "@/components/brand-mark";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api } from "@/lib/api/client";
import { parseRetryAfter } from "@/lib/api/problem";
import { setCsrfToken } from "@/lib/auth";
import { safeNextPath } from "@/lib/safe-next";

type LoginError =
  | { kind: "invalid" }
  | { kind: "locked"; minutes: number }
  | { kind: "network" }
  | { kind: "session" }
  | { kind: "generic" };

/** Amendment 2: round Retry-After up to whole minutes, minimum 1. */
export function lockoutMinutes(retryAfterSeconds: number | null): number {
  return Math.max(1, Math.ceil((retryAfterSeconds ?? 60) / 60));
}

function errorCopy(error: LoginError): string {
  switch (error.kind) {
    case "invalid":
      return "Incorrect email or password. Check both and try again.";
    case "locked":
      return `Too many failed attempts. Try again in ${error.minutes} ${error.minutes === 1 ? "minute" : "minutes"}.`;
    case "network":
      return "Can't reach the server. Check that the backend is running, then try again.";
    case "session":
      return "Your session has expired. Log in again to continue.";
    case "generic":
      return "Couldn't log in. Try again; if it keeps failing, check the backend logs.";
  }
}

export function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const passwordRef = useRef<HTMLInputElement>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<LoginError | null>(null);
  const [lockedUntil, setLockedUntil] = useState<number | null>(null);

  useEffect(() => {
    if (lockedUntil === null) return;
    const id = setTimeout(() => setLockedUntil(null), Math.max(0, lockedUntil - Date.now()));
    return () => clearTimeout(id);
  }, [lockedUntil]);

  function fail(next: LoginError) {
    setError(next);
    setPassword("");
    passwordRef.current?.focus();
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || lockedUntil !== null) return;
    setPending(true);
    setError(null);
    try {
      const { data, response } = await api.POST("/api/v1/auth/login", { body: { email, password } });
      if (response.ok && data) {
        setCsrfToken(data.csrf_token);
        router.replace(safeNextPath(searchParams.get("next")));
        return;
      }
      if (response.status === 401) {
        fail({ kind: "invalid" });
      } else if (response.status === 429) {
        const minutes = lockoutMinutes(parseRetryAfter(response));
        setLockedUntil(Date.now() + minutes * 60_000);
        fail({ kind: "locked", minutes });
      } else if (response.status === 403) {
        fail({ kind: "session" });
      } else {
        fail({ kind: "generic" });
      }
    } catch {
      fail({ kind: "network" });
    } finally {
      setPending(false);
    }
  }

  const locked = lockedUntil !== null;

  return (
    <Card className="w-full max-w-sm">
      <CardContent className="flex flex-col gap-4 p-8">
        <div className="flex flex-col gap-1">
          <BrandMark className="mb-3 size-6" />
          <h1 className="text-2xl leading-8 font-medium tracking-[-0.01em]">Sign in</h1>
          <p className="text-sm leading-5 text-muted-foreground">AI Security Control Plane</p>
        </div>
        {error ? (
          <Alert variant={error.kind === "locked" ? "warning" : "destructive"}>
            <AlertDescription>{errorCopy(error)}</AlertDescription>
          </Alert>
        ) : null}
        <form onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
          <div className="flex flex-col gap-1">
            <Label htmlFor="email">Email</Label>
            <Input
              id="email"
              name="email"
              type="email"
              autoComplete="username"
              autoFocus
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor="password">Password</Label>
            <Input
              id="password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
              ref={passwordRef}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>
          <Button type="submit" className="w-full" disabled={pending || locked}>
            {pending ? (
              <>
                <LoaderCircle aria-hidden="true" className="size-4 animate-spin" />
                Logging in…
              </>
            ) : (
              "Log in"
            )}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
