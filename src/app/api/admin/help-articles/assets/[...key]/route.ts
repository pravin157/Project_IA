import fs from 'node:fs/promises';
import path from 'node:path';
import { getHelpArticleActor } from '@/backend/help-articles/authorization';
import { contentRootAbsolute, getHelpCorpus } from '@/backend/help-articles/content-repository';

const CONTENT_TYPES: Record<string, string> = {
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  gif: 'image/gif',
  webp: 'image/webp',
  avif: 'image/avif',
};

/**
 * GET /api/admin/help-articles/assets/<storage key>
 * Serves approved local screenshots that live next to the articles, to
 * authenticated users only. The key must be one discovered by the content scan;
 * request input is never used to build an arbitrary filesystem path.
 */
export async function GET(_request: Request, ctx: { params: Promise<{ key: string[] }> }) {
  const actor = await getHelpArticleActor();
  if (!actor) return new Response('Authentication required', { status: 401 });

  const { key } = await ctx.params;
  const storageKey = key.join('/');
  const corpus = await getHelpCorpus();
  if (!corpus.knownAssets.has(storageKey)) return new Response('Not found', { status: 404 });

  const ext = storageKey.split('.').pop()?.toLowerCase() ?? '';
  const type = CONTENT_TYPES[ext];
  if (!type) return new Response('Not found', { status: 404 });

  const root = contentRootAbsolute(corpus.contentRoot);
  const file = path.join(/* turbopackIgnore: true */ root, ...storageKey.split('/'));
  if (!file.startsWith(root + path.sep)) return new Response('Not found', { status: 404 });
  const bytes = await fs.readFile(file);
  return new Response(new Uint8Array(bytes), {
    headers: {
      'Content-Type': type,
      'Cache-Control': 'private, max-age=3600',
      'X-Content-Type-Options': 'nosniff',
    },
  });
}
