#!/usr/bin/env node
/**
 * Deterministic import of approved help articles from the local Obsidian vault
 * into the Git-tracked content root.
 *
 * Usage:
 *   node scripts/import-help-articles.mjs [--source "vault/Help Articles"] [--dest content/help-articles] [--check]
 *
 * - Copies only `.md` files (no `.obsidian/`, hidden files, caches or attachments).
 * - Never modifies or deletes anything in the source vault.
 * - Normalizes line endings to LF so the files match what Git stores and what the
 *   GitHub API returns to the editor.
 * - Requires YAML frontmatter with a unique `article_id`; files without one are
 *   reported and skipped instead of being given an invented ID.
 * - Refuses symlinks and paths that would escape the destination root.
 * - `--check` reports what would change without writing.
 *
 * Exit code is non-zero when any file is skipped or invalid, so the import can be
 * used as a CI gate.
 */
import fs from "node:fs";
import path from "node:path";

const args = process.argv.slice(2);
const getArg = (name, fallback) => {
  const i = args.indexOf(name);
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback;
};
const projectRoot = process.cwd();
const source = path.resolve(projectRoot, getArg("--source", "vault/Help Articles"));
const dest = path.resolve(projectRoot, getArg("--dest", "content/help-articles"));
const checkOnly = args.includes("--check");

if (!fs.existsSync(source)) {
  console.error(`Source not found: ${source}`);
  process.exit(2);
}
if (!dest.startsWith(projectRoot + path.sep)) {
  console.error("Destination must be inside the project.");
  process.exit(2);
}

const issues = [];
const skipped = [];
const files = [];

function walk(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    const rel = path.relative(source, full);
    if (entry.name.startsWith(".")) {
      skipped.push(`${rel} (hidden)`);
      continue;
    }
    if (entry.isSymbolicLink()) {
      issues.push(`${rel}: symbolic links are not allowed`);
      continue;
    }
    if (entry.isDirectory()) {
      walk(full);
      continue;
    }
    if (!entry.name.toLowerCase().endsWith(".md")) {
      skipped.push(`${rel} (not Markdown)`);
      continue;
    }
    files.push(full);
  }
}
walk(source);
files.sort();

const ids = new Map();
let written = 0;
let unchanged = 0;

for (const file of files) {
  const rel = path.relative(source, file);
  const segments = rel.split(path.sep);
  if (segments.length < 3) {
    issues.push(`${rel}: expected <group>/<folder>/<article>.md`);
    continue;
  }
  if (segments.some((s) => /[\u0000-\u001f\\]/.test(s))) {
    issues.push(`${rel}: control characters in path`);
    continue;
  }
  const raw = fs.readFileSync(file, "utf8").replace(/^\uFEFF/, "");
  const normalized = raw.replace(/\r\n?/g, "\n");
  const fm = normalized.match(/^---\n([\s\S]*?)\n---\n/);
  if (!fm) {
    issues.push(`${rel}: missing YAML frontmatter`);
    continue;
  }
  const idMatch = fm[1].match(/^article_id:\s*['"]?([A-Za-z0-9_-]+)['"]?\s*$/m);
  if (!idMatch) {
    issues.push(`${rel}: missing article_id`);
    continue;
  }
  const id = idMatch[1];
  if (ids.has(id)) {
    issues.push(`${rel}: duplicate article_id ${id} (also ${ids.get(id)})`);
    continue;
  }
  ids.set(id, rel);

  const target = path.join(dest, rel);
  if (!target.startsWith(dest + path.sep)) {
    issues.push(`${rel}: resolves outside destination`);
    continue;
  }
  const existing = fs.existsSync(target) ? fs.readFileSync(target, "utf8") : null;
  if (existing === normalized) {
    unchanged++;
    continue;
  }
  if (!checkOnly) {
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, normalized, "utf8");
  }
  written++;
}

// Report files present in the destination that no longer exist in the source.
// They are NOT deleted automatically: removal must be a reviewed decision.
const orphans = [];
if (fs.existsSync(dest)) {
  (function scan(dir) {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) scan(full);
      else if (entry.name.endsWith(".md") && !fs.existsSync(path.join(source, path.relative(dest, full)))) {
        orphans.push(path.relative(dest, full));
      }
    }
  })(dest);
}

const groups = new Set(files.map((f) => path.relative(source, f).split(path.sep)[0]));
const folders = new Set(files.map((f) => path.dirname(path.relative(source, f))));
console.log(`Source:     ${path.relative(projectRoot, source)}`);
console.log(`Destination: ${path.relative(projectRoot, dest)}${checkOnly ? " (check only)" : ""}`);
console.log(`Markdown files: ${files.length} | groups: ${groups.size} | folders: ${folders.size}`);
console.log(`Imported/updated: ${written} | unchanged: ${unchanged} | invalid: ${issues.length} | skipped non-article: ${skipped.length}`);
if (skipped.length) console.log("Skipped:\n  " + skipped.join("\n  "));
if (orphans.length) console.log("In destination but not in source (not deleted):\n  " + orphans.join("\n  "));
if (issues.length) {
  console.error("Invalid:\n  " + issues.join("\n  "));
  process.exit(1);
}
