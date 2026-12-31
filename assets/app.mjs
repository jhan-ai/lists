import {activeItems, selectItems, upcomingDeadlines, soonCount, expiryTime, nextExpiry, timezoneLabel, isExcludedItem, q1AreaCounts, escapeHtml as e, safeUrl, formatDate} from './catalog.mjs';
import {sourceStatus,sourceSummary,pageStatus} from './source-status.mjs';
import {q1MetadataHTML,q1CoverageHTML,q1StoredNoticeHTML} from './q1.mjs';

const $ = id => document.getElementById(id);
const state = {catalog:null,view:'conferences',query:'',area:'all',loadedAt:0,loading:false,error:null};
const views = ['conferences','specialIssues','q1Issues'];
const viewHashes = {conferences:'#conferences',specialIssues:'#wlan',q1Issues:'#q1'};
let expiryTimer;
let renderedStatusCatalog;
let renderedCoverageCatalog;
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
  const expiry = expiryTime(deadline.date,deadline.timezone);
  if (expiry === null || expiry < now) return '';
  const remaining = Math.ceil((expiry - now) / 86_400_000);
  const label = remaining <= 1 ? '24시간 이내' : `D-${remaining}`;
  const tone = remaining <= 14 ? 'urgent' : '';
  const clock = /T(\d{2}:\d{2}(?::\d{2})?)/.exec(deadline.date)?.[1];
  const instantZone = clock ? (deadline.date.endsWith('Z') ? 'UTC' : `UTC${deadline.date.slice(-6)}`) : '';
  const zoneName = instantZone || timezoneLabel(deadline.timezone);
  const zone = zoneName ? ` · ${e(zoneName)}` : '';
  const tentative = deadline.status === 'tentative' ? '<span class="status-tag tentative">잠정 마감 · 확정 전</span>' : '';
  return `<li class="deadline"><div class="deadline-header"><time class="deadline-date" datetime="${e(deadline.date)}">${formatDate(deadline.date)}${clock ? ` ${e(clock)}` : ''}</time><span class="status-tag ${tone}">${label}</span></div><span class="deadline-label">${e(deadline.label || '논문 제출')}${zone}</span>${tentative}${deadline.sourceUrl ? sourceLink(deadline.sourceUrl,'마감 출처') : ''}</li>`;
}

function conferenceHTML(item, now) {
  const deadlines = upcomingDeadlines(item,'conferences',now);
  const start = formatDate(item.startDate);
  const end = formatDate(item.endDate);
  const eventDate = start === end ? start : `${start} – ${start.slice(0,4) === end.slice(0,4) ? end.slice(5) : end}`;
  const started = Date.parse(`${item.startDate}T00:00:00Z`) <= now;
  return `<article class="conference-card" aria-label="${e(item.acronym || item.name)}">
    <div class="conference-title"><span class="acronym-mark" aria-hidden="true"></span><div><h2 class="conference-name">${titleLink(item.url,item.acronym || item.name)}</h2><p class="full-name">${e(item.name || '')}</p>${topics(item.topics)}${item.note ? `<p class="item-note">${e(item.note)}</p>` : ''}</div></div>
    <div class="event-info"><span class="mini-label">개최 일정 · 장소</span><div class="event-dates"><time datetime="${e(item.startDate)}">${e(eventDate)}</time></div>${item.dateStatus === 'tentative' ? '<span class="status-tag tentative">개최일 잠정 · 확정 전</span>' : ''}${started ? '<span class="status-tag ongoing">개최 기간</span>' : ''}<div class="location">${mapIcon}<span>${e(item.location || '장소 미정')}</span></div><div class="record-source">${sourceLink(item.sourceUrl || item.url)}${verifiedAtHTML(item.verifiedAt)}</div></div>
    <div class="deadline-block"><span class="mini-label">접수 중인 논문 제출 마감</span><ul class="deadline-list">${deadlines.map(d => deadlineHTML(d,now)).join('')}</ul></div>
  </article>`;
}

