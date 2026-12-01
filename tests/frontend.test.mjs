import test from 'node:test';
import assert from 'node:assert/strict';
import {activeItems,selectItems,upcomingDeadlines,soonCount,nextExpiry,isOpen,isSubmissionDeadline,expiryTime,timezoneLabel,escapeHtml,safeUrl,dateValue} from '../assets/catalog.mjs';

const now = Date.parse('2026-11-30T00:00:00Z');
const data = {conferences:[
  {id:'future',acronym:'ICC 2027',name:'Communications',location:'Glasgow',startDate:'2027-06-06',endDate:'2027-06-10',deadlines:[{date:'2026-12-20'}]},
  {id:'closed',acronym:'GLOBECOM',startDate:'2026-12-07',endDate:'2026-12-11',deadlines:[{date:'2026-05-01'}]},
  {id:'unknown',acronym:'WCNC',startDate:'2027-03-01',endDate:'2027-03-04',deadlines:[]},
  {id:'expired',acronym:'Old Conference',startDate:'2026-10-01',endDate:'2026-10-04',deadlines:[{date:'2026-12-20'}]}
],specialIssues:[
  {id:'open',title:'IEEE 802.11 research',journal:'Communications',deadline:'2026-12-15'},
  {id:'expired',title:'Wi-Fi past',deadline:'2026-10-01'}
]};

