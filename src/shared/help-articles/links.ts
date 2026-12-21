// Link and image URL policy shared by the reader, the editor preview and validation.

export const HELP_ARTICLES_BASE_PATH = '/dashboard/help-articles';
/**
 * URL prefix for approved local screenshots stored next to the articles. Served by
 * an authenticated route; swap `assetUrlForKey` to point at S3/CDN later without
 * touching article Markdown (storage keys stay the same).
 */
export const HELP_ASSET_BASE_PATH = '/api/admin/help-articles/assets';

const SAFE_LINK_PROTOCOLS = new Set(['http:', 'https:', 'mailto:', 'tel:']);
const FRESHDESK_HOST = 'intoaecorg.freshdesk.com';

/**
 * Remote image sources that are allowed to render. Everything else is shown as a
 * blocked-image notice so editors cannot embed tracking pixels or arbitrary hosts.
 */
const ALLOWED_IMAGE_SOURCES: Array<{ host: string; pathPrefix?: string; suffix?: boolean }> = [
  { host: 's3-ap-south-1.amazonaws.com', pathPrefix: '/ind-cdn.freshdesk.com/' },
  { host: '.freshdesk.com', suffix: true },
  { host: '.freshdeskusercontent.com', suffix: true },
];

export const UPLOAD_ARTICLE_PATH = `${HELP_ARTICLES_BASE_PATH}/upload`;

/** Runs the normal help-article search for a question. */
export function searchHref(query: string): string {
  return `${HELP_ARTICLES_BASE_PATH}?${new URLSearchParams({ q: query }).toString()}`;
}

export function articleHref(articleId: string): string {
  return `${HELP_ARTICLES_BASE_PATH}/${encodeURIComponent(articleId)}`;
}

export function editArticleHref(articleId: string): string {
  return `${HELP_ARTICLES_BASE_PATH}/manage/${encodeURIComponent(articleId)}`;
}

function parseAbsolute(url: string): URL | null {
  if (!/^[a-z][a-z0-9+.-]*:/i.test(url)) return null;
  try {
    return new URL(url);
  } catch {
    return null;
  }
}

/** Freshdesk article id referenced by a Freshdesk or Obsidian-style relative link. */
export function extractArticleIdFromHref(href: string): string | null {
  const abs = parseAbsolute(href);
  if (abs) {
    if (abs.hostname.toLowerCase() !== FRESHDESK_HOST) return null;
    const m = abs.pathname.match(/\/solutions\/articles\/(\d+)/);
    return m ? m[1] : null;
  }
  // Relative vault link such as "../Lead/Managing Your Leads-1060000096765.md"
  let decoded = href;
  try {
    decoded = decodeURIComponent(href);
  } catch {
    /* keep raw */
  }
  const m = decoded.split('#')[0].match(/-(\d+)\.md$/i);
  return m ? m[1] : null;
}

export function isVideoUrl(url: URL): boolean {
  const host = url.hostname.toLowerCase();
  return /(^|\.)youtube\.com$|(^|\.)youtu\.be$|(^|\.)vimeo\.com$|(^|\.)loom\.com$/.test(host);
}

/** Convert a YouTube embed URL into a normal watch URL (opens properly in a new tab). */
function normalizeVideoHref(url: URL): string {
  const embed = url.pathname.match(/^\/embed\/([A-Za-z0-9_-]{6,})/);
  if (/(^|\.)youtube\.com$/.test(url.hostname) && embed) {
    const watch = new URL('https://www.youtube.com/watch');
    watch.searchParams.set('v', embed[1]);
    const list = url.searchParams.get('list');
    if (list) watch.searchParams.set('list', list);
    return watch.toString();
  }
  return url.toString();
}

export interface VideoEmbed {
  provider: 'youtube' | 'vimeo' | 'loom';
  /** Player URL for the iframe. Always rebuilt from the parsed id, never the raw href. */
  embedUrl: string;
  /** Normal page URL, for the "open in a new tab" fallback link. */
  watchUrl: string;
}

const VIDEO_ID = /^[A-Za-z0-9_-]{6,64}$/;

/**
 * Embeddable player for a YouTube, Vimeo or Loom page URL, or null for anything
 * else. Only the video id (and a YouTube playlist id) is carried over, so an
 * article cannot point the iframe at an arbitrary page.
 */
