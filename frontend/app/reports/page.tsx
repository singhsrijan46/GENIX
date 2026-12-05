"use client";

import { useQuery } from "@tanstack/react-query";
import { Download, FileBarChart } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state-panels";
import { API_BASE, genixApi } from "@/lib/api";

export default function ReportsPage() {
  const [selectedRunId, setSelectedRunId] = useState("");

  const { data: runs, isLoading: runsLoading } = useQuery({
    queryKey: ["pipelines-summary"],
    queryFn: genixApi.listPipelines,
  });

  useEffect(() => {
    if (!selectedRunId && runs && runs.length > 0) {
      const completed = runs.find((r) => r.status === "completed") || runs[0];
      setSelectedRunId(completed.run_id);
    }
  }, [runs, selectedRunId]);

  const { data: report, isLoading: reportLoading, error } = useQuery({
    queryKey: ["report", selectedRunId],
    queryFn: () => genixApi.getReport(selectedRunId),
    enabled: Boolean(selectedRunId),
    retry: false,
  });

  if (runsLoading) return <LoadingState label="Loading pipeline runs..." />;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">
            Pipeline Quality Reports
          </h1>
          <p className="mt-1 text-xs text-slate-400">
            Comprehensive verification reports with downloadable JSON and Markdown summaries.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={selectedRunId}
            onChange={(e) => setSelectedRunId(e.target.value)}
            className="rounded-lg border border-border bg-surface px-3 py-2 text-xs text-slate-100"
          >
            {!runs || runs.length === 0 ? (
              <option value="">No runs available</option>
            ) : (
              runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id} ({r.status})
                </option>
              ))
            )}
          </select>

          {report && (
            <>
              <a
                href={`${API_BASE}/api/reports/${report.run_id}/download?format=json`}
                download
              >
                <Button size="sm" variant="secondary">
                  <Download className="h-3.5 w-3.5" />
                  Download JSON
                </Button>
              </a>
              <a
                href={`${API_BASE}/api/reports/${report.run_id}/download?format=markdown`}
                download
              >
                <Button size="sm" variant="outline">
                  <Download className="h-3.5 w-3.5" />
                  Download Markdown
                </Button>
              </a>
            </>
          )}
        </div>
      </div>

      {!selectedRunId ? (
        <EmptyState
          title="No pipeline runs found"
          description="Complete a pipeline run to generate a downloadable GENIX quality report."
        />
      ) : reportLoading ? (
        <LoadingState label="Loading quality report..." />
      ) : error || !report ? (
        <EmptyState
          title={`Report not ready for ${selectedRunId}`}
          description="Final reports are produced in Stage 16 after task generation, Harbor validation, and mutation testing complete."
        />
      ) : (
        <div className="space-y-6">
          <Card>
            <CardHeader>
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <FileBarChart className="h-4 w-4 text-blue-400" />
                  <CardTitle>{report.repository_name} — Quality Assessment</CardTitle>
                </div>
                <Badge variant={report.validated_tasks_count === report.tasks.length ? "success" : "warning"}>
                  {report.validated_tasks_count}/{report.tasks.length} Validated
                </Badge>
              </div>
              <CardDescription className="font-mono">
                Commit: {report.base_commit} • Ref: {report.requested_ref}
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4 text-xs">
              <div className="rounded-lg border border-border bg-canvas/70 p-4 text-slate-200">
                {report.overall_quality_assessment}
              </div>

              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-lg border border-border p-3">
                  <div className="text-slate-400">Baseline Verified</div>
                  <div className="mt-1 font-mono font-semibold text-white">
                    {report.baseline_verified ? "PASSED" : "FAILED"}
                  </div>
                </div>
                <div className="rounded-lg border border-border p-3">
                  <div className="text-slate-400">Features Accepted / Rejected</div>
                  <div className="mt-1 font-mono font-semibold text-white">
                    {report.accepted_features_count} / {report.rejected_features_count}
                  </div>
                </div>
                <div className="rounded-lg border border-border p-3">
                  <div className="text-slate-400">Diversity Score</div>
                  <div className="mt-1 font-mono font-semibold text-cyan-300">
                    {report.diversity_report?.overall_diversity_score ?? "—"}
                  </div>
                </div>
                <div className="rounded-lg border border-border p-3">
                  <div className="text-slate-400">Avg Mutation Score</div>
                  <div className="mt-1 font-mono font-semibold text-emerald-300">
                    {report.average_mutation_score}%
                  </div>
                </div>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Task-by-Task Packaging & Validation Summary</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              {report.tasks.map((t) => (
                <div
                  key={t.task_id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface-elevated/40 p-3"
                >
                  <div>
                    <div className="font-mono text-cyan-300">{t.task_id}</div>
                    <div className="font-medium text-white">{t.specification.title}</div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant="outline">div={t.diversity_score.toFixed(2)}</Badge>
                    <Badge variant={t.validation?.nop_outcome?.reward === 0 ? "success" : "warning"}>
                      NOP={t.validation?.nop_outcome?.reward ?? "N/A"}
                    </Badge>
                    <Badge variant={t.validation?.oracle_outcome?.reward === 1 ? "success" : "warning"}>
                      Oracle={t.validation?.oracle_outcome?.reward ?? "N/A"}
                    </Badge>
                    <Badge variant="info">
                      Mut={t.mutation ? `${t.mutation.mutation_score}%` : "N/A"}
                    </Badge>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
