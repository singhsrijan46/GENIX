"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  Box,
  Cpu,
  FileBarChart,
  FlaskConical,
  GitBranch,
  Layers,
  LayoutDashboard,
  ListChecks,
  Menu,
  Play,
  Settings,
  ShieldCheck,
  Sparkles,
  Terminal,
  X,
} from "lucide-react";
import { useState } from "react";
import { genixApi } from "@/lib/api";
import { cn } from "@/lib/utils";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/pipelines/new", label: "New Pipeline", icon: Play },
  { href: "/repositories", label: "Repositories", icon: GitBranch },
  { href: "/intelligence", label: "Repository Intelligence", icon: Cpu },
  { href: "/features", label: "Feature Discovery", icon: Sparkles },
  { href: "/tasks", label: "Generated Tasks", icon: ListChecks },
  { href: "/validation", label: "Validation Center", icon: ShieldCheck },
  { href: "/mutation", label: "Mutation Testing", icon: FlaskConical },
  { href: "/logs", label: "Execution Logs", icon: Terminal },
  { href: "/reports", label: "Reports", icon: FileBarChart },
  { href: "/settings", label: "Settings", icon: Settings },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);

  const { data: sysSettings } = useQuery({
    queryKey: ["system-settings"],
    queryFn: genixApi.getSettings,
    refetchInterval: 30000,
  });

  const { data: pipelines } = useQuery({
    queryKey: ["pipelines-summary"],
    queryFn: genixApi.listPipelines,
    refetchInterval: 5000,
  });

  const runningRun = pipelines?.find((p) => p.status === "running");

  return (
    <div className="flex min-h-screen bg-canvas text-slate-100">
      {/* Sidebar */}
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r border-border bg-[#080d19] transition-transform lg:static lg:translate-x-0",
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        )}
      >
        <div className="flex h-16 items-center justify-between border-b border-border px-5">
          <Link href="/" className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-blue-500 to-cyan-500 shadow-md shadow-blue-900/40">
              <Layers className="h-4 w-4 text-white" />
            </div>
            <div>
              <div className="text-sm font-bold tracking-wider text-white">GENIX</div>
              <div className="text-[10px] uppercase tracking-widest text-slate-400">
                Task Factory
              </div>
            </div>
          </Link>
          <button
            className="text-slate-400 lg:hidden"
            onClick={() => setMobileOpen(false)}
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active =
              item.href === "/"
                ? pathname === "/"
                : pathname === item.href || pathname.startsWith(item.href + "/");
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setMobileOpen(false)}
                className={cn(
                  "flex items-center gap-3 rounded-lg px-3 py-2 text-xs font-medium transition-colors",
                  active
                    ? "border border-blue-500/30 bg-blue-500/10 text-blue-300"
                    : "border border-transparent text-slate-400 hover:bg-slate-800/50 hover:text-slate-200"
                )}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="border-t border-border p-4 text-xs">
          <div className="mb-2 flex items-center justify-between text-slate-400">
            <span className="flex items-center gap-1.5">
              <Box className="h-3.5 w-3.5" /> Harbor
            </span>
            <span
              className={cn(
                "font-mono text-[11px]",
                sysSettings?.harbor_available ? "text-emerald-400" : "text-amber-400"
              )}
            >
              {sysSettings?.harbor_available
                ? `v${sysSettings.harbor_version || "0.25"}`
                : "Unavailable"}
            </span>
          </div>
          <div className="flex items-center justify-between text-slate-400">
            <span>Docker Engine</span>
            <span
              className={cn(
                "flex items-center gap-1.5 font-mono text-[11px]",
                sysSettings?.docker_available ? "text-emerald-400" : "text-rose-400"
              )}
            >
              <span
                className={cn(
                  "h-1.5 w-1.5 rounded-full",
                  sysSettings?.docker_available ? "bg-emerald-400" : "bg-rose-400"
                )}
              />
              {sysSettings?.docker_available ? "Online" : "Offline"}
            </span>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b border-border bg-canvas/85 px-6 backdrop-blur-md">
          <div className="flex items-center gap-3">
            <button
              className="rounded-md border border-border p-1.5 text-slate-300 lg:hidden"
              onClick={() => setMobileOpen(true)}
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="text-xs font-medium text-slate-400">
              Generative Engineering Intelligence eXecutor
            </div>
          </div>

          <div className="flex items-center gap-3">
            {runningRun ? (
              <Link
                href={`/pipelines/${runningRun.run_id}`}
                className="flex items-center gap-2 rounded-full border border-cyan-500/40 bg-cyan-500/10 px-3 py-1 text-xs text-cyan-300 hover:bg-cyan-500/20"
              >
                <Activity className="h-3.5 w-3.5 animate-pulse" />
                <span className="font-mono">{runningRun.run_id}</span>
                <span>({runningRun.progress_percent}%)</span>
              </Link>
            ) : (
              <span className="rounded-full border border-border bg-surface px-3 py-1 text-xs text-slate-400">
                Idle • Ready for execution
              </span>
            )}
          </div>
        </header>

        <main className="mx-auto w-full max-w-7xl flex-1 p-6">{children}</main>
      </div>
    </div>
  );
}
