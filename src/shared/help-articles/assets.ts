// Image reference resolution. Stable storage keys (paths relative to the content
// root) make a later move from packaged static assets to S3 a config change:
// only `HELP_ASSET_BASE_PATH`/the URL builder changes, not the articles.
import type { ArticleAsset } from '@/types/help-articles';
import { HELP_ASSET_BASE_PATH, isAllowedRemoteImage } from './links';

const IMAGE_EXT = /\.(png|jpe?g|gif|webp|avif)$/i;

/** Posix-normalize `relative` against `baseDir`; returns null if it escapes the root. */
export function resolveContentPath(baseDir: string, relative: string): string | null {
  if (relative.includes('\\') || relative.includes('\0')) return null;
  if (relative.startsWith('/')) return null;
  const parts = baseDir ? baseDir.split('/').filter(Boolean) : [];
  for (const segment of relative.split('/')) {
    if (segment === '' || segment === '.') continue;
    if (segment === '..') {
      if (parts.length === 0) return null;
      parts.pop();
      continue;
    }
    parts.push(segment);
  }
  return parts.length ? parts.join('/') : null;
}

export function assetUrlForKey(storageKey: string): string {
  return `${HELP_ASSET_BASE_PATH}/${storageKey.split('/').map(encodeURIComponent).join('/')}`;
}

/**
 * @param src           Image reference as written in Markdown.
 * @param articleDir    Directory of the owning article relative to the content root.
 * @param knownAssets   Storage keys of approved local assets that exist.
 */
export function resolveImageSource(
  src: string | undefined | null,
  alt: string,
  articleDir: string,
  knownAssets: ReadonlySet<string>
): ArticleAsset {
  const originalSrc = (src ?? '').trim();
  const base = { originalSrc, alt };
  if (!originalSrc) return { ...base, status: 'missing', resolvedUrl: null, storageKey: null };

  if (/^[a-z][a-z0-9+.-]*:/i.test(originalSrc) || originalSrc.startsWith('//')) {
    let url: URL;
    try {
      url = new URL(originalSrc.startsWith('//') ? `https:${originalSrc}` : originalSrc);
    } catch {
      return { ...base, status: 'blocked', resolvedUrl: null, storageKey: null };
    }
    if (originalSrc.startsWith('//') || !isAllowedRemoteImage(url)) {
      return { ...base, status: 'blocked', resolvedUrl: null, storageKey: null };
    }
    return { ...base, status: 'remote', resolvedUrl: url.toString(), storageKey: null };
  }

  let decoded = originalSrc;
  try {
    decoded = decodeURIComponent(originalSrc);
  } catch {
    /* keep raw */
  }
  const key = resolveContentPath(articleDir, decoded.split(/[?#]/)[0]);
  if (!key || !IMAGE_EXT.test(key)) {
    return { ...base, status: 'blocked', resolvedUrl: null, storageKey: null };
  }
  if (!knownAssets.has(key)) return { ...base, status: 'missing', resolvedUrl: null, storageKey: key };
  return { ...base, status: 'local', resolvedUrl: assetUrlForKey(key), storageKey: key };
}
