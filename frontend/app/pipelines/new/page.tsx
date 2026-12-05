"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Check, GitCommitHorizontal, Loader2, Play, ShieldAlert } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState, LoadingState } from "@/components/ui/state-panels";
import { genixApi } from "@/lib/api";
import type { CommitResolution } from "@/types/genix";

export default function NewPipelinePage() {
  const router = useRouter();
  const [repoId, setRepoId] = useState("click");
  const [commitRef, setCommitRef] = useState("8.5.1");
  const [numTasks, setNumTasks] = useState(5);
  const [provider, setProvider] = useState("openai");
  const [model, setModel] = useState("gpt-4o");
  const [runHarbor, setRunHarbor] = useState(true);
  const [runMutation, setRunMutation] = useState(true);
  const [resolved, setResolved] = useState<CommitResolution | null>(null);

  const { data: repos, isLoading: reposLoading } = useQuery({
    queryKey: ["repositories"],
    queryFn: genixApi.listRepositories,
  });

  const { data: settings, isLoading: settingsLoading } = useQuery({
    queryKey: ["system-settings"],
    queryFn: genixApi.getSettings,
  });

  const selectedRepo = repos?.find((r) => r.id === repoId);
  const selectedProvider = settings?.providers.find((p) => p.provider_id === provider);

  useEffect(() => {
    if (selectedRepo) {
      setCommitRef(selectedRepo.default_ref);
      setResolved(null);
    }
  }, [selectedRepo?.id]);

  useEffect(() => {
    if (selectedProvider) {
      setModel(selectedProvider.default_model);
    }
  }, [selectedProvider?.provider_id]);

  const resolveMutation = useMutation({
    mutationFn: () => genixApi.resolveCommit(repoId, commitRef),
    onSuccess: (res) => setResolved(res),
  });

  const startMutation = useMutation({
    mutationFn: () =>
      genixApi.createPipeline({
        repository_id: repoId,
        commit_ref: commitRef.trim() || undefined,
        num_tasks: numTasks,
        provider,
        model,
        run_harbor_validation: runHarbor,
        run_mutation_testing: runMutation,
      }),
    onSuccess: (run) => {
      router.push(`/pipelines/${run.run_id}`);
    },
  });

  if (reposLoading || settingsLoading) {
    return <LoadingState label="Loading repository and provider configuration..." />;
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-white">
          Configure New Pipeline
        </h1>
        <p className="mt-1 text-xs text-slate-400">
          Select a supported upstream repository, resolve a stable 40-character base commit, and launch the 16-stage task factory.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          {/* Repository Selection */}
          <Card>
            <CardHeader>
              <CardTitle>1. Target Repository & Commit</CardTitle>
              <CardDescription>
                Only curated open-source repositories with verified test harnesses are permitted.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                {repos?.map((repo) => (
                  <button
                    key={repo.id}
                    type="button"
                    onClick={() => setRepoId(repo.id)}
                    className={`rounded-xl border p-4 text-left transition-all ${
                      repoId === repo.id
                        ? "border-blue-500 bg-blue-500/10"
                        : "border-border bg-surface-elevated/40 hover:border-slate-600"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-semibold text-white">
                        {repo.display_name}
                      </span>
                      <Badge variant="outline">{repo.language}</Badge>
                    </div>
                    <div className="mt-1 font-mono text-[11px] text-slate-400">
                      {repo.name}
                    </div>
                    <div className="mt-2 text-[11px] text-slate-500">
                      Runner: {repo.test_framework}
                    </div>
                  </button>
                ))}
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <div className="sm:col-span-2">
                  <label className="mb-1.5 block text-xs font-medium text-slate-300">
                    Release Tag or Commit Hash
                  </label>
                  <div className="flex gap-2">
                    <input
                      value={commitRef}
                      onChange={(e) => {
                        setCommitRef(e.target.value);
                        setResolved(null);
                      }}
                      placeholder="e.g. 8.1.8"
                      className="w-full rounded-lg border border-border bg-canvas px-3 py-2 font-mono text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
                    />
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => resolveMutation.mutate()}
                      disabled={resolveMutation.isPending}
                    >
                      {resolveMutation.isPending ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <GitCommitHorizontal className="h-3.5 w-3.5" />
                      )}
                      Resolve SHA
                    </Button>
                  </div>
                  {selectedRepo?.recommended_refs && (
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {selectedRepo.recommended_refs.map((ref) => (
                        <button
                          key={ref}
                          type="button"
                          onClick={() => {
                            setCommitRef(ref);
                            setResolved(null);
                          }}
                          className="rounded border border-border bg-slate-900 px-2 py-0.5 font-mono text-[11px] text-slate-300 hover:border-blue-500/50"
                        >
                          {ref}
                        </button>
                      ))}
                    </div>
                  )}
                </div>

                <div>
                  <label className="mb-1.5 block text-xs font-medium text-slate-300">
                    Number of Tasks
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={10}
                    value={numTasks}
                    onChange={(e) => setNumTasks(Number(e.target.value) || 5)}
                    className="w-full rounded-lg border border-border bg-canvas px-3 py-2 font-mono text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
                  />
                </div>
              </div>

              {resolveMutation.error && (
                <ErrorState message={(resolveMutation.error as Error).message} />
              )}

              {resolved && (
                <div className="rounded-lg border border-emerald-500/30 bg-emerald-950/15 p-3 text-xs">
                  <div className="flex items-center gap-2 text-emerald-300 font-medium">
                    <Check className="h-4 w-4" />
                    Resolved 40-Character Upstream Commit
                  </div>
                  <div className="mt-1 font-mono text-slate-200 break-all">
                    {resolved.resolved_commit}
                  </div>
                  {resolved.commit_message && (
                    <div className="mt-1 text-slate-400">
                      {resolved.commit_message} ({resolved.commit_date})
                    </div>
                  )}
                </div>
              )}
            </CardContent>
          </Card>

          {/* Model & Validation Options */}
          <Card>
            <CardHeader>
              <CardTitle>2. Model Provider & Validation Settings</CardTitle>
              <CardDescription>
                API keys are read strictly from backend environment variables—never passed or stored in the browser.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-slate-300">
                    Model Provider
                  </label>
                  <select
                    value={provider}
                    onChange={(e) => setProvider(e.target.value)}
                    className="w-full rounded-lg border border-border bg-canvas px-3 py-2 text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
                  >
                    {settings?.providers.map((p) => (
                      <option key={p.provider_id} value={p.provider_id}>
                        {p.display_name} ({p.api_key_configured ? "Key Set" : `Missing ${p.api_key_env}`})
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="mb-1.5 block text-xs font-medium text-slate-300">
                    Model Name
                  </label>
                  <input
                    value={model}
                    onChange={(e) => setModel(e.target.value)}
                    list="provider-models"
                    className="w-full rounded-lg border border-border bg-canvas px-3 py-2 font-mono text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
                  />
                  <datalist id="provider-models">
                    {selectedProvider?.available_models.map((m) => (
                      <option key={m} value={m} />
                    ))}
                  </datalist>
                </div>
              </div>

              {selectedProvider && !selectedProvider.api_key_configured && (
                <div className="flex items-start gap-2.5 rounded-lg border border-amber-500/30 bg-amber-950/20 p-3 text-xs text-amber-200">
                  <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
                  <div>
                    Environment variable{" "}
                    <code className="font-mono font-semibold">{selectedProvider.api_key_env}</code>{" "}
                    is not configured on the backend. Stages 1–5 (clone, baseline tests, AST analysis) can still run,
                    but LLM-powered feature discovery will require this key.
                  </div>
                </div>
              )}

              <div className="flex flex-wrap gap-6 pt-2 text-xs">
                <label className="flex items-center gap-2 text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={runHarbor}
                    onChange={(e) => setRunHarbor(e.target.checked)}
                    className="rounded border-slate-700 bg-canvas"
                  />
                  Run Harbor 0.25.x NOP & Oracle Docker validation
                </label>
                <label className="flex items-center gap-2 text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={runMutation}
                    onChange={(e) => setRunMutation(e.target.checked)}
                    className="rounded border-slate-700 bg-canvas"
                  />
                  Run AST mutation testing on generated tests
                </label>
              </div>
            </CardContent>
          </Card>
        </div>

        {/* Summary Card */}
        <div>
          <Card className="sticky top-24">
            <CardHeader>
              <CardTitle>Execution Summary</CardTitle>
              <CardDescription>Review pipeline parameters before launch</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div className="flex justify-between py-1 border-b border-border/60">
                <span className="text-slate-400">Repository</span>
                <span className="font-mono text-slate-100">{selectedRepo?.name}</span>
              </div>
              <div className="flex justify-between py-1 border-b border-border/60">
                <span className="text-slate-400">Base Ref</span>
                <span className="font-mono text-slate-100">{commitRef || selectedRepo?.default_ref}</span>
              </div>
              <div className="flex justify-between py-1 border-b border-border/60">
                <span className="text-slate-400">Resolved SHA</span>
                <span className="font-mono text-slate-300">
                  {resolved ? resolved.resolved_commit.slice(0, 12) + "..." : "Will resolve on start"}
                </span>
              </div>
              <div className="flex justify-between py-1 border-b border-border/60">
                <span className="text-slate-400">Target Tasks</span>
                <span className="font-mono text-slate-100">{numTasks}</span>
              </div>
              <div className="flex justify-between py-1 border-b border-border/60">
                <span className="text-slate-400">Provider / Model</span>
                <span className="font-mono text-slate-100">{provider} / {model}</span>
              </div>
              <div className="flex justify-between py-1 border-b border-border/60">
                <span className="text-slate-400">Harbor Docker</span>
                <span className={settings?.docker_available ? "text-emerald-400" : "text-amber-400"}>
                  {runHarbor ? (settings?.docker_available ? "Enabled (Online)" : "Enabled (Docker Offline)") : "Disabled"}
                </span>
              </div>

              {startMutation.error && (
                <ErrorState message={(startMutation.error as Error).message} />
              )}

              <Button
                className="mt-4 w-full"
                size="lg"
                disabled={startMutation.isPending}
                onClick={() => startMutation.mutate()}
              >
                {startMutation.isPending ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Play className="h-4 w-4" />
                )}
                Start Autonomous Pipeline
              </Button>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
