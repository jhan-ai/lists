export function sourceStatus(source) {
  const count = Number.isFinite(source.recordsFound) ? source.recordsFound : null;
  const suffix = count === null ? '' : ` · ${count}건`;
  const statuses = {
    ok: {label:count === 0 ? '확인 완료 · 해당 공고 없음' : `확인 완료${suffix}`,tone:'ok'},
    partial: {label:`일부 확인${suffix}`,tone:'partial'},
    blocked: {label:'자동 접근 제한',tone:'blocked'},
    unannounced: {label:'차기 공지 미확인',tone:'pending'},
    error: {label:'확인하지 못함',tone:'error'}
  };
  return statuses[source.status] || {label:'확인 대기',tone:'pending'};
}

export function sourceSummary(sources) {
  if (!sources.length) return '초기 확인 데이터';
  const counts = sources.reduce((all,source)=>{all[source.status]=(all[source.status] || 0)+1;return all;},{});
  return [['ok','완료'],['partial','일부 확인'],['blocked','자동 접근 제한'],['unannounced','차기 공지 미확인'],['error','오류']]
    .filter(([key])=>counts[key]).map(([key,label])=>`${label} ${counts[key]}`).join(' · ') || '확인 대기';
}

export function pageStatus(page) {
  return ({ok:'본문 확인', 'not-found':'없는 링크', blocked:'자동 접근 제한', unparsed:'일정 해석 미완료', error:'접속 오류', unannounced:'일정 공지 미확인'})[page.status] || '확인 대기';
}
