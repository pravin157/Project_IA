import { UPLOAD_IMAGE_RE, kbUploadImage } from '@/backend/help-articles/kb-service';
import { guardUpload } from '@/backend/help-articles/upload-guards';

const TYPES: Record<string, string> = { png: 'image/png', jpg: 'image/jpeg', gif: 'image/gif', webp: 'image/webp' };

/** GET: an extracted image of a draft, for the preview. */
export async function GET(request: Request, ctx: { params: Promise<{ uploadId: string; name: string }> }) {
  const { uploadId, name } = await ctx.params;
  const guard = await guardUpload(request, { id: uploadId });
  if (!guard.ok) return guard.response;
  if (!UPLOAD_IMAGE_RE.test(name)) return new Response('Not found', { status: 404 });
  try {
    const upstream = await kbUploadImage(uploadId, name);
    if (!upstream.ok) return new Response('Not found', { status: 404 });
    return new Response(new Uint8Array(await upstream.arrayBuffer()), {
      headers: {
        'Content-Type': TYPES[name.split('.').pop() ?? ''] ?? 'application/octet-stream',
        'Cache-Control': 'private, max-age=3600',
        'X-Content-Type-Options': 'nosniff',
      },
    });
  } catch {
    return new Response('Image service unavailable', { status: 503 });
  }
}
