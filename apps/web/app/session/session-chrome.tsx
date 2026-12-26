'use client';

import { forwardRef } from 'react';
import { Loader2, Pause, Play, ShieldAlert, ShieldCheck, Square } from 'lucide-react';

import { cn } from '@/lib/utils';

import type { Status } from './session-types';

export function FridayMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg" className={className} aria-hidden>
      <path d="M14 16 Q12 4 22 8 L20 20 Z" fill="#075985" />
      <path d="M50 16 Q52 4 42 8 L44 20 Z" fill="#075985" />
      <ellipse cx="32" cy="36" rx="20" ry="22" fill="#0284c7" />
      <ellipse cx="32" cy="42" rx="11" ry="14" fill="#7dd3fc" />
      <circle cx="23" cy="28" r="10" fill="#f0f9ff" />
      <circle cx="41" cy="28" r="10" fill="#f0f9ff" />
      <circle cx="23" cy="28" r="6" fill="#0c4a6e" />
      <circle cx="41" cy="28" r="6" fill="#0c4a6e" />
      <circle cx="23" cy="28" r="3" fill="#1e293b" />
      <circle cx="41" cy="28" r="3" fill="#1e293b" />
      <circle cx="24.5" cy="26.5" r="1.2" fill="white" />
      <circle cx="42.5" cy="26.5" r="1.2" fill="white" />
      <path d="M29 34 L35 34 L32 40 Z" fill="#f59e0b" />
      <path d="M14 36 Q10 44 14 50 Q18 46 16 40 Z" fill="#075985" />
      <path d="M50 36 Q54 44 50 50 Q46 46 48 40 Z" fill="#075985" />
    </svg>
  );
}

export function CaptureCluster({
  status,
  screenActive,
  elapsedDisplay,
  onPause,
  onResume,
  onStop,
}: {
  status: Status;
  screenActive: boolean;
  elapsedDisplay: string;
  onPause: () => void;
  onResume: () => void;
  onStop: () => void;
}) {
  const isRecording = status === 'recording';
  const isPaused = status === 'paused';
  const isLive = isRecording || isPaused;
  const isStarting = status === 'starting';
  const captureName = screenActive ? 'Assist' : 'listening';

  if (!isLive) {
    // Idle: nothing here — the session is started from the AI Help panel's
    // Start button. We still surface a small "Starting…" indicator so the user
    // gets feedback while the WS handshake / Deepgram connection comes up.
    if (!isStarting) return null;
    return (
      <span
        className={cn(
          'inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-xs font-medium',
          'border-sky-300/60 bg-sky-500/10 text-sky-700 dark:border-sky-500/40 dark:text-sky-300',
        )}
        aria-label="Starting"
        title="Starting…"
      >
        <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden />
        <span>Starting…</span>
      </span>
    );
  }

  // Live (recording or paused) — segmented pill: timer · pause/resume · stop.
  // Tint encodes status (red = recording, amber = paused). Pause stays on the
  // bar so the user can pause without opening the overflow menu.
  const tone = isRecording
    ? {
        wrap: 'border-red-400/40 bg-red-500/10 dark:border-red-500/40',
        text: 'text-red-700 dark:text-red-300',
        dot: 'animate-pulse bg-red-500',
        primaryHover: 'hover:bg-red-500/20',
      }
    : {
        wrap: 'border-amber-400/40 bg-amber-500/10 dark:border-amber-500/40',
        text: 'text-amber-700 dark:text-amber-300',
        dot: 'bg-amber-500',
        primaryHover: 'hover:bg-amber-500/20',
      };

  return (
    <div
      className={cn('inline-flex h-8 items-center gap-0.5 rounded-full border p-0.5', tone.wrap)}
      role="group"
      aria-label={isRecording ? `${captureName} active` : `${captureName} paused`}
    >
      <span
        className={cn(
          'flex items-center gap-1.5 px-2 font-mono text-[11px] tabular-nums',
          tone.text,
        )}
      >
        <span className={cn('h-1.5 w-1.5 rounded-full', tone.dot)} aria-hidden />
        {elapsedDisplay}
      </span>
      <button
        type="button"
        onClick={isRecording ? onPause : onResume}
        aria-label={isRecording ? `Pause ${captureName}` : `Resume ${captureName}`}
        title={isRecording ? `Pause ${captureName}` : `Resume ${captureName}`}
        className={cn(
          'flex h-6 w-6 items-center justify-center rounded-full transition-colors',
          tone.text,
          tone.primaryHover,
        )}
      >
        {isRecording ? (
          <Pause className="h-3 w-3" aria-hidden />
        ) : (
          <Play className="h-3 w-3" aria-hidden />
        )}
      </button>
      <button
        type="button"
        onClick={onStop}
        aria-label="Stop"
        title="Stop"
        className={cn(
          'flex h-6 w-6 items-center justify-center rounded-full transition-colors',
          'text-neutral-700 hover:bg-neutral-200/70 dark:text-neutral-300 dark:hover:bg-white/10',
        )}
      >
        <Square className="h-3 w-3" aria-hidden />
      </button>
    </div>
  );
}

