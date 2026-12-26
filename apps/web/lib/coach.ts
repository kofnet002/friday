// Interview preparation: job fit, practice questions and session review.

const BACKEND_HTTP_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://127.0.0.1:8000';

export interface JobFit {
  role_focus: string;
  projects: { name: string; why: string; points: string[] }[];
  gaps: { requirement: string; say: string }[];
  questions: string[];
}

export interface PracticeQuestion {
  question: string;
  topic: string;
}

export interface PracticeScore {
  score: number;
  verdict: string;
  good: string[];
  improve: string[];
  better_answer: string;
}

export interface PracticeAttempt extends PracticeQuestion {
  id: number;
  answer: string;
  score: number;
  feedback: PracticeScore;
  created_at: number;
}

export interface SessionReview {
  summary: string;
  strengths: string[];
  weak: { question: string; problem: string; better: string }[];
  study: { topic: string; why: string; how: string }[];
}

export interface SavedReview {
  review: SessionReview | null;
  created_at?: number;
  /** More questions were answered after this review was written. */
  outdated?: boolean;
}

/** Throws an Error whose message can be shown as is. */
async function call<T>(
  sessionId: string,
  path: string,
  method: 'GET' | 'POST' | 'DELETE' = 'GET',
  body?: unknown,
): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BACKEND_HTTP_URL}/api/sessions/${encodeURIComponent(sessionId)}/${path}`, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error("Can't reach the Friday backend.");
  }
  const data = (await res.json().catch(() => ({}))) as { detail?: unknown };
  if (!res.ok) {
    if (res.status === 404) throw new Error('Save this session first with “Start session”.');
    throw new Error(
      typeof data.detail === 'string' ? data.detail : `Request failed (${res.status})`,
    );
  }
  return data as T;
}

export const fetchJob = (sid: string) =>
  call<{ job_description: string | null; fit: JobFit | null }>(sid, 'job');
export const tailorToJob = (sid: string, jobDescription: string) =>
  call<{ fit: JobFit }>(sid, 'job', 'POST', { job_description: jobDescription });
export const clearJob = (sid: string) => call<{ ok: boolean }>(sid, 'job', 'DELETE');

export const fetchAttempts = (sid: string) =>
  call<{ attempts: PracticeAttempt[] }>(sid, 'practice');
export const askPracticeQuestion = (sid: string, skip: string[]) =>
  call<PracticeQuestion>(sid, 'practice/question', 'POST', { skip });
export const scorePracticeAnswer = (sid: string, q: PracticeQuestion, answer: string) =>
  call<PracticeScore>(sid, 'practice/answer', 'POST', { ...q, answer });

export const fetchReview = (sid: string) => call<SavedReview>(sid, 'review');
export const createReview = (sid: string) => call<SavedReview>(sid, 'review', 'POST');
