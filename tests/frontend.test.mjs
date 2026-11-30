import test from 'node:test';
import assert from 'node:assert/strict';
import {activeItems,selectItems,soonCount,isOpen,expiryTime,escapeHtml,safeUrl,dateValue} from '../assets/catalog.mjs';

const now = Date.parse('2026-11-30T00:00:00Z');
const data = {conferences:[
  {id:'future',acronym:'ICC 2027',name:'Communications',location:'Glasgow',startDate:'2027-06-06',endDate:'2027-06-10',deadlines:[{date:'2026-12-20'}]},
  {id:'closed',acronym:'GLOBECOM',startDate:'2026-12-07',endDate:'2026-12-11',deadlines:[{date:'2026-05-01'}]},
  {id:'unknown',acronym:'WCNC',startDate:'2027-03-01',endDate:'2027-03-04',deadlines:[]},
  {id:'expired',acronym:'Old Conference',startDate:'2026-10-01',endDate:'2026-10-04',deadlines:[]}
],specialIssues:[
  {id:'open',title:'IEEE 802.11 research',journal:'Communications',deadline:'2026-12-15'},
  {id:'expired',title:'Wi-Fi past',deadline:'2026-10-01'}
]};

test('date-only expiry retains the complete AoE final day',() => {
  assert.equal(expiryTime('2026-11-30'),Date.parse('2026-12-01T11:59:59.999Z'));
  assert.equal(isOpen('2026-11-30',Date.parse('2026-12-01T11:59:59.999Z')),true);
  assert.equal(isOpen('2026-11-30',Date.parse('2026-12-01T12:00:00Z')),false);
  assert.equal(expiryTime('2026-11-30T23:00:00+09:00'),Date.parse('2026-11-30T14:00:00Z'));
});
test('invalid and unspecified dates cannot create immortal listings',() => {
  for (const date of ['2026-02-30','n/a','2026-13-01',undefined,'2026-11-30T10:00:00']) assert.equal(expiryTime(date),null);
  assert.equal(dateValue('2024-02-29'),Date.parse('2024-02-29T00:00:00Z'));
});
test('conference remains after submission close until event end; issues expire at submission',() => {
  assert.deepEqual(activeItems(data,'conferences',now).map(x=>x.id),['future','closed','unknown']);
  assert.deepEqual(activeItems(data,'specialIssues',now).map(x=>x.id),['open']);
});
test('search and open filters compose without hiding unknown dates by default',() => {
  assert.deepEqual(selectItems(data,{query:'GLASGOW',openOnly:true},now).map(x=>x.id),['future']);
  assert.equal(selectItems(data,{openOnly:true},now).length,1);
  assert.equal(selectItems(data,{query:'WCNC'},now).length,1);
});
test('sorts upcoming deadlines before closed/unknown; event date sort is independent',() => {
  assert.equal(selectItems(data,{sort:'deadline'},now)[0].id,'future');
  assert.deepEqual(selectItems(data,{sort:'date'},now).map(x=>x.id),['closed','unknown','future']);
  assert.equal(soonCount(data,now),2);
});
test('camera-ready, proposals and notifications do not imply paper submissions remain open',() => {
  const catalog = {conferences:[{id:'final',endDate:'2027-01-01',deadlines:[{label:'최종 원고',date:'2026-12-20'},{label:'워크숍 제안',date:'2026-12-15'},{label:'Acceptance notification',date:'2026-12-12'}]},{id:'paper',endDate:'2027-01-01',deadlines:[{label:'워크숍 논문 제출',date:'2026-12-20'}]}],specialIssues:[]};
  assert.deepEqual(selectItems(catalog,{openOnly:true},now).map(x=>x.id),['paper']);
  assert.equal(soonCount(catalog,now),1);
});
test('remote content cannot inject markup or executable link protocols',() => {
  assert.equal(escapeHtml('<img src="x" onerror="alert(1)">'), '&lt;img src=&quot;x&quot; onerror=&quot;alert(1)&quot;&gt;');
  assert.equal(safeUrl('javascript:alert(1)'),'#');
  assert.equal(safeUrl('data:text/html,hello'),'#');
  assert.equal(safeUrl('https://example.org/cfp'),'https://example.org/cfp');
});
