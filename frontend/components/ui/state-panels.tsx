import { AlertTriangle, Inbox, Loader2 } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";

export function LoadingState({ label = "Loading live data..." }: { label?: string }) {
  return (
    <Card>
      <CardContent className="flex flex-col items-center justify-center py-14 text-slate-400">
        <Loader2 className="mb-3 h-6 w-6 animate-spin text-blue-400" />
        <p className="text-sm">{label}</p>
      </CardContent>
    </Card>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <Card className="border-dashed">
      <CardContent className="flex flex-col items-center justify-center py-14 text-center">
        <div className="mb-3 rounded-full border border-slate-800 bg-slate-900 p-3 text-slate-400">
          <Inbox className="h-5 w-5" />
        </div>
        <p className="text-sm font-medium text-slate-200">{title}</p>
        <p className="mt-1 max-w-md text-xs text-slate-400">{description}</p>
        {action && <div className="mt-4">{action}</div>}
      </CardContent>
    </Card>
  );
}

export function ErrorState({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  return (
    <Card className="border-rose-500/30 bg-rose-950/10">
      <CardContent className="flex items-start gap-3 py-5">
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" />
        <div className="flex-1">
          <p className="text-sm font-medium text-rose-200">Backend Request Error</p>
          <p className="mt-1 text-xs text-rose-300/80">{message}</p>
          {onRetry && (
            <button
              onClick={onRetry}
              className="mt-3 rounded-md border border-rose-500/40 bg-rose-500/10 px-3 py-1 text-xs text-rose-200 hover:bg-rose-500/20"
            >
              Retry
            </button>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
