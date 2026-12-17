import { getHelpArticleActor } from '@/backend/help-articles/authorization';
import { KB_IMAGE_KEY_RE, KbServiceError, kbImage } from '@/backend/help-articles/kb-service';

const TYPES: Record<string, string> = { png: 'image/png', jpg: 'image/jpeg', gif: 'image/gif', webp: 'image/webp' };

/**
 * GET /api/admin/help-articles/kb-images/<ab>/<sha256>.<ext>
 * Screenshots stored by the knowledge base, for signed-in users only. The key is
 * validated against the content-addressed pattern before it reaches the service.
 */
export async function GET(_request: Request, ctx: { params: Promise<{ key: string[] }> }) {
  const actor = await getHelpArticleActor();
  if (!actor) return new Response('Authentication required', { status: 401 });

  const { key } = await ctx.params;
  const storageKey = key.join('/');
  if (!KB_IMAGE_KEY_RE.test(storageKey)) return new Response('Not found', { status: 404 });

  try {
    const upstream = await kbImage(storageKey);
    if (!upstream.ok) return new Response('Not found', { status: 404 });
    const bytes = new Uint8Array(await upstream.arrayBuffer());
    return new Response(bytes, {
      headers: {
        'Content-Type': TYPES[storageKey.split('.').pop() ?? ''] ?? 'application/octet-stream',
        // Content-addressed: the bytes behind a key never change.
        'Cache-Control': 'private, max-age=31536000, immutable',
        'X-Content-Type-Options': 'nosniff',
      },
    });
  } catch (error) {
    const status = error instanceof KbServiceError && error.status === 404 ? 404 : 503;
    return new Response(status === 404 ? 'Not found' : 'Image service unavailable', { status });
  }
}