export function videoEmbedFor(rawUrl: string | null | undefined): VideoEmbed | null {
  const abs = parseAbsolute((rawUrl ?? '').trim());
  if (!abs || (abs.protocol !== 'https:' && abs.protocol !== 'http:')) return null;
  const host = abs.hostname.toLowerCase().replace(/^(www|m)\./, '');
  const path = abs.pathname;

  if (host === 'youtube.com' || host === 'youtube-nocookie.com' || host === 'youtu.be') {
    const id =
      host === 'youtu.be'
        ? path.slice(1).split('/')[0]
        : path === '/watch'
          ? abs.searchParams.get('v') ?? ''
          : (path.match(/^\/(?:embed|shorts|live)\/([^/]+)/) ?? [])[1] ?? '';
    if (!VIDEO_ID.test(id)) return null;
    const list = abs.searchParams.get('list');
    const embed = new URL(`https://www.youtube-nocookie.com/embed/${id}`);
    const watch = new URL('https://www.youtube.com/watch');
    watch.searchParams.set('v', id);
    if (list && VIDEO_ID.test(list)) {
      embed.searchParams.set('list', list);
      watch.searchParams.set('list', list);
    }
    embed.searchParams.set('rel', '0');
    return { provider: 'youtube', embedUrl: embed.toString(), watchUrl: watch.toString() };
  }
  if (host === 'vimeo.com' || host === 'player.vimeo.com') {
    const id = (path.match(/^\/(?:video\/)?(\d{5,12})(?:\/|$)/) ?? [])[1];
    if (!id) return null;
    return { provider: 'vimeo', embedUrl: `https://player.vimeo.com/video/${id}`, watchUrl: `https://vimeo.com/${id}` };
  }
  if (host === 'loom.com') {
    const id = (path.match(/^\/(?:share|embed)\/([A-Za-z0-9]{10,64})(?:\/|$)/) ?? [])[1];
    if (!id) return null;
    return { provider: 'loom', embedUrl: `https://www.loom.com/embed/${id}`, watchUrl: `https://www.loom.com/share/${id}` };
  }
  return null;
}

export type ResolvedLink =
  | { kind: 'internal'; href: string; articleId: string }
  | { kind: 'external'; href: string; video: boolean }
  | { kind: 'anchor'; href: string }
  | { kind: 'unresolved'; href: null; reason: string }
  | { kind: 'blocked'; href: null; reason: string };

export function resolveLink(rawHref: string | undefined | null, knownArticleIds: ReadonlySet<string>): ResolvedLink {
  const href = (rawHref ?? '').trim();
  if (!href) return { kind: 'unresolved', href: null, reason: 'Empty link' };
  if (/[\u0000-\u001f\u007f]/.test(href)) return { kind: 'blocked', href: null, reason: 'Control characters in link' };
  if (href.startsWith('#')) return { kind: 'anchor', href };

  const articleId = extractArticleIdFromHref(href);
  if (articleId && knownArticleIds.has(articleId)) {
    return { kind: 'internal', href: articleHref(articleId), articleId };
  }

  const abs = parseAbsolute(href);
  if (abs) {
    if (!SAFE_LINK_PROTOCOLS.has(abs.protocol)) {
      return { kind: 'blocked', href: null, reason: `Unsupported link protocol ${abs.protocol}` };
    }
    const video = isVideoUrl(abs);
    return { kind: 'external', href: video ? normalizeVideoHref(abs) : abs.toString(), video };
  }
  if (href.startsWith('//')) return { kind: 'blocked', href: null, reason: 'Protocol-relative links are not allowed' };
  return { kind: 'unresolved', href: null, reason: `Link target not found: ${href}` };
}

export function isAllowedRemoteImage(url: URL): boolean {
  if (url.protocol !== 'https:') return false;
  const host = url.hostname.toLowerCase();
  return ALLOWED_IMAGE_SOURCES.some((rule) => {
    const hostOk = rule.suffix ? host.endsWith(rule.host) : host === rule.host;
    return hostOk && (!rule.pathPrefix || url.pathname.startsWith(rule.pathPrefix));
  });
}

/**
 * URL transform for react-markdown: keeps safe protocols, anchors and relative
 * references (resolved later by the link/image components); drops everything else.
 */
export function safeUrlTransform(url: string): string {
  const value = url.trim();
  if (!value || /[\u0000-\u001f\u007f]/.test(value)) return '';
  const abs = parseAbsolute(value);
  if (abs) return SAFE_LINK_PROTOCOLS.has(abs.protocol) ? value : '';
  if (value.startsWith('//')) return '';
  return value;
}
