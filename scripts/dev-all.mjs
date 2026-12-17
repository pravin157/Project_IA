// Starts the Next.js dev server and the local knowledge-base search service together.
//   npm run dev:all
// Ctrl+C (or either process exiting) stops both. If the KB service is already
// running on its port, only the website is started.
import { spawn, execSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import net from 'node:net';
import path from 'node:path';

const root = path.resolve(import.meta.dirname, '..');
const isWin = process.platform === 'win32';
const kbPort = Number(process.env.KB_SERVICE_PORT) || 8765;
const python = path.join(root, '.venv', isWin ? 'Scripts/python.exe' : 'bin/python');

function portInUse(port) {
  return new Promise((resolve) => {
    const socket = net.connect({ host: '127.0.0.1', port });
    socket.once('connect', () => { socket.destroy(); resolve(true); });
    socket.once('error', () => resolve(false));
  });
}

const children = [];
let stopping = false;

function stopAll(code = 0) {
  if (stopping) return;
  stopping = true;
  for (const child of children) {
    if (child.exitCode !== null) continue;
    try {
      if (isWin) execSync(`taskkill /pid ${child.pid} /T /F`, { stdio: 'ignore' });
      else child.kill('SIGTERM');
    } catch { /* already gone */ }
  }
  process.exit(code);
}

function run(name, color, command, args, options = {}) {
  const prefix = `\x1b[${color}m[${name}]\x1b[0m `;
  const child = spawn(command, args, { cwd: root, stdio: ['inherit', 'pipe', 'pipe'], ...options });
  const pipe = (stream, out) => {
    let buf = '';
    stream.on('data', (chunk) => {
      buf += chunk.toString();
      const lines = buf.split(/\r?\n/);
      buf = lines.pop();
      for (const line of lines) out.write(prefix + line + '\n');
    });
  };
  pipe(child.stdout, process.stdout);
  pipe(child.stderr, process.stderr);
  child.on('exit', (code) => {
    if (stopping) return;
    console.log(`${prefix}exited with code ${code}; stopping everything.`);
    stopAll(code ?? 1);
  });
  children.push(child);
  return child;
}

if (await portInUse(kbPort)) {
  console.log(`[kb] search service already running on port ${kbPort}; not starting another.`);
} else if (!existsSync(python)) {
  console.log(`[kb] ${path.relative(root, python)} not found; starting the website only (search will use keywords).`);
} else {
  run('kb', '35', python, ['-m', 'kb.cli', 'serve-api'], { env: { ...process.env, PYTHONUNBUFFERED: '1' } });
}

// npx is a .cmd file on Windows, so it needs a shell; pass one fixed string (no user input).
if (isWin) run('web', '36', 'npx next dev', [], { shell: true });
else run('web', '36', 'npx', ['next', 'dev']);

process.on('SIGINT', () => stopAll(0));
process.on('SIGTERM', () => stopAll(0));
