"use client";

import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Sparkles, XCircle } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state-panels";
import { genixApi } from "@/lib/api";

export default function FeaturesPage() {
  const [filterRunId, setFilterRunId] = useState("");
  const { data: runs } = useQuery({
    queryKey: ["pipelines-summary"],
    queryFn: genixApi.listPipelines,
  });

  const { data: features, isLoading, error, refetch } = useQuery({
    queryKey: ["features", filterRunId],
    queryFn: () => genixApi.listFeatures(filterRunId || undefined),
    refetchInterval: 6000,
  });

  if (isLoading) return <LoadingState label="Loading feature proposals..." />;
  if (error) {
    return (
      <ErrorState
        message={error instanceof Error ? error.message : "Failed to load features"}
        onRetry={() => refetch()}
      />
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">
            Feature Discovery & Novelty Verification
          </h1>
          <p className="mt-1 text-xs text-slate-400">
            Proposals evaluated against existing source code, tests, APIs, and bug-fix exclusion rules.
          </p>
        </div>

        <select
          value={filterRunId}
          onChange={(e) => setFilterRunId(e.target.value)}
          className="rounded-lg border border-border bg-surface px-3 py-2 text-xs text-slate-100"
        >
          <option value="">All Pipeline Runs</option>
          {runs?.map((r) => (
            <option key={r.run_id} value={r.run_id}>
              {r.run_id} ({r.repository_id})
            </option>
          ))}
        </select>
      </div>

      {!features || features.length === 0 ? (
        <EmptyState
          title="No feature proposals discovered yet"
          description="Run a pipeline with an active LLM provider key to discover and verify novel features."
        />
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          {features.map((item) => {
            const p = item.proposal;
            const n = item.novelty;
            return (
              <Card key={item.feature_id} className="flex flex-col justify-between">
                <CardHeader>
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-center gap-2">
                      <Sparkles className="h-4 w-4 shrink-0 text-cyan-400" />
                      <CardTitle className="text-base">{p.feature_name}</CardTitle>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      <Badge variant="outline">{p.estimated_complexity}</Badge>
                      <Badge variant={n.is_novel ? "success" : "danger"}>
                        {n.is_novel ? (
                          <CheckCircle2 className="h-3 w-3" />
                        ) : (
                          <XCircle className="h-3 w-3" />
                        )}
                        {n.verdict}
                      </Badge>
                    </div>
                  </div>
                  <CardDescription className="font-mono text-[11px]">
                    {item.run_id} • {p.category}
                  </CardDescription>
                </CardHeader>

                <CardContent className="space-y-3 text-xs">
                  <div>
                    <div className="font-medium text-slate-300">Problem Statement</div>
                    <p className="mt-0.5 text-slate-400">{p.problem_statement}</p>
                  </div>

                  <div>
                    <div className="font-medium text-slate-300">Related Modules</div>
                    <div className="mt-1 flex flex-wrap gap-1">
                      {p.relevant_modules.map((m) => (
                        <Badge key={m} variant="info" className="font-mono">
                          {m}
                        </Badge>
                      ))}
                    </div>
                  </div>

                  <div>
                    <div className="font-medium text-slate-300">Acceptance Criteria</div>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-400">
                      {p.acceptance_criteria.slice(0, 4).map((ac, idx) => (
                        <li key={idx}>{ac}</li>
                      ))}
                    </ul>
                  </div>

                  <div
                    className={`rounded-lg border p-3 ${
                      n.is_novel
                        ? "border-emerald-500/25 bg-emerald-950/15 text-emerald-200"
                        : "border-rose-500/25 bg-rose-950/15 text-rose-200"
                    }`}
                  >
                    <div className="font-medium">
                      Novelty Decision (similarity={n.similarity_score})
                    </div>
                    <p className="mt-1 text-[11px] opacity-90">{n.reasoning}</p>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
