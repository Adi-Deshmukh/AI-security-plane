"use client";

import { useQuery } from "@tanstack/react-query";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { AppSidebar, pageTitle } from "@/components/app-sidebar";
import { QueryError } from "@/components/query-error";
import { Separator } from "@/components/ui/separator";
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar";
import { Skeleton } from "@/components/ui/skeleton";
import { api, unwrap } from "@/lib/api/client";
import { setCsrfToken } from "@/lib/auth";

async function fetchMe() {
  const me = await unwrap(api.GET("/api/v1/auth/me"));
  setCsrfToken(me.csrf_token);
  return me;
}

function ShellSkeleton() {
  return (
    <div className="flex min-h-svh w-full" aria-busy="true" aria-label="Loading">
      <div className="hidden w-60 shrink-0 flex-col gap-2 border-r bg-sidebar p-2 md:flex">
        <Skeleton className="h-8 w-full" />
        {Array.from({ length: 4 }, (_, i) => (
          <Skeleton key={i} className="h-8 w-full" />
        ))}
      </div>
      <div className="flex flex-1 flex-col">
        <div className="h-12 border-b" />
        <div className="p-4 md:p-6">
          <Skeleton className="h-8 w-48" />
        </div>
      </div>
    </div>
  );
}

export default function AppLayout({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const me = useQuery({ queryKey: ["me"], queryFn: fetchMe, staleTime: 60_000 });

  if (me.isPending) return <ShellSkeleton />;
  // A 401 is handled by the API client (cache clear + redirect to /login).
  if (me.isError) {
    return (
      <div className="mx-auto w-full max-w-md p-6">
        <QueryError what="your session" error={me.error} onRetry={() => void me.refetch()} />
      </div>
    );
  }

  const title = pageTitle(pathname);

  return (
    <SidebarProvider>
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:m-2 focus:rounded-md focus:bg-background focus:px-3 focus:py-2 focus:text-sm"
      >
        Skip to content
      </a>
      <AppSidebar email={me.data.email} />
      <SidebarInset>
        <header className="flex h-12 shrink-0 items-center gap-2 border-b bg-background px-4">
          <SidebarTrigger aria-label="Toggle sidebar" />
          <Separator orientation="vertical" className="h-4" />
          <span className="text-sm leading-5 font-medium text-foreground">{title}</span>
        </header>
        <main id="main-content" tabIndex={-1} className="flex-1 p-4 outline-none md:px-8 md:py-8">
          {children}
        </main>
      </SidebarInset>
    </SidebarProvider>
  );
}
