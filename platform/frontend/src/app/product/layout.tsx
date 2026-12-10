import type { Metadata } from "next";
import type { ReactNode } from "react";

import { SmoothScroll } from "@/components/site/motion/smooth-scroll";
import { SiteFooter } from "@/components/site/site-footer";
import { SiteHeader } from "@/components/site/site-header";

import "./site-tokens.css";

export const metadata: Metadata = {
  // Set NEXT_PUBLIC_SITE_URL once a canonical domain exists; until then Next
  // warns at build and resolves the OG image against the serving origin.
  metadataBase: process.env.NEXT_PUBLIC_SITE_URL
    ? new URL(process.env.NEXT_PUBLIC_SITE_URL)
    : undefined,
  title: {
    default: "Secure your code. Automate the path to remediation.",
    template: "%s | AI Security Plane",
  },
  description:
    "Scan your GitHub repositories, let a model propose a fix for each finding, check it in a disposable container, and open the pull request only when you approve it.",
  openGraph: {
    title: "AI Security Plane",
    description:
      "Findings, model-proposed fixes checked in disposable containers, and pull requests opened only on your approval.",
    type: "website",
    images: ["/og/product.png"],
  },
};

/**
 * Public marketing shell. Deliberately outside the (app) route group: no
 * sidebar, no session query, no API calls. The root layout still provides
 * fonts, theme, and providers.
 */
export default function ProductLayout({ children }: { children: ReactNode }) {
  return (
    <div
      className={`aiscp-site flex min-h-svh flex-col bg-background text-foreground`}
    >
      <SmoothScroll />
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:m-2 focus:rounded-md focus:bg-background focus:px-3 focus:py-2 focus:text-sm"
      >
        Skip to content
      </a>
      <SiteHeader />
      <main id="main-content" tabIndex={-1} className="flex-1 outline-none">
        {children}
      </main>
      <SiteFooter />
    </div>
  );
}