function issueHTML(item, now) {
  const q1 = state.view === 'q1Issues';
  return `<article class="issue-card${q1 ? ' q1-card' : ''}"><div><div class="issue-journal">${e(item.journal || item.publisher || 'Journal Special Issue')}</div><h2 class="issue-title">${titleLink(item.url,item.title)}</h2><p class="issue-meta">${e(item.publisher || '')}</p>${q1 ? q1MetadataHTML(item) : topics(item.matchedKeywords?.length ? item.matchedKeywords : item.topics)}${item.note ? `<p class="item-note">${e(item.note)}</p>` : ''}<div class="record-source">${sourceLink(item.sourceUrl || item.url,'공식 Call for Papers')}${verifiedAtHTML(item.verifiedAt)}${q1 ? q1StoredNoticeHTML(item) : ''}</div></div><div><span class="mini-label">논문 제출 마감</span><ul class="deadline-list">${deadlineHTML({date:item.deadline,label:'Manuscript submission',timezone:item.timezone,sourceUrl:item.deadlineSourceUrl},now)}</ul></div></article>`;
}

function emptyHTML(items, active) {
  if (state.error && !state.catalog) return `<div class="empty-state"><div class="empty-icon">${calendarIcon}</div><h2>일정을 불러오지 못했습니다</h2><p>네트워크 연결을 확인한 뒤 다시 시도해 주세요.</p><button class="primary-button" type="button" data-action="retry">다시 불러오기</button></div>`;
  if (active.length && !items.length) return `<div class="empty-state"><div class="empty-icon">${calendarIcon}</div><h2>검색 조건에 맞는 일정이 없습니다</h2><p>다른 학회명, 장소 또는 키워드로 검색해 보세요.</p><button class="primary-button" type="button" data-action="reset">검색 조건 초기화</button></div>`;
  if (state.view === 'q1Issues') return `<div class="empty-state"><div class="empty-icon">${calendarIcon}</div><h2>현재 확인된 모집 중 Q1 특집호가 없습니다</h2><p>통신·디지털 트윈 분야와 Q1 등급 근거, 제출 마감이 확인된 공고를 표시합니다.<br>조사한 저널과 등급 기준은 위의 조사 범위에서 확인할 수 있습니다.</p></div>`;
  if (state.view === 'specialIssues') return `<div class="empty-state"><div class="empty-icon">${calendarIcon}</div><h2>현재 확인된 모집 중 Special Issue가 없습니다</h2><p>IEEE 802.11, Wireless LAN, WLAN, Wi-Fi를 명시한 저널 공고를 수집합니다.<br>새 공고와 제출 마감이 확인되면 이곳에 자동으로 표시됩니다.</p></div>`;
  return `<div class="empty-state"><div class="empty-icon">${calendarIcon}</div><h2>현재 확인된 논문 접수 중 학회가 없습니다</h2><p>본 학회의 제출 마감이 남은 공고만 표시합니다.<br>수집 대상과 확인 기록에서 다음 공지를 기다리는 학회도 확인할 수 있습니다.</p></div>`;
}

function scheduleExpiry(now) {
  clearTimeout(expiryTimer);
  const next = nextExpiry(state.catalog,now);
  if (next !== null) expiryTimer = setTimeout(render,Math.min(2_147_483_647,Math.max(1,next - now + 1)));
}

function render() {
  if (!state.catalog && !state.error) return;
  const now = Date.now();
  const catalog = state.catalog || {};
  const conferences = activeItems(catalog,'conferences',now);
  const issues = activeItems(catalog,'specialIssues',now);
  const q1Issues = activeItems(catalog,'q1Issues',now);
  const active = state.view === 'conferences' ? conferences : state.view === 'q1Issues' ? q1Issues : issues;
  const items = selectItems(catalog,state,now);
  $('conference-count').textContent = state.catalog ? conferences.length : '—';
  $('issue-count').textContent = state.catalog ? issues.length : '—';
  $('q1-count').textContent = state.catalog ? q1Issues.length : '—';
  $('soon-count').textContent = state.catalog ? soonCount(catalog,now) : '—';
  $('conference-tab-count').textContent = conferences.length;
  $('issue-tab-count').textContent = issues.length;
  $('q1-tab-count').textContent = q1Issues.length;
  if (state.view === 'q1Issues') {
    const counts = q1AreaCounts(catalog,state.query,now);
    document.querySelectorAll('[data-area]').forEach(button=>{
      button.setAttribute('aria-pressed',String(button.dataset.area === state.area));
      $(`q1-area-${button.dataset.area}`).textContent = counts[button.dataset.area];
    });
  }
  if (state.catalog && renderedCoverageCatalog !== catalog) {
    $('q1-coverage-content').innerHTML = q1CoverageHTML(catalog.q1Coverage);
    renderedCoverageCatalog = catalog;
  }
  $('results-summary').innerHTML = `<strong>${items.length}</strong>개의 ${state.view === 'conferences' ? '학회' : 'Special Issue'}${items.length !== active.length ? ` · 전체 ${active.length}개` : ''}`;
  $('results').innerHTML = items.length ? items.map(item => state.view === 'conferences' ? conferenceHTML(item,now) : issueHTML(item,now)).join('') : emptyHTML(items,active);
  $('results').setAttribute('aria-busy','false');
  renderStatus(now);
  scheduleExpiry(now);
}

