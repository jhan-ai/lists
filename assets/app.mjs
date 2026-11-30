import {activeItems, selectItems, soonCount, expiryTime, isOpen, escapeHtml as e, safeUrl, formatDate} from './catalog.mjs';

const $ = id => document.getElementById(id);
const state = {catalog:null,view:'conferences',query:'',openOnly:false,sort:'deadline',loadedAt:0,loading:false,error:null};
const mapIcon = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 10c0 6-8 11-8 11S4 16 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/></svg>';
const calendarIcon = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="5" width="16" height="16" rx="2"/><path d="M8 3v4M16 3v4M4 11h16M8 15h2M14 15h2"/></svg>';

function sourceLink(url, text = '공식 페이지') {
  if (safeUrl(url) === '#') return '';
  return `<a class="source-link" href="${e(safeUrl(url))}" target="_blank" rel="noopener noreferrer">${e(text)}</a>`;
}

function titleLink(url, title) {
  return safeUrl(url) === '#' ? e(title) : `<a class="title-link" href="${e(safeUrl(url))}" target="_blank" rel="noopener noreferrer">${e(title)}</a>`;
}

function verifiedAtHTML(value) {
  if (!value || Number.isNaN(Date.parse(value))) return '<span class="verified-at">개별 확인일 미기록</span>';
  const date = new Intl.DateTimeFormat('ko-KR',{year:'numeric',month:'2-digit',day:'2-digit',timeZone:'Asia/Seoul'}).format(new Date(value)).replace(/\. /g,'.');
  return `<span class="verified-at">최종 확인 <time datetime="${e(value)}">${e(date)}</time></span>`;
}

function topics(values = []) {
  return Array.isArray(values) && values.length ? `<div class="topics">${values.slice(0,4).map(topic => `<span class="topic">${e(topic)}</span>`).join('')}</div>` : '';
}

function deadlineHTML(deadline, now) {
  const expiry = expiryTime(deadline.date);
  if (expiry === null) return '';
  const open = isOpen(deadline.date,now);
  const remaining = Math.ceil((expiry - now) / 86_400_000);
  const label = !open ? '마감' : remaining <= 1 ? '24시간 이내' : `D-${remaining}`;
  const tone = !open ? 'closed' : remaining <= 14 ? 'urgent' : '';
  const zone = deadline.timezone ? ` · ${e(deadline.timezone)}` : '';
  return `<li class="deadline ${open ? '' : 'closed'}"><div class="deadline-header"><time class="deadline-date" datetime="${e(deadline.date)}">${formatDate(deadline.date)}</time><span class="status-tag ${tone}">${label}</span></div><span class="deadline-label">${e(deadline.label || '논문 제출')}${zone}</span>${deadline.sourceUrl ? sourceLink(deadline.sourceUrl,'마감 출처') : ''}</li>`;
}

function conferenceHTML(item, now) {
  const deadlines = (Array.isArray(item.deadlines) ? item.deadlines : []).filter(d => expiryTime(d.date) !== null);
  const start = formatDate(item.startDate);
  const end = formatDate(item.endDate);
  const eventDate = start === end ? start : `${start} – ${start.slice(0,4) === end.slice(0,4) ? end.slice(5) : end}`;
  const started = Date.parse(`${item.startDate}T00:00:00Z`) <= now;
  return `<article class="conference-card" aria-label="${e(item.acronym || item.name)}">
    <div class="conference-title"><span class="acronym-mark" aria-hidden="true"></span><div><h2 class="conference-name">${titleLink(item.url,item.acronym || item.name)}</h2><p class="full-name">${e(item.name || '')}</p>${topics(item.topics)}${item.note ? `<p class="item-note">${e(item.note)}</p>` : ''}</div></div>
    <div class="event-info"><span class="mini-label">개최 일정 · 장소</span><div class="event-dates"><time datetime="${e(item.startDate)}">${e(eventDate)}</time></div>${started ? '<span class="status-tag ongoing">개최 기간</span>' : ''}<div class="location">${mapIcon}<span>${e(item.location || '장소 미정')}</span></div><div class="record-source">${sourceLink(item.sourceUrl || item.url)}${verifiedAtHTML(item.verifiedAt)}</div></div>
    <div class="deadline-block"><span class="mini-label">제출 일정</span>${deadlines.length ? `<ul class="deadline-list">${deadlines.map(d => deadlineHTML(d,now)).join('')}</ul>` : '<span class="unknown-date">제출 마감 미정</span><span class="unknown-note">공식 공지를 확인하는 중입니다</span>'}</div>
  </article>`;
}

