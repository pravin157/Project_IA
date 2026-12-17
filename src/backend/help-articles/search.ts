import 'server-only';
import type { ArticleSummary, SearchResult, SnippetPart } from '@/types/help-articles';

/**
 * Length-preserving fold (case + diacritics + curly quotes) so match positions
 * in the folded string are valid in the original text for highlighting.
 */
export function fold(text: string): string {
  let out = '';
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    const code = ch.charCodeAt(0);
    if (code < 128) {
      out += ch.toLowerCase();
      continue;
    }
    if (ch === '’' || ch === '‘') {
      out += "'";
      continue;
    }
    if (ch === '“' || ch === '”') {
      out += '"';
      continue;
    }
    if (/\s/.test(ch)) {
      out += ' ';
      continue;
    }
    const base = ch.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
    out += base.length === 1 ? base : ch.toLowerCase().length === 1 ? ch.toLowerCase() : ch;
  }
  return out;
}

export function tokenizeQuery(query: string): string[] {
  const tokens = fold(query.normalize('NFC'))
    .replace(/[^\p{L}\p{N}'&+.\-/#]+/gu, ' ')
    .split(' ')
    .map((t) => t.replace(/^[.'\-/]+|[.'\-/]+$/g, ''))
    .filter((t) => t.length > 0)
    .slice(0, 10)
    .map((t) => t.slice(0, 60));
  return Array.from(new Set(tokens));
}

export interface SearchDocument {
  summary: ArticleSummary;
  title: string;
  headings: string;
  folder: string;
  bodyOriginal: string;
  body: string;
}

export function createSearchDocument(summary: ArticleSummary, headings: string[], plainText: string): SearchDocument {
  const bodyOriginal = plainText.replace(/\s+/g, ' ').trim();
  return {
    summary,
    title: fold(summary.title.replace(/\s+/g, ' ')),
    headings: fold(headings.join(' \n ')),
    folder: fold(`${summary.group.name} ${summary.folder.name} ${summary.tags.join(' ')}`),
    bodyOriginal,
    body: fold(bodyOriginal),
  };
}

function countOccurrences(haystack: string, needle: string, cap: number): number {
  let count = 0;
  let idx = haystack.indexOf(needle);
  while (idx !== -1 && count < cap) {
    count++;
    idx = haystack.indexOf(needle, idx + needle.length);
  }
  return count;
}

const SNIPPET_BEFORE = 70;
const SNIPPET_LENGTH = 220;

export function buildSnippet(original: string, folded: string, tokens: string[], phrase: string): SnippetPart[] {
  if (!original) return [];
  let anchor = phrase ? folded.indexOf(phrase) : -1;
  if (anchor === -1) {
    for (const t of tokens) {
      const i = folded.indexOf(t);
      if (i !== -1 && (anchor === -1 || i < anchor)) anchor = i;
    }
  }
  let start = anchor === -1 ? 0 : Math.max(0, anchor - SNIPPET_BEFORE);
  if (start > 0) {
    const space = original.indexOf(' ', start);
    if (space !== -1 && space < start + 20) start = space + 1;
  }
  let end = Math.min(original.length, start + SNIPPET_LENGTH);
  if (end < original.length) {
    const space = original.lastIndexOf(' ', end);
    if (space > start + 40) end = space;
  }

  const windowFolded = folded.slice(start, end);
  const ranges: Array<[number, number]> = [];
  for (const t of tokens) {
    let i = windowFolded.indexOf(t);
    while (i !== -1) {
      ranges.push([i, i + t.length]);
      i = windowFolded.indexOf(t, i + t.length);
    }
  }
  ranges.sort((x, y) => x[0] - y[0]);
  const merged: Array<[number, number]> = [];
  for (const r of ranges) {
    const last = merged[merged.length - 1];
    if (last && r[0] <= last[1]) last[1] = Math.max(last[1], r[1]);
    else merged.push([r[0], r[1]]);
  }

  const text = original.slice(start, end);
  const parts: SnippetPart[] = [];
  if (start > 0) parts.push({ text: '…', match: false });
  let cursor = 0;
  for (const [s, e] of merged) {
    if (s > cursor) parts.push({ text: text.slice(cursor, s), match: false });
    parts.push({ text: text.slice(s, e), match: true });
    cursor = e;
  }
  if (cursor < text.length) parts.push({ text: text.slice(cursor), match: false });
  if (end < original.length) parts.push({ text: '…', match: false });
  return parts;
}

export interface SearchOptions {
  folderKey?: string | null;
  groupKey?: string | null;
  limit?: number;
}

export function searchDocuments(docs: SearchDocument[], query: string, options: SearchOptions = {}): { total: number; results: SearchResult[] } {
  const tokens = tokenizeQuery(query);
  if (tokens.length === 0) return { total: 0, results: [] };
  const phrase = tokens.join(' ');

  const scored: SearchResult[] = [];
  for (const doc of docs) {
    if (options.folderKey && doc.summary.folder.key !== options.folderKey) continue;
    if (options.groupKey && doc.summary.group.key !== options.groupKey) continue;

    const fields = [doc.title, doc.headings, doc.folder, doc.body];
    if (!tokens.every((t) => fields.some((f) => f.includes(t)))) continue;

    let score = 0;
    const matchedIn = new Set<SearchResult['matchedIn'][number]>();
    if (doc.title === phrase) score += 1000;
    else if (doc.title.startsWith(phrase)) score += 300;
    else if (doc.title.includes(phrase)) score += 200;
    for (const t of tokens) {
      if (doc.title.includes(t)) {
        score += 40;
        matchedIn.add('title');
      }
      if (doc.headings.includes(t)) {
        score += 10;
        matchedIn.add('heading');
      }
      if (doc.folder.includes(t)) {
        score += 10;
        matchedIn.add('folder');
      }
      const bodyHits = countOccurrences(doc.body, t, 5);
      if (bodyHits) {
        score += bodyHits * 2;
        matchedIn.add('body');
      }
    }
    if (tokens.length > 1) {
      if (doc.headings.includes(phrase)) score += 60;
      if (doc.folder.includes(phrase)) score += 40;
      if (doc.body.includes(phrase)) score += 30;
    }

    scored.push({
      article: doc.summary,
      score,
      snippet: buildSnippet(doc.bodyOriginal, doc.body, tokens, phrase),
      matchedIn: Array.from(matchedIn),
    });
  }

  scored.sort((a, b) => b.score - a.score || a.article.title.localeCompare(b.article.title, 'en', { numeric: true }));
  return { total: scored.length, results: scored.slice(0, options.limit ?? 100) };
}
