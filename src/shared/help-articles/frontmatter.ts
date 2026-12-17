// String-level frontmatter handling. YAML parsing happens server-side only.

const FRONTMATTER_RE = /^---\r?\n[\s\S]*?\r?\n---(?:\r?\n|$)/;

export interface SplitMarkdown {
  /** The exact frontmatter block including both `---` fences and trailing newline, or ''. */
  frontmatterBlock: string;
  body: string;
}

export function splitFrontmatter(markdown: string): SplitMarkdown {
  const match = markdown.match(FRONTMATTER_RE);
  if (!match) return { frontmatterBlock: '', body: markdown };
  return { frontmatterBlock: match[0], body: markdown.slice(match[0].length) };
}

export function joinFrontmatter(frontmatterBlock: string, body: string): string {
  return frontmatterBlock + body;
}
