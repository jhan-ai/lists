import { mkdir, copyFile, cp, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {isVerifiedQ1, expiryTime, isExcludedItem, safeUrl} from '../assets/catalog.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const output = path.join(root, 'dist');
const catalog = JSON.parse(await readFile(path.join(root, 'data/catalog.json'), 'utf8'));
for (const group of ['conferences', 'specialIssues', 'q1Issues']) {
  if (!Array.isArray(catalog[group])) throw new Error(`Missing catalog list: ${group}`);
  for (const item of catalog[group]) {
    if (!item.id || safeUrl(item.url) === '#') throw new Error(`Invalid ${group} entry`);
    if (group === 'q1Issues' && (!isVerifiedQ1(item) || !item.title || !item.journal
        || !catalog.q1Coverage?.rankedJournals?.includes(item.journal)
        || item.jcr.jifYear !== catalog.q1Coverage.jifYear || item.jcr.jcrEdition !== catalog.q1Coverage.jcrEdition
        || expiryTime(item.deadline, item.timezone) === null || isExcludedItem(item, catalog.exclusions))) {
      throw new Error(`Missing Q1 evidence or invalid submission: ${item.id}`);
    }
  }
}
await mkdir(path.join(output, 'data'), { recursive: true });
await copyFile(path.join(root, 'index.html'), path.join(output, 'index.html'));
await cp(path.join(root, 'assets'), path.join(output, 'assets'), { recursive: true });
await copyFile(path.join(root, 'data/catalog.json'), path.join(output, 'data/catalog.json'));
await writeFile(path.join(output, '.nojekyll'), '');
console.log(`Built dist: ${catalog.conferences.length} conferences, ${catalog.specialIssues.length} WLAN calls, ${catalog.q1Issues.length} Q1 calls`);
