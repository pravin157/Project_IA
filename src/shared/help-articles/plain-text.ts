// Fast, approximate Markdown → text conversion used only for the search index.
// Full CommonMark/GFM parsing of the whole corpus costs several seconds, so the
// index uses this; anchors and rendering always use the real parser.

export interface QuickOutline {
  headings: string[];
  plainText: string;
}

function stripInline(line: string): string {
  return line
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/!\[\[[^\]]*\]\]/g, ' ')
    .replace(/\[\[([^\]|]*\|)?([^\]]*)\]\]/g, '$2')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/<(https?:[^>\s]+)>/g, '$1')
    .replace(/<\/?[A-Za-z][^>]*>/g, ' ')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/\*\*|__/g, '')
    .replace(/(^|[^\p{L}\p{N}\\])[*_](?=\S)/gu, '$1')
    .replace(/(\S)[*_](?=[^\p{L}\p{N}]|$)/gu, '$1')
    .replace(/\\([\\`*_{}[\]()#+\-.!|>~])/g, '$1')
    .replace(/\|/g, ' ');
}

export function quickOutline(body: string): QuickOutline {
  const headings: string[] = [];
  const out: string[] = [];
  let inFence = false;
  for (const raw of body.split(/\r?\n/)) {
    if (/^\s*(```|~~~)/.test(raw)) {
      inFence = !inFence;
      continue;
    }
    if (inFence) {
      out.push(raw);
      continue;
    }
    if (/^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/.test(raw)) continue; // table separator / hr
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(raw)) continue; // horizontal rule
    const heading = raw.match(/^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$/);
    let line = heading ? heading[1] : raw.replace(/^\s*(>\s*)+/, '').replace(/^\s*([*+-]|\d+[.)])\s+/, '');
    if (!heading) {
      line = line.replace(/^\[!(note|tip|important|warning|caution)\]\s*/i, ''); // callout marker
      if (/^<?https?:\/\/\S+>?$/.test(line.trim())) continue; // standalone URL (e.g. embedded video)
    }
    line = stripInline(line).replace(/\s+/g, ' ').trim();
    if (!line) continue;
    if (heading) headings.push(line);
    out.push(line);
  }
  return { headings, plainText: out.join('\n') };
}
