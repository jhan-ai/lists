import { mkdir, copyFile, cp, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const output = path.join(root, 'dist');
const catalog = JSON.parse(await readFile(path.join(root, 'data/catalog.json'), 'utf8'));
if (!Array.isArray(catalog.conferences) || !Array.isArray(catalog.specialIssues)) {
  throw new Error('Invalid catalog: both lists are required.');
}
for (const group of ['conferences', 'specialIssues']) {
  for (const item of catalog[group]) {
    if (!item.id || !/^https?:\/\//.test(item.url)) throw new Error(`Invalid ${group} entry`);
  }
}
await mkdir(path.join(output, 'data'), { recursive: true });
await copyFile(path.join(root, 'index.html'), path.join(output, 'index.html'));
await cp(path.join(root, 'assets'), path.join(output, 'assets'), { recursive: true });
await copyFile(path.join(root, 'data/catalog.json'), path.join(output, 'data/catalog.json'));
await writeFile(path.join(output, '.nojekyll'), '');
console.log(`Built dist: ${catalog.conferences.length} conferences, ${catalog.specialIssues.length} special issues`);
