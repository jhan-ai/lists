const DAY = 86_400_000;
const DEFAULT_TIMEZONE = 'Asia/Seoul';
const zoneCache = new Map();
const expiryCache = new Map();

function resolveTimezone(value) {
  const raw = typeof value === 'string' ? value.trim() : '';
  if (zoneCache.has(raw)) return zoneCache.get(raw);
  const absent = !raw || /^(unspecified|unknown|n\/?a|tbd|not specified|미정)$/i.test(raw);
  const name = absent ? DEFAULT_TIMEZONE : raw;
  const offsets = {AOE:-720,KST:540,UTC:0,GMT:0,EST:-300,EDT:-240,PST:-480,PDT:-420,CET:60,CEST:120};
  const fixed = /^(?:UTC|GMT)\s*([+-])(\d{1,2})(?::?(\d{2}))?$/i.exec(name);
  let offset = offsets[name.toUpperCase()];
  if (/^anywhere on earth$/i.test(name)) offset = -720;
  if (fixed && Number(fixed[2]) <= 14 && Number(fixed[3] || 0) < 60) offset = (fixed[1] === '+' ? 1 : -1) * (Number(fixed[2]) * 60 + Number(fixed[3] || 0));
  let zone;
  if (offset !== undefined) zone = {offset,label:absent ? '' : offset === -720 ? 'AoE' : name};
  else {
    try {new Intl.DateTimeFormat('en-US',{timeZone:name}).format();zone = {name,label:absent ? '' : name};}
    catch {zone = {offset:540,label:''};}
  }
  zoneCache.set(raw,zone);
  return zone;
}

export function timezoneLabel(value) {return resolveTimezone(value).label;}

export function dateValue(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const parsed = Date.parse(`${value}T00:00:00Z`);
  return Number.isFinite(parsed) && new Date(parsed).toISOString().slice(0, 10) === value ? parsed : null;
}

// Date-only deadlines use their explicit zone, or the displayed KST fallback.
export function expiryTime(value, timezone) {
  const date = dateValue(value);
  if (date !== null) {
    const key = `${value}|${timezone || ''}`;
    if (expiryCache.has(key)) return expiryCache.get(key);
    const zone = resolveTimezone(timezone);
    let expiry;
    if (zone.offset !== undefined) expiry = date + DAY - zone.offset * 60_000 - 1;
    else {
      const formatter = new Intl.DateTimeFormat('en-US',{timeZone:zone.name,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
      const nextMidnight = date + DAY;
      let guess = nextMidnight;
      for (let index=0;index<3;index++) {
        const parts = Object.fromEntries(formatter.formatToParts(new Date(guess)).map(part=>[part.type,part.value]));
        const local = Date.UTC(Number(parts.year),Number(parts.month)-1,Number(parts.day),Number(parts.hour),Number(parts.minute),Number(parts.second));
        guess = nextMidnight - (local - guess);
      }
      expiry = guess - 1;
    }
    expiryCache.set(key,expiry);
    return expiry;
  }
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:\d{2})$/.test(value)) return null;
  if (dateValue(value.slice(0,10)) === null) return null;
  const instant = Date.parse(value);
  return Number.isFinite(instant) ? instant : null;
}

export function isOpen(value, now = Date.now(), timezone) {
  const expiry = expiryTime(value,timezone);
  return expiry !== null && now <= expiry;
}

export function activeItems(catalog, view, now = Date.now()) {
  const items = Array.isArray(catalog?.[view]) ? catalog[view] : [];
  const candidates = items.filter(item => item && !isExcludedItem(item,catalog?.exclusions) && (view !== 'q1Issues' || isVerifiedQ1(item)));
  return (view === 'q1Issues' ? uniqueIssues(candidates) : candidates).filter(item => (view === 'conferences'
    ? isOpen(item.endDate,now) && upcomingDeadlines(item,view,now).length > 0
    : isOpen(item.deadline,now,item.timezone)));
}

