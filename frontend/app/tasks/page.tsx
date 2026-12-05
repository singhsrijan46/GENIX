"use client";

import { useQuery } from "@tanstack/react-query";
import { FileText, ListChecks, X } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state-panels";
import { genixApi } from "@/lib/api";
import type { TaskRecord } from "@/types/genix";

export default function TasksPage() {
  const [filterRunId, setFilterRunId] = useState("");
  const [selectedTask, setSelectedTask] = useState<TaskRecord | null>(null);

  const { data: runs } = useQuery({
    queryKey: ["pipelines-summary"],
    queryFn: genixApi.listPipelines,
  });

  const { data: tasks, isLoading, error, refetch } = useQuery({
    queryKey: ["tasks", filterRunId],
    queryFn: () => genixApi.listTasks(filterRunId || undefined),
    refetchInterval: 6000,
  });

  if (isLoading) return <LoadingState label="Loading generated tasks..." />;
  if (error) {
    return (
      <ErrorState
        message={error instanceof Error ? error.message : "Failed to load tasks"}
        onRetry={() => refetch()}
      />
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">
            Generated Coding Tasks
          </h1>
          <p className="mt-1 text-xs text-slate-400">
            Self-contained feature tasks with diversity scoring and full instruction documents.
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

      {!tasks || tasks.length === 0 ? (
        <EmptyState
          title="No tasks generated yet"
          description="Generated tasks will appear here once a pipeline completes Stage 8 (Task Generation)."
        />
      ) : (
        <div className="grid grid-cols-1 gap-4">
          {tasks.map((task) => (
            <Card key={task.task_id}>
              <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <ListChecks className="h-4 w-4 text-blue-400" />
                    <span className="font-mono text-xs text-cyan-300">{task.task_id}</span>
                    <Badge variant={task.status === "packaged" || task.status === "validated" ? "success" : task.status === "failed" ? "danger" : "info"}>
                      {task.status}
                    </Badge>
                    <Badge variant="outline">{task.specification.category}</Badge>
                    <Badge variant="outline">{task.specification.complexity}</Badge>
                  </div>
                  <CardTitle className="mt-2 text-base">{task.specification.title}</CardTitle>
                  <CardDescription className="mt-1">
                    Diversity Score:{" "}
                    <span className="font-mono text-emerald-300">
                      {task.diversity_score.toFixed(2)}
                    </span>{" "}
                    • Base Commit:{" "}
                    <code className="font-mono text-slate-300">{task.base_commit.slice(0, 12)}</code>
                  </CardDescription>
                </div>

                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => setSelectedTask(task)}
                >
                  <FileText className="h-3.5 w-3.5" />
                  Inspect instruction.md
                </Button>
              </CardHeader>

              <CardContent className="space-y-2 text-xs">
                <p className="text-slate-300">{task.specification.description}</p>
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {task.specification.relevant_modules.map((mod) => (
                    <Badge key={mod} variant="default" className="font-mono">
                      {mod}
                    </Badge>
                  ))}
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {/* Instruction Modal */}
      {selectedTask && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="flex max-h-[88vh] w-full max-w-3xl flex-col rounded-xl border border-border bg-surface shadow-2xl">
            <div className="flex items-center justify-between border-b border-border px-5 py-4">
              <div>
                <div className="font-mono text-xs text-cyan-300">{selectedTask.task_id}</div>
                <div className="text-sm font-semibold text-white">
                  {selectedTask.specification.title} — instruction.md
                </div>
              </div>
              <button
                onClick={() => setSelectedTask(null)}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <pre className="flex-1 overflow-y-auto whitespace-pre-wrap p-5 font-mono text-xs leading-relaxed text-slate-200">
              {selectedTask.specification.instruction_markdown}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}