function localTimestamp(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '확인 전' : new Intl.DateTimeFormat('ko-KR',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false,timeZone:'Asia/Seoul'}).format(date).replace(/\. /g,'.').replace(/\.(\d{2}:)/,' $1');
}

function renderStatus(now) {
  if (!state.catalog) {$('updated-at').textContent = '데이터 연결 실패';$('source-summary').textContent = '데이터를 불러오지 못했습니다';return;}
  const catalog = state.catalog;
  const generated = catalog.generatedAt || catalog.lastSuccessfulUpdate;
  const timestamp = Date.parse(generated);
  const stale = !Number.isFinite(timestamp) || now - timestamp > 2 * 86_400_000;
  $('updated-at').textContent = state.error ? '데이터 다시 읽기 실패 · 이전 수집본 표시 중' : `${stale ? '최근 수집 지연 · ' : ''}${localTimestamp(generated)} KST 갱신`;
  $('updated-at').classList.toggle('stale',stale || Boolean(state.error));
  if (renderedStatusCatalog === catalog) return;
  renderedStatusCatalog = catalog;
  const sources = Array.isArray(catalog.sources) ? catalog.sources.filter(source=>!isExcludedItem(source,catalog.exclusions)) : [];
  $('source-summary').textContent = sourceSummary(sources);
  const lastSuccess = catalog.lastSuccessfulUpdate ? ` 최근 수집 성공: ${localTimestamp(catalog.lastSuccessfulUpdate)} KST.` : '';
  $('collection-note').textContent = `공식 홈페이지의 메뉴와 CFP·Important Dates 링크를 따라 확인합니다. ‘일부 확인’은 정상적으로 읽은 자료와 확인하지 못한 페이지가 함께 있는 경우입니다. ‘자동 접근 제한’은 수집 요청이 거절된 상태로, 일반 브라우저에서는 열릴 수 있습니다. 차년도 주소의 추가 탐색 결과는 정상 수집한 학회의 실패로 집계하지 않습니다. 아래에서 실제 확인한 페이지와 결과를 볼 수 있습니다. 확인 완료 상태에서 공고가 없으면 현재 수집 조건에 맞는 공고를 찾지 못한 것입니다. 원문 수집은 매일 09:17 KST에 예약되어 있습니다.${lastSuccess}`;
  const openSources = new Set([...document.querySelectorAll('.source-pages[open]')].map(details=>details.dataset.sourceKey));
  $('source-list').innerHTML = sources.map(source => {
    const message = [source.discoveryNote,source.message].filter(Boolean).join(' ').replace(/\s+/g,' ').trim();
    const shortMessage = message.length > 180 ? `${message.slice(0,177)}…` : message;
    const status = sourceStatus(source);
    const pages = Array.isArray(source.pages) ? source.pages.filter(page=>!isExcludedItem(page,catalog.exclusions)) : [];
    const sourceKey = `${source.name}|${source.url}`;
    const pageDetails = pages.length ? `<details class="source-pages" data-source-key="${e(sourceKey)}"${openSources.has(sourceKey) ? ' open' : ''}><summary>페이지 확인 기록 ${pages.length}건</summary><ol>${pages.map(page=>{
      const address = safeUrl(page.url || page.finalUrl);
      const original = safeUrl(page.url);
      const finalAddress = safeUrl(page.finalUrl);
      let label = address;
      try {const url=new URL(address);label=url.hostname+url.pathname+url.search;} catch {}
      const message = String(page.message || '').replace(/\s+/g,' ').trim().slice(0,180);
      return `<li><a href="${e(address)}" target="_blank" rel="noopener noreferrer">${e(label)}</a><span class="page-check ${e(page.status || '')}">${pageStatus(page)}${page.optional ? ' · 추가 탐색' : ''}</span>${finalAddress !== original && finalAddress !== '#' ? `<span class="redirect-note">최종 주소: ${e(finalAddress)}</span>` : ''}${message ? `<span class="page-check-message">${e(message)}</span>` : ''}</li>`;
    }).join('')}</ol></details>` : '';
    return `<li class="source-entry"><div class="source-description"><a href="${e(safeUrl(source.url))}" target="_blank" rel="noopener noreferrer">${e(source.name || new URL(safeUrl(source.url) === '#' ? 'https://unknown.invalid' : source.url).hostname)}</a>${source.mandatory === true ? `<span class="source-required">지정 ${source.sourceType === 'journal' ? '저널' : '학회'}</span>` : ''}${shortMessage ? `<p class="source-message">${e(shortMessage)}</p>` : ''}${pageDetails}</div><span class="source-status ${status.tone}">${e(status.label)}${source.checkedAt ? `<small>${e(localTimestamp(source.checkedAt))} KST</small>` : ''}</span></li>`;
  }).join('');
}

