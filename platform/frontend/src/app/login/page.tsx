import type { Metadata } from "next";
import { Suspense } from "react";

import { LoginForm } from "@/components/login-form";

export const metadata: Metadata = { title: "Sign in | AI Security Control Plane" };

export default function LoginPage() {
  return (
    <main className="flex min-h-svh items-center justify-center bg-background p-4 [@media(min-height:720px)]:items-start [@media(min-height:720px)]:pt-[18vh]">
      <Suspense fallback={null}>
        <LoginForm />
      </Suspense>
    </main>
  );
}
