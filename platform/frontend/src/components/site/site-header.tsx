"use client";

import { Menu } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { BrandMark } from "@/components/brand-mark";
import { cn } from "@/lib/utils";

export { BrandMark };

const NAV_LINKS = [
  { href: "/product", label: "Product" },
  { href: "/product/how-it-works", label: "How it works" },
  { href: "/product/architecture", label: "Architecture" },
  { href: "/product/security-model", label: "Security model" },
] as const;

/** The mark: main line, a fix branch that forks and merges back. */
export function SiteBrand({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex min-w-0 items-center gap-2.5", className)}>
      <BrandMark />
      <span className="truncate text-[15px] leading-5 font-medium">
        AI Security Plane
      </span>
    </span>
  );
}

function NavLink({
  href,
  label,
  active,
  onNavigate,
  className,
}: {
  href: string;
  label: string;
  active: boolean;
  onNavigate?: () => void;
  className?: string;
}) {
  return (
    <Link
      href={href}
      onClick={onNavigate}
      aria-current={active ? "page" : undefined}
      className={cn(
        "inline-flex min-h-11 items-center gap-2 text-sm transition-colors duration-200",
        active ? "text-foreground" : "text-muted-foreground hover:text-foreground",
        className,
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          "size-1.5 rounded-full bg-[var(--ink-950)] transition-opacity duration-200",
          active ? "opacity-100" : "opacity-0",
        )}
      />
      {label}
    </Link>
  );
}

export function SiteHeader() {
  const pathname = usePathname();
  const [menuOpen, setMenuOpen] = useState(false);
  const isActive = (href: string) =>
    href === "/product" ? pathname === href : pathname.startsWith(href);

  return (
    <header className="sticky top-0 z-40 border-b bg-[var(--ink-50)]">
      <div className="mx-auto flex h-16 w-full max-w-7xl items-center justify-between gap-4 px-4 sm:px-6">
        <Link href="/product" aria-label="AI Security Plane overview" className="min-w-0">
          <SiteBrand />
        </Link>

        <nav aria-label="Site" className="hidden items-center gap-7 md:flex">
          {NAV_LINKS.map((link) => (
            <NavLink key={link.href} {...link} active={isActive(link.href)} />
          ))}
        </nav>

        <div className="hidden items-center gap-5 md:flex">
          <Link
            href="/login"
            className="inline-flex min-h-11 items-center text-sm text-muted-foreground transition-colors duration-200 hover:text-foreground"
          >
            Sign in
          </Link>
          <Link
            href="/login"
            className="inline-flex h-9 items-center rounded-[8px] bg-[var(--ink-950)] px-3.5 text-sm font-medium text-[var(--ink-50)] transition-colors duration-200 hover:bg-[var(--ink-800)]"
          >
            Get started
          </Link>
        </div>

        <Sheet open={menuOpen} onOpenChange={setMenuOpen}>
          <SheetTrigger
            render={<Button variant="ghost" size="icon" aria-label="Open menu" />}
            className="md:hidden"
          >
            <Menu aria-hidden="true" />
          </SheetTrigger>
          <SheetContent side="top" className="aiscp-site p-0">
            <SheetHeader className="border-b">
              <SheetTitle>Menu</SheetTitle>
              <SheetDescription className="sr-only">Site navigation</SheetDescription>
            </SheetHeader>
            <nav aria-label="Site" className="flex flex-col px-4 py-2">
              {NAV_LINKS.map((link) => (
                <NavLink
                  key={link.href}
                  {...link}
                  active={isActive(link.href)}
                  onNavigate={() => setMenuOpen(false)}
                  className="border-b text-base last:border-b-0"
                />
              ))}
              <Link
                href="/login"
                onClick={() => setMenuOpen(false)}
                className="inline-flex min-h-11 items-center text-base text-muted-foreground transition-colors duration-200 hover:text-foreground"
              >
                Sign in
              </Link>
              <Link
                href="/login"
                onClick={() => setMenuOpen(false)}
                className="mt-3 mb-2 inline-flex h-11 items-center justify-center rounded-[10px] bg-[var(--ink-950)] px-4 text-[15px] font-medium text-[var(--ink-50)]"
              >
                Get started
              </Link>
            </nav>
          </SheetContent>
        </Sheet>
      </div>
    </header>
  );
}
