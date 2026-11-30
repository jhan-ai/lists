const DAY = 86_400_000;

export function dateValue(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const parsed = Date.parse(`${value}T00:00:00Z`);
  return Number.isFinite(parsed) && new Date(parsed).toISOString().slice(0, 10) === value ? parsed : null;
}

// An unspecified date is retained through its complete Anywhere on Earth day.
export function expiryTime(value) {
  const date = dateValue(value);
  if (date !== null) return date + DAY * 1.5 - 1;
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:\d{2})$/.test(value)) return null;
  const instant = Date.parse(value);
  return Number.isFinite(instant) ? instant : null;
}

export function isOpen(value, now = Date.now()) {
  const expiry = expiryTime(value);
  return expiry !== null && now <= expiry;
}

export function activeItems(catalog, view, now = Date.now()) {
  const items = Array.isArray(catalog?.[view]) ? catalog[view] : [];
  return items.filter(item => item && isOpen(view === 'conferences' ? item.endDate : item.deadline, now));
}

export function upcomingDeadlines(item, view, now = Date.now()) {
  const values = view === 'conferences' ? (Array.isArray(item.deadlines) ? item.deadlines : []) : [{date: item.deadline}];
  return values.filter(deadline => isOpen(deadline.date, now) && isSubmissionDeadline(deadline)).sort((a,b) => expiryTime(a.date) - expiryTime(b.date));
}

export function isSubmissionDeadline(deadline) {
  return !/camera[\s-]*ready|final (?:paper|manuscript)|notification|acceptance|revision|registration fee|proposal|최종\s*(?:원고|논문)|카메라|채택|심사\s*결과|수정\s*원고|제안|참가\s*등록/i.test(deadline.label || '');
}

export function selectItems(catalog, {view = 'conferences', query = '', openOnly = false, sort = 'deadline'} = {}, now = Date.now()) {
  const term = query.trim().toLocaleLowerCase();
  const filtered = activeItems(catalog, view, now).filter(item => {
    const haystack = [item.acronym, item.name, item.title, item.location, item.journal, item.publisher, ...(Array.isArray(item.topics) ? item.topics : []), ...(Array.isArray(item.matchedKeywords) ? item.matchedKeywords : [])].filter(Boolean).join(' ').toLocaleLowerCase();
    return (!term || haystack.includes(term)) && (!openOnly || view !== 'conferences' || upcomingDeadlines(item, view, now).length > 0);
  });
  const itemName = item => item.acronym || item.title || item.name || '';
  const next = item => expiryTime(upcomingDeadlines(item, view, now)[0]?.date) ?? Infinity;
  return filtered.sort((a,b) => {
    let difference = 0;
    if (sort === 'name') return itemName(a).localeCompare(itemName(b), 'ko');
    if (sort === 'date' && view === 'conferences') difference = (dateValue(a.startDate) ?? Infinity) - (dateValue(b.startDate) ?? Infinity);
    else difference = next(a) - next(b);
    return (Number.isNaN(difference) ? 0 : difference) || itemName(a).localeCompare(itemName(b), 'ko');
  });
}

export function soonCount(catalog, now = Date.now()) {
  return ['conferences','specialIssues'].reduce((sum,view) => sum + activeItems(catalog,view,now).filter(item => upcomingDeadlines(item,view,now).some(d => expiryTime(d.date) <= now + DAY * 30)).length,0);
}

export function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

export function safeUrl(value) {
  try {const url = new URL(value); return ['https:','http:'].includes(url.protocol) ? url.href : '#';} catch {return '#';}
}

export function formatDate(value) {
  return typeof value === 'string' && dateValue(value.slice(0,10)) !== null ? value.slice(0,10).replaceAll('-','.') : '미정';
}
