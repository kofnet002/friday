'use client';

import { useLayoutEffect, useMemo, useRef, useState } from 'react';

import { cn } from '@/lib/utils';

import type { Interims, Status, TranscriptLine, TranscriptSource } from './session-types';

const AUTOSCROLL_THRESHOLD_PX = 48;

export function Transcript({
  status,
  finals,
  interims,
  privacyMode,
  compact = false,
  fill = false,
}: {
  status: Status;
  finals: TranscriptLine[];
  interims: Interims;
  privacyMode: boolean;
  /** Slim layout for embedded use inside the Listen panel. */
  compact?: boolean;
  /** Fills the parent column instead of using a fixed height (used in
   *  the side-by-side Listen layout where the column controls height). */
  fill?: boolean;
}) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const [pinned, setPinned] = useState(true);

  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (!el || !pinned) return;
    el.scrollTop = el.scrollHeight;
  }, [finals, interims, pinned]);

  const onScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    setPinned(distanceFromBottom <= AUTOSCROLL_THRESHOLD_PX);
  };

  const jumpToLatest = () => {
    setPinned(true);
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  };

  const empty = finals.length === 0 && !interims.interviewer && !interims.candidate;
  const emptyHeadline =
    status === 'idle' ? 'Press Start to listen' : status === 'paused' ? 'Paused' : 'Listening…';
  const emptyHint =
    status === 'idle'
      ? 'Play a video in any app and Friday will transcribe it here.'
      : status === 'paused'
        ? 'Hit Resume to keep transcribing.'
        : 'Waiting for the first words.';

  const glowTone = useMemo(() => {
    if (status === 'recording') return 'bg-sky-500/10 opacity-100 dark:bg-sky-400/10';
    if (status === 'paused') return 'bg-amber-400/10 opacity-80';
    return 'opacity-0';
  }, [status]);

  return (
    <div
      className={cn(
        'relative overflow-hidden rounded-xl',
        // In fill mode the outer wrapper must take the full height of its
        // parent column — otherwise the inner scroll div's `h-full` resolves
        // to the wrapper's intrinsic (content) height and nothing scrolls,
        // so newly-arriving transcript lines stack off the bottom edge.
        fill && 'flex h-full flex-col',
      )}
    >
      <div
        aria-hidden
        className={cn(
          'pointer-events-none absolute bottom-0 left-1/2 h-72 w-[60rem] -translate-x-1/2 rounded-full blur-3xl transition-opacity duration-500',
          glowTone,
        )}
      />
      <div
        ref={scrollRef}
        onScroll={onScroll}
        className={cn(
          'relative z-10 overflow-y-auto scroll-smooth',
          fill ? 'min-h-0 flex-1 px-3 py-3' : compact ? 'h-[22vh] px-5 py-4' : 'h-[60vh] px-8 py-8',
        )}
      >
        <div
          className={cn(
            'mx-auto flex flex-col gap-4 tracking-normal',
            compact || fill
              ? 'max-w-[64ch] text-sm leading-snug'
              : 'max-w-[60ch] text-lg leading-relaxed',
          )}
        >
          {empty ? (
            <div className="flex h-full flex-col items-center justify-center gap-3 py-16 text-center">
              <div
                className={cn(
                  'flex h-9 w-9 items-center justify-center rounded-full border',
                  status === 'recording'
                    ? 'border-sky-300 bg-sky-50 text-sky-600 dark:border-sky-500/40 dark:bg-sky-950/30 dark:text-sky-400'
                    : status === 'paused'
                      ? 'border-amber-300 bg-amber-50 text-amber-600 dark:border-amber-500/40 dark:bg-amber-950/30 dark:text-amber-400'
                      : 'border-neutral-300 bg-neutral-50 text-neutral-500 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-400',
                )}
                aria-hidden
              >
                <span
                  className={cn(
                    'inline-block h-2 w-2 rounded-full bg-current',
                    status === 'recording' && 'animate-pulse',
                  )}
                />
              </div>
              <p className="text-base font-medium text-neutral-700 dark:text-neutral-200">
                {emptyHeadline}
              </p>
              <p className="max-w-[36ch] text-sm text-neutral-500 dark:text-neutral-400">
                {emptyHint}
              </p>
            </div>
          ) : (
            <div
              role="log"
              aria-live="polite"
              className={cn('flex flex-col gap-3.5', privacyMode && 'select-none blur-md')}
            >
              {groupTurns(finals, interims).map((turn, i) => (
                <TranscriptTurn key={i} turn={turn} />
              ))}
            </div>
          )}
        </div>
      </div>
      {privacyMode ? (
        <div className="pointer-events-none absolute inset-x-6 top-6 z-20 rounded-lg border border-neutral-200/80 bg-white/85 px-3 py-2 text-xs font-medium text-neutral-700 shadow-sm backdrop-blur dark:border-neutral-800/80 dark:bg-neutral-900/85 dark:text-neutral-200">
          Stealth mode is on. Transcript content is masked in this window.
        </div>
      ) : null}
      {!pinned ? (
        <button
          type="button"
          onClick={jumpToLatest}
          className="absolute bottom-4 left-1/2 z-20 flex -translate-x-1/2 items-center gap-1.5 rounded-full border border-neutral-300 bg-white/90 px-3 py-1.5 text-xs font-medium text-neutral-700 shadow-md backdrop-blur transition-colors hover:bg-white dark:border-neutral-700 dark:bg-neutral-900/90 dark:text-neutral-200 dark:hover:bg-neutral-900"
        >
          <svg viewBox="0 0 20 20" fill="currentColor" className="h-3.5 w-3.5" aria-hidden>
            <path
              fillRule="evenodd"
              d="M10 3a.75.75 0 0 1 .75.75v10.69l3.97-3.97a.75.75 0 1 1 1.06 1.06l-5.25 5.25a.75.75 0 0 1-1.06 0l-5.25-5.25a.75.75 0 1 1 1.06-1.06l3.97 3.97V3.75A.75.75 0 0 1 10 3Z"
              clipRule="evenodd"
            />
          </svg>
        </button>
      ) : null}
    </div>
  );
}

