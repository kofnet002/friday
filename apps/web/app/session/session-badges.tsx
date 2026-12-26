'use client';

import { useEffect, useState } from 'react';
import type { AnswerProvider } from '@friday/shared-types';

import { fetchAnswerSpeed, type SessionUsageSummary, type SpeedRow } from '@/lib/session-context';
import { cn } from '@/lib/utils';

// Descriptive session-cost pill: shows running USD spend + an itemized
// breakdown by call-kind on hover. Pulls from /api/sessions/{id}/usage,
// which aggregates the usage_log table. Tones scale with cost so a runaway
// session is visible at a glance.
export function CostPill({ usage }: { usage: SessionUsageSummary | null }) {
  if (!usage) {
    return (
      <div
        className="flex items-center gap-1.5 rounded-full bg-neutral-100 px-2 py-1 font-mono text-[10px] text-neutral-500 dark:bg-neutral-800/80 dark:text-neutral-500"
        title="No LLM calls yet this session"
      >
        <span className="h-1.5 w-1.5 rounded-full bg-neutral-400" />
        <span>$0.0000</span>
      </div>
    );
  }
  const total = usage.total_cost_usd ?? 0;
  // Tone thresholds tuned to typical usage: <$0.05 = green (cheap), <$0.50
  // = amber (heavy session), >$0.50 = red (probably runaway coding mode).
  const tone =
    total < 0.05
      ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400'
      : total < 0.5
        ? 'bg-amber-500/15 text-amber-700 dark:text-amber-400'
        : 'bg-red-500/15 text-red-700 dark:text-red-400';
  const dot = total < 0.05 ? 'bg-emerald-500' : total < 0.5 ? 'bg-amber-500' : 'bg-red-500';

  // Multi-line tooltip with per-row breakdown so the user can see *what's*
  // costing them without opening the export.
  const breakdown = usage.rows
    .map((r) => {
      const cost = r.cost_usd ?? 0;
      const label = `${r.kind}${r.model ? ` · ${r.model}` : ''}`;
      return `${label}: ${r.calls}× → $${cost.toFixed(4)}`;
    })
    .join('\n');
  const tooltip = [
    `Session spend: $${total.toFixed(4)}`,
    `${usage.total_calls} LLM calls (${usage.total_input_tokens.toLocaleString()} in / ${usage.total_output_tokens.toLocaleString()} out tokens)`,
    breakdown ? '' : null,
    breakdown || null,
  ]
    .filter((s): s is string => s !== null)
    .join('\n');

  // Display formatting: keep 4 decimals while cheap so $0.0023 reads cleanly,
  // 2 decimals once we cross a cent so totals stay scannable.
  const displayCost = total >= 0.01 ? `$${total.toFixed(2)}` : `$${total.toFixed(4)}`;

  return (
    <div
      className={cn('flex items-center gap-1.5 rounded-full px-2 py-1 font-mono text-[10px]', tone)}
      title={tooltip}
      aria-label={`Session cost ${displayCost} across ${usage.total_calls} calls`}
    >
      <span className={cn('h-1.5 w-1.5 rounded-full', dot)} />
      <span>{displayCost}</span>
      <span className="text-neutral-500 dark:text-neutral-400">·</span>
      <span>{usage.total_calls}</span>
      <span className="uppercase tracking-wider text-neutral-500 dark:text-neutral-400">
        {usage.total_calls === 1 ? 'call' : 'calls'}
      </span>
    </div>
  );
}

/** Share of the per-session token budget at which to warn. */
export const TOKEN_WARN_RATIO = 0.9;

/** Tokens this session has used against its cap. At the cap, Friday stops
 *  answering, so it turns amber past 75% and red past 90%. */