export const Q1_AREAS = {communications:'통신',digitalTwin:'디지털 트윈'};
export function issueAreas(item) {
  return [...new Set((Array.isArray(item.areas) ? item.areas : []).filter(area=>Object.hasOwn(Q1_AREAS,area)))];
}
export function isVerifiedQ1(item) {
  const jcr = item.jcr;
  return jcr?.quartile === 'Q1' && Number.isFinite(jcr.jif) && jcr.jif >= 0
    && /^\d{4}$/.test(String(jcr.jifYear)) && Boolean(jcr.jcrEdition)
    && typeof jcr.category === 'string' && Boolean(jcr.category.trim())
    && safeUrl(jcr.evidenceUrl) !== '#' && issueAreas(item).length > 0;
}
function issueIdentity(item) {
  const normalize = value=>String(value || '').normalize('NFKC').toLocaleLowerCase().replace(/\s+/g,' ').trim();
  if (item.journal && item.title) return `${normalize(item.journal)}|${normalize(item.title)}`;
  const url = safeUrl(item.url);
  return url !== '#' ? url.replace(/#.*$/,'') : item.id || item;
}
export function uniqueIssues(items) {
  const seen = new Map();
  for (const item of items) {
    const key = issueIdentity(item);
    const previous = seen.get(key);
    if (!previous) {seen.set(key,item);continue;}
    const newest = Date.parse(item.verifiedAt) > Date.parse(previous.verifiedAt) ? item : previous;
    seen.set(key,{...newest,areas:[...new Set([...issueAreas(previous),...issueAreas(item)])]});
  }
  return [...seen.values()];
}
export function matchesQ1Area(item, area = 'all') {
  const areas = issueAreas(item);
  return area === 'both' ? areas.length === 2 : area === 'all' || areas.includes(area);
}
export function q1AreaCounts(catalog, query = '', now = Date.now()) {
  const items = selectItems(catalog,{view:'q1Issues',query},now);
  return Object.fromEntries(['all','communications','digitalTwin','both'].map(area=>[area,items.filter(item=>matchesQ1Area(item,area)).length]));
}

export function upcomingDeadlines(item, view, now = Date.now()) {
  const values = view === 'conferences' ? (Array.isArray(item.deadlines) ? item.deadlines : []) : [{date:item.deadline,timezone:item.timezone}];
  return values.filter(deadline => deadline && isOpen(deadline.date,now,deadline.timezone) && isSubmissionDeadline(deadline)).sort((a,b) => expiryTime(a.date,a.timezone) - expiryTime(b.date,b.timezone));
}

export function isSubmissionDeadline(deadline) {
  const label = deadline.label || 'Paper submission';
  const track = `${label} ${deadline.track || ''}`;
  return !/\bwork[\s_-]*shops?\b|\bspecial[\s_-]*sessions?\b|워크[숍샵]|특별\s*세션|스페셜\s*세션/i.test(track)
    && !/camera[\s-]*ready|final (?:paper|manuscript|submission|version)|notification|acceptance|revis(?:ion|ed)|registration fee|proposal|최종\s*(?:원고|논문|제출)|카메라|채택|심사\s*결과|수정\s*원고|제안|참가\s*등록/i.test(label)
    && /paper|manuscript|abstract|poster|demo|recent results|논문|원고|초록|포스터|데모/i.test(label);
}

export function isExcludedItem(item, policy = {}) {
  const publisher = String(item.publisher || '').trim().toLowerCase();
  if ((policy.publishers || []).some(name=>String(name).toLowerCase() === publisher)) return true;
  const urls = [item.url,item.sourceUrl,item.finalUrl].filter(Boolean);
  if (urls.some(value=>{
    try {
      const host = new URL(value).hostname.toLowerCase();
      return (policy.domains || []).some(value=>{const domain=String(value).toLowerCase();return host===domain || host.endsWith(`.${domain}`);});
    } catch {return false;}
  })) return true;
  const journalName = value=>String(value || '').split(' · ')[0].toLowerCase().replace(/[^a-z0-9]/g,'');
  if ((policy.journals || []).some(rule=>{
    const names = [rule.name,...(rule.aliases || [])].map(journalName).filter(Boolean);
    if ([item.journal,item.name].some(value=>names.includes(journalName(value)))) return true;
    return urls.some(value=>{
      try {
        const target = new URL(value);
        return (rule.urlPrefixes || []).some(prefix=>{
          const base = new URL(prefix);
          const path = base.pathname.replace(/\/+$/,'');
          return target.origin === base.origin && (target.pathname === path || target.pathname.startsWith(`${path}/`));
        });
      } catch {return false;}
    });
  })) return true;
  const identity = [item.id,item.acronym,item.name,...urls].filter(Boolean).join(' ');
  const words = value=>String(value).toLowerCase().replace(/\b(?:the|on|of|and)\b/g,'').replace(/[^a-z0-9]/g,'');
  return (policy.conferences || []).some(rule=>{
    const acronym=String(rule.acronym || '').replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
    return (acronym && new RegExp(`\\b${acronym}(?:20\\d{2})?\\b`,'i').test(identity))
      || (rule.aliases || []).some(alias=>words(alias) && words(identity).includes(words(alias)));
  });
}

export function selectItems(catalog, {view = 'conferences', query = '', area = 'all'} = {}, now = Date.now()) {
  const term = query.trim().toLocaleLowerCase();
  const filtered = activeItems(catalog, view, now).filter(item => {
    const haystack = [item.acronym, item.name, item.title, item.location, item.journal, item.publisher, ...(view === 'q1Issues' ? [item.jcr?.category,item.scopeSummary,item.note,...issueAreas(item).map(area=>Q1_AREAS[area])] : []), ...(Array.isArray(item.topics) ? item.topics : []), ...(Array.isArray(item.matchedKeywords) ? item.matchedKeywords : [])].filter(Boolean).join(' ').toLocaleLowerCase();
    return (!term || haystack.includes(term)) && (view !== 'q1Issues' || matchesQ1Area(item,area));
  });
  const itemName = item => item.acronym || item.title || item.name || '';
  const next = item => {const first = upcomingDeadlines(item,view,now)[0];return expiryTime(first?.date,first?.timezone) ?? Infinity;};
  return filtered.sort((a,b) => (next(a) - next(b)) || itemName(a).localeCompare(itemName(b),'ko'));
}

export function soonCount(catalog, now = Date.now()) {
  const conferences = activeItems(catalog,'conferences',now).filter(item=>upcomingDeadlines(item,'conferences',now).some(d=>expiryTime(d.date,d.timezone) <= now + DAY * 30));
  const issues = uniqueIssues(['specialIssues','q1Issues'].flatMap(view=>activeItems(catalog,view,now).filter(item=>expiryTime(item.deadline,item.timezone) <= now + DAY * 30)));
  return conferences.length + issues.length;
}

export function nextExpiry(catalog, now = Date.now()) {
  const times = ['conferences','specialIssues','q1Issues'].flatMap(view => activeItems(catalog,view,now).flatMap(item => [
    ...(view === 'conferences' ? [expiryTime(item.endDate)] : []),
    ...upcomingDeadlines(item,view,now).map(d=>expiryTime(d.date,d.timezone))
  ])).filter(time => time !== null && time >= now);
  return times.length ? Math.min(...times) : null;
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
