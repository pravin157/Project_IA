import path from 'node:path';
import { buildCorpus, readContentDirectory } from '@/backend/help-articles/content-repository';

export async function loadCorpusFrom(relativeRoot: string, contentRoot = relativeRoot) {
  const abs = path.resolve(__dirname, '../../..', relativeRoot);
  const { files, assets, issues } = await readContentDirectory(abs);
  return buildCorpus(files, assets, contentRoot, issues);
}