export function TokenBudgetPill({ used, limit }: { used: number; limit: number }) {
  if (limit <= 0) return null;
  const ratio = used / limit;
  const tone =
    ratio >= TOKEN_WARN_RATIO
      ? 'bg-red-500/15 text-red-700 dark:text-red-400'
      : ratio >= 0.75
        ? 'bg-amber-500/15 text-amber-700 dark:text-amber-400'
        : 'bg-black/5 text-neutral-600 dark:bg-white/5 dark:text-neutral-300';
  return (
    <span
      className={cn('inline-flex rounded-full px-2 py-0.5 font-mono text-[10px]', tone)}
      title={`${used.toLocaleString()} of ${limit.toLocaleString()} tokens used. Friday stops answering in a session at the limit; start a new session from Setup for a fresh budget.`}
    >
      {ratio >= 1 ? 'tokens spent' : `${Math.floor(ratio * 100)}% tokens`}
    </span>
  );
}

/** How long answers usually take to start, across all sessions. */
export function TypicalSpeed() {
  const [rows, setRows] = useState<SpeedRow[]>([]);
  useEffect(() => {
    let live = true;
    void fetchAnswerSpeed().then((r) => {
      if (live) setRows(r);
    });
    return () => {
      live = false;
    };
  }, []);
  const starts = rows.filter((r) => r.metric === 'first_token');
  const main = starts[0];
  if (!main) return null;
  const sec = (ms: number) => `${(ms / 1000).toFixed(1)} s`;
  const tooltip = starts
    .map((r) => `${r.model}: ${sec(r.p50_ms)} typical, ${sec(r.p90_ms)} slow (${r.count} answers)`)
    .join('\n');
  return (
    <div className="flex items-center justify-between gap-2" title={tooltip}>
      <span className="text-neutral-600 dark:text-neutral-400">Starts in</span>
      <span className="font-mono text-[10px]">
        {sec(main.p50_ms)} · slow {sec(main.p90_ms)}
      </span>
    </div>
  );
}

export function LatencyBadge({ ms }: { ms: number | null }) {
  if (ms === null) return null;
  const tone =
    ms < 500
      ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400'
      : ms < 1000
        ? 'bg-amber-500/15 text-amber-700 dark:text-amber-400'
        : 'bg-red-500/15 text-red-700 dark:text-red-400';
  const dot = ms < 500 ? 'bg-emerald-500' : ms < 1000 ? 'bg-amber-500' : 'bg-red-500';
  return (
    <div className={cn('flex items-center gap-1.5 rounded-full px-2 py-1', tone)}>
      <span className={cn('h-1.5 w-1.5 rounded-full', dot)} />
      <span className="font-mono">{Math.round(ms)} ms</span>
    </div>
  );
}

// Answer-stream latency, tagged with the effective provider (which can
// differ from the user's selection after auto-fallback). Hovering shows
// the per-provider history so you can compare Gemini vs OpenAI etc.
// Thresholds intentionally higher than transcribe latency — answer
// generation is bound by model latency (1–10s typical), not network.
export function AnswerLatencyBadge({
  ms,
  provider,
  byProvider,
}: {
  ms: number;
  provider: AnswerProvider;
  byProvider: Partial<Record<AnswerProvider, number>>;
}) {
  const tone =
    ms < 1500
      ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400'
      : ms < 4000
        ? 'bg-amber-500/15 text-amber-700 dark:text-amber-400'
        : 'bg-red-500/15 text-red-700 dark:text-red-400';
  const dot = ms < 1500 ? 'bg-emerald-500' : ms < 4000 ? 'bg-amber-500' : 'bg-red-500';
  const shortName: Record<AnswerProvider, string> = {
    gemini: 'gem',
    openai: 'gpt',
    deepseek: 'ds',
    claude: 'cla',
  };
  // Tooltip: list every provider we've seen with their most recent
  // elapsed_ms. Useful when comparing providers or debugging slow runs.
  const tooltip = (Object.keys(byProvider) as AnswerProvider[])
    .map((p) => `${p}: ${Math.round(byProvider[p] ?? 0)} ms`)
    .join('\n');
  return (
    <div
      className={cn('flex items-center gap-1.5 rounded-full px-2 py-1', tone)}
      title={tooltip || undefined}
    >
      <span className={cn('h-1.5 w-1.5 rounded-full', dot)} />
      <span className="font-mono">
        {shortName[provider]} · {Math.round(ms)} ms
      </span>
    </div>
  );
}
