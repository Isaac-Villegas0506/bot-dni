#!/usr/bin/env node
/**
 * Syntax check for every JavaScript file in the service (src, test, scripts).
 * `node --check` parses ESM according to package.json "type": "module".
 */
import { spawnSync } from 'node:child_process';
import { readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('..', import.meta.url));
const folders = ['src', 'test', 'scripts'];

function collect(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    if (entry === 'node_modules' || entry.startsWith('.')) continue;
    const full = join(dir, entry);
    const info = statSync(full);
    if (info.isDirectory()) collect(full, out);
    else if (entry.endsWith('.js') && !entry.endsWith('.test.js')) out.push(full);
  }
  return out;
}

const files = [];
for (const folder of folders) {
  try {
    collect(join(root, folder), files);
  } catch {
    // optional folder
  }
}
// Also syntax-check test files themselves.
function collectTests(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    const info = statSync(full);
    if (info.isDirectory()) collectTests(full, out);
    else if (entry.endsWith('.test.js')) out.push(full);
  }
  return out;
}
try {
  collectTests(join(root, 'test'), files);
} catch {
  // no tests yet
}

let failed = 0;
for (const file of files) {
  const result = spawnSync(process.execPath, ['--check', file], { encoding: 'utf8' });
  if (result.status !== 0) {
    failed += 1;
    process.stderr.write(`Syntax error in ${relative(root, file)}:\n${result.stderr}\n`);
  }
}

if (failed > 0) {
  process.stderr.write(`${failed} file(s) failed syntax check.\n`);
  process.exit(1);
}
process.stdout.write(`Syntax OK: ${files.length} file(s) checked.\n`);