function issueHTML(item, now) {
  return `<article class="issue-card"><div><div class="issue-journal">${e(item.journal || item.publisher || 'Journal Special Issue')}</div><h2 class="issue-title">${titleLink(item.url,item.title)}</h2><p class="issue-meta">${e(item.publisher || '')}</p>${topics(item.matchedKeywords?.length ? item.matchedKeywords : item.topics)}${item.note ? `<p class="item-note">${e(item.note)}</p>` : ''}<div class="record-source">${sourceLink(item.sourceUrl || item.url,'공식 Call for Papers')}${verifiedAtHTML(item.verifiedAt)}</div></div><div><span class="mini-label">논문 제출 마감</span><ul class="deadline-list">${deadlineHTML({date:item.deadline,label:'Manuscript submission',timezone:item.timezone},now)}</ul></div></article>`;
}

function emptyHTML(items, active) {
  if (state.error && !state.catalog) return `<div class="empty-state"><div class="empty-icon">${calendarIcon}</div><h2>일정을 불러오지 못했습니다</h2><p>네트워크 연결을 확인한 뒤 다시 시도해 주세요.</p><button class="primary-button" type="button" data-action="retry">다시 불러오기</button></div>`;
  if (active.length && !items.length) return `<div class="empty-state"><div class="empty-icon">${calendarIcon}</div><h2>검색 조건에 맞는 일정이 없습니다</h2><p>다른 검색어를 입력하거나 제출 가능 필터를 해제해 보세요.</p><button class="primary-button" type="button" data-action="reset">검색 조건 초기화</button></div>`;
  if (state.view === 'specialIssues') return `<div class="empty-state"><div class="empty-icon">${calendarIcon}</div><h2>현재 확인된 모집 중 Special Issue가 없습니다</h2><p>IEEE 802.11, Wireless LAN, WLAN, Wi-Fi를 명시한 저널 공고를 수집합니다.<br>새 공고와 제출 마감이 확인되면 이곳에 자동으로 표시됩니다.</p></div>`;
  return `<div class="empty-state"><div class="empty-icon">${calendarIcon}</div><h2>현재 확인된 다가오는 학회가 없습니다</h2><p>공식 일정이 확인된 국제 통신 학회가 이곳에 표시됩니다.<br>아래 수집 상태에서 최신 확인 결과를 볼 수 있습니다.</p></div>`;
}

function render() {
  if (!state.catalog && !state.error) return;
  const now = Date.now();
  const catalog = state.catalog || {};
  const conferences = activeItems(catalog,'conferences',now);
  const issues = activeItems(catalog,'specialIssues',now);
  const active = state.view === 'conferences' ? conferences : issues;
  const items = selectItems(catalog,state,now);
  $('conference-count').textContent = state.catalog ? conferences.length : '—';
  $('issue-count').textContent = state.catalog ? issues.length : '—';
  $('soon-count').textContent = state.catalog ? soonCount(catalog,now) : '—';
  $('conference-tab-count').textContent = conferences.length;
  $('issue-tab-count').textContent = issues.length;
  $('results-summary').innerHTML = `<strong>${items.length}</strong>개의 ${state.view === 'conferences' ? '학회' : 'Special Issue'}${items.length !== active.length ? ` · 전체 ${active.length}개` : ''}`;
  $('results').innerHTML = items.length ? items.map(item => state.view === 'conferences' ? conferenceHTML(item,now) : issueHTML(item,now)).join('') : emptyHTML(items,active);
  $('results').setAttribute('aria-busy','false');
  renderStatus(now);
}

function localTimestamp(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '확인 전' : new Intl.DateTimeFormat('ko-KR',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false,timeZone:'Asia/Seoul'}).format(date).replace(/\. /g,'.');
}

