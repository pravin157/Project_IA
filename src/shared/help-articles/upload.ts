// Upload limits shared by the form and the server routes. The KB service
// enforces the same limits and also checks the file contents.

export const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;
export const UPLOAD_ACCEPT = '.pdf,.docx,.csv,.xlsx,.xlsm';
export const UPLOAD_TITLE_MIN = 3;
export const UPLOAD_TITLE_MAX = 200;
export const FOLDER_NAME_MIN = 2;
export const FOLDER_NAME_MAX = 80;
/** IDs of articles uploaded in the portal (Freshdesk articles have numeric IDs). */
export const UPLOADED_ARTICLE_ID_RE = /^manual_[0-9a-f]{12}$/;

/** Reason the file cannot be uploaded, or null when it looks fine. */
export function uploadFileProblem(name: string, size: number): { code: string; message: string } | null {
  if (!/\.(pdf|docx|csv|xlsx|xlsm)$/i.test(name)) {
    const old = /\.(doc|xls)$/i.exec(name)?.[1].toLowerCase();
    const message = old
      ? `Old .${old} files are not supported. Save the file as .${old}x and upload it again.`
      : 'Only PDF, DOCX, CSV and Excel (.xlsx) files can be uploaded.';
    return { code: 'UNSUPPORTED_TYPE', message };
  }
  if (size === 0) return { code: 'EMPTY_FILE', message: 'The file is empty.' };
  if (size > MAX_UPLOAD_BYTES) {
    return { code: 'TOO_LARGE', message: `The file is larger than ${MAX_UPLOAD_BYTES / 1024 / 1024} MB.` };
  }
  return null;
}

export function normalizeUploadTitle(title: string): string {
  return title.replace(/\s+/g, ' ').trim();
}

export function uploadTitleProblem(title: string): string | null {
  const value = normalizeUploadTitle(title);
  return value.length < UPLOAD_TITLE_MIN || value.length > UPLOAD_TITLE_MAX || !/[\p{L}\p{N}]/u.test(value)
    ? `Enter a title of ${UPLOAD_TITLE_MIN} to ${UPLOAD_TITLE_MAX} characters.`
    : null;
}

export function folderNameProblem(name: string): string | null {
  const value = normalizeUploadTitle(name);
  if (value.length < FOLDER_NAME_MIN || value.length > FOLDER_NAME_MAX || !/[\p{L}\p{N}]/u.test(value)) {
    return `Enter a folder name of ${FOLDER_NAME_MIN} to ${FOLDER_NAME_MAX} characters.`;
  }
  return value.startsWith('.') || value.toLowerCase() === 'images' ? 'This folder name cannot be used. Choose another name.' : null;
}

/** Case- and punctuation-insensitive title comparison. */
export function titleKey(title: string): string {
  return title.toLowerCase().replace(/[^\p{L}\p{N}_]+/gu, ' ').trim();
}
