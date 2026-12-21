import fs from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

const ROOT = 'storage/test-corpus-cache';
const folder = path.resolve(ROOT, 'Guides', 'Basics');

function write(id: string, title: string) {
  fs.mkdirSync(folder, { recursive: true });
  fs.writeFileSync(path.join(folder, `${title}-${id}.md`), `---\ntitle: "${title}"\narticle_id: "${id}"\n---\n\nSome text.\n`);
}

beforeEach(() => {
  vi.stubEnv('HELP_ARTICLES_CONTENT_ROOT', ROOT);
  write('1001', 'First');
});
afterEach(async () => {
  (await import('@/backend/help-articles/content-repository')).invalidateHelpCorpus();
  vi.unstubAllEnvs();
  fs.rmSync(path.resolve(ROOT), { recursive: true, force: true });
});

// A production build gives pages and route handlers separate copies of the module.
it('an invalidation in one copy of the module reaches the other', async () => {
  const page = await import('@/backend/help-articles/content-repository');
  page.invalidateHelpCorpus();
  expect((await page.getHelpCorpus()).articles.size).toBe(1);
  write('manual_0123456789ab', 'Second');
  expect((await page.getHelpCorpus()).articles.size).toBe(1);

  vi.resetModules();
  const route = await import('@/backend/help-articles/content-repository');
  expect(route).not.toBe(page);
  route.invalidateHelpCorpus();

  expect((await page.getHelpCorpus()).articles.has('manual_0123456789ab')).toBe(true);
});

// In development the folder is re-read only when a file changed, not on every page load.
it('development mode keeps the corpus until a file changes', async () => {
  vi.stubEnv('NODE_ENV', 'development');
  vi.useFakeTimers({ toFake: ['Date'] });
  try {
    const repo = await import('@/backend/help-articles/content-repository');
    repo.invalidateHelpCorpus();
    const first = await repo.getHelpCorpus();
    expect(first.articles.size).toBe(1);

    vi.setSystemTime(Date.now() + 5000);
    expect(await repo.getHelpCorpus()).toBe(first); // nothing changed: same object, nothing re-read

    write('1002', 'Added');
    expect(await repo.getHelpCorpus()).toBe(first); // checked at most once a second
    vi.setSystemTime(Date.now() + 1500);
    const second = await repo.getHelpCorpus();
    expect(second.articles.has('1002')).toBe(true);

    fs.writeFileSync(path.join(folder, 'First-1001.md'), '---\ntitle: "First, edited"\narticle_id: "1001"\n---\n\nOther text.\n');
    vi.setSystemTime(Date.now() + 1500);
    expect((await repo.getHelpCorpus()).articles.get('1001')?.title).toBe('First, edited');
  } finally {
    vi.useRealTimers();
  }
});
