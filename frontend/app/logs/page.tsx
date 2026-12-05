"use client";

import { useQuery } from "@tanstack/react-query";
import { Terminal } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state-panels";
import { genixApi } from "@/lib/api";

export default function LogsPage() {
  const [runFilter, setRunFilter] = useState("");
  const [levelFilter, setLevelFilter] = useState("ALL");

  const { data: runs } = useQuery({
    queryKey: ["pipelines-summary"],
    queryFn: genixApi.listPipelines,
  });

  const { data: logs, isLoading, error, refetch } = useQuery({
    queryKey: ["all-logs", runFilter],
    queryFn: () => genixApi.listLogs(runFilter || undefined, 400),
    refetchInterval: 4000,
  });

  if (isLoading) return <LoadingState label="Loading structured execution logs..." />;
  if (error) {
    return (
      <ErrorState
        message={error instanceof Error ? error.message : "Failed to load logs"}
        onRetry={() => refetch()}
      />
    );
  }

  const filtered = (logs || []).filter((l) =>
    levelFilter === "ALL" ? true : l.level === levelFilter
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">
            Execution Logs
          </h1>
          <p className="mt-1 text-xs text-slate-400">
            Secret-redacted structured logs emitted by all 10 GENIX agents and Harbor runners.
          </p>
        </div>

        <div className="flex gap-2">
          <select
            value={runFilter}
            onChange={(e) => setRunFilter(e.target.value)}
            className="rounded-lg border border-border bg-surface px-3 py-2 text-xs text-slate-100"
          >
            <option value="">All Runs</option>
            {runs?.map((r) => (
              <option key={r.run_id} value={r.run_id}>
                {r.run_id}
              </option>
            ))}
          </select>

          <select
            value={levelFilter}
            onChange={(e) => setLevelFilter(e.target.value)}
            className="rounded-lg border border-border bg-surface px-3 py-2 text-xs text-slate-100"
          >
            <option value="ALL">All Levels</option>
            <option value="INFO">INFO</option>
            <option value="WARNING">WARNING</option>
            <option value="ERROR">ERROR</option>
          </select>
        </div>
      </div>

      {filtered.length === 0 ? (
        <EmptyState
          title="No execution logs recorded"
          description="Logs appear automatically as soon as a pipeline run starts."
        />
      ) : (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Terminal className="h-4 w-4 text-cyan-400" />
              Structured Event Stream ({filtered.length} entries)
            </CardTitle>
            <CardDescription>Auto-refreshes every 4 seconds</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="max-h-[640px] space-y-1.5 overflow-y-auto rounded-lg border border-border bg-canvas p-4 font-mono text-[11px]">
              {filtered.map((entry, idx) => (
                <div key={entry.id ?? idx} className="flex items-start gap-2 border-b border-border/30 pb-1">
                  <span className="shrink-0 text-slate-500">
                    {new Date(entry.timestamp).toLocaleTimeString()}
                  </span>
                  <Badge
                    variant={
                      entry.level === "ERROR"
                        ? "danger"
                        : entry.level === "WARNING"
                        ? "warning"
                        : "default"
                    }
                    className="shrink-0"
                  >
                    {entry.level}
                  </Badge>
                  <span className="shrink-0 text-cyan-400">
                    [{entry.agent || "GENIX"}]
                  </span>
                  {entry.stage && (
                    <span className="shrink-0 text-slate-500">({entry.stage})</span>
                  )}
                  <span className="text-slate-200 break-words">{entry.message}</span>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