/** Consecutive lines from one speaker, plus that speaker's live partial. */
interface Turn {
  speaker: TranscriptSource;
  lines: TranscriptLine[];
  partial: string;
}

/** Group finals into speaker turns and attach each live partial to the
 *  speaker's trailing turn (or a new one if someone else spoke last). Lines
 *  without a source (single-stream sessions) count as the interviewer. */
function groupTurns(finals: TranscriptLine[], interims: Interims): Turn[] {
  const turns: Turn[] = [];
  for (const line of finals) {
    const speaker: TranscriptSource = line.source ?? 'interviewer';
    const last = turns[turns.length - 1];
    if (last && last.speaker === speaker) last.lines.push(line);
    else turns.push({ speaker, lines: [line], partial: '' });
  }
  for (const speaker of ['interviewer', 'candidate'] as const) {
    const partial = interims[speaker];
    if (!partial) continue;
    const last = turns[turns.length - 1];
    if (last && last.speaker === speaker) last.partial = partial;
    else turns.push({ speaker, lines: [], partial });
  }
  return turns;
}

function TranscriptTurn({ turn }: { turn: Turn }) {
  const isCandidate = turn.speaker === 'candidate';
  const asked = turn.lines.some((l) => l.asked);
  return (
    <section className={cn(isCandidate && 'pl-4')}>
      <header className="mb-1 flex items-baseline justify-between gap-2 text-[11px] font-medium">
        <span className="text-neutral-500 dark:text-neutral-400">
          {isCandidate ? 'You' : 'Interviewer'}
        </span>
        {asked ? <span className="text-sky-600 dark:text-sky-400">Question</span> : null}
      </header>
      <div className="flex flex-col gap-1.5">
        {turn.lines.map((line, i) => (
          <p
            key={i}
            className={cn(
              isCandidate
                ? 'text-[0.92em] text-neutral-500 dark:text-neutral-400'
                : cn(
                    'border-l-2 pl-2.5',
                    line.asked
                      ? 'border-sky-500 text-neutral-950 dark:border-sky-400 dark:text-white'
                      : 'border-neutral-300 text-neutral-800 dark:border-neutral-700 dark:text-neutral-200',
                  ),
            )}
          >
            {line.text}
          </p>
        ))}
        {turn.partial ? (
          <p
            className={cn(
              'italic',
              isCandidate
                ? 'text-[0.92em] text-neutral-400 dark:text-neutral-500'
                : 'border-l-2 border-sky-300/60 pl-2.5 text-sky-700 dark:border-sky-400/40 dark:text-sky-300',
            )}
          >
            {turn.partial}
            <span className="ml-1 inline-block animate-pulse motion-reduce:animate-none">▍</span>
          </p>
        ) : null}
      </div>
    </section>
  );
}
