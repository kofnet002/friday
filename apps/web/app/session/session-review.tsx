'use client';

import { useEffect, useState } from 'react';

import { Button } from '@/components/ui/button';
import { createReview, fetchReview, type SavedReview } from '@/lib/coach';

/** What went weakly in this session and what to study, above the history. */
export function SessionReviewCard({ sessionId, qaCount }: { sessionId: string; qaCount: number }) {
  const [saved, setSaved] = useState<SavedReview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setError(null);
    fetchReview(sessionId)
      .then((r) => live && setSaved(r))
      .catch(() => live && setSaved(null));
    return () => {
      live = false;
    };
  }, [sessionId, qaCount]);

  if (qaCount === 0) return null;
  const review = saved?.review;

  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      setSaved(await createReview(sessionId));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="mb-4 flex flex-col gap-3 text-sm text-neutral-700 dark:text-neutral-200">
      <div className="flex items-center justify-between gap-3">
        <p className="text-xs text-neutral-500 dark:text-neutral-400">
          {review
            ? saved?.outdated
              ? 'More questions were answered since this review.'
              : 'Session review'
            : 'Find the weak answers and what to study next.'}
        </p>
        {!review || saved?.outdated ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => void run()}
          >
            {busy ? 'Reviewing…' : review ? 'Review again' : 'Review session'}
          </Button>
        ) : null}
      </div>
      {error ? (
        <p role="alert" className="text-xs text-red-600 dark:text-red-400">
          {error}
        </p>
      ) : null}
      {review ? (
        <div className="flex flex-col gap-4 rounded-xl border border-neutral-200 p-3.5 dark:border-neutral-800">
          <p>{review.summary}</p>
          {review.weak.length > 0 ? (
            <div className="flex flex-col gap-2">
              <h4 className="text-xs font-semibold text-neutral-500 dark:text-neutral-400">
                Weak answers
              </h4>
              {review.weak.map((w) => (
                <div key={w.question}>
                  <p className="font-medium text-neutral-900 dark:text-neutral-100">{w.question}</p>
                  <p className="text-xs text-amber-700 dark:text-amber-400">{w.problem}</p>
                  <p className="text-xs text-neutral-600 dark:text-neutral-300">{w.better}</p>
                </div>
              ))}
            </div>
          ) : null}
          {review.study.length > 0 ? (
            <div className="flex flex-col gap-2">
              <h4 className="text-xs font-semibold text-neutral-500 dark:text-neutral-400">
                Study next
              </h4>
              {review.study.map((s) => (
                <div key={s.topic}>
                  <p className="font-medium text-neutral-900 dark:text-neutral-100">{s.topic}</p>
                  <p className="text-xs text-neutral-600 dark:text-neutral-300">
                    {s.why} {s.how}
                  </p>
                </div>
              ))}
            </div>
          ) : null}
          {review.strengths.length > 0 ? (
            <div>
              <h4 className="text-xs font-semibold text-neutral-500 dark:text-neutral-400">
                Went well
              </h4>
              <ul className="ml-4 mt-1 list-disc text-xs">
                {review.strengths.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
