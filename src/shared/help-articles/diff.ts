// Line diff (LCS after common prefix/suffix trimming). Small articles only.

export interface DiffLine {
  type: 'context' | 'add' | 'remove';
  text: string;
  oldNumber: number | null;
  newNumber: number | null;
}

export interface DiffHunk {
  lines: DiffLine[];
}

export interface DiffResult {
  lines: DiffLine[];
  added: number;
  removed: number;
}

const MAX_LCS_CELLS = 6_000_000;

export function splitLines(text: string): string[] {
  if (text === '') return [];
  const lines = text.split('\n');
  if (lines[lines.length - 1] === '') lines.pop();
  return lines;
}

export function diffLines(before: string, after: string): DiffResult {
  const a = splitLines(before.replace(/\r\n/g, '\n'));
  const b = splitLines(after.replace(/\r\n/g, '\n'));

  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start++;
  let endA = a.length;
  let endB = b.length;
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
    endA--;
    endB--;
  }

  const lines: DiffLine[] = [];
  for (let i = 0; i < start; i++) lines.push({ type: 'context', text: a[i], oldNumber: i + 1, newNumber: i + 1 });

  const midA = a.slice(start, endA);
  const midB = b.slice(start, endB);
  const n = midA.length;
  const m = midB.length;

  if (n * m > MAX_LCS_CELLS) {
    midA.forEach((text, i) => lines.push({ type: 'remove', text, oldNumber: start + i + 1, newNumber: null }));
    midB.forEach((text, j) => lines.push({ type: 'add', text, oldNumber: null, newNumber: start + j + 1 }));
  } else {
    // dp[i][j] = LCS length of midA[i:] and midB[j:]
    const dp = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
    for (let i = n - 1; i >= 0; i--) {
      for (let j = m - 1; j >= 0; j--) {
        dp[i][j] = midA[i] === midB[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
      }
    }
    let i = 0;
    let j = 0;
    while (i < n || j < m) {
      if (i < n && j < m && midA[i] === midB[j]) {
        lines.push({ type: 'context', text: midA[i], oldNumber: start + i + 1, newNumber: start + j + 1 });
        i++;
        j++;
      } else if (i < n && (j === m || dp[i + 1][j] >= dp[i][j + 1])) {
        // Prefer removals first so a replaced line reads "- old / + new".
        lines.push({ type: 'remove', text: midA[i], oldNumber: start + i + 1, newNumber: null });
        i++;
      } else {
        lines.push({ type: 'add', text: midB[j], oldNumber: null, newNumber: start + j + 1 });
        j++;
      }
    }
  }

  for (let k = 0; k < a.length - endA; k++) {
    lines.push({ type: 'context', text: a[endA + k], oldNumber: endA + k + 1, newNumber: endB + k + 1 });
  }

  return {
    lines,
    added: lines.filter((l) => l.type === 'add').length,
    removed: lines.filter((l) => l.type === 'remove').length,
  };
}

/** Group changed lines into hunks with `context` unchanged lines around them. */
export function toHunks(lines: DiffLine[], context = 3): DiffHunk[] {
  const keep = new Array<boolean>(lines.length).fill(false);
  lines.forEach((line, idx) => {
    if (line.type === 'context') return;
    for (let k = Math.max(0, idx - context); k <= Math.min(lines.length - 1, idx + context); k++) keep[k] = true;
  });
  const hunks: DiffHunk[] = [];
  let current: DiffLine[] | null = null;
  lines.forEach((line, idx) => {
    if (keep[idx]) {
      if (!current) {
        current = [];
        hunks.push({ lines: current });
      }
      current.push(line);
    } else {
      current = null;
    }
  });
  return hunks;
}
