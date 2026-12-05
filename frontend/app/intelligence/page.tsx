"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Cpu, FolderTree, Loader2, Search } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state-panels";
import { genixApi } from "@/lib/api";

export default function IntelligencePage() {
  const queryClient = useQueryClient();
  const [repoId, setRepoId] = useState("click");
  const [search, setSearch] = useState("");

  const { data: analysis, isLoading, error } = useQuery({
    queryKey: ["repo-analysis", repoId],
    queryFn: () => genixApi.getRepositoryAnalysis(repoId),
    retry: false,
  });

  const analyzeMut = useMutation({
    mutationFn: () => genixApi.analyzeRepository(repoId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["repo-analysis", repoId] });
    },
  });

  const filteredInventory = (analysis?.source_inventory || []).filter((item) =>
    item.path.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">
            Repository Intelligence
          </h1>
          <p className="mt-1 text-xs text-slate-400">
            AST symbol extraction, module dependency graph, directory tree, and searchable source inventory.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <select
            value={repoId}
            onChange={(e) => setRepoId(e.target.value)}
            className="rounded-lg border border-border bg-surface px-3 py-2 text-xs text-slate-100"
          >
            <option value="click">pallets/click</option>
            <option value="zod">colinhacks/zod</option>
            <option value="jsoncpp">open-source-parsers/jsoncpp</option>
          </select>
          <Button
            size="sm"
            onClick={() => analyzeMut.mutate()}
            disabled={analyzeMut.isPending}
          >
            {analyzeMut.isPending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Cpu className="h-3.5 w-3.5" />
            )}
            Analyze Repository
          </Button>
        </div>
      </div>

      {analyzeMut.error && (
        <ErrorState message={(analyzeMut.error as Error).message} />
      )}

      {isLoading ? (
        <LoadingState label="Loading AST intelligence..." />
      ) : error || !analysis ? (
        <EmptyState
          title={`No analysis cached for ${repoId}`}
          description="Click 'Analyze Repository' above or launch a pipeline run to clone and analyze the repository AST."
          action={
            <Button size="sm" onClick={() => analyzeMut.mutate()} disabled={analyzeMut.isPending}>
              Run Repository Scout Now
            </Button>
          }
        />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <Card>
              <CardContent className="p-4">
                <div className="text-xs text-slate-400">Language</div>
                <div className="mt-1 font-mono text-lg font-bold text-white">{analysis.language}</div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-4">
                <div className="text-xs text-slate-400">Source Files</div>
                <div className="mt-1 font-mono text-lg font-bold text-cyan-400">{analysis.source_file_count}</div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-4">
                <div className="text-xs text-slate-400">Test Files</div>
                <div className="mt-1 font-mono text-lg font-bold text-emerald-400">{analysis.test_file_count}</div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-4">
                <div className="text-xs text-slate-400">Public APIs</div>
                <div className="mt-1 font-mono text-lg font-bold text-blue-400">{analysis.public_apis.length}</div>
              </CardContent>
            </Card>
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>Core Modules & Symbols</CardTitle>
                <CardDescription>
                  Commit <code className="font-mono text-slate-300">{analysis.commit_hash.slice(0, 12)}</code>
                </CardDescription>
              </CardHeader>
              <CardContent className="max-h-96 space-y-3 overflow-y-auto text-xs">
                {analysis.modules.map((mod) => (
                  <div key={mod.file_path} className="rounded-lg border border-border bg-canvas/60 p-3">
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-semibold text-blue-300">{mod.module_name}</span>
                      <span className="text-slate-500">{mod.line_count} lines</span>
                    </div>
                    <div className="mt-1 font-mono text-[11px] text-slate-400">{mod.file_path}</div>
                    {mod.classes.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1">
                        {mod.classes.map((c) => (
                          <Badge key={c.name} variant="info">
                            class {c.name} ({c.methods.length}m)
                          </Badge>
                        ))}
                      </div>
                    )}
                    {mod.functions.length > 0 && (
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {mod.functions.slice(0, 8).map((f) => (
                          <Badge key={f.name} variant="outline">
                            def {f.name}()
                          </Badge>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Module Dependency Edges & Directory Tree</CardTitle>
                <CardDescription>
                  {analysis.dependencies.length} dependency relationships • {analysis.architectural_patterns.join(", ")}
                </CardDescription>
              </CardHeader>
              <CardContent className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div className="max-h-96 overflow-y-auto rounded-lg border border-border bg-canvas p-3 font-mono text-[11px]">
                  <div className="mb-2 flex items-center gap-1.5 text-slate-400">
                    <FolderTree className="h-3.5 w-3.5" /> Directory Tree
                  </div>
                  {analysis.directory_tree.slice(0, 120).map((entry) => (
                    <div key={entry} className="truncate text-slate-300">
                      {entry}
                    </div>
                  ))}
                </div>

                <div className="max-h-96 overflow-y-auto rounded-lg border border-border bg-canvas p-3 font-mono text-[11px]">
                  <div className="mb-2 text-slate-400">Dependencies</div>
                  {analysis.dependencies.slice(0, 100).map((dep, idx) => (
                    <div key={idx} className="mb-1 truncate text-slate-300">
                      <span className="text-cyan-400">{dep.source}</span>{" "}
                      <span className="text-slate-600">→</span>{" "}
                      <span className="text-emerald-300">{dep.target}</span>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Architecture Summary</CardTitle>
            </CardHeader>
            <CardContent>
              <pre className="max-h-80 overflow-y-auto whitespace-pre-wrap rounded-lg border border-border bg-canvas p-4 font-mono text-xs text-slate-300">
                {analysis.architecture_summary}
              </pre>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3">
              <div>
                <CardTitle>Searchable Source Inventory</CardTitle>
                <CardDescription>{filteredInventory.length} matching files</CardDescription>
              </div>
              <div className="relative w-72">
                <Search className="absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-500" />
                <input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Filter by file path..."
                  className="w-full rounded-lg border border-border bg-canvas py-1.5 pl-8 pr-3 text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
                />
              </div>
            </CardHeader>
            <CardContent className="max-h-80 overflow-y-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border text-slate-400">
                  <tr>
                    <th className="py-2">File Path</th>
                    <th className="py-2">Kind</th>
                    <th className="py-2">Lines</th>
                    <th className="py-2">Symbols</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/50 font-mono text-[11px]">
                  {filteredInventory.slice(0, 150).map((item) => (
                    <tr key={item.path} className="hover:bg-slate-800/30">
                      <td className="py-1.5 text-slate-200">{item.path}</td>
                      <td className="py-1.5">
                        <Badge variant={item.kind === "source" ? "info" : item.kind === "test" ? "success" : "default"}>
                          {item.kind}
                        </Badge>
                      </td>
                      <td className="py-1.5 text-slate-400">{item.line_count}</td>
                      <td className="py-1.5 text-slate-400">{item.symbols_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}
