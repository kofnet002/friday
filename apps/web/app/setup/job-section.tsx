'use client';

import { useEffect, useState } from 'react';

import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { clearJob, fetchJob, tailorToJob, type JobFit } from '@/lib/coach';

/** Paste a job description: Friday picks the projects to lead with, names the
 *  gaps, and live answers follow the result. */
export function JobSection({ sessionId }: { sessionId: string }) {
  const [text, setText] = useState('');
  const [fit, setFit] = useState<JobFit | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!sessionId) return;
    let live = true;
    setError(null);
    fetchJob(sessionId)
      .then((job) => {
        if (!live) return;
        setText(job.job_description ?? '');
        setFit(job.fit);
      })
      .catch(() => {
        if (live) setFit(null);
      });
    return () => {
      live = false;
    };
  }, [sessionId]);

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <Textarea
        aria-label="Job description"
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="Paste the job description"
        className="min-h-[110px]"
        disabled={busy}
      />
      <div className="flex items-center gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={busy || text.trim().length < 40}
          onClick={() => void run(async () => setFit((await tailorToJob(sessionId, text)).fit))}
        >
          {busy ? 'Working…' : fit ? 'Update match' : 'Match my projects'}
        </Button>
        {fit ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={busy}
            onClick={() =>
              void run(async () => {
                await clearJob(sessionId);
                setFit(null);
                setText('');
              })
            }
          >
            Remove job
          </Button>
        ) : null}
      </div>
      {error ? (
        <p role="alert" className="text-xs text-red-600 dark:text-red-400">
          {error}
        </p>
      ) : null}
      {fit ? <Fit fit={fit} /> : null}
    </div>
  );
}

function Fit({ fit }: { fit: JobFit }) {
  return (
    <div className="flex flex-col gap-4 rounded-xl border border-neutral-200 p-3.5 text-sm text-neutral-700 dark:border-neutral-800 dark:text-neutral-200">
      <p>{fit.role_focus}</p>
      <Group title="Lead with">
        {fit.projects.map((p) => (
          <li key={p.name}>
            <span className="font-medium text-neutral-900 dark:text-neutral-100">{p.name}</span>
            <span className="text-neutral-600 dark:text-neutral-300"> · {p.why}</span>
            <ul className="ml-4 list-disc text-xs text-neutral-500 dark:text-neutral-400">
              {p.points.map((point) => (
                <li key={point}>{point}</li>
              ))}
            </ul>
          </li>
        ))}
      </Group>
      <Group title="Gaps to prepare for">
        {fit.gaps.map((g) => (
          <li key={g.requirement}>
            <span className="font-medium text-amber-700 dark:text-amber-400">{g.requirement}</span>
            <p className="text-xs text-neutral-500 dark:text-neutral-400">{g.say}</p>
          </li>
        ))}
      </Group>
      <Group title="Likely questions">
        {fit.questions.map((q) => (
          <li key={q} className="text-xs">
            {q}
          </li>
        ))}
      </Group>
    </div>
  );
}

function Group({ title, children }: { title: string; children: React.ReactNode[] }) {
  if (children.length === 0) return null;
  return (
    <div className="flex flex-col gap-1.5">
      <h4 className="text-xs font-semibold text-neutral-500 dark:text-neutral-400">{title}</h4>
      <ul className="flex flex-col gap-2">{children}</ul>
    </div>
  );
}
