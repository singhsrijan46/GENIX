"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  Clock,
  Layers,
  Play,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state-panels";
import { genixApi } from "@/lib/api";
import { formatDuration, formatRelativeTime } from "@/lib/utils";

const PIE_COLORS = ["#3b82f6", "#06b6d4", "#10b981", "#f59e0b"];

export default function OverviewPage() {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["overview"],
    queryFn: genixApi.getOverview,
    refetchInterval: 5000,
  });

  if (isLoading) return <LoadingState label="Loading GENIX telemetry..." />;
  if (error || !data) {
    return (
      <ErrorState
        message={error instanceof Error ? error.message : "Failed to load overview stats"}
        onRetry={() => refetch()}
      />
    );
  }

  const repoChartData = Object.entries(data.repository_distribution).map(([name, count]) => ({
    name,
    count,
  }));

  const validationChartData = [
    { name: "Oracle Passed", value: data.oracle_successes, fill: "#10b981" },
    { name: "Tasks Validated", value: data.tasks_validated, fill: "#3b82f6" },
    { name: "Failed", value: data.validation_failures, fill: "#f43f5e" },
  ];

  const kpis = [
    {
      label: "Total Pipeline Runs",
      value: data.total_runs,
      sub: `${data.running_runs} running • ${data.completed_runs} completed`,
      icon: Activity,
      color: "text-blue-400",
    },
    {
      label: "Tasks Generated",
      value: data.tasks_generated,
      sub: `${data.tasks_validated} fully validated`,
      icon: Layers,
      color: "text-cyan-400",
    },
    {
      label: "Oracle Validations",
      value: data.oracle_successes,
      sub: `${data.validation_failures} validation failures`,
      icon: ShieldCheck,
      color: "text-emerald-400",
    },
    {
      label: "Avg Generation Time",
      value: formatDuration(data.average_generation_seconds),
      sub: `${data.pipeline_success_rate}% pipeline success rate`,
      icon: Clock,
      color: "text-amber-400",
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">
            Command Center Overview
          </h1>
          <p className="mt-1 text-xs text-slate-400">
            Live metrics aggregated from persisted SQLite pipeline runs, Harbor validations, and execution logs.
          </p>
        </div>
        <Link href="/pipelines/new">
          <Button>
            <Play className="h-4 w-4" />
            New Pipeline Run
          </Button>
        </Link>
      </div>

      {/* KPI Grid */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {kpis.map((kpi) => {
          const Icon = kpi.icon;
          return (
            <Card key={kpi.label} className="bg-gradient-to-b from-surface-elevated/80 to-surface">
              <CardContent className="p-5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium text-slate-400">{kpi.label}</span>
                  <Icon className={`h-4 w-4 ${kpi.color}`} />
                </div>
                <div className="mt-2 font-mono text-2xl font-bold text-white">
                  {kpi.value}
                </div>
                <div className="mt-1 text-[11px] text-slate-400">{kpi.sub}</div>
              </CardContent>
            </Card>
          );
        })}
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Validation Statistics</CardTitle>
            <CardDescription>
              Harbor Oracle passes, validated task packages, and failures
            </CardDescription>
          </CardHeader>
          <CardContent className="h-64">
            {data.tasks_generated === 0 ? (
              <div className="flex h-full items-center justify-center text-xs text-slate-500">
                No tasks generated yet. Launch a pipeline run to populate validation metrics.
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={validationChartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="name" stroke="#94a3b8" fontSize={12} />
                  <YAxis stroke="#94a3b8" fontSize={12} allowDecimals={false} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#0c1220",
                      border: "1px solid #1c2740",
                      borderRadius: "8px",
                      fontSize: "12px",
                    }}
                  />
                  <Bar dataKey="value" radius={[6, 6, 0, 0]}>
                    {validationChartData.map((entry, idx) => (
                      <Cell key={idx} fill={entry.fill} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Repository Distribution</CardTitle>
            <CardDescription>Pipeline runs grouped by target repository</CardDescription>
          </CardHeader>
          <CardContent className="h-64">
            {repoChartData.length === 0 ? (
              <div className="flex h-full items-center justify-center text-xs text-slate-500">
                No repository runs recorded yet.
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={repoChartData}
                    dataKey="count"
                    nameKey="name"
                    cx="50%"
                    cy="50%"
                    innerRadius={52}
                    outerRadius={82}
                    paddingAngle={4}
                  >
                    {repoChartData.map((_, idx) => (
                      <Cell key={idx} fill={PIE_COLORS[idx % PIE_COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#0c1220",
                      border: "1px solid #1c2740",
                      borderRadius: "8px",
                      fontSize: "12px",
                    }}
                  />
                </PieChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Recent Runs & Recent Errors */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader className="flex flex-row items-center justify-between">
            <div>
              <CardTitle>Recent Pipeline Runs</CardTitle>
              <CardDescription>Click any run to inspect real-time 16-stage progress</CardDescription>
            </div>
          </CardHeader>
          <CardContent>
            {data.recent_runs.length === 0 ? (
              <EmptyState
                title="No pipeline runs yet"
                description="Configure pallets/click, colinhacks/zod, or open-source-parsers/jsoncpp to generate your first batch of five validated tasks."
                action={
                  <Link href="/pipelines/new">
                    <Button size="sm">Create First Pipeline</Button>
                  </Link>
                }
              />
            ) : (
              <div className="divide-y divide-border">
                {data.recent_runs.map((run) => (
                  <Link
                    key={run.run_id}
                    href={`/pipelines/${run.run_id}`}
                    className="flex items-center justify-between py-3 transition-colors hover:bg-slate-800/30 px-2 rounded-lg"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs font-semibold text-slate-100">
                          {run.run_id}
                        </span>
                        <Badge
                          variant={
                            run.status === "completed"
                              ? "success"
                              : run.status === "failed"
                              ? "danger"
                              : run.status === "running"
                              ? "info"
                              : "default"
                          }
                        >
                          {run.status}
                        </Badge>
                      </div>
                      <div className="mt-1 text-xs text-slate-400">
                        {run.repository_name} • ref <code className="text-slate-300">{run.requested_ref}</code> •{" "}
                        {run.tasks_validated}/{run.tasks_generated} validated
                      </div>
                    </div>
                    <div className="flex items-center gap-3 text-right">
                      <div>
                        <div className="font-mono text-xs text-slate-200">
                          {run.progress_percent}%
                        </div>
                        <div className="text-[11px] text-slate-500">
                          {formatDuration(run.duration_seconds)}
                        </div>
                      </div>
                      <ArrowRight className="h-4 w-4 text-slate-500" />
                    </div>
                  </Link>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Recent Errors</CardTitle>
            <CardDescription>Latest ERROR/CRITICAL events across runs</CardDescription>
          </CardHeader>
          <CardContent>
            {data.recent_errors.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-10 text-center text-xs text-slate-500">
                <CheckCircle2 className="mb-2 h-5 w-5 text-emerald-500/70" />
                No recent pipeline errors recorded.
              </div>
            ) : (
              <div className="space-y-3">
                {data.recent_errors.map((err, i) => (
                  <div
                    key={err.id ?? i}
                    className="rounded-lg border border-rose-500/20 bg-rose-950/15 p-3 text-xs"
                  >
                    <div className="flex items-center justify-between text-rose-300">
                      <span className="flex items-center gap-1 font-mono font-medium">
                        {err.level === "CRITICAL" ? (
                          <XCircle className="h-3.5 w-3.5" />
                        ) : (
                          <AlertCircle className="h-3.5 w-3.5" />
                        )}
                        {err.stage || "system"}
                      </span>
                      <span className="text-[10px] text-slate-500">
                        {formatRelativeTime(err.timestamp)}
                      </span>
                    </div>
                    <p className="mt-1 line-clamp-3 text-slate-300">{err.message}</p>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
