import test from 'node:test';
import assert from 'node:assert/strict';
import {activeItems,selectItems,q1AreaCounts,soonCount,nextExpiry,expiryTime,isVerifiedQ1} from '../assets/catalog.mjs';
import {q1MetadataHTML,q1CoverageHTML,q1EvidenceHTML,q1StoredNoticeHTML} from '../assets/q1.mjs';

const now = Date.parse('2026-12-06T00:00:00Z');
const jcr = {jifYear:2025,jcrEdition:2026,jif:6.2,quartile:'Q1',category:'Telecommunications',evidenceUrl:'https://example.org/ranking',evidenceLabel:'Publisher JCR facts'};
const issue = (id,areas,extra={})=>({id,title:`Issue ${id}`,journal:'Test Journal',url:`https://example.org/cfp/${id}`,sourceUrl:'https://example.org/cfp',deadline:'2026-12-20',verifiedAt:'2026-12-06T00:00:00Z',jcr,areas,...extra});
const a = issue('communications',['communications']);
const b = issue('digital',['digitalTwin']);
const c = issue('both',['communications','digitalTwin']);
const catalog = {conferences:[],specialIssues:[],q1Issues:[a,b,c]};

test('Q1 union counts one call once and intersections do not inflate the total',()=>{
  const copy={...a,id:'alternate-import',areas:['digitalTwin']};
  const data={...catalog,q1Issues:[...catalog.q1Issues,copy]};
  assert.equal(activeItems(data,'q1Issues',now).length,3);
  assert.deepEqual(q1AreaCounts(data,'',now),{all:3,communications:2,digitalTwin:3,both:2});
  assert.deepEqual(selectItems(data,{view:'q1Issues',area:'both'},now).map(x=>x.id),['both','communications']);
  assert.deepEqual(a.areas,['communications'],'dedup must not mutate input data');
});
test('Q1 filters compose with search and count query matches independently of selected area',()=>{
  assert.deepEqual(selectItems(catalog,{view:'q1Issues',area:'digitalTwin',query:'Issue both'},now).map(x=>x.id),['both']);
  assert.deepEqual(q1AreaCounts(catalog,'ISSUE BOTH',now),{all:1,communications:1,digitalTwin:1,both:1});
  assert.equal(selectItems(catalog,{view:'q1Issues',query:'디지털 트윈'},now).length,2);
  assert.equal(selectItems(catalog,{view:'q1Issues',query:'telecommunications'},now).length,3);
});
test('unconfirmed quartiles, incomplete evidence and unknown areas do not claim Q1',()=>{
  const invalid=[
    issue('q2',['communications'],{jcr:{...jcr,quartile:'Q2'}}),
    issue('no-evidence',['communications'],{jcr:{...jcr,evidenceUrl:'javascript:alert(1)'}}),
    issue('no-year',['communications'],{jcr:{...jcr,jifYear:null}}),
    issue('no-edition',['communications'],{jcr:{...jcr,jcrEdition:null}}),
    issue('no-category',['communications'],{jcr:{...jcr,category:''}}),
    issue('no-jif',['communications'],{jcr:{...jcr,jif:'6.2'}}),
    issue('unknown-area',['medicine']),
    issue('no-jcr',['communications'],{jcr:undefined})
  ];
  for(const item of invalid) assert.equal(isVerifiedQ1(item),false,item.id);
  assert.deepEqual(activeItems({q1Issues:invalid},'q1Issues',now),[]);
  assert.deepEqual(activeItems({},'q1Issues',now),[],'old catalogs remain compatible');
});
test('Q1 keeps existing exclusion policy and does not restrict original WLAN journal calls to Q1',()=>{
  const excluded=issue('mdpi',['communications'],{publisher:'MDPI'});
  const data={...catalog,exclusions:{publishers:['MDPI']},q1Issues:[a,excluded],specialIssues:[{id:'wlan',deadline:'2026-12-20',jcr:{quartile:'Q3'}}]};
  assert.equal(activeItems(data,'q1Issues',now).length,1);
  assert.equal(activeItems(data,'specialIssues',now).length,1);
});
test('Q1 expiry uses KST by default and preserves explicit AoE and exact timestamp ordering',()=>{
  const end=expiryTime('2026-12-06');
  const data={q1Issues:[issue('aoe',['communications'],{deadline:'2026-12-06',timezone:'AoE'}),issue('kst',['digitalTwin'],{deadline:'2026-12-06'}),issue('instant',['communications'],{deadline:'2026-12-06T14:00:00Z'})]};
  assert.deepEqual(selectItems(data,{view:'q1Issues'},now).map(x=>x.id),['instant','kst','aoe']);
  assert.equal(nextExpiry(data,now),Date.parse('2026-12-06T14:00:00Z'));
  assert.equal(activeItems(data,'q1Issues',end).length,2);
  assert.deepEqual(activeItems(data,'q1Issues',end+1).map(x=>x.id),['aoe']);
  assert.equal(nextExpiry(data,end+1),expiryTime('2026-12-06','AoE'));
  assert.equal(nextExpiry(data,expiryTime('2026-12-06','AoE')+1),null);
});
test('shared WLAN/Q1 calls count once in closing soon while tabs stay independent',()=>{
  const data={...catalog,specialIssues:[{...a,id:'wlan-import'}]};
  assert.equal(soonCount(data,now),3);
  assert.equal(activeItems(data,'q1Issues',now).length,3);
  assert.equal(activeItems(data,'specialIssues',now).length,1);
  assert.equal(soonCount({...data,conferences:[{endDate:'2027-01-01',deadlines:[{date:'2026-12-21'}]}]},now),4);
});
test('Q1 metadata distinguishes JIF year, JCR edition, category and safe evidence',()=>{
  const html=q1MetadataHTML(c);
  for(const value of ['2025 JIF','2026 JCR','6.2','Telecommunications','통신','디지털 트윈','https://example.org/ranking']) assert(html.includes(value),value);
  const unsafe=q1MetadataHTML({...a,jcr:{...jcr,category:'<img onerror="x">',evidenceLabel:'<script>x</script>',evidenceUrl:'javascript:alert(1)',rank:'<b>1/2</b>'}});
  assert(!unsafe.includes('<img'));
  assert(!unsafe.includes('<script'));
  assert(!unsafe.includes('javascript:'));
  assert(unsafe.includes('&lt;b&gt;1/2&lt;/b&gt;'));
});
test('coverage states the actual deduplicated journal scope and handles absent metadata',()=>{
  const html=q1CoverageHTML({jifYear:2025,jcrEdition:'2026 JCR',checkedOn:'2026-12-06',rankedJournals:['Journal A','Journal A','<script>Journal B</script>']});
  assert(html.includes('2개 저널'));
  assert(html.includes('2025년 JIF · 2026 JCR · 등급 확인 2026.12.06'));
  assert(html.includes('현재 모집 공고 수와는 다릅니다'));
  assert(!html.includes('<script>'));
  assert(q1CoverageHTML(undefined).includes('아직 제공되지 않았습니다'));
});
test('separate JIF, Q1 and category sources get short labels and shared URLs are not repeated',()=>{
  const split=q1EvidenceHTML({...jcr,quartileEvidenceUrl:'https://example.org/quartile',categoryEvidenceUrl:'https://example.org/category'});
  assert.equal((split.match(/<a /g) || []).length,3);
  for(const label of ['>JIF 근거<','>Q1 근거<','>분야 순위<']) assert(split.includes(label));
  assert(split.includes('title="Publisher JCR facts"'));
  const shared=q1EvidenceHTML({...jcr,quartileEvidenceUrl:jcr.evidenceUrl});
  assert.equal((shared.match(/<a /g) || []).length,1);
  assert(shared.includes('>JIF·Q1 근거<'));
  const pair=q1EvidenceHTML({...jcr,quartileEvidenceUrl:'https://example.org/other',categoryEvidenceUrl:'https://example.org/other'});
  assert.equal((pair.match(/<a /g) || []).length,2);
  assert(pair.includes('>Q1·분야 근거<'));
  assert(!q1EvidenceHTML({...jcr,evidenceLabel:'" onclick="x',categoryEvidenceUrl:'javascript:alert(1)'}).includes('" onclick="'));
});
test('stored Q1 records are labelled only when stale and latest expired revisions cannot resurrect an old call',()=>{
  assert(q1StoredNoticeHTML({...a,stale:true}).includes('이전 확인 자료'));
  assert(q1StoredNoticeHTML({...a,stale:true}).includes('재확인하지 못해'));
  assert.equal(q1StoredNoticeHTML(a),'');
  const latest={...a,deadline:'2026-12-01',verifiedAt:'2026-12-06T12:00:00Z'};
  assert.deepEqual(activeItems({q1Issues:[a,latest]},'q1Issues',now),[]);
});
