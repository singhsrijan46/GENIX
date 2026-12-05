"use client";

import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, KeyRound, Settings as SettingsIcon, XCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState, LoadingState } from "@/components/ui/state-panels";
import { genixApi } from "@/lib/api";

export default function SettingsPage() {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["system-settings"],
    queryFn: genixApi.getSettings,
  });

  if (isLoading) return <LoadingState label="Loading system settings..." />;
  if (error || !data) {
    return (
      <ErrorState
        message={error instanceof Error ? error.message : "Failed to load settings"}
        onRetry={() => refetch()}
      />
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-white">
          System & Model Configuration
        </h1>
        <p className="mt-1 text-xs text-slate-400">
          Environment-based API credential readiness, per-agent model routing, and Harbor/Docker diagnostics.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <Card>
          <CardContent className="p-4 text-xs">
            <div className="text-slate-400">Docker Engine</div>
            <div className="mt-1 flex items-center gap-2 font-medium text-white">
              {data.docker_available ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-400" />
              ) : (
                <XCircle className="h-4 w-4 text-rose-400" />
              )}
              {data.docker_status_message}
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4 text-xs">
            <div className="text-slate-400">Harbor CLI</div>
            <div className="mt-1 flex items-center gap-2 font-medium text-white">
              {data.harbor_available ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-400" />
              ) : (
                <XCircle className="h-4 w-4 text-rose-400" />
              )}
              {data.harbor_available ? `Installed (v${data.harbor_version})` : "Not Installed"}
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4 text-xs">
            <div className="text-slate-400">Workspace Root</div>
            <div className="mt-1 truncate font-mono text-[11px] text-slate-200">
              {data.workspace_dir}
            </div>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <KeyRound className="h-4 w-4 text-amber-400" />
            Model Providers (Environment Variable Secrets)
          </CardTitle>
          <CardDescription>
            Configure API keys in <code className="font-mono">.env</code> or shell environment variables. Secrets are never displayed or committed.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 text-xs">
          {data.providers.map((p) => (
            <div key={p.provider_id} className="rounded-lg border border-border bg-canvas/60 p-3.5">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-white">{p.display_name}</span>
                <Badge variant={p.api_key_configured ? "success" : "warning"}>
                  {p.api_key_configured ? "Configured" : "Not Set"}
                </Badge>
              </div>
              <div className="mt-2 font-mono text-[11px] text-slate-400">
                Env: <span className="text-slate-200">{p.api_key_env}</span>
              </div>
              <div className="mt-1 truncate font-mono text-[11px] text-slate-500">
                Default: {p.default_model}
              </div>
            </div>
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <SettingsIcon className="h-4 w-4 text-blue-400" />
            Per-Agent Role Model Routing (<code className="font-mono">configs/models.yaml</code>)
          </CardTitle>
        </CardHeader>
        <CardContent>
          <table className="w-full text-left text-xs">
            <thead className="border-b border-border text-slate-400">
              <tr>
                <th className="py-2">Agent Role</th>
                <th className="py-2">Provider</th>
                <th className="py-2">Model</th>
                <th className="py-2">Temperature</th>
                <th className="py-2">Max Tokens</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {data.agent_roles.map((r) => (
                <tr key={r.role}>
                  <td className="py-2.5">
                    <div className="font-mono font-medium text-slate-100">{r.role}</div>
                    <div className="text-[11px] text-slate-400">{r.description}</div>
                  </td>
                  <td className="py-2.5 font-mono text-slate-300">{r.provider}</td>
                  <td className="py-2.5 font-mono text-cyan-300">{r.model}</td>
                  <td className="py-2.5 font-mono text-slate-300">{r.temperature}</td>
                  <td className="py-2.5 font-mono text-slate-300">{r.max_tokens}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </div>
  );
}