const areaHashes = {all:'#q1',communications:'#q1/communications',digitalTwin:'#q1/digital-twin',both:'#q1/both'};
function syncLink(replace = true) {
  const q1Hash = areaHashes[state.area];
  $('q1-permalink').setAttribute('href',q1Hash);
  if (replace) history.replaceState(null,'',state.view === 'q1Issues' ? q1Hash : viewHashes[state.view]);
}
function changeView(view, focus = false, updateHash = true) {
  if (!views.includes(view)) return;
  state.view = view;
  syncLink(updateHash);
  document.querySelectorAll('[role="tab"]').forEach(tab => {
    const selected = tab.dataset.view === view;
    tab.classList.toggle('active',selected);
    tab.setAttribute('aria-selected',String(selected));
    tab.tabIndex = selected ? 0 : -1;
    if (selected && focus) tab.focus();
  });
  const conferenceView = view === 'conferences';
  const q1View = view === 'q1Issues';
  $('q1-context').hidden = !q1View;
  $('q1-filters').hidden = !q1View;
  $('results-panel').setAttribute('aria-labelledby',conferenceView ? 'conference-tab' : q1View ? 'q1-tab' : 'issue-tab');
  $('search').placeholder = conferenceView ? '학회명, 장소, 키워드 검색' : '저널명, Special Issue, 키워드 검색';
  $('view-description').textContent = q1View ? 'Q1 근거와 제출 마감이 확인된 공고' : '제출 마감이 남은 공고만 표시됩니다';
  const heading = document.querySelector('.list-heading');
  heading.classList.toggle('issue-heading',!conferenceView);
  heading.innerHTML = conferenceView ? '<span>학회</span><span>개최 일정 · 장소</span><span>접수 중인 논문 제출 마감</span>' : '<span>저널 · Special Issue</span><span>논문 제출 마감</span>';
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
document.querySelectorAll('[role="tab"]').forEach(tab => {
  tab.addEventListener('click',() => changeView(tab.dataset.view));
  tab.addEventListener('keydown',event => {
    if (['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) {
      event.preventDefault();
      const index = views.indexOf(state.view);
      changeView(event.key === 'Home' ? views[0] : event.key === 'End' ? views.at(-1) : views[(index + (event.key === 'ArrowRight' ? 1 : views.length - 1)) % views.length],true);
    }
  });
});
document.querySelectorAll('[data-area]').forEach(button=>button.addEventListener('click',()=>{state.area = button.dataset.area;syncLink();render();}));
$('refresh-button').addEventListener('click',loadData);
$('source-nav').addEventListener('click',() => {$('source-details').open = true;});
$('results').addEventListener('click',event => {
  const action = event.target.closest('[data-action]')?.dataset.action;
  if (action === 'retry') loadData();
  if (action === 'reset') {state.query = '';state.area = 'all';$('search').value = '';syncLink();render();$('search').focus();}
});
document.addEventListener('visibilitychange',() => {
  if (!document.hidden) {render();if (Date.now() - state.loadedAt > 15 * 60_000) loadData();}
});
window.addEventListener('focus',render);
function followHash() {
  const area = Object.keys(areaHashes).find(key=>areaHashes[key] === location.hash);
  if (area) state.area = area;
  const view = area ? 'q1Issues' : views.find(view=>viewHashes[view] === location.hash);
  if (view) changeView(view,false,false);
}
window.addEventListener('hashchange',followHash);
setInterval(() => {if (!document.hidden) render();},60_000);
setInterval(() => {if (!document.hidden) loadData();},30 * 60_000);
followHash();
loadData();
