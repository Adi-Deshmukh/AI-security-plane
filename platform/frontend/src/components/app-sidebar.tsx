"use client";

import {
  ChartColumn,
  FolderGit2,
  LayoutDashboard,
  LogOut,
  Settings,
  ShieldAlert,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { BrandMark } from "@/components/brand-mark";
import { ThemeToggle } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarSeparator,
} from "@/components/ui/sidebar";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { api } from "@/lib/api/client";
import { setCsrfToken } from "@/lib/auth";
import { hardRedirect } from "@/lib/navigation";

interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  soon?: boolean;
}

export const MAIN_NAV: NavItem[] = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard },
  { href: "/repositories", label: "Repositories", icon: FolderGit2 },
  { href: "/findings", label: "Findings", icon: ShieldAlert },
  { href: "/analytics", label: "Analytics", icon: ChartColumn },
  { href: "/pipelines", label: "Pipelines", icon: Workflow, soon: true },
];
const SETTINGS_NAV: NavItem = { href: "/settings", label: "Settings", icon: Settings };

export const PAGE_TITLES: Record<string, string> = Object.fromEntries(
  [...MAIN_NAV, SETTINGS_NAV].map((item) => [item.href, item.label]),
);

export function pageTitle(pathname: string): string {
  if (pathname in PAGE_TITLES) return PAGE_TITLES[pathname];
  if (pathname.startsWith("/repositories/")) return "Repository details";
  if (pathname.startsWith("/findings/")) return "Finding details";
  return "";
}

function isActive(pathname: string, href: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

function NavLink({ item, pathname }: { item: NavItem; pathname: string }) {
  const active = isActive(pathname, item.href);
  const Icon = item.icon;
  return (
    <SidebarMenuItem>
      <SidebarMenuButton
        isActive={active}
        tooltip={item.label}
        className="after:absolute after:top-1/2 after:left-0 after:h-4 after:w-0.5 after:-translate-y-1/2 after:rounded-full after:bg-sidebar-primary after:opacity-0 after:transition-opacity data-active:after:opacity-100"
        render={<Link href={item.href} aria-current={active ? "page" : undefined} />}
      >
        <Icon aria-hidden="true" />
        <span>{item.label}</span>
        {item.soon ? (
          <span className="ml-auto text-xs leading-4 font-normal text-muted-foreground group-data-[collapsible=icon]:hidden">
            Soon
          </span>
        ) : null}
      </SidebarMenuButton>
    </SidebarMenuItem>
  );
}

export function AppSidebar({ email }: { email: string }) {
  const pathname = usePathname();
  const [loggingOut, setLoggingOut] = useState(false);

  async function logout() {
    setLoggingOut(true);
    try {
      const { response } = await api.POST("/api/v1/auth/logout");
      if (response.status === 401) {
        // The session was already gone; the API client's 401 handler has cleared the cookie-backed
        // state and is navigating to /login?reason=expired. Keep the button disabled meanwhile.
        setCsrfToken(null);
        return;
      }
      if (!response.ok) {
        toast.error("Couldn't log out. Try again.");
        setLoggingOut(false);
        return;
      }
      // Navigate first (FE-WR-09). Clearing the query cache here would refetch /auth/me from the
      // still-mounted authenticated layout and race the navigation; the full page load drops all
      // in-memory state anyway.
      setCsrfToken(null);
      hardRedirect("/login");
    } catch {
      toast.error("Can't reach the server. Check that the backend is running, then try again.");
      setLoggingOut(false);
    }
  }

  return (
    <Sidebar collapsible="icon">
      <SidebarHeader>
        <div className="flex h-8 items-center gap-2 px-2">
          <BrandMark className="text-sidebar-primary" />
          <span className="truncate text-sm leading-5 font-medium group-data-[collapsible=icon]:hidden">
            AI Security Control Plane
          </span>
        </div>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupContent>
            <SidebarMenu>
              {MAIN_NAV.map((item) => (
                <NavLink key={item.href} item={item} pathname={pathname} />
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>
      <SidebarFooter>
        <SidebarMenu>
          <NavLink item={SETTINGS_NAV} pathname={pathname} />
        </SidebarMenu>
        <SidebarSeparator />
        <div className="flex items-center gap-2 px-2 group-data-[collapsible=icon]:hidden">
          <Tooltip>
            <TooltipTrigger
              render={<span className="min-w-0 flex-1 truncate text-xs leading-4 text-muted-foreground" />}
            >
              {email}
            </TooltipTrigger>
            <TooltipContent>{email}</TooltipContent>
          </Tooltip>
          <ThemeToggle />
        </div>
        <Tooltip>
          <TooltipTrigger
            render={
              <Button
                type="button"
                variant="ghost"
                className="justify-start group-data-[collapsible=icon]:size-8 group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:p-0"
                aria-label="Log out"
                disabled={loggingOut}
                onClick={logout}
              />
            }
          >
            <LogOut aria-hidden="true" className="size-4" />
            <span className="group-data-[collapsible=icon]:hidden">Log out</span>
          </TooltipTrigger>
          <TooltipContent side="right">Log out</TooltipContent>
        </Tooltip>
      </SidebarFooter>
    </Sidebar>
  );
}
