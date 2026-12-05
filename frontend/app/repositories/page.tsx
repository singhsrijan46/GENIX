"use client";

import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Cpu, ExternalLink, GitBranch, Loader2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState, LoadingState } from "@/components/ui/state-panels";
import { genixApi } from "@/lib/api";

export default function RepositoriesPage() {
  const queryClient = useQueryClient();
  const { data: repos, isLoading, error, refetch } = useQuery({
    queryKey: ["repositories"],
    queryFn: genixApi.listRepositories,
  });

  const analyzeMut = useMutation({
    mutationFn: ({ id, ref }: { id: string; ref: string }) =>
      genixApi.analyzeRepository(id, ref),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["repositories"] });
    },
  });

  if (isLoading) return <LoadingState label="Loading supported repositories..." />;
  if (error || !repos) {
    return (
      <ErrorState
        message={error instanceof Error ? error.message : "Failed to load repositories"}
        onRetry={() => refetch()}
      />
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-white">
          Supported Repositories
        </h1>
        <p className="mt-1 text-xs text-slate-400">
          Curated upstream open-source projects with adapter-backed build, test, and Harbor Docker environments.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {repos.map((repo) => (
          <Card key={repo.id} className="flex flex-col justify-between">
            <CardHeader>
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <GitBranch className="h-4 w-4 text-blue-400" />
                  <CardTitle>{repo.display_name}</CardTitle>
                </div>
                <Badge variant="info">{repo.language}</Badge>
              </div>
              <CardDescription className="font-mono">{repo.name}</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4 text-xs">
              <p className="text-slate-300">{repo.description}</p>
              <div className="space-y-1.5 rounded-lg border border-border bg-canvas/70 p-3 font-mono text-[11px]">
                <div className="flex justify-between">
                  <span className="text-slate-500">Default Ref</span>
                  <span className="text-slate-200">{repo.default_ref}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Test Runner</span>
                  <span className="text-slate-200">{repo.test_framework}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">License</span>
                  <span className="text-slate-200">{repo.license}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Analysis</span>
                  <span className={repo.has_analysis ? "text-emerald-400" : "text-slate-400"}>
                    {repo.has_analysis ? `Cached (${repo.cached_commit?.slice(0, 8)})` : "Not analyzed yet"}
                  </span>
                </div>
              </div>

              <div className="flex flex-wrap gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={analyzeMut.isPending}
                  onClick={() => analyzeMut.mutate({ id: repo.id, ref: repo.default_ref })}
                >
                  {analyzeMut.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Cpu className="h-3.5 w-3.5" />
                  )}
                  Run Scout Analysis
                </Button>
                <Link href={`/intelligence?repo=${repo.id}`}>
                  <Button size="sm" variant="outline">
                    Inspect AST
                  </Button>
                </Link>
                <a
                  href={repo.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 px-2 text-slate-400 hover:text-slate-200"
                >
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>
              </div>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
