import test from 'node:test';
import assert from 'node:assert/strict';
import {sourceStatus,sourceSummary,pageStatus} from '../assets/source-status.mjs';

test('a successful current source is not labelled failure for optional future discovery',()=>{
  const source={status:'ok',recordsFound:1,pages:[{status:'ok'},{status:'unannounced',optional:true}]};
  assert.equal(sourceStatus(source).tone,'ok');
  assert.equal(sourceSummary([source]),'완료 1');
});
test('partial results, publisher restrictions and genuine errors remain distinct',()=>{
  assert.equal(sourceStatus({status:'partial',recordsFound:3}).label,'일부 확인 · 3건');
  assert.equal(sourceStatus({status:'blocked',recordsFound:0}).label,'자동 접근 제한');
  assert.equal(sourceStatus({status:'error'}).label,'확인하지 못함');
  assert.equal(sourceStatus({status:'ok',recordsFound:0}).label,'확인 완료 · 해당 공고 없음');
  assert.equal(pageStatus({status:'unparsed'}),'일정 해석 미완료');
});
