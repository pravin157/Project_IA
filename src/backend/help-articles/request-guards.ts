import 'server-only';
import type { ProposalErrorCode } from '@/types/help-articles';

export const MAX_PROPOSAL_BODY_BYTES = 300 * 1024;

export function jsonError(
  status: number,
  code: ProposalErrorCode,
  message: string,
  extra: Record<string, unknown> = {},
  headers: Record<string, string> = {}
): Response {
  return Response.json(
    { ok: false, code, message, ...extra },
    { status, headers: { 'Cache-Control': 'no-store', ...headers } }
  );
}

/**
 * CSRF defence for cookie-authenticated mutations: the browser must send an
 * Origin (or Sec-Fetch-Site) proving the request came from this site. The
 * session cookie is also SameSite=Strict.
 */
export function isSameOriginRequest(request: Request): boolean {
  const expected = new URL(request.url).origin;
  const origin = request.headers.get('origin');
  if (origin) return origin === expected;
  const fetchSite = request.headers.get('sec-fetch-site');
  return fetchSite === 'same-origin';
}

export type JsonBodyResult = { ok: true; value: unknown } | { ok: false; response: Response };

export async function readJsonBody(request: Request, maxBytes = MAX_PROPOSAL_BODY_BYTES): Promise<JsonBodyResult> {
  const contentType = request.headers.get('content-type') ?? '';
  if (!contentType.toLowerCase().startsWith('application/json')) {
    return { ok: false, response: jsonError(415, 'INVALID_REQUEST', 'Content-Type must be application/json.') };
  }
  const declared = Number(request.headers.get('content-length') ?? '0');
  if (Number.isFinite(declared) && declared > maxBytes) {
    return { ok: false, response: jsonError(413, 'PAYLOAD_TOO_LARGE', 'The request is too large.') };
  }
  let text: string;
  try {
    text = await request.text();
  } catch {
    return { ok: false, response: jsonError(400, 'INVALID_REQUEST', 'Could not read the request body.') };
  }
  if (new TextEncoder().encode(text).byteLength > maxBytes) {
    return { ok: false, response: jsonError(413, 'PAYLOAD_TOO_LARGE', 'The request is too large.') };
  }
  try {
    return { ok: true, value: JSON.parse(text) };
  } catch {
    return { ok: false, response: jsonError(400, 'INVALID_REQUEST', 'The request body is not valid JSON.') };
  }
}
