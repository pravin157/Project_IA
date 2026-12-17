import 'server-only';
import type { SemanticResult } from '@/types/help-articles';
import { KB_IMAGE_KEY_RE, KbServiceError, kbSearch } from './kb-service';
import { toSummary, type HelpCorpus } from './content-repository';

export const KB_IMAGE_ROUTE = '/api/admin/help-articles/kb-images';

export type SemanticOutcome =
  | { ok: true; results: SemanticResult[]; tookMs: number }
  | { ok: false; reason: string };

/**
 * Meaning-based search through the local pgvector service, joined with the
 * article list the site serves. Hits for articles the site does not know (for
 * example during a sync) are dropped so every link works.
 */
export async function semanticSearch(
  corpus: HelpCorpus,
  query: string,
  scope: { folderKey?: string | null; groupKey?: string | null } = {}
): Promise<SemanticOutcome> {
  const folder = scope.folderKey ? corpus.folders.get(scope.folderKey) ?? null : null;
  try {
    const response = await kbSearch(query, {
      // A folder maps to one KB category; a group is filtered here from a wider result set.
      topK: folder ? 10 : scope.groupKey ? 20 : 10,
      category: folder ? folder.name : null,
    });
    const results: SemanticResult[] = [];
    for (const hit of response.results) {
      const parsed = corpus.articles.get(hit.articleId);
      if (!parsed) continue;
      if (scope.groupKey && !folder && parsed.group.key !== scope.groupKey) continue;
      if (folder && parsed.folder.key !== folder.key) continue;
      results.push({
        article: toSummary(parsed),
        // The first heading is the article title, which the result already shows.
        section: hit.section.slice(1),
        snippet: hit.snippet,
        score: hit.score,
        images: hit.images
          .map((im) => im.key.replace(/^images\//, ''))
          .filter((key) => KB_IMAGE_KEY_RE.test(key))
          .slice(0, 3)
          .map((key) => ({ src: `${KB_IMAGE_ROUTE}/${key}`, alt: `Screenshot from ${parsed.title}` })),
      });
      if (results.length >= 10) break;
    }
    return { ok: true, results, tookMs: response.tookMs };
  } catch (error) {
    if (error instanceof KbServiceError) return { ok: false, reason: error.message };
    return { ok: false, reason: 'Smart search failed.' };
  }
}
