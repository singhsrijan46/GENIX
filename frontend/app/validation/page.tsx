"use client";

import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, ShieldCheck, Terminal, XCircle } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state-panels";
import { genixApi } from "@/lib/api";
import { formatDuration } from "@/lib/utils";
import type { ValidationStatus } from "@/types/genix";

function statusBadge(status: ValidationStatus | undefined) {
  if (!status || status === "pending") return <Badge variant="default">pending</Badge>;
  if (status === "passed") return <Badge variant="success">passed</Badge>;
  if (status === "environment_unavailable") return <Badge variant="warning">env unavailable</Badge>;
  return <Badge variant="danger">failed</Badge>;
}

export default function ValidationPage() {
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);

  const { data: tasks, isLoading, error, refetch } = useQuery({
    queryKey: ["tasks-validation"],
    queryFn: () => genixApi.listTasks(),
    refetchInterval: 6000,
  });

  const { data: valLogs } = useQuery({
    queryKey: ["validation-logs", selectedTaskId],
    queryFn: () => genixApi.getValidationLogs(selectedTaskId!),
    enabled: Boolean(selectedTaskId),
  });

  if (isLoading) return <LoadingState label="Loading Harbor validation results..." />;
  if (error) {
    return (
      <ErrorState
        message={error instanceof Error ? error.message : "Failed to load validation data"}
        onRetry={() => refetch()}
      />
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-white">
          Harbor Validation Center
        </h1>
        <p className="mt-1 text-xs text-slate-400">
          Task-by-task Harbor 0.25.x NOP (reward=0.0) and Oracle (reward=1.0) Docker validation status and logs.
        </p>
      </div>

      {!tasks || tasks.length === 0 ? (
        <EmptyState
          title="No validated tasks yet"
          description="Tasks appear here after reference implementations and Harbor validation run."
        />
      ) : (
        <div className="space-y-4">
          {tasks.map((task) => {
            const v = task.validation;
            return (
              <Card key={task.task_id}>
                <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <ShieldCheck className="h-4 w-4 text-emerald-400" />
                      <span className="font-mono text-xs text-cyan-300">{task.task_id}</span>
                      {v?.overall_valid ? (
                        <Badge variant="success">
                          <CheckCircle2 className="h-3 w-3" /> Validated
                        </Badge>
                      ) : (
                        <Badge variant="warning">
                          <XCircle className="h-3 w-3" /> Not Validated
                        </Badge>
                      )}
                    </div>
                    <CardTitle className="mt-1.5 text-base">{task.specification.title}</CardTitle>
                    <CardDescription>{task.package_dir || "Package path pending"}</CardDescription>
                  </div>

                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() =>
                      setSelectedTaskId(selectedTaskId === task.task_id ? null : task.task_id)
                    }
                  >
                    <Terminal className="h-3.5 w-3.5" />
                    {selectedTaskId === task.task_id ? "Hide Logs" : "View Validation Logs"}
                  </Button>
                </CardHeader>

                <CardContent>
                  <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-3 lg:grid-cols-6">
                    <div className="rounded-lg border border-border bg-canvas/70 p-3">
                      <div className="text-slate-400">Docker Build</div>
                      <div className="mt-1">{statusBadge(v?.docker_build_status)}</div>
                    </div>
                    <div className="rounded-lg border border-border bg-canvas/70 p-3">
                      <div className="text-slate-400">Patch Apply</div>
                      <div className="mt-1">{statusBadge(v?.patch_apply_status)}</div>
                    </div>
                    <div className="rounded-lg border border-border bg-canvas/70 p-3">
                      <div className="text-slate-400">Harbor NOP</div>
                      <div className="mt-1 flex items-center gap-1.5">
                        {statusBadge(v?.nop_outcome?.status)}
                        <span className="font-mono text-slate-300">
                          {v?.nop_outcome?.reward ?? "—"}
                        </span>
                      </div>
                    </div>
                    <div className="rounded-lg border border-border bg-canvas/70 p-3">
                      <div className="text-slate-400">Harbor Oracle</div>
                      <div className="mt-1 flex items-center gap-1.5">
                        {statusBadge(v?.oracle_outcome?.status)}
                        <span className="font-mono text-slate-300">
                          {v?.oracle_outcome?.reward ?? "—"}
                        </span>
                      </div>
                    </div>
                    <div className="rounded-lg border border-border bg-canvas/70 p-3">
                      <div className="text-slate-400">Regression Suite</div>
                      <div className="mt-1">
                        {v?.regression_tests_passed ? (
                          <Badge variant="success">passed</Badge>
                        ) : (
                          <Badge variant="danger">failed/pending</Badge>
                        )}
                      </div>
                    </div>
                    <div className="rounded-lg border border-border bg-canvas/70 p-3">
                      <div className="text-slate-400">Harbor Duration</div>
                      <div className="mt-1 font-mono text-slate-200">
                        {formatDuration(
                          (v?.nop_outcome?.duration_seconds || 0) +
                            (v?.oracle_outcome?.duration_seconds || 0)
                        )}
                      </div>
                    </div>
                  </div>

                  {(v?.nop_outcome?.failure_details || v?.oracle_outcome?.failure_details) && (
                    <div className="mt-3 rounded-lg border border-amber-500/30 bg-amber-950/15 p-3 text-xs text-amber-200">
                      {v?.nop_outcome?.failure_details || v?.oracle_outcome?.failure_details}
                    </div>
                  )}

                  {selectedTaskId === task.task_id && valLogs && (
                    <div className="mt-4 space-y-3">
                      <div>
                        <div className="mb-1 text-xs font-medium text-slate-300">
                          Oracle / Implementation Test Output
                        </div>
                        <pre className="max-h-64 overflow-y-auto rounded-lg border border-border bg-canvas p-3 font-mono text-[11px] text-slate-300">
                          {valLogs.oracle_stdout || valLogs.implementation_test_output || "No output recorded."}
                        </pre>
                      </div>
                      <div>
                        <div className="mb-1 text-xs font-medium text-slate-300">
                          NOP / Baseline Test Output
                        </div>
                        <pre className="max-h-64 overflow-y-auto rounded-lg border border-border bg-canvas p-3 font-mono text-[11px] text-slate-300">
                          {valLogs.nop_stdout || valLogs.baseline_test_output || "No output recorded."}
                        </pre>
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
