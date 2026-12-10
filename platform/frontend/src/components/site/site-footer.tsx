import Link from "next/link";

import { SiteBrand } from "@/components/site/site-header";

const PRODUCT_LINKS = [
  { href: "/product", label: "Product" },
  { href: "/product/how-it-works", label: "How it works" },
  { href: "/product/architecture", label: "Architecture" },
  { href: "/product/security-model", label: "Security model" },
] as const;

const linkClass =
  "inline-flex min-h-11 items-center text-sm text-muted-foreground transition-colors duration-200 hover:text-foreground";

export function SiteFooter() {
  return (
    <footer className="border-t bg-[var(--ink-50)]">
      <div className="mx-auto grid w-full max-w-7xl gap-10 px-4 pt-14 pb-10 sm:px-6 md:grid-cols-[1fr_auto]">
        <div className="flex flex-col gap-4">
          <SiteBrand />
          <p className="max-w-sm text-sm leading-6 text-muted-foreground">
            Findings, model-proposed fixes checked in disposable containers, and pull requests
            opened only on your approval.
          </p>
        </div>
        <nav aria-label="Footer" className="grid grid-cols-2 gap-x-14 gap-y-1">
          <div className="flex flex-col">
            <span className="pb-2 text-sm font-medium">Product</span>
            {PRODUCT_LINKS.map((link) => (
              <Link key={link.href} href={link.href} className={linkClass}>
                {link.label}
              </Link>
            ))}
          </div>
          <div className="flex flex-col">
            <span className="pb-2 text-sm font-medium">Access</span>
            <Link href="/login" className={linkClass}>
              Sign in
            </Link>
            <Link href="/login" className={linkClass}>
              Get started
            </Link>
          </div>
        </nav>
      </div>
      <div className="border-t">
        <p className="mx-auto w-full max-w-7xl px-4 py-5 text-xs leading-5 text-muted-foreground sm:px-6">
          The model proposes. Deterministic checks and you decide. Nothing merges without you
        </p>
      </div>
    </footer>
  );
}
