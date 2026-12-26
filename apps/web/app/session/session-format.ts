// Pull the first fenced code block (```lang … ```) from a Markdown
// response. Falls back to the full string if no fence is found — better
// to send something than nothing.
export function extractFirstCodeBlock(markdown: string): string {
  const fence = markdown.match(/```[a-zA-Z+#]*\n([\s\S]*?)```/);
  return (fence?.[1] ?? markdown).trim();
}

export function formatElapsed(ms: number): string {
  const totalSeconds = Math.floor(ms / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}:${seconds.toString().padStart(2, '0')}`;
}
