'use client';

import { Mic, Square, Volume2 } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';

import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import {
  askPracticeQuestion,
  fetchAttempts,
  scorePracticeAnswer,
  type PracticeAttempt,
  type PracticeQuestion,
  type PracticeScore,
} from '@/lib/coach';
import { cn } from '@/lib/utils';

import type { TranscriptLine } from './session-types';

/** Friday asks about the candidate's own projects and scores the answer.
 *  Answers are spoken (the candidate's lines land in the box) or typed. */
export function PracticePanel({
  sessionId,
  finals,
  partial,
  listening,
  onListen,
  onStopListening,
  onClose,
}: {
  sessionId: string;
  finals: TranscriptLine[];
  /** What the candidate is saying right now, not final yet. */
  partial: string;
  listening: boolean;
  onListen: () => Promise<boolean>;
  onStopListening: () => Promise<unknown>;
  onClose: () => void;
}) {
  const [question, setQuestion] = useState<PracticeQuestion | null>(null);
  const [skipped, setSkipped] = useState<string[]>([]);
  const [answer, setAnswer] = useState('');
  const [result, setResult] = useState<PracticeScore | null>(null);
  const [attempts, setAttempts] = useState<PracticeAttempt[]>([]);
  const [busy, setBusy] = useState<'asking' | 'scoring' | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Transcript lines before this point belong to something else.
  const seenRef = useRef(finals.length);
  const [speaking, setSpeaking] = useState(false);
  // Practice only stops listening that it started itself.
  const startedByUs = useRef(false);
  const stopRef = useRef(onStopListening);
  stopRef.current = onStopListening;

  useEffect(() => {
    let live = true;
    setQuestion(null);
    setResult(null);
    setAnswer('');
    fetchAttempts(sessionId)
      .then((r) => live && setAttempts(r.attempts))
      .catch(() => live && setAttempts([]));
    return () => {
      live = false;
    };
  }, [sessionId]);

  // Leaving practice ends the listening that practice started.
  useEffect(
    () => () => {
      window.speechSynthesis?.cancel();
      if (startedByUs.current) void stopRef.current();
    },
    [],
  );

  useEffect(() => {
    if (finals.length < seenRef.current) seenRef.current = 0; // transcript cleared
    const fresh = finals.slice(seenRef.current);
    seenRef.current = finals.length;
    if (!question || result || !speaking) return;
    const spoken = fresh.filter((l) => l.source !== 'interviewer').map((l) => l.text);
    if (spoken.length) setAnswer((prev) => [prev.trim(), ...spoken].filter(Boolean).join(' '));
  }, [finals, question, result, speaking]);

  const ask = async () => {
    const skip = question && !result ? [...skipped, question.question] : skipped;
    setSkipped(skip);
    setBusy('asking');
    setError(null);
    window.speechSynthesis?.cancel();
    try {
      const next = await askPracticeQuestion(sessionId, skip);
      setQuestion(next);
      setAnswer('');
      setResult(null);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(null);
    }
  };

  /** Ends the spoken answer and returns it, with the words still in flight. */
  const stopSpeaking = async (): Promise<string> => {
    const full = [answer.trim(), partial.trim()].filter(Boolean).join(' ');
    setAnswer(full);
    setSpeaking(false);
    if (startedByUs.current) {
      startedByUs.current = false;
      await onStopListening();
    }
    return full;
  };

  const toggleSpeak = async () => {
    if (speaking) {
      await stopSpeaking();
      return;
    }
    window.speechSynthesis?.cancel();
    setSpeaking(true);
    if (!listening) {
      startedByUs.current = true;
      if (!(await onListen())) {
        startedByUs.current = false;
        setSpeaking(false);
        setError("Couldn't start listening. You can type the answer instead.");
      }
    }
  };

  const score = async () => {
    if (!question) return;
    setBusy('scoring');
    setError(null);
    const said = speaking ? await stopSpeaking() : answer;
    try {
      setResult(await scorePracticeAnswer(sessionId, question, said));
      setAttempts((await fetchAttempts(sessionId)).attempts);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const readAloud = () => {
    if (!question || !window.speechSynthesis) return;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(new SpeechSynthesisUtterance(question.question));
  };

  const average = attempts.length
    ? attempts.reduce((sum, a) => sum + a.score, 0) / attempts.length
    : null;

  return (
    <div className="flex flex-col gap-4 text-sm text-neutral-800 dark:text-neutral-100">
      <div className="flex items-center justify-between">
        <h3 className="font-semibold">Practice</h3>
        <Button type="button" variant="ghost" size="sm" onClick={onClose}>
          Done
        </Button>
      </div>
      {question ? (
        <>
          <div className="flex items-start gap-2">
            <p className="flex-1 text-base leading-snug">{question.question}</p>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-label="Read the question aloud"
              title="Read aloud"
              disabled={speaking}
              onClick={readAloud}
            >
              <Volume2 className="h-4 w-4" aria-hidden />
            </Button>
          </div>
          {result ? (
            <Result result={result} answer={answer} />
          ) : (
            <Textarea
              aria-label="Your answer"
              value={speaking && partial ? `${answer} ${partial}`.trim() : answer}
              onChange={(e) => setAnswer(e.target.value)}
              placeholder={speaking ? 'Listening. Start talking…' : 'Speak or type your answer'}
              className="min-h-[130px]"
              readOnly={speaking}
              disabled={busy === 'scoring'}
            />
          )}
          <div className="flex flex-wrap items-center gap-2">
            {result ? null : (
              <>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={busy !== null}
                  onClick={() => void toggleSpeak()}
                >
                  {speaking ? (
                    <Square className="mr-1.5 h-3.5 w-3.5" aria-hidden />
                  ) : (
                    <Mic className="mr-1.5 h-3.5 w-3.5" aria-hidden />
                  )}
                  {speaking ? 'Stop speaking' : 'Speak answer'}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  disabled={busy !== null || `${answer} ${partial}`.trim().split(/\s+/).length < 3}
                  onClick={() => void score()}
                >
                  {busy === 'scoring' ? 'Scoring…' : 'Score answer'}
                </Button>
              </>
            )}
            <Button
              type="button"
              variant={result ? 'default' : 'ghost'}
              size="sm"
              disabled={busy !== null || speaking}
              onClick={() => void ask()}
            >
              {busy === 'asking' ? 'Thinking…' : result ? 'Next question' : 'Skip'}
            </Button>
          </div>
        </>
      ) : (
        <div className="flex flex-col items-start gap-3">
          <p className="text-neutral-600 dark:text-neutral-300">
            Friday asks about your own projects, then scores what you say. Live answers are off
            while this is open.
          </p>
          <Button type="button" size="sm" disabled={busy !== null} onClick={() => void ask()}>
            {busy === 'asking' ? 'Thinking…' : 'Ask me a question'}
          </Button>
        </div>
      )}
      {error ? (
        <p role="alert" className="text-xs text-red-600 dark:text-red-400">
          {error}
        </p>
      ) : null}
      {attempts.length > 0 ? (
        <div className="border-t border-neutral-200 pt-3 dark:border-neutral-800">
          <p className="mb-2 text-xs text-neutral-500 dark:text-neutral-400">
            {attempts.length} answered · average {average?.toFixed(1)} out of 10
          </p>
          <ul className="flex flex-col gap-1.5">
            {attempts.slice(0, 8).map((a) => (
              <li
                key={a.id}
                className="flex items-baseline gap-2 text-xs"
                title={a.feedback.verdict}
              >
                <Score value={a.score} />
                <span className="truncate text-neutral-600 dark:text-neutral-300">
                  {a.question}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

function Score({ value }: { value: number }) {
  return (
    <span
      className={cn(
        'shrink-0 font-mono font-semibold tabular-nums',
        value >= 7
          ? 'text-emerald-700 dark:text-emerald-400'
          : value >= 4
            ? 'text-amber-700 dark:text-amber-400'
            : 'text-red-700 dark:text-red-400',
      )}
    >
      {value}/10
    </span>
  );
}

function Result({ result, answer }: { result: PracticeScore; answer: string }) {
  return (
    <div className="flex flex-col gap-3">
      <p className="border-l-2 border-neutral-300 pl-2.5 text-xs text-neutral-500 dark:border-neutral-700 dark:text-neutral-400">
        {answer}
      </p>
      <p className="flex items-baseline gap-2">
        <Score value={result.score} />
        <span>{result.verdict}</span>
      </p>
      <Points title="Improve" items={result.improve} />
      <Points title="Worked" items={result.good} />
      {result.better_answer ? (
        <div>
          <h4 className="text-xs font-semibold text-neutral-500 dark:text-neutral-400">
            Stronger answer
          </h4>
          <p className="mt-1 leading-relaxed">{result.better_answer}</p>
        </div>
      ) : null}
    </div>
  );
}

function Points({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div>
      <h4 className="text-xs font-semibold text-neutral-500 dark:text-neutral-400">{title}</h4>
      <ul className="ml-4 mt-1 list-disc">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  );
}
