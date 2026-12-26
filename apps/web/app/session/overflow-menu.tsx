'use client';

import { useEffect, useRef } from 'react';
import { Download, Eraser, Keyboard, MoreVertical } from 'lucide-react';
import type { AnswerProvider, Project } from '@friday/shared-types';

import type { SessionUsageSummary } from '@/lib/session-context';
import { cn } from '@/lib/utils';

import { AudioBudgetPill, type AudioUsage } from './answer-panel';
import { SECONDARY_FEATURES, type FeatureKey } from './feature-bar';
import { AttachedProjectChips } from './project-chips';
import {
  AnswerLatencyBadge,
  CostPill,
  LatencyBadge,
  TokenBudgetPill,
  TypicalSpeed,
} from './session-badges';
import { StealthIndicator } from './session-chrome';
import { ConnectionPill } from './session-modals';

// Overflow menu — Parakeet's ⋮ trigger. Holds the secondary chrome that
// used to live on the second utility row: stealth status, connection pills,
// latency, cost, session id, the non-hero features (Setup, History,
// Settings), and the trio of session actions (clear, shortcuts, export).
//
// Built on a manual relative+absolute container rather than Radix Popover.
// We used to nest a Popover.Root here inside the feature Popover.Root's
// Anchor; that combination would silently swallow secondary-feature opens
// (Setup / History / Settings would not surface their popover when picked
// from inside the overflow). Plain divs sidestep the issue entirely.
export function OverflowMenu({
  open,
  onOpenChange,
  desktopStatus,
  stealthMode,
  shieldOpen,
  onShieldToggle,
  transcribeStatus,
  answerConnected,
  codingConnected,
  latencyMs,
  answerLatencyMs,
  answerLatencyProvider,
  answerLatencyByProvider,
  usage,
  audioUsage,
  sessionId,
  activeSecondaryFeature,
  onSecondaryFeature,
  onClearTranscript,
  onShortcuts,
  onExport,
  onOpenProject,
}: {
  open: boolean;
  onOpenChange: (next: boolean) => void;
  desktopStatus: FridayWindowStatus | null;
  stealthMode: boolean;
  shieldOpen: boolean;
  onShieldToggle: () => void;
  transcribeStatus: 'idle' | 'live' | 'error';
  answerConnected: boolean;
  codingConnected: boolean;
  latencyMs: number | null;
  answerLatencyMs: number | null;
  answerLatencyProvider: AnswerProvider | null;
  answerLatencyByProvider: Partial<Record<AnswerProvider, number>>;
  usage: SessionUsageSummary | null;
  audioUsage: AudioUsage | null;
  sessionId: string;
  activeSecondaryFeature: FeatureKey | null;
  onSecondaryFeature: (key: FeatureKey) => void;
  onClearTranscript: () => void;
  onShortcuts: () => void;
  onExport: () => void;
  onOpenProject: (project: Project) => void;
}) {
  const panelRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const handler = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (!target) return;
      if (panelRef.current?.contains(target)) return;
      if (triggerRef.current?.contains(target)) return;
      onOpenChange(false);
    };
    const escHandler = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onOpenChange(false);
    };
    window.addEventListener('mousedown', handler);
    window.addEventListener('keydown', escHandler);
    return () => {
      window.removeEventListener('mousedown', handler);
      window.removeEventListener('keydown', escHandler);
    };
  }, [open, onOpenChange]);

  return (
    <div className="relative">
      <button
        ref={triggerRef}
        type="button"
        aria-label="More"
        aria-expanded={open}
        title="More"
        onClick={() => onOpenChange(!open)}
        className={cn(
          'flex h-7 w-7 items-center justify-center rounded-md text-neutral-500 transition-colors hover:bg-white/60 hover:text-neutral-800 dark:text-neutral-400 dark:hover:bg-white/10 dark:hover:text-neutral-100',
          open && 'bg-white/60 text-neutral-800 dark:bg-white/10 dark:text-neutral-100',
        )}
      >
        <MoreVertical className="h-4 w-4" aria-hidden />
      </button>
      {open ? (
        <div
          ref={panelRef}
          data-interactive="true"
          className="pointer-events-auto absolute right-0 top-full z-50 mt-2 w-72 rounded-xl bg-white/85 p-3 text-[12px] text-neutral-700 shadow-[0_20px_50px_rgba(15,23,42,0.16)] backdrop-blur-2xl backdrop-saturate-150 dark:bg-neutral-900/85 dark:text-neutral-200 dark:shadow-[0_20px_50px_rgba(0,0,0,0.55)]"
        >
          {/* Status section */}
          <div className="mb-2 px-1 text-[10px] font-semibold uppercase tracking-wider text-neutral-500 dark:text-neutral-500">
            Status
          </div>
          <div className="flex flex-col gap-1.5 px-1">
            <div className="flex items-center justify-between gap-2">
              <span className="text-neutral-600 dark:text-neutral-400">Stealth</span>
              <StealthIndicator
                desktopStatus={desktopStatus}
                stealthMode={stealthMode}
                open={shieldOpen}
                onToggle={onShieldToggle}
              />
            </div>
            <div className="flex items-center justify-between gap-2">
              <span className="text-neutral-600 dark:text-neutral-400">Connection</span>
              <ConnectionPill
                transcribe={transcribeStatus}
                answer={answerConnected}
                coding={codingConnected}
              />
            </div>
            {latencyMs !== null ? (
              <div className="flex items-center justify-between gap-2">
                <span className="text-neutral-600 dark:text-neutral-400">Transcribe</span>
                <LatencyBadge ms={latencyMs} />
              </div>
            ) : null}
            {answerLatencyMs !== null && answerLatencyProvider ? (
              <div className="flex items-center justify-between gap-2">
                <span className="text-neutral-600 dark:text-neutral-400">Answer</span>
                <AnswerLatencyBadge
                  ms={answerLatencyMs}
                  provider={answerLatencyProvider}
                  byProvider={answerLatencyByProvider}
                />
              </div>
            ) : null}
            <TypicalSpeed />
            <div className="flex items-center justify-between gap-2">
              <span className="text-neutral-600 dark:text-neutral-400">Cost</span>
              <CostPill usage={usage} />
            </div>
            {usage?.token_limit ? (
              <div className="flex items-center justify-between gap-2">
                <span className="text-neutral-600 dark:text-neutral-400">Tokens</span>
                <TokenBudgetPill
                  used={usage.total_input_tokens + usage.total_output_tokens}
                  limit={usage.token_limit}
                />
              </div>
            ) : null}
            {audioUsage ? (
              <div className="flex items-center justify-between gap-2">
                <span className="text-neutral-600 dark:text-neutral-400">Audio</span>
                <AudioBudgetPill usage={audioUsage} />
              </div>
            ) : null}
            {sessionId ? (
              <div className="flex items-center justify-between gap-2">
                <span className="text-neutral-600 dark:text-neutral-400">Session</span>
                <span className="rounded-full bg-black/5 px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider text-neutral-600 dark:bg-white/5 dark:text-neutral-300">
                  {sessionId.slice(0, 8)}
                </span>
              </div>
            ) : null}
            {sessionId ? (
              <AttachedProjectChips sessionId={sessionId} onOpen={onOpenProject} />
            ) : null}
          </div>

          <div className="my-3 h-px bg-neutral-300/60 dark:bg-white/10" />

          {/* Secondary features */}
          <div className="mb-2 px-1 text-[10px] font-semibold uppercase tracking-wider text-neutral-500 dark:text-neutral-500">
            Open
          </div>
          <div className="flex flex-col">
            {SECONDARY_FEATURES.map((f) => {
              const Icon = f.icon;
              const isActive = activeSecondaryFeature === f.key;
              return (
                <button
                  key={f.key}
                  type="button"
                  data-feature-trigger
                  onClick={() => onSecondaryFeature(f.key)}
                  className={cn(
                    'flex items-center gap-2 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-black/5 dark:hover:bg-white/10',
                    isActive && 'bg-black/5 text-neutral-900 dark:bg-white/10 dark:text-white',
                  )}
                >
                  <Icon
                    className="h-3.5 w-3.5 text-neutral-500 dark:text-neutral-400"
                    aria-hidden
                  />
                  <span>{f.label}</span>
                </button>
              );
            })}
          </div>

          <div className="my-3 h-px bg-neutral-300/60 dark:bg-white/10" />

          {/* Actions */}
          <div className="flex flex-col">
            <button
              type="button"
              onClick={onClearTranscript}
              className="flex items-center gap-2 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-black/5 dark:hover:bg-white/10"
            >
              <Eraser className="h-3.5 w-3.5 text-neutral-500 dark:text-neutral-400" aria-hidden />
              <span>Clear transcript</span>
            </button>
            <button
              type="button"
              onClick={onShortcuts}
              className="flex items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-black/5 dark:hover:bg-white/10"
            >
              <span className="flex items-center gap-2">
                <Keyboard
                  className="h-3.5 w-3.5 text-neutral-500 dark:text-neutral-400"
                  aria-hidden
                />
                <span>Shortcuts</span>
              </span>
              <span className="font-mono text-[10px] text-neutral-500">⌘/</span>
            </button>
            <button
              type="button"
              onClick={onExport}
              className="flex items-center gap-2 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-black/5 dark:hover:bg-white/10"
            >
              <Download
                className="h-3.5 w-3.5 text-neutral-500 dark:text-neutral-400"
                aria-hidden
              />
              <span>Export session</span>
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