export const StealthIndicator = forwardRef<
  HTMLDivElement,
  {
    desktopStatus: FridayWindowStatus | null;
    stealthMode: boolean;
    open: boolean;
    onToggle: () => void;
  }
>(function StealthIndicator({ desktopStatus, stealthMode, open, onToggle }, ref) {
  const screenShareProtected = Boolean(
    desktopStatus?.stealth.contentProtection &&
    (desktopStatus.stealth.nativeApplied || !desktopStatus.stealth.nativeSupported),
  );
  const tone = stealthMode
    ? 'border-emerald-300 bg-emerald-500/10 text-emerald-700 dark:border-emerald-700 dark:text-emerald-400'
    : 'border-red-300 bg-red-500/10 text-red-700 dark:border-red-800 dark:text-red-400';

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={onToggle}
        className={cn(
          'inline-flex h-8 w-8 items-center justify-center rounded-full border transition-colors',
          tone,
        )}
        aria-label="Stealth status"
        title={stealthMode ? 'Stealth active' : 'Stealth disabled'}
      >
        {stealthMode ? <ShieldCheck className="h-4 w-4" /> : <ShieldAlert className="h-4 w-4" />}
      </button>
      {open ? (
        <div className="absolute right-0 top-10 z-40 w-72 rounded-xl border border-neutral-200 bg-white/95 p-3 shadow-xl backdrop-blur dark:border-neutral-800 dark:bg-neutral-900/95">
          <div className="flex items-center gap-2">
            {stealthMode ? (
              <ShieldCheck className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
            ) : (
              <ShieldAlert className="h-4 w-4 text-red-600 dark:text-red-400" />
            )}
            <div className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
              Stealth status
            </div>
          </div>
          <div className="mt-3 space-y-2 text-xs text-neutral-600 dark:text-neutral-300">
            <StatusRow
              label="Screen-share protection"
              value={screenShareProtected ? 'Active' : 'Reduced'}
              tone={screenShareProtected ? 'good' : 'bad'}
            />
            <StatusRow
              label="Dock hidden"
              value={desktopStatus?.dockHidden ? 'Yes' : 'No'}
              tone={desktopStatus?.dockHidden ? 'good' : 'bad'}
            />
            <StatusRow
              label="Always on top"
              value={desktopStatus?.preferences.alwaysOnTop ? 'Yes' : 'No'}
              tone={desktopStatus?.preferences.alwaysOnTop ? 'good' : 'bad'}
            />
            <StatusRow
              label="Current opacity"
              value={desktopStatus ? `${Math.round(desktopStatus.opacity * 100)}%` : '—'}
            />
            <StatusRow
              label="Accessory app"
              value={desktopStatus?.accessoryApp ? 'Yes' : 'No'}
              tone={desktopStatus?.accessoryApp ? 'good' : 'bad'}
            />
            {desktopStatus?.redisAvailable !== null &&
            desktopStatus?.redisAvailable !== undefined ? (
              <StatusRow
                label="Redis session context"
                value={desktopStatus.redisAvailable ? 'Available' : 'Unavailable · reduced context'}
                tone={desktopStatus.redisAvailable ? 'good' : 'bad'}
              />
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
});

function StatusRow({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone?: 'good' | 'bad';
}) {
  return (
    <div className="flex items-center justify-between gap-3">
      <span>{label}</span>
      <span
        className={cn(
          'font-medium',
          tone === 'good' && 'text-emerald-700 dark:text-emerald-400',
          tone === 'bad' && 'text-red-700 dark:text-red-400',
        )}
      >
        {value}
      </span>
    </div>
  );
}

export function DesktopToast({ message }: { message: string }) {
  return (
    <div className="pointer-events-none fixed right-6 top-16 z-[90] rounded-full border border-neutral-200 bg-white/90 px-3 py-1.5 text-xs font-medium text-neutral-700 shadow-lg backdrop-blur dark:border-neutral-800 dark:bg-neutral-900/90 dark:text-neutral-200">
      {message}
    </div>
  );
}

export function ClusterDivider() {
  return (
    <span
      aria-hidden
      className="hidden h-5 w-px bg-neutral-300/60 dark:bg-white/10 sm:inline-block"
    />
  );
}
