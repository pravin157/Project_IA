import { invalidateHelpCorpus } from '@/backend/help-articles/content-repository';
import { kbDiscardUpload, kbUpload } from '@/backend/help-articles/kb-service';
import { NO_STORE, guardUpload, uploadServiceError } from '@/backend/help-articles/upload-guards';

type Context = { params: Promise<{ uploadId: string }> };

/** GET: the draft and, while publishing, its progress. */
export async function GET(request: Request, ctx: Context) {
  const { uploadId } = await ctx.params;
  const guard = await guardUpload(request, { id: uploadId });
  if (!guard.ok) return guard.response;
  try {
    const upload = await kbUpload(uploadId);
    // The article is a new content file: make the site read it before the user opens or searches it.
    if (upload.status === 'published') invalidateHelpCorpus();
    return Response.json(upload, { headers: NO_STORE });
  } catch (error) {
    return uploadServiceError(error);
  }
}

/** DELETE: discard a draft that will not be published. */
export async function DELETE(request: Request, ctx: Context) {
  const { uploadId } = await ctx.params;
  const guard = await guardUpload(request, { id: uploadId });
  if (!guard.ok) return guard.response;
  try {
    await kbDiscardUpload(uploadId);
    return Response.json({ ok: true }, { headers: NO_STORE });
  } catch (error) {
    return uploadServiceError(error);
  }
}
