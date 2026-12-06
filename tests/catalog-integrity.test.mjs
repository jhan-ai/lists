import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {dateValue,expiryTime} from '../assets/catalog.mjs';

const seed = JSON.parse(await readFile(new URL('../data/seed.json',import.meta.url),'utf8'));

test('verified seed records have traceable sources, valid dates and distinct identities', () => {
  for (const group of ['conferences','specialIssues']) {
    assert(Array.isArray(seed[group]));
    const ids = new Set();
    for (const item of seed[group]) {
      assert(item.id && !ids.has(item.id), `duplicate identity: ${item.id}`);
      ids.add(item.id);
      for (const field of ['url','sourceUrl']) {
        assert(['https:','http:'].includes(new URL(item[field]).protocol));
      }
      assert(Number.isFinite(Date.parse(item.verifiedAt)));
      if (group === 'conferences') {
        assert(item.name && item.acronym && item.location);
        assert(dateValue(item.startDate) !== null && dateValue(item.endDate) !== null);
        assert(item.startDate <= item.endDate);
        for (const deadline of item.deadlines) assert(expiryTime(deadline.date,deadline.timezone) !== null);
      } else {
        assert(item.title && item.journal && item.publisher);
        assert(dateValue(item.deadline) !== null);
        assert(item.matchedKeywords.length > 0);
      }
    }
  }
});
