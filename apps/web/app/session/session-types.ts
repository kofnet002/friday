import type { AnswerMessage } from '@friday/shared-types';

import type { AnswerStatus } from './answer-panel';

export type Status = 'idle' | 'starting' | 'recording' | 'paused' | 'error';

export interface AnswerEntry {
  id: string;
  /** Multi-turn thread — first message is always a user turn (the original
   *  question), and the conversation alternates from there. `question` and
   *  `answer` are derived caches over this array; everything that needs the
   *  full thread (follow-ups, persistence) reads `messages` directly. */
  messages: AnswerMessage[];
  /** Stable identifier shared by every turn in this thread. Sent on each WS
   *  payload so the backend can persist follow-ups against the same row
   *  group in qa_history (idx_qa_thread). */
  threadId: string;
  /** First user message, cached for the panel header and history list. */
  question: string;
  /** Most recent assistant content. Tokens stream into this as they arrive
   *  AND into messages[messages.length-1].content so the two stay in sync.
   *  Cached separately so panel re-renders are cheap. */
  answer: string;
  status: AnswerStatus;
  error: string | null;
  marked: boolean;
  createdAt: number;
  /** Answers a question read off the screen. Shown in the Screen tab;
   *  everything else (spoken / typed) is shown in AI Help. */
  fromScreen?: boolean;
}

export type TranscriptSource = 'interviewer' | 'candidate';

/** One finalized transcript line. `source` is set on the dual-stream path
 *  (system audio = interviewer, mic = candidate); null on single-stream. */
export interface TranscriptLine {
  text: string;
  source: TranscriptSource | null;
  /** This interviewer line produced a detected question. */
  asked?: boolean;
}

export type Interims = Record<TranscriptSource, string>;
export const EMPTY_INTERIMS: Interims = { interviewer: '', candidate: '' };

/** A speculative answer: started when the interviewer *probably* finished a
 *  question (question_candidate), streaming into a hidden entry until the
 *  backend confirms (question_detected with the same candidate_id) or
 *  retracts it. `targetId` is set for a follow-up into an existing thread. */
export interface PendingAnswer {
  candidateId: string;
  entry: AnswerEntry;
  targetId: string | null;
  streaming: boolean;
}
