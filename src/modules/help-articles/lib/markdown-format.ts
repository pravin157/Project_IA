// Pure Markdown formatting operations for the editor toolbar.

export type FormatAction = 'h2' | 'h3' | 'bold' | 'italic' | 'ul' | 'ol' | 'link' | 'image' | 'tip' | 'video';

export interface TextEdit {
  /** Range of the original text to replace. */
  from: number;
  to: number;
  insert: string;
  /** Selection after the edit, in the new text. */
  selectionStart: number;
  selectionEnd: number;
}

function wrap(value: string, start: number, end: number, marker: string, placeholder: string): TextEdit {
  const selected = value.slice(start, end);
  if (selected.startsWith(marker) && selected.endsWith(marker) && selected.length >= marker.length * 2) {
    const inner = selected.slice(marker.length, selected.length - marker.length);
    return { from: start, to: end, insert: inner, selectionStart: start, selectionEnd: start + inner.length };
  }
  const text = selected || placeholder;
  return {
    from: start,
    to: end,
    insert: `${marker}${text}${marker}`,
    selectionStart: start + marker.length,
    selectionEnd: start + marker.length + text.length,
  };
}

function lineRange(value: string, start: number, end: number): [number, number] {
  const lineStart = value.lastIndexOf('\n', start - 1) + 1;
  let lineEnd = value.indexOf('\n', end > start && value[end - 1] === '\n' ? end - 1 : end);
  if (lineEnd === -1) lineEnd = value.length;
  return [lineStart, lineEnd];
}

/**
 * @param existing  Any prefix of this kind (removed before applying the new one).
 * @param same      The exact prefix being applied; if every line already has it, it is toggled off.
 */
function prefixLines(value: string, start: number, end: number, makePrefix: (index: number) => string, existing: RegExp, same: RegExp = existing): TextEdit {
  const [from, to] = lineRange(value, start, end);
  const lines = value.slice(from, to).split('\n');
  const allHave = lines.every((l) => same.test(l) || l.trim() === '');
  const next = lines.map((line, i) => {
    if (line.trim() === '' && lines.length > 1) return line;
    const stripped = line.replace(existing, '');
    return allHave ? stripped : `${makePrefix(i)}${stripped}`;
  });
  const insert = next.join('\n');
  return { from, to, insert, selectionStart: from, selectionEnd: from + insert.length };
}

export function formatMarkdown(value: string, selectionStart: number, selectionEnd: number, action: FormatAction): TextEdit {
  const start = Math.min(selectionStart, selectionEnd);
  const end = Math.max(selectionStart, selectionEnd);
  switch (action) {
    case 'bold':
      return wrap(value, start, end, '**', 'bold text');
    case 'italic':
      return wrap(value, start, end, '*', 'italic text');
    case 'h2':
      return prefixLines(value, start, end, () => '## ', /^#{1,6}\s+/, /^##\s+/);
    case 'h3':
      return prefixLines(value, start, end, () => '### ', /^#{1,6}\s+/, /^###\s+/);
    case 'ul':
      return prefixLines(value, start, end, () => '- ', /^\s*[-*+]\s+/);
    case 'ol':
      return prefixLines(value, start, end, (i) => `${i + 1}. `, /^\s*\d+[.)]\s+/);
    case 'link': {
      const text = value.slice(start, end) || 'link text';
      const insert = `[${text}](https://)`;
      const urlStart = start + text.length + 3;
      return { from: start, to: end, insert, selectionStart: urlStart, selectionEnd: urlStart + 'https://'.length };
    }
    case 'image': {
      const alt = value.slice(start, end) || 'Describe the screenshot';
      const insert = `![${alt}](https://)`;
      const urlStart = start + alt.length + 4;
      return { from: start, to: end, insert, selectionStart: urlStart, selectionEnd: urlStart + 'https://'.length };
    }
    case 'tip': {
      // Yellow callout box (GitHub/Obsidian alert syntax). Selected lines become its body.
      const [from, to] = lineRange(value, start, end);
      const selected = value.slice(from, to);
      const text = selected.trim() ? selected : '**Tip:** Write the tip here.';
      const body = text.split('\n').map((l) => (l.trim() ? `> ${l.replace(/^>\s?/, '')}` : '>')).join('\n');
      const before = from > 0 && value[from - 1] === '\n' && (from < 2 || value[from - 2] !== '\n') ? '\n' : '';
      const insert = `${before}> [!TIP]\n${body}`;
      return { from, to, insert, selectionStart: from + insert.length, selectionEnd: from + insert.length };
    }
    case 'video': {
      // A YouTube/Vimeo/Loom link alone on its own line is shown as an embedded player.
      const placeholder = 'https://www.youtube.com/watch?v=VIDEO_ID';
      const [from, to] = lineRange(value, start, end);
      const lineText = value.slice(from, to);
      const prefix = lineText.trim() ? `${lineText}\n\n` : '';
      const insert = `${prefix}${placeholder}`;
      const urlStart = from + prefix.length;
      return { from, to, insert, selectionStart: urlStart, selectionEnd: urlStart + placeholder.length };
    }
  }
}

export function applyTextEdit(value: string, edit: TextEdit): string {
  return value.slice(0, edit.from) + edit.insert + value.slice(edit.to);
}
