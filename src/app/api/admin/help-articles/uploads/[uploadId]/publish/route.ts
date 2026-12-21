import { logHelpArticleEvent } from '@/backend/help-articles/audit-log';
import { getHelpCorpus, type HelpCorpus } from '@/backend/help-articles/content-repository';
import { kbPublishUpload } from '@/backend/help-articles/kb-service';
import { readJsonBody } from '@/backend/help-articles/request-guards';
import { NO_STORE, guardUpload, uploadError, uploadServiceError } from '@/backend/help-articles/upload-guards';
import { slugify } from '@/shared/help-articles/slug';
import { folderNameProblem, normalizeUploadTitle, titleKey, uploadTitleProblem } from '@/shared/help-articles/upload';

type Destination = { folder: string[]; category: string; parentCategory: string; createFolder: boolean };

/** The path always comes from the content scan; only the name of a new folder comes from the request. */
function resolveDestination(corpus: HelpCorpus, folderKey: unknown, newFolder: unknown): Destination | Response {
  const pathOf = (repoPath: string) => repoPath.slice(corpus.contentRoot.length + 1).split('/').slice(0, -1);
  if (newFolder === undefined) {
    const folder = typeof folderKey === 'string' ? corpus.folders.get(folderKey) : undefined;
    if (!folder) return uploadError(400, 'INVALID_FOLDER', 'Choose an existing folder for the article.');
    return { folder: pathOf(folder.articles[0].repoPath), category: folder.name, parentCategory: folder.group.name, createFolder: false };
  }
  const input = (typeof newFolder === 'object' && newFolder !== null ? newFolder : {}) as { groupKey?: unknown; name?: unknown };
  const group = corpus.categories.find((g) => g.key === input.groupKey);
  if (!group) return uploadError(400, 'INVALID_FOLDER', 'Choose where to create the new folder.');
  const name = normalizeUploadTitle(typeof input.name === 'string' ? input.name : '');
  const problem = folderNameProblem(name);
  if (problem) return uploadError(400, 'INVALID_FOLDER_NAME', problem);
  const existing = group.folders.find((f) => titleKey(f.name) === titleKey(name) || f.key === `${group.key}/${slugify(name)}`);
  if (existing) return uploadError(409, 'FOLDER_EXISTS', `The folder “${existing.name}” already exists. Choose it from the list.`);
  return { folder: [pathOf(group.folders[0].articles[0].repoPath)[0], name], category: name, parentCategory: group.name, createFolder: true };
}

/**
 * POST /api/admin/help-articles/uploads/<id>/publish
 *   { "title", "folderKey" }  or  { "title", "newFolder": { "groupKey", "name" } }
 * Starts publishing (202); poll the upload for progress.
 */
export async function POST(request: Request, ctx: { params: Promise<{ uploadId: string }> }) {
  const { uploadId } = await ctx.params;
  const guard = await guardUpload(request, { id: uploadId });
  if (!guard.ok) return guard.response;
  const body = await readJsonBody(request, 4096);
  if (!body.ok) return body.response;
  const input = (typeof body.value === 'object' && body.value !== null ? body.value : {}) as { title?: unknown; folderKey?: unknown; newFolder?: unknown };

  const title = normalizeUploadTitle(typeof input.title === 'string' ? input.title : '');
  const titleProblem = uploadTitleProblem(title);
  if (titleProblem) return uploadError(400, 'INVALID_TITLE', titleProblem);

  const destination = resolveDestination(await getHelpCorpus(), input.folderKey, input.newFolder);
  if (destination instanceof Response) return destination;

  try {
    const upload = await kbPublishUpload(uploadId, { title, ...destination });
    logHelpArticleEvent({ event: 'upload_publish_started', actorId: guard.actor.id, actorEmail: guard.actor.email, uploadId, articleId: upload.articleId });
    return Response.json(upload, { status: 202, headers: NO_STORE });
  } catch (error) {
    return uploadServiceError(error);
  }
}