function renderStatus(now) {
  if (!state.catalog) {$('updated-at').textContent = '데이터 연결 실패';$('source-summary').textContent = '데이터를 불러오지 못했습니다';return;}
  const catalog = state.catalog;
  const generated = catalog.generatedAt || catalog.lastSuccessfulUpdate;
  const timestamp = Date.parse(generated);
  const stale = !Number.isFinite(timestamp) || now - timestamp > 2 * 86_400_000;
  $('updated-at').textContent = state.error ? '다시 읽기 실패 · 이전 데이터 표시 중' : `${stale ? '업데이트 확인 필요 · ' : ''}${localTimestamp(generated)} KST 갱신`;
  $('updated-at').classList.toggle('stale',stale || Boolean(state.error));
  const sources = Array.isArray(catalog.sources) ? catalog.sources : [];
  const failed = sources.filter(source => source.status !== 'ok');
  $('source-summary').textContent = sources.length ? `${sources.length}개 출처${failed.length ? ` · ${failed.length}개 확인 필요` : ' · 확인 완료'}` : '초기 확인 데이터';
  const lastSuccess = catalog.lastSuccessfulUpdate ? ` 최근 수집 성공: ${localTimestamp(catalog.lastSuccessfulUpdate)} KST.` : '';
  $('collection-note').textContent = `등록된 공식 학회·출판사 페이지를 매일 확인합니다. 웹사이트 구조나 접근 제한에 따라 일부 공고 수집이 지연될 수 있으며, 전체 공고를 보장하지 않습니다.${failed.length ? ' 접근하지 못한 출처는 마지막으로 확인된 정보를 유지합니다.' : ''}${lastSuccess}`;
  $('source-list').innerHTML = sources.map(source => {
    const message = String(source.message || '').replace(/\s+/g,' ').trim();
    const shortMessage = message.length > 180 ? `${message.slice(0,177)}…` : message;
    return `<li><div class="source-description"><a href="${e(safeUrl(source.url))}" target="_blank" rel="noopener noreferrer">${e(source.name || new URL(safeUrl(source.url) === '#' ? 'https://unknown.invalid' : source.url).hostname)}</a>${shortMessage ? `<p class="source-message">${e(shortMessage)}</p>` : ''}</div><span class="source-status ${source.status !== 'ok' ? 'error' : ''}">${source.status === 'ok' ? '확인 완료' : '확인 필요'}${source.checkedAt ? `<small>${e(localTimestamp(source.checkedAt))} KST</small>` : ''}</span></li>`;
  }).join('');
}

function changeView(view, focus = false) {
  state.view = view;
  document.querySelectorAll('[role="tab"]').forEach(tab => {
    const selected = tab.dataset.view === view;
    tab.classList.toggle('active',selected);
    tab.setAttribute('aria-selected',String(selected));
    tab.tabIndex = selected ? 0 : -1;
    if (selected && focus) tab.focus();
  });
  const conferenceView = view === 'conferences';
  $('results-panel').setAttribute('aria-labelledby',conferenceView ? 'conference-tab' : 'issue-tab');
  $('open-filter-label').hidden = !conferenceView;
  $('search').placeholder = conferenceView ? '학회명, 장소, 키워드 검색' : '저널명, Special Issue, 키워드 검색';
  $('view-description').textContent = conferenceView ? '학회 종료일까지 표시됩니다' : '제출 마감 전인 공고만 표시됩니다';
  const heading = document.querySelector('.list-heading');
  heading.classList.toggle('issue-heading',!conferenceView);
  heading.innerHTML = conferenceView ? '<span>학회</span><span>개최 일정 · 장소</span><span>제출 일정</span>' : '<span>저널 · Special Issue</span><span>논문 제출 마감</span>';
  $('sort').querySelector('[value="date"]').disabled = !conferenceView;
  if (!conferenceView && state.sort === 'date') {$('sort').value = 'deadline';state.sort = 'deadline';}
  render();
}

async function loadData() {
  if (state.loading) return;
  state.loading = true;
  $('refresh-button').disabled = true;
  try {
    const response = await fetch(`./data/catalog.json?t=${Math.floor(Date.now()/60_000)}`,{cache:'no-cache',signal:AbortSignal.timeout(20_000)});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const catalog = await response.json();
    if (!Array.isArray(catalog.conferences) || !Array.isArray(catalog.specialIssues)) throw new Error('Invalid catalog');
    state.catalog = catalog;
    state.error = null;
    state.loadedAt = Date.now();
  } catch (error) {state.error = error.message;}
  finally {state.loading = false;$('refresh-button').disabled = false;render();}
}

$('search').addEventListener('input',event => {state.query = event.target.value;render();});
$('open-only').addEventListener('change',event => {state.openOnly = event.target.checked;render();});
$('sort').addEventListener('change',event => {state.sort = event.target.value;render();});
document.querySelectorAll('[role="tab"]').forEach(tab => {
  tab.addEventListener('click',() => changeView(tab.dataset.view));
  tab.addEventListener('keydown',event => {
    if (['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) {
      event.preventDefault();
      changeView(event.key === 'Home' ? 'conferences' : event.key === 'End' ? 'specialIssues' : state.view === 'conferences' ? 'specialIssues' : 'conferences',true);
    }
  });
});
$('refresh-button').addEventListener('click',loadData);
$('results').addEventListener('click',event => {
  const action = event.target.closest('[data-action]')?.dataset.action;
  if (action === 'retry') loadData();
  if (action === 'reset') {state.query = '';state.openOnly = false;$('search').value = '';$('open-only').checked = false;render();$('search').focus();}
});
document.addEventListener('visibilitychange',() => {
  if (!document.hidden) {render();if (Date.now() - state.loadedAt > 15 * 60_000) loadData();}
});
window.addEventListener('focus',render);
setInterval(() => {if (!document.hidden) render();},60_000);
setInterval(() => {if (!document.hidden) loadData();},30 * 60_000);
loadData();