test('unspecified timezone expires at KST midnight, including legacy Unspecified tokens',() => {
  const end = Date.parse('2026-11-30T14:59:59.999Z');
  for (const zone of [undefined,'','Unspecified','unknown','Asia/Seoul','KST']) {
    assert.equal(expiryTime('2026-11-30',zone),end);
    assert.equal(isOpen('2026-11-30',end,zone),true);
    assert.equal(isOpen('2026-11-30',end+1,zone),false);
  }
  assert.equal(timezoneLabel('Unspecified'),'');
  assert.equal(timezoneLabel(undefined),'');
  assert.equal(timezoneLabel('AoE'),'AoE');
});
test('explicit AoE stays open through UTC-12 day and precise timestamps use their instant',() => {
  const end = Date.parse('2026-12-01T11:59:59.999Z');
  assert.equal(expiryTime('2026-11-30','AoE'),end);
  assert.equal(isOpen('2026-11-30',end,'AoE'),true);
  assert.equal(isOpen('2026-11-30',end+1,'AoE'),false);
  assert.equal(expiryTime('2026-11-30T23:00:00+09:00','AoE'),Date.parse('2026-11-30T14:00:00Z'));
  assert.equal(expiryTime('2026-11-30','UTC+02:00'),Date.parse('2026-11-30T21:59:59.999Z'));
  assert.equal(expiryTime('2026-07-01','America/New_York'),Date.parse('2026-07-02T03:59:59.999Z'));
});
test('invalid and timezone-less timestamp dates cannot create immortal listings',() => {
  for (const date of ['2026-02-30','n/a','2026-13-01',undefined,'2026-11-30T10:00:00','2026-02-30T10:00:00Z']) assert.equal(expiryTime(date),null);
  assert.equal(dateValue('2024-02-29'),Date.parse('2024-02-29T00:00:00Z'));
});
test('only open paper opportunities display; closed, unknown and ended conferences disappear',() => {
  assert.deepEqual(activeItems(data,'conferences',now).map(x=>x.id),['future']);
  assert.deepEqual(activeItems(data,'specialIssues',now).map(x=>x.id),['open']);
  assert.deepEqual(selectItems(data,{query:'GLASGOW'},now).map(x=>x.id),['future']);
  assert.equal(selectItems(data,{query:'WCNC'},now).length,0);
  assert.equal(soonCount(data,now),2);
});
test('current KST day does not retain yesterday deadlines until AoE',() => {
  const instant = Date.parse('2026-11-30T15:00:00Z');
  const catalog = {conferences:[{id:'legacy',endDate:'2027-01-01',deadlines:[{date:'2026-11-30',timezone:'Unspecified'}]},{id:'aoe',endDate:'2027-01-01',deadlines:[{date:'2026-11-30',timezone:'AoE'}]}],specialIssues:[{id:'closed',deadline:'2026-11-30'},{id:'aoe',deadline:'2026-11-30',timezone:'AoE'}]};
  assert.deepEqual(activeItems(catalog,'conferences',instant).map(x=>x.id),['aoe']);
  assert.deepEqual(activeItems(catalog,'specialIssues',instant).map(x=>x.id),['aoe']);
});
test('expired regular tracks hide while future workshop/recent-result/abstract tracks remain',() => {
  const item = {id:'tracks',endDate:'2027-06-01',deadlines:[
    {label:'Recent results paper',date:'2026-12-10'},
    {label:'Paper submission',date:'2026-11-01'},
    {label:'Workshop paper',date:'2026-12-05'},
    {label:'Abstract registration',date:'2026-12-01'},
    {label:'Final manuscript',date:'2026-12-03'},
    {label:'Tutorial proposal',date:'2026-12-02'}
  ]};
  assert.deepEqual(upcomingDeadlines(item,'conferences',now).map(x=>x.label),['Abstract registration','Workshop paper','Recent results paper']);
  assert.equal(activeItems({conferences:[item]},'conferences',now).length,1);
  assert.equal(activeItems({conferences:[item]},'conferences',Date.parse('2026-12-10T15:00:00Z')).length,0);
});
test('camera-ready, proposals, notifications, registration and revisions are not new submissions',() => {
  for (const label of ['최종 원고','워크숍 제안','Acceptance notification','Camera-ready paper','Revised paper submission','Final submission','Author registration','Early registration','Submission deadline']) assert.equal(isSubmissionDeadline({label}),false,label);
  for (const label of ['워크숍 논문 제출','Paper registration','Abstract registration','Poster / Demo','Recent results paper','논문 제출']) assert.equal(isSubmissionDeadline({label}),true,label);
  const catalog = {conferences:[{id:'final',endDate:'2027-01-01',deadlines:[{label:'최종 원고',date:'2026-12-20'}]}],specialIssues:[]};
  assert.equal(activeItems(catalog,'conferences',now).length,0);
  assert.equal(soonCount(catalog,now),0);
});
test('nearest actual submission instant orders cards and tracks regardless of printed date',() => {
  const catalog = {conferences:[
    {id:'later',acronym:'A',endDate:'2027-01-01',deadlines:[{date:'2026-12-02'},{date:'2026-12-01',timezone:'AoE'}]},
    {id:'earlier',acronym:'Z',endDate:'2027-01-01',deadlines:[{date:'2026-12-01'}]}
  ],specialIssues:[{id:'later',deadline:'2026-12-01',timezone:'AoE'},{id:'earlier',deadline:'2026-12-01'}]};
  assert.deepEqual(selectItems(catalog,{},now).map(x=>x.id),['earlier','later']);
  assert.deepEqual(selectItems(catalog,{view:'specialIssues'},now).map(x=>x.id),['earlier','later']);
  assert.deepEqual(upcomingDeadlines(catalog.conferences[0],'conferences',now).map(x=>x.date),['2026-12-01','2026-12-02']);
});
test('next expiry handles exact boundary, advances to next track, and includes conference end',() => {
  const first = '2026-12-01T12:00:00Z';
  const second = '2026-12-01T12:00:02Z';
  const catalog = {conferences:[{id:'c',endDate:'2026-12-02',deadlines:[{date:first},{date:second}]}],specialIssues:[]};
  assert.equal(nextExpiry(catalog,now),Date.parse(first));
  assert.equal(nextExpiry(catalog,Date.parse(first)),Date.parse(first));
  assert.equal(nextExpiry(catalog,Date.parse(first)+1),Date.parse(second));
  assert.equal(nextExpiry(catalog,Date.parse(second)+1),null);
  const ended = {conferences:[{endDate:'2026-11-30',deadlines:[{date:'2026-12-20'}]}]};
  assert.equal(nextExpiry(ended,now),Date.parse('2026-11-30T14:59:59.999Z'));
});
test('remote content cannot inject markup or executable link protocols',() => {
  assert.equal(escapeHtml('<img src="x" onerror="alert(1)">'), '&lt;img src=&quot;x&quot; onerror=&quot;alert(1)&quot;&gt;');
  assert.equal(safeUrl('javascript:alert(1)'),'#');
  assert.equal(safeUrl('data:text/html,hello'),'#');
  assert.equal(safeUrl('https://example.org/cfp'),'https://example.org/cfp');
});
