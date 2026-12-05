"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  Circle,
  Loader2,
  RotateCcw,
  Square,
  XCircle,
} from "lucide-react";
import { useEffect } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState, LoadingState } from "@/components/ui/state-panels";
import { usePipelineStream } from "@/hooks/use-pipeline-stream";
import { genixApi } from "@/lib/api";
import { formatDuration, stageLabel } from "@/lib/utils";

export default function PipelineDetailPage() {
  const params = useParams<{ runId: string }>();
  const runId = params.runId;
  const queryClient = useQueryClient();

  const { data: run, isLoading, error, refetch } = useQuery({
    queryKey: ["pipeline", runId],
    queryFn: () => genixApi.getPipeline(runId),
    refetchInterval: (q) => (q.state.data?.status === "running" || q.state.data?.status === "pending" ? 2500 : false),
  });

  const { data: logs } = useQuery({
    queryKey: ["logs", runId],
    queryFn: () => genixApi.listLogs(runId, 200),
    refetchInterval: run?.status === "running" ? 2500 : false,
  });

  const { events, connected } = usePipelineStream(
    runId,
    run?.status === "running" || run?.status === "pending"
  );

  useEffect(() => {
    if (events.length > 0) {
      queryClient.invalidateQueries({ queryKey: ["pipeline", runId] });
      queryClient.invalidateQueries({ queryKey: ["logs", runId] });
    }
  }, [events.length, queryClient, runId]);

  const cancelMut = useMutation({
    mutationFn: () => genixApi.cancelPipeline(runId),
    onSuccess: () => refetch(),
  });

  const resumeMut = useMutation({
    mutationFn: () => genixApi.resumePipeline(runId),
    onSuccess: () => refetch(),
  });

  if (isLoading) return <LoadingState label={`Loading run ${runId}...`} />;
  if (error || !run) {
    return (
      <ErrorState
        message={error instanceof Error ? error.message : "Failed to load pipeline run"}
        onRetry={() => refetch()}
      />
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="font-mono text-xl font-semibold text-white">{run.run_id}</h1>
            <Badge
              variant={
                run.status === "completed"
                  ? "success"
                  : run.status === "failed"
                  ? "danger"
                  : run.status === "running"
                  ? "info"
                  : "warning"
              }
            >
              {run.status}
            </Badge>
            {connected && <Badge variant="info">Live WS Connected</Badge>}
          </div>
          <p className="mt-1 text-xs text-slate-400">
            {run.repository_name} • Ref: <code className="text-slate-300">{run.requested_ref}</code>
            {run.resolved_commit && (
              <>
                {" "}
                • Commit: <code className="text-slate-300">{run.resolved_commit}</code>
              </>
            )}
          </p>
        </div>

        <div className="flex items-center gap-2">
          {(run.status === "running" || run.status === "pending") && (
            <Button variant="danger" size="sm" onClick={() => cancelMut.mutate()}>
              <Square className="h-3.5 w-3.5" />
              Cancel
            </Button>
          )}
          {(run.status === "failed" || run.status === "cancelled") && (
            <Button variant="secondary" size="sm" onClick={() => resumeMut.mutate()}>
              <RotateCcw className="h-3.5 w-3.5" />
              Resume from Last Stage
            </Button>
          )}
          {run.status === "completed" && (
            <Link href="/reports">
              <Button size="sm">View Quality Report</Button>
            </Link>
          )}
        </div>
      </div>

      {/* Progress Bar */}
      <Card>
        <CardContent className="p-5">
          <div className="mb-2 flex items-center justify-between text-xs">
            <span className="text-slate-300">
              Current Stage: <span className="font-semibold text-white">{run.current_stage ? stageLabel(run.current_stage) : "—"}</span>
            </span>
            <span className="font-mono text-slate-200">{run.progress_percent}%</span>
          </div>
          <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-900">
            <div
              className="h-full rounded-full bg-gradient-to-r from-blue-500 to-cyan-400 transition-all duration-300"
              style={{ width: `${Math.min(100, run.progress_percent)}%` }}
            />
          </div>
          {run.error && (
            <div className="mt-3 rounded-lg border border-rose-500/30 bg-rose-950/20 p-3 text-xs text-rose-200">
              {run.error}
            </div>
          )}
        </CardContent>
      </Card>

      {/* 16-stage timeline + Live Logs */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>16-Stage Pipeline Execution</CardTitle>
            <CardDescription>Persistent stage state with failure recovery</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            {run.stages.map((st) => (
              <div
                key={st.stage}
                className="flex items-center justify-between rounded-lg border border-border/70 bg-surface-elevated/40 px-3 py-2 text-xs"
              >
                <div className="flex items-center gap-2.5">
                  {st.status === "completed" ? (
                    <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                  ) : st.status === "running" ? (
                    <Loader2 className="h-4 w-4 animate-spin text-cyan-400" />
                  ) : st.status === "failed" ? (
                    <XCircle className="h-4 w-4 text-rose-400" />
                  ) : (
                    <Circle className="h-4 w-4 text-slate-600" />
                  )}
                  <div>
                    <div className="font-medium text-slate-200">
                      {st.order_index + 1}. {stageLabel(st.stage)}
                    </div>
                    {st.error && <div className="text-[11px] text-rose-300">{st.error}</div>}
                  </div>
                </div>
                <div className="font-mono text-[11px] text-slate-400">
                  {formatDuration(st.duration_seconds)}
                </div>
              </div>
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Live Execution Stream</CardTitle>
            <CardDescription>Agent logs and real-time progress events</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="h-[540px] overflow-y-auto rounded-lg border border-border bg-canvas p-3 font-mono text-[11px] leading-relaxed">
              {(!logs || logs.length === 0) && events.length === 0 ? (
                <div className="text-slate-500">Waiting for pipeline log entries...</div>
              ) : (
                logs?.map((log, i) => (
                  <div key={log.id ?? i} className="mb-1.5">
                    <span className="text-slate-500">
                      [{new Date(log.timestamp).toLocaleTimeString()}]
                    </span>{" "}
                    <span
                      className={
                        log.level === "ERROR"
                          ? "text-rose-400"
                          : log.level === "WARNING"
                          ? "text-amber-400"
                          : "text-cyan-400"
                      }
                    >
                      [{log.agent || "GENIX"}]
                    </span>{" "}
                    <span className="text-slate-200">{log.message}</span>
                  </div>
                ))
              )}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
