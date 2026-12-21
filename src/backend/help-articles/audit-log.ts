import 'server-only';

// Structured, sanitized audit events for help-article proposals. Never include
// tokens, request bodies or article content. Events go to the server log
// (Vercel log drain); the pull request itself is the durable record.

const ALLOWED_KEYS = new Set([
  'event',
  'actorId',
  'actorEmail',
  'articleId',
  'branch',
  'requestId',
  'prNumber',
  'commitSha',
  'baseCommitSha',
  'baseMoved',
  'expectedBlobSha',
  'actualBlobSha',
  'reason',
  'resumed',
  'uploadId',
]);

export type AuditSink = (line: string) => void;
let sink: AuditSink = (line) => console.info(line);

export function setAuditSink(next: AuditSink): void {
  sink = next;
}

export function logHelpArticleEvent(fields: Record<string, unknown>): void {
  const entry: Record<string, unknown> = { scope: 'help-articles', at: new Date().toISOString() };
  for (const [key, value] of Object.entries(fields)) {
    if (!ALLOWED_KEYS.has(key)) continue;
    if (typeof value === 'string') entry[key] = value.slice(0, 200);
    else if (typeof value === 'number' || typeof value === 'boolean') entry[key] = value;
  }
  sink(JSON.stringify(entry));
}
