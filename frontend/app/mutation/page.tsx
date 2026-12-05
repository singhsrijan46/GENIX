"use client";

import { useQuery } from "@tanstack/react-query";
import { FlaskConical } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state-panels";
import { genixApi } from "@/lib/api";

export default function MutationTestingPage() {
  const { data: tasks, isLoading, error, refetch } = useQuery({
    queryKey: ["tasks-mutation"],
    queryFn: () => genixApi.listTasks(),
    refetchInterval: 6000,
  });

  if (isLoading) return <LoadingState label="Loading mutation testing reports..." />;
  if (error) {
    return (
      <ErrorState
        message={error instanceof Error ? error.message : "Failed to load mutation reports"}
        onRetry={() => refetch()}
      />
    );
  }

  const tasksWithMutation = (tasks || []).filter((t) => t.mutation !== null);
  const totalMut = tasksWithMutation.reduce((acc, t) => acc + (t.mutation?.total_mutations || 0), 0);
  const detectedMut = tasksWithMutation.reduce((acc, t) => acc + (t.mutation?.mutations_detected || 0), 0);
  const survivedMut = tasksWithMutation.reduce((acc, t) => acc + (t.mutation?.mutations_survived || 0), 0);
  const avgScore = totalMut > 0 ? ((detectedMut / totalMut) * 100).toFixed(1) : "0.0";

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-white">
          Mutation Testing Center
        </h1>
        <p className="mt-1 text-xs text-slate-400">
          AST-injected faults verify that generated feature tests catch real implementation regressions.
        </p>
      </div>

      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Card>
          <CardContent className="p-4">
            <div className="text-xs text-slate-400">Total Mutations</div>
            <div className="mt-1 font-mono text-2xl font-bold text-white">{totalMut}</div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <div className="text-xs text-slate-400">Mutations Detected</div>
            <div className="mt-1 font-mono text-2xl font-bold text-emerald-400">{detectedMut}</div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <div className="text-xs text-slate-400">Mutations Survived</div>
            <div className="mt-1 font-mono text-2xl font-bold text-rose-400">{survivedMut}</div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <div className="text-xs text-slate-400">Overall Mutation Score</div>
            <div className="mt-1 font-mono text-2xl font-bold text-cyan-400">{avgScore}%</div>
          </CardContent>
        </Card>
      </div>

      {tasksWithMutation.length === 0 ? (
        <EmptyState
          title="No mutation testing results yet"
          description="Mutation reports are generated during Stage 14 for implemented tasks."
        />
      ) : (
        <div className="space-y-4">
          {tasksWithMutation.map((task) => {
            const m = task.mutation!;
            return (
              <Card key={task.task_id}>
                <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <FlaskConical className="h-4 w-4 text-cyan-400" />
                      <span className="font-mono text-xs text-cyan-300">{task.task_id}</span>
                      <Badge
                        variant={
                          m.test_effectiveness === "strong"
                            ? "success"
                            : m.test_effectiveness === "moderate"
                            ? "warning"
                            : "danger"
                        }
                      >
                        {m.test_effectiveness} ({m.mutation_score}%)
                      </Badge>
                    </div>
                    <CardTitle className="mt-1 text-base">{task.specification.title}</CardTitle>
                    <CardDescription>
                      {m.mutations_detected} detected • {m.mutations_survived} survived • {m.total_mutations} total
                    </CardDescription>
                  </div>
                </CardHeader>
                <CardContent>
                  <div className="space-y-2 text-xs">
                    {m.attempts.map((att) => (
                      <div
                        key={att.mutation_id}
                        className="flex items-center justify-between rounded-lg border border-border bg-canvas/60 px-3 py-2"
                      >
                        <div>
                          <span className="font-mono text-slate-400">{att.mutation_id}</span>{" "}
                          <Badge variant="outline" className="mx-1">
                            {att.mutation_type}
                          </Badge>
                          <span className="text-slate-200">{att.description}</span>
                        </div>
                        <Badge variant={att.detected ? "success" : "danger"}>
                          {att.detected ? "Killed" : "Survived"}
                        </Badge>
                      </div>
                    ))}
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
