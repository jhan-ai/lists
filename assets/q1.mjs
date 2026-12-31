import {escapeHtml as e,safeUrl,formatDate,issueAreas,Q1_AREAS} from './catalog.mjs';

const link = (url,label,title)=>safeUrl(url) === '#' ? '' : `<a class="source-link" href="${e(safeUrl(url))}"${title ? ` title="${e(title)}"` : ''} target="_blank" rel="noopener noreferrer">${e(label)}</a>`;
const edition = value=>String(value || '').replace(/\bJCR\b/gi,'').trim();

export function q1EvidenceHTML(jcr) {
  const evidence = new Map();
  const add = (url,type)=>{
    const safe = safeUrl(url);
    if (safe === '#') return;
    evidence.set(safe,[...(evidence.get(safe) || []),type]);
  };
  add(jcr.evidenceUrl,'JIF');
  add(jcr.quartileEvidenceUrl || jcr.evidenceUrl,'Q1');
  if (jcr.categoryEvidenceUrl) add(jcr.categoryEvidenceUrl,'분야');
  return `<div class="q1-evidence">${[...evidence].map(([url,types])=>link(url,types.length === 1 && types[0] === '분야' ? '분야 순위' : `${types.join('·')} 근거`,jcr.evidenceLabel)).join('')}</div>`;
}
export function q1StoredNoticeHTML(item) {
  return item.stale === true ? '<span class="stored-notice" title="이번 수집에서 재확인하지 못해 마지막으로 확인한 공고를 표시합니다.">이전 확인 자료</span>' : '';
}

export function q1MetadataHTML(item) {
  const jcr = item.jcr;
  return `<div class="q1-areas">${issueAreas(item).map(area=>`<span>${Q1_AREAS[area]}</span>`).join('')}</div>
    ${item.scopeSummary ? `<p class="item-note">${e(item.scopeSummary)}</p>` : ''}
    <div class="q1-ranking"><div class="q1-ranking-line"><strong class="q1-badge">Q1</strong><span>${e(jcr.jifYear)} JIF <strong>${e(jcr.jif.toFixed(1))}</strong></span><span>${e(edition(jcr.jcrEdition))} JCR</span></div><p><span>Q1 확인 분야</span> ${e(jcr.category)}${jcr.rank ? ` · ${e(jcr.rank)}` : ''}</p>${q1EvidenceHTML(jcr)}</div>`;
}

export function q1CoverageHTML(coverage) {
  if (!coverage || !Array.isArray(coverage.rankedJournals)) return '<p>Q1 등급과 조사 저널 목록이 아직 제공되지 않았습니다. 확인 자료가 등록되면 이곳에 표시합니다.</p>';
  const names = [...new Set(coverage.rankedJournals.map(value=>typeof value === 'string' ? value : value?.journal || value?.name).filter(Boolean))];
  const basis = [coverage.jifYear ? `${e(coverage.jifYear)}년 JIF` : '',coverage.jcrEdition ? `${e(edition(coverage.jcrEdition))} JCR` : '',coverage.checkedOn ? `등급 확인 ${formatDate(coverage.checkedOn)}` : ''].filter(Boolean).join(' · ');
  const individual = new Set(coverage.individualCallsOnly || []);
  const sources = Array.isArray(coverage.sources) ? coverage.sources : [];
  const note = individual.size ? `<p>이 중 ${individual.size}개 저널은 개별 공고만 추적합니다. 자동 접근이 제한되면 마지막으로 확인한 원고 마감까지 공고를 유지합니다.</p>` : '';
  const journalList = names.map(name=>{
    const entries = sources.filter(row=>row.journal === name);
    const status = individual.has(name) ? '개별 공고' : entries.length && entries.every(row=>row.status === 'blocked') ? '자동 접근 제한'
      : entries.some(row=>row.status !== 'ok') ? '일부 확인' : '';
    return `<li>${e(name)}${status ? ` <small>· ${status}</small>` : ''}</li>`;
  }).join('');
  return `<p class="q1-basis">${basis || '등급 연도는 각 카드의 근거를 확인하세요.'}</p><p>Q1은 카드에 표시한 JCR 분야의 등급입니다. 다른 분야·연도에서는 등급이 다를 수 있습니다. 조사 대상은 <strong>${names.length}개 저널</strong>이며, 현재 모집 공고 수와는 다릅니다.</p>${note}${names.length ? `<ul class="q1-journal-list">${journalList}</ul>` : '<p>확인된 조사 저널이 아직 없습니다.</p>'}`;
}
