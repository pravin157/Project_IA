import { logHelpArticleEvent } from '@/backend/help-articles/audit-log';
import { kbCreateUpload } from '@/backend/help-articles/kb-service';
import { NO_STORE, guardUpload, uploadError, uploadServiceError } from '@/backend/help-articles/upload-guards';
import { uploadFileProblem } from '@/shared/help-articles/upload';

export const maxDuration = 300;

/**
 * POST /api/admin/help-articles/uploads
 * Raw PDF, DOCX, CSV or XLSX body with the percent-encoded name in `X-File-Name`. Extracts the
 * document and returns a draft for preview (201). Nothing is published yet.
 */
export async function POST(request: Request) {
  const guard = await guardUpload(request);
  if (!guard.ok) return guard.response;

  let fileName: string;
  try {
    fileName = decodeURIComponent(request.headers.get('x-file-name') ?? '');
  } catch {
    fileName = '';
  }
  // Check the declared size before reading the body, and the real size after.
  const declared = Number(request.headers.get('content-length') ?? '1') || 1;
  const early = uploadFileProblem(fileName, declared);
  if (early) return uploadError(early.code === 'TOO_LARGE' ? 413 : 415, early.code, early.message);
  let bytes: ArrayBuffer;
  try {
    bytes = await request.arrayBuffer();
  } catch {
    return uploadError(400, 'INVALID_REQUEST', 'The upload was interrupted. Try again.');
  }
  const problem = uploadFileProblem(fileName, bytes.byteLength);
  if (problem) return uploadError(problem.code === 'TOO_LARGE' ? 413 : 400, problem.code, problem.message);

  try {
    const upload = await kbCreateUpload(fileName, bytes);
    logHelpArticleEvent({ event: 'upload_created', actorId: guard.actor.id, uploadId: upload.id, articleId: upload.articleId });
    return Response.json(upload, { status: 201, headers: NO_STORE });
  } catch (error) {
    return uploadServiceError(error);
  }
}
