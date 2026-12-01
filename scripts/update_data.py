#!/usr/bin/env python3
"""Discover official communications events and WLAN CFPs without API keys.

Run from any directory: python scripts/update_data.py
--offline rebuilds from saved evidence; --as-of makes expiry deterministic.
Dates without an explicit time expire at the end of that date in UTC-12 (AoE).
Publisher HTTP restrictions are respected: blocked pages are reported, never
bypassed. A partially failed crawl retains previously verified records.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, time, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import threading
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse, urldefrag
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc
AOE = timezone(timedelta(hours=-12))
MONTHS = {name.lower(): number for number, name in enumerate(
    ["", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
) if name}
MONTHS.update({key[:3]: value for key, value in list(MONTHS.items())})
MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
DATE_RE = re.compile(rf"\b(?:(?P<iso>20\d{{2}}-\d{{2}}-\d{{2}})|(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?\s+(?P<m1>{MONTH})[,\s]+(?P<y1>20\d{{2}})|(?P<m2>{MONTH})\s+(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?[,\s]+(?P<y2>20\d{{2}}))\b", re.I)
KEYWORDS = [("IEEE 802.11", r"\b(?:IEEE\s*)?802\.11[a-z]*\b"),
            ("WLAN", r"\bWLANs?\b"), ("Wireless LAN", r"\bwireless\s+(?:local[\s-]+area\s+networks?|LANs?)\b"),
            ("Wi-Fi", r"\bwi[\s‐‑–-]?fi(?:[\s-]*[678])?\b")]
SERIES = [("GLOBECOM", "global communications"), ("ICC", "international conference on communications"),
          ("INFOCOM", "computer communications"), ("WCNC", "wireless communications and networking"),
          ("CCNC", "consumer communications"), ("PIMRC", "personal, indoor and mobile"),
          ("SECON", "sensing, communication, and networking"), ("DySPAN", "dynamic spectrum"),
          ("NOMS", "network operations and management"), ("ICMLCN", "machine learning for communication"),
          ("HPSR", "high-performance switching"), ("SmartGridComm", "computing technologies for smart grids"),
          ("HEALTHCOM", "e-health networking"), ("MeditCom", "mediterranean conference"),
          ("ANTS", "advanced networks and telecommunications"), ("LANMAN", "local and metropolitan"),
          ("NetSoft", "network softwarization")]


def clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def canonical(url):
    p = urlparse(urldefrag(url)[0])
    return (p.netloc.lower().removeprefix("www.") + p.path).rstrip("/")


def safe_url(url):
    p = urlparse(url)
    return p.scheme in {"https", "http"} and bool(p.netloc) and not p.username


def stamp(now):
    return now.astimezone(UTC).isoformat().replace("+00:00", "Z")


def parse_dates(text):
    found = []
    for m in DATE_RE.finditer(clean(text)):
        try:
            if m["iso"]:
                value = date.fromisoformat(m["iso"])
            else:
                day = int(m["d1"] or m["d2"])
                month = MONTHS[(m["m1"] or m["m2"]).lower().rstrip(".")]
                value = date(int(m["y1"] or m["y2"]), month, day)
            found.append(value.isoformat())
        except ValueError:
            continue
    return list(dict.fromkeys(found))


def parse_date_range(text):
    """Only complete dates / explicitly written ranges, never infer a year."""
    text = clean(text).replace("–", "-").replace("—", "-")
    patterns = [
        rf"\b({MONTH})\s+(\d{{1,2}})\s*-\s*(\d{{1,2}})[,\s]+(20\d{{2}})\b",
        rf"\b(\d{{1,2}})\s*-\s*(\d{{1,2}})\s+({MONTH})[,\s]+(20\d{{2}})\b",
        rf"\b(\d{{1,2}})\s+({MONTH})\s*(?:-|to)\s*(\d{{1,2}})\s+({MONTH})[,\s]+(20\d{{2}})\b",
        rf"\b({MONTH})\s+(\d{{1,2}})\s*(?:-|to)\s*({MONTH})\s+(\d{{1,2}})[,\s]+(20\d{{2}})\b",
    ]
    for index, pattern in enumerate(patterns):
        m = re.search(pattern, text, re.I)
        if not m:
            continue
        g = m.groups()
        try:
            if index == 0:
                start, end = date(int(g[3]), MONTHS[g[0].lower().rstrip(".")], int(g[1])), date(int(g[3]), MONTHS[g[0].lower().rstrip(".")], int(g[2]))
            elif index == 1:
                start, end = date(int(g[3]), MONTHS[g[2].lower().rstrip(".")], int(g[0])), date(int(g[3]), MONTHS[g[2].lower().rstrip(".")], int(g[1]))
            elif index == 2:
                start, end = date(int(g[4]), MONTHS[g[1].lower().rstrip(".")], int(g[0])), date(int(g[4]), MONTHS[g[3].lower().rstrip(".")], int(g[2]))
            else:
                start, end = date(int(g[4]), MONTHS[g[0].lower().rstrip(".")], int(g[1])), date(int(g[4]), MONTHS[g[2].lower().rstrip(".")], int(g[3]))
            if start <= end and (end - start).days < 31:
                return start.isoformat(), end.isoformat()
        except ValueError:
            pass
    dates = parse_dates(text)
    if len(dates) == 2 and dates[0] <= dates[1] and (date.fromisoformat(dates[1]) - date.fromisoformat(dates[0])).days < 31:
        return dates[0], dates[1]
    return None


def active_until(value, now):
    try:
        expires = datetime.combine(date.fromisoformat(value) + timedelta(days=1), time(), AOE)
        return now < expires
    except (ValueError, TypeError):
        return False


def matches_wlan(text):
    return [label for label, expression in KEYWORDS if re.search(expression, text, re.I)]


def soup_for(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.select("script:not([type='application/ld+json']), style, nav, footer, aside, del, s"):
        tag.decompose()
    return soup


def body_for(soup):
    return soup.find("main") or soup.find("article") or soup


def extract_deadlines(soup, source_url):
    """Extract labelled submissions; never mistake camera-ready/revisions for CFP."""
    body = body_for(soup)
    page_heading = " ".join(node.get_text(" ", strip=True) for node in soup.select("title, h1"))
    recent_results_page = bool(re.search(r"recent[\s_/-]*results|late[\s_/-]*breaking", source_url + " " + page_heading, re.I))
    # Use the smallest DOM block containing both a milestone and complete date.
    # A flat text stream loses whether the date belongs before or after a label.
    milestone = r"submission|papers?\s+(?:due|deadline)|abstract.*deadline|proposal.*(?:due|deadline)"
    snippets = []
    for element in body.find_all(["p", "li", "tr", "div", "header", "section"]):
        text = clean(element.get_text(" ", strip=True))
        if not (8 < len(text) < 600) or not re.search(milestone, text, re.I) or not parse_dates(text):
            continue
        if any(re.search(milestone, child.get_text(" ", strip=True), re.I) and parse_dates(child.get_text(" ", strip=True))
               for child in element.find_all(["p", "li", "tr", "div", "header", "section"])):
            continue
        # Multiple labelled dates in a paragraph are often separated with BR.
        pieces = re.split(r"<br\s*/?>", element.decode_contents(), flags=re.I)
        snippets.extend(clean(BeautifulSoup(piece, "html.parser").get_text(" ", strip=True)) for piece in pieces)
    candidates = []
    for snippet in snippets:
        if not re.search(r"submission|papers?\s+(?:due|deadline)|abstract.*deadline|proposal.*(?:due|deadline)", snippet, re.I):
            continue
        if len(re.findall(r"\bsubmission\b", snippet, re.I)) > 1 and not re.search(r"extended|firm deadline", snippet, re.I):
            continue
        # A snippet with two different milestones is ambiguous; use a smaller one.
        if re.search(r"camera.ready|final\s+(?:paper|manuscript|submission)|revis(?:ed|ion)|acceptance|notification|publication date|submission.{0,12}(?:opens|opening)", snippet, re.I):
            continue
        values = parse_dates(snippet)
        if not values:
            continue
        if re.search(r"recent.results|late.breaking", snippet, re.I) or (recent_results_page and not re.search(r"workshop|tutorial|proposal", snippet, re.I)):
            label = "Recent results paper"
        elif re.search(r"workshop", snippet, re.I):
            label = "Workshop proposal" if "proposal" in snippet.lower() else "Workshop paper"
        elif re.search(r"tutorial", snippet, re.I):
            label = "Tutorial proposal"
        elif re.search(r"abstract", snippet, re.I):
            label = "Abstract"
        elif re.search(r"demo|poster", snippet, re.I):
            label = "Poster / Demo"
        elif re.search(r"proposal", snippet, re.I):
            label = "Proposal"
        else:
            label = "Paper submission"
        # Extended dates usually follow the original date in the same block.
        candidate = {"label": label, "date": max(values), "sourceUrl": source_url}
        if re.search(r"\bAoE\b|anywhere on earth", snippet, re.I):
            candidate["timezone"] = "AoE"
        candidates.append((candidate, bool(re.search(r"regular|full(?:/short)?\s+paper|technical\s+paper|symposium", snippet, re.I))))
    specialized = {item["date"] for item, _ in candidates if item["label"] == "Recent results paper"}
    result = {}
    for candidate, explicit_main in candidates:
        label = candidate["label"]
        # An announcement may omit 'recent results' from a generic sentence.
        # Do not let that generic duplicate replace the regular-paper deadline.
        if label == "Paper submission" and candidate["date"] in specialized and not explicit_main:
            continue
        previous = result.get(label)
        if previous is None or candidate["date"] > previous["date"]:
            result[label] = candidate
    return sorted(result.values(), key=lambda d: (d["date"], d["label"]))


def event_identity(record):
    acronym = re.sub(r"20\d{2}", "", record.get("acronym", "").lower().replace("ieee", "").replace("acm", ""))
    acronym = re.sub(r"[^a-z0-9]", "", acronym)
    year = record.get("startDate", "")[:4]
    return acronym, year


def acronym_for(title):
    head = title.split(":", 1)[0]
    if ":" in title and len(head) < 60:
        return re.sub(r"\s+20\d{2}\b", "", head).strip()
    for name, fragment in SERIES:
        if fragment in title.lower():
            return "IEEE " + name
    return re.sub(r"\s+20\d{2}\b", "", title).strip()


def parse_comsoc_event(html, url, now):
    soup = soup_for(html)
    heading = soup.find("h1")
    details = soup.select_one(".event-detail-wrapper")
    if not heading or not details:
        return None
    title = clean(heading.get_text(" ", strip=True))
    dates = [t.get("datetime", "")[:10] for t in details.select(".smart-date--date time[datetime]")]
    if not dates:
        date_field = details.select_one(".field--with-label")
        dates = list(parse_date_range(date_field.get_text(" ", strip=True)) or []) if date_field else []
    if not dates or not all(re.fullmatch(r"20\d{2}-\d{2}-\d{2}", d) for d in dates):
        return None
    start, end = dates[0], dates[-1]
    title_year = re.search(r"\b(20\d{2})\b", title)
    if (title_year and start[:4] != title_year[1]) or end < start:
        return None
    location = "To be announced"
    for field in details.select(".field--with-label"):
        label, content = field.select_one(".field__label"), field.select_one(".field__content--with-label-inline")
        if label and content and clean(label.get_text()) == "Location":
            location = clean(content.get_text(" ", strip=True))
    official = soup.select_one(".field--name-field-link a[href]")
    official_url = urljoin(url, official["href"]) if official else url
    acronym = acronym_for(title)
    return {"id": "conf-" + re.sub(r"[^a-z0-9]+", "-", acronym.lower()).strip("-") + "-" + start[:4],
            "acronym": acronym, "name": title.split(":", 1)[-1].strip(), "location": location,
            "startDate": start, "endDate": end, "url": official_url, "sourceUrl": url,
            "deadlines": [], "topics": ["Communications"], "verifiedAt": stamp(now),
            "dateStatus": "confirmed"}


def parse_generic_event(html, url, series_name, year, now):
    soup = soup_for(html)
    # JSON-LD is unambiguous and preferred to free prose.
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.string or script.get_text())
        except (ValueError, TypeError):
            continue
        stack = data if isinstance(data, list) else [data]
        for item in stack:
            if not isinstance(item, dict):
                continue
            if "@graph" in item:
                stack.extend(item["@graph"])
            if "Event" not in str(item.get("@type", "")):
                continue
            start, end = str(item.get("startDate", ""))[:10], str(item.get("endDate", ""))[:10]
            if parse_dates(start) and parse_dates(end) and start[:4] == str(year):
                location = item.get("location", {})
                address = location.get("address", {}) if isinstance(location, dict) else {}
                loc = ", ".join(str(address[k]) for k in ["addressLocality", "addressCountry"] if address.get(k)) if isinstance(address, dict) else str(address)
                return new_generic_event(series_name, year, start, end, loc or "To be announced", url, now)
    # Conference templates put date and location in a dedicated header/banner.
    for selector in [".conference-date", ".conference-dates", ".event-date", ".header-date", ".dates", "header", "#header", "#banner", ".hero", ".jumbotron", "main"]:
        region = soup.select_one(selector)
        if not region:
            continue
        text = clean(region.get_text(" ", strip=True))[:500 if selector == "main" else 2500]
        if selector == "main" and re.search(r"submission|deadline|rebuttal", text, re.I):
            continue
        span = parse_date_range(text)
        if span and span[0][:4] == str(year) and not re.search(r"(?:deadline|submission).{0,35}" + re.escape(span[0]), text, re.I):
            # Require the page itself to identify the requested edition.
            if str(year) not in clean(soup.get_text(" ", strip=True))[:6000]:
                return None
            loc = soup.select_one(".conference-location, .event-location, .header-location, .location")
            return new_generic_event(series_name, year, *span, clean(loc.get_text(" ", strip=True)) if loc else "To be announced", url, now)
    # WordPress-based VTC pages describe the event in an explicit sentence.
    for p in soup.find_all(["p", "h1", "h2", "h3"]):
        text = clean(p.get_text(" ", strip=True))
        if len(text) > 1300 or not re.search(r"(?:conference|symposium|workshop).{0,160}will (?:be held|take place)", text, re.I):
            continue
        span = parse_date_range(text)
        if span and span[0][:4] == str(year):
            location = "To be announced"
            match = re.search(r"will (?:be held|take place) in (.{3,90}?)(?=\s+(?:on\s+)?\d{1,2}\s*[-–]|\.|$)", text, re.I)
            if match:
                location = clean(match[1]).rstrip(",")
            return new_generic_event(series_name, year, *span, location, url, now)
    return None


def new_generic_event(name, year, start, end, location, url, now):
    return {"id": "conf-" + re.sub(r"[^a-z0-9]+", "-", name.lower()) + "-" + str(year),
            "acronym": name, "name": f"{name} {year}", "location": location, "startDate": start,
            "endDate": end, "url": url, "sourceUrl": url, "deadlines": [], "topics": ["Communications"],
            "verifiedAt": stamp(now), "dateStatus": "confirmed"}


def conference_links(html, url):
    soup = soup_for(html)
    found = []
    for a in soup.select("article.node--type-event h6 a[href], article.node--type-event h3 a[href]"):
        found.append(urljoin(url, a["href"]))
    return list(dict.fromkeys(found))


def issue_candidates(html, source, now):
    soup = soup_for(html)
    result, closed = [], []
    if source["kind"] == "comsoc":
        tables = soup.find_all("table")
        if not tables:
            raise ValueError("Expected CFP table was not found; source layout may have changed")
        for table in tables:
            for row in table.select("tbody tr"):
                cells = row.find_all("td")
                a = row.find("a", href=True)
                if len(cells) < 3 or not a:
                    continue
                url = urljoin(source["url"], a["href"])
                text = clean(cells[-1].get_text(" ", strip=True))
                if re.search(r"closed|discontinued", text, re.I):
                    closed.append(canonical(url))
                    continue
                dates = parse_dates(text)
                if dates:
                    if active_until(dates[-1], now):
                        result.append({"url": url, "title": clean(a.get_text(" ", strip=True)), "deadline": dates[-1]})
                    else:
                        closed.append(canonical(url))
    else:
        for a in body_for(soup).select("a[href]"):
            url = urljoin(source["url"], a["href"])
            if urlparse(url).netloc != urlparse(source["url"]).netloc:
                continue
            if re.search(r"/(?:special_issues|special-issue|special-issues|collections|about/call-for-papers)/[^/?#]+", url) and canonical(url) != canonical(source["url"]):
                result.append({"url": url, "title": clean(a.get_text(" ", strip=True))})
    return list({canonical(row["url"]): row for row in result}.values()), closed


def issue_scope(soup):
    body = body_for(soup)
    # Only scope/introduction text, not related articles, editor biographies, nav.
    for heading in body.find_all(re.compile(r"^h[1-6]$")):
        if re.search(r"^(?:scope|special issue information|about this collection|collection overview)$", clean(heading.get_text()), re.I):
            parts = []
            for node in heading.next_siblings:
                if getattr(node, "name", None) and re.fullmatch(r"h[1-6]", node.name):
                    break
                parts.append(node.get_text(" ", strip=True) if hasattr(node, "get_text") else str(node))
            if clean(" ".join(parts)):
                return clean(" ".join(parts))
    text = clean(body.get_text(" ", strip=True))
    text = re.split(r"(?:Guest Editors?|Guest editor biographies|About the editors|Published Papers|Related collections)", text, flags=re.I)[0]
    return text[:16000]


def parse_issue(html, candidate, source, now):
    soup = soup_for(html)
    heading = soup.find("h1")
    title = clean(heading.get_text(" ", strip=True)) if heading else candidate.get("title", "")
    title = re.sub(r"^(?:Special Issue\s*[-:|]\s*)", "", title, flags=re.I)
    scope = issue_scope(soup)
    matched = matches_wlan(title + " " + scope)
    if not matched or not title:
        return None
    deadlines = extract_deadlines(soup, candidate["url"])
    paper_dates = [d["date"] for d in deadlines if d["label"] == "Paper submission"]
    # The publisher directory is authoritative for a closed/extended submission.
    deadline = candidate.get("deadline") or (max(paper_dates) if paper_dates else None)
    if not deadline:
        return None
    return {"id": "si-" + hashlib.sha256(canonical(candidate["url"]).encode()).hexdigest()[:14],
            "title": title, "journal": source["journal"], "publisher": source["publisher"],
            "deadline": deadline, "url": candidate["url"], "sourceUrl": candidate["url"],
            "topics": ["Wireless LAN"], "matchedKeywords": matched, "verifiedAt": stamp(now)}


class Fetcher:
    def __init__(self, now, max_requests=350):
        self.now = now
        self.max_requests = max_requests
        self.cache = {}
        self.lock = threading.Lock()
        self.requests = 0

    def get(self, url):
        if not safe_url(url):
            raise ValueError("Unsupported URL")
        with self.lock:
            if url in self.cache:
                saved = self.cache[url]
                if isinstance(saved, Exception):
                    raise saved
                return saved
            if self.requests >= self.max_requests:
                raise RuntimeError("Daily request budget reached")
            self.requests += 1
        try:
            req = Request(url, headers={"User-Agent": "CommunicationsResearchCalendar/1.0 (+https://jhan-ai.github.io/lists/)", "Accept": "text/html,application/xhtml+xml"})
            with urlopen(req, timeout=18) as response:
                kind = response.headers.get("Content-Type", "")
                if "html" not in kind and "text" not in kind:
                    raise ValueError("Non-HTML source; manual verification required")
                raw = response.read(3_000_001)
                if len(raw) > 3_000_000:
                    raise ValueError("Source exceeded page-size limit")
                value = raw.decode(response.headers.get_content_charset() or "utf-8", errors="replace")
                if re.search(r"<title>\s*(?:Just a moment|Access Denied|Attention Required|Robot Check)", value, re.I):
                    raise ValueError("Publisher access restriction")
            with self.lock:
                self.cache[url] = value
            return value
        except (HTTPError, URLError, TimeoutError, ValueError, OSError) as exc:
            with self.lock:
                self.cache[url] = exc
            raise


def source_report(source, now, count=0, errors=None):
    errors = errors or []
    return {"name": source["name"], "url": source["url"], "status": "error" if errors else "ok",
            "checkedAt": stamp(now), "recordsFound": count,
            **({"message": "; ".join(errors)[:800]} if errors else {})}


def enrich_event(event, fetcher):
    errors = []
    url = event["url"]
    try:
        html = fetcher.get(url)
    except Exception as exc:
        return event, [f"{url}: {short_error(exc)}"]
    soup = soup_for(html)
    deadlines = extract_deadlines(soup, url)
    links = []
    for a in soup.select("a[href]"):
        label = clean(a.get_text(" ", strip=True)) + " " + a["href"]
        target = urljoin(url, a["href"])
        if urlparse(target).netloc != urlparse(url).netloc or target.lower().endswith(".pdf"):
            continue
        if re.search(r"important.?dates|call.?for.?papers|call.?symposium.?papers|call.?workshop.?papers|submission.?deadline", label, re.I):
            links.append(target)
    for target in list(dict.fromkeys(links))[:4]:
        try:
            deadlines.extend(extract_deadlines(soup_for(fetcher.get(target)), target))
        except Exception as exc:
            errors.append(f"{target}: {short_error(exc)}")
    by_label = {}
    for item in deadlines:
        if item["date"] > event["startDate"]:
            continue
        if item["label"] not in by_label or item["date"] > by_label[item["label"]]["date"]:
            by_label[item["label"]] = item
    if by_label:
        if ("Paper submission" in by_label and "Recent results paper" in by_label
                and by_label["Paper submission"]["date"] == by_label["Recent results paper"]["date"]):
            del by_label["Paper submission"]
        event["deadlines"] = list(by_label.values())
        event["deadlinesVerifiedAt"] = stamp(fetcher.now)
    return event, errors


def short_error(exc):
    if isinstance(exc, HTTPError):
        return f"HTTP {exc.code}"
    return clean(str(exc))[:160]


def collect_directory(source, fetcher):
    results, errors, seen = [], [], set()
    try:
        next_url = source["url"]
        for _ in range(source.get("maxPages", 1)):
            html = fetcher.get(next_url)
            urls = conference_links(html, next_url)
            if not urls:
                raise ValueError("Expected conference cards were not found; source layout may have changed")
            page_events = []
            for url in urls:
                if url in seen:
                    continue
                seen.add(url)
                try:
                    event = parse_comsoc_event(fetcher.get(url), url, fetcher.now)
                    if event:
                        failures = []
                        if active_until(event["endDate"], fetcher.now):
                            event, failures = enrich_event(event, fetcher)
                            page_events.append(event)
                        results.append(event)
                        errors.extend(failures)
                except Exception as exc:
                    errors.append(f"{url}: {short_error(exc)}")
            # The directory sorts newest first. Stop once all events are past.
            if not page_events:
                break
            soup = soup_for(html)
            more = soup.select_one(".pager__item--next a[href], .pager__item a[rel='next']")
            if not more:
                more = soup.find("a", string=re.compile(r"Load More Results", re.I))
            if not more:
                break
            next_url = urljoin(next_url, more["href"])
    except Exception as exc:
        errors.append(short_error(exc))
    return results, source_report(source, fetcher.now, len(results), errors)


def collect_series(source, fetcher):
    results, errors = [], []
    # Three editions: includes future announcements without hard-coded years.
    for year in range(fetcher.now.year, fetcher.now.year + 3):
        url = source["url"].format(year=year)
        try:
            html = fetcher.get(url)
            event = parse_generic_event(html, url, source["name"], year, fetcher.now)
            if event:
                failures = []
                if active_until(event["endDate"], fetcher.now):
                    event, failures = enrich_event(event, fetcher)
                results.append(event)
                errors.extend(failures)
        except Exception as exc:
            # Future sites routinely do not exist. Still make the limit visible.
            errors.append(f"{year}: {short_error(exc)}")
    report_source = {**source, "url": source["url"].format(year=fetcher.now.year + 1)}
    return results, source_report(report_source, fetcher.now, len(results), errors)


def collect_journal(source, fetcher):
    results, errors, closed = [], [], []
    try:
        candidates, closed = issue_candidates(fetcher.get(source["url"]), source, fetcher.now)
        if len(candidates) > 60:
            errors.append("Only the first 60 CFP detail pages were checked; source has more candidates")
        for item in candidates[:60]:
            try:
                record = parse_issue(fetcher.get(item["url"]), item, source, fetcher.now)
                if record:
                    if active_until(record["deadline"], fetcher.now):
                        results.append(record)
                    else:
                        closed.append(canonical(record["url"]))
            except Exception as exc:
                errors.append(f"{item['url']}: {short_error(exc)}")
    except Exception as exc:
        errors.append(short_error(exc))
    return results, source_report(source, fetcher.now, len(results), errors), closed


def normalize_timezone_fields(record):
    """Omit legacy placeholders while retaining timezones backed by evidence."""
    normalized = dict(record)
    for field in ("timezone", "deadlineTimezone"):
        if clean(normalized.get(field)).casefold() == "unspecified":
            normalized.pop(field)
    if "deadlines" in normalized:
        normalized["deadlines"] = [normalize_timezone_fields(item) for item in normalized["deadlines"]]
    return normalized


def merge_records(seed, previous, fresh, field, now, closed=()):
    """Saved evidence beats seeds; new evidence updates it; failures retain it."""
    merged = {}
    def key(record):
        if field != "conferences":
            return canonical(record.get("url", ""))
        identity = event_identity(record)
        urls = {canonical(record.get(name, "")) for name in ["url", "sourceUrl"]} - {""}
        for old_key, old in merged.items():
            old_urls = {canonical(old.get(name, "")) for name in ["url", "sourceUrl"]} - {""}
            if identity[1] == old.get("startDate", "")[:4] and urls & old_urls:
                return old_key
        return identity
    def deadline_key(label):
        for pattern, category in [(r"camera.ready|final|최종", "final"), (r"revis|수정", "revision"),
                                  (r"recent.results|late.breaking", "recent-results"),
                                  (r"workshop|워크[숍샵]", "workshop"), (r"tutorial|튜토리얼", "tutorial"),
                                  (r"abstract|초록", "abstract"), (r"demo|poster|데모|포스터", "poster"),
                                  (r"paper|manuscript|논문|원고", "paper")]:
            if re.search(pattern, label, re.I):
                track = " ".join(re.findall(r"\([^)]*\)|\b(?:summer|winter|spring|fall|round\s*\d+)\b", label, re.I)).lower()
                return category + ("-proposal" if re.search(r"proposal|제안", label, re.I) else "") + track
        return label.lower()
    for record in [*seed.get(field, []), *previous.get(field, [])]:
        merged[key(record)] = {**record}
    for record in fresh:
        k = key(record)
        old = merged.get(k, {})
        new = {**old, **record}
        if field == "conferences":
            # Directory discovery should not erase a verified venue or deadlines.
            if record.get("location") == "To be announced" and old.get("location"):
                new["location"] = old["location"]
            deadline_map = {deadline_key(d["label"]): d for d in old.get("deadlines", [])}
            for item in record.get("deadlines", []):
                deadline_map[deadline_key(item["label"])] = item
            new["deadlines"] = sorted(deadline_map.values(), key=lambda d: (d["date"], d["label"]))
            new["id"] = old.get("id", new["id"])
            # More detailed seeded names remain useful when generic site has only acronym.
            if len(new["name"]) < len(old.get("name", "")):
                new["name"] = old["name"]
        else:
            new["id"] = old.get("id", new["id"])
        new["stale"] = False
        if field == "conferences" and not re.search(r"\b20\d{2}\b", new.get("acronym", "")):
            new["acronym"] = new["acronym"] + " " + new["startDate"][:4]
        merged[k] = new
    fresh_keys = {key(record) for record in fresh}
    output = []
    for k, record in merged.items():
        expires = record.get("endDate") if field == "conferences" else record.get("deadline")
        retired_key = "|".join(event_identity(record)) if field == "conferences" else canonical(record.get("url", ""))
        if not active_until(expires, now) or retired_key in closed:
            continue
        if k not in fresh_keys:
            record["stale"] = True
        output.append(normalize_timezone_fields(record))
    return sorted(output, key=lambda r: (r.get("startDate", r.get("deadline", "")), r.get("name", r.get("title", ""))))


def read_json(path):
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig") as file:
        return json.load(file)


def run(now, offline=False, max_requests=350):
    seed = read_json(ROOT / "data" / "seed.json")
    previous = read_json(ROOT / "data" / "catalog.json")
    config = read_json(ROOT / "config" / "sources.json")
    conferences, issues, reports = [], [], []
    closed = list(previous.get("closedIssueUrls", []))
    retired_conferences = set(previous.get("retiredConferenceKeys", []))
    closed_this_run = set()
    fetcher = Fetcher(now, max_requests)
    if not offline:
        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = {}
            for src in config["conferenceDirectories"]:
                futures[pool.submit(collect_directory, src, fetcher)] = "conferences"
            for src in config["conferenceSeries"]:
                futures[pool.submit(collect_series, src, fetcher)] = "conferences"
            for src in config["journalDirectories"]:
                futures[pool.submit(collect_journal, src, fetcher)] = "specialIssues"
            for future in as_completed(futures):
                result = future.result()
                if futures[future] == "conferences":
                    conferences.extend(result[0])
                else:
                    issues.extend(result[0])
                    closed.extend(result[2])
                    closed_this_run.update(result[2])
                reports.append(result[1])
                print(f"{result[1]['status'].upper():5} {result[1]['name']}: {result[1]['recordsFound']} records", flush=True)
        # Refresh known conference pages even when a changing landing-page
        # template prevents automatic extraction of the next year's venue.
        known_events = {event_identity(item): item for item in [*seed.get("conferences", []), *previous.get("conferences", [])]}
        seen_events = {event_identity(item) for item in conferences}
        for key, old in known_events.items():
            if key in seen_events or not active_until(old.get("endDate"), now):
                continue
            refreshed, failures = enrich_event({**old}, fetcher)
            if not failures and refreshed.get("deadlinesVerifiedAt") == stamp(now):
                refreshed["verifiedAt"] = stamp(now)
                conferences.append(refreshed)
            elif not failures:
                failures = ["No labelled submission dates parsed; previous evidence retained"]
            reports.append(source_report({"name": old["acronym"], "url": old["url"]}, now, int(not failures), failures))
        # Refresh manually verified CFPs as well, so extensions on sources whose
        # discovery pages are unavailable can still be detected.
        known = {canonical(item["url"]): item for item in [*seed.get("specialIssues", []), *previous.get("specialIssues", [])]}
        for old in known.values():
            if canonical(old["url"]) in closed_this_run or any(canonical(i["url"]) == canonical(old["url"]) for i in issues):
                continue
            source = {"name": old["journal"], "journal": old["journal"], "publisher": old["publisher"], "url": old["url"]}
            try:
                html = fetcher.get(old["url"])
                item = parse_issue(html, {"url": old["url"], "title": old["title"]}, source, now)
                if item:
                    if active_until(item["deadline"], now):
                        issues.append(item)
                    else:
                        closed.append(canonical(old["url"]))
                elif re.search(r"submissions?\s+(?:are\s+)?closed|closed\s+for\s+submissions", body_for(soup_for(html)).get_text(" ", strip=True), re.I):
                    closed.append(canonical(old["url"]))
                else:
                    raise ValueError("Could not verify WLAN scope and manuscript deadline; previous evidence retained")
                reports.append(source_report(source, now, int(bool(item))))
            except Exception as exc:
                reports.append(source_report(source, now, 0, [short_error(exc)]))
    else:
        reports = previous.get("sources", [])
    # Positive reopening evidence supersedes an earlier closure. Retain closure
    # tombstones across failed runs so old seed deadlines cannot reappear.
    reopened = {canonical(item["url"]) for item in issues}
    closed = sorted(set(closed) - reopened)
    for item in conferences:
        identity = "|".join(event_identity(item))
        if active_until(item.get("endDate"), now):
            retired_conferences.discard(identity)
        else:
            retired_conferences.add(identity)
    active_conf = merge_records(seed, previous, conferences, "conferences", now, retired_conferences)
    active_issues = merge_records(seed, previous, issues, "specialIssues", now, closed)
    successful = any(report["status"] == "ok" for report in reports) and not offline
    # 'lastSuccessfulUpdate' means all configured sources succeeded. A partial
    # refresh has its own timestamp so a failed publisher cannot look healthy.
    complete = bool(reports) and all(report["status"] == "ok" for report in reports) and not offline
    catalog = {"schemaVersion": 1, "generatedAt": stamp(now),
               "lastSuccessfulUpdate": stamp(now) if complete else previous.get("lastSuccessfulUpdate"),
               "lastPartialUpdate": stamp(now) if successful else previous.get("lastPartialUpdate"),
               "conferences": active_conf, "specialIssues": active_issues,
               "closedIssueUrls": closed,
               "retiredConferenceKeys": sorted(retired_conferences),
               "sources": sorted(reports, key=lambda item: (item["name"], item["url"])),
               "stats": {"conferences": len(active_conf), "specialIssues": len(active_issues),
                         "sourcesOk": sum(r["status"] == "ok" for r in reports),
                         "sourcesFailed": sum(r["status"] != "ok" for r in reports),
                         "requests": fetcher.requests},
               "coverage": {"mode": "official-source-registry", "allInternet": False,
                            "keywords": [label for label, _ in KEYWORDS],
                            "dateOnlyExpiryTimezone": "UTC-12:00",
                            "note": "등록된 공식 학회·출판사 페이지를 정기 수집합니다. 접근 제한·PDF 전용·구조 변경 페이지는 누락될 수 있으며 실패 시 이전 확인 자료를 유지합니다."}}
    (ROOT / "data").mkdir(exist_ok=True)
    target = ROOT / "data" / "catalog.json"
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(target)
    print(f"Saved {len(active_conf)} conferences / {len(active_issues)} special issues; {catalog['stats']['sourcesFailed']} source warnings.")
    return catalog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--as-of", help="UTC date or ISO datetime, for reproducible checks")
    parser.add_argument("--max-requests", type=int, default=350)
    args = parser.parse_args()
    now = datetime.fromisoformat(args.as_of.replace("Z", "+00:00")) if args.as_of else datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    run(now, args.offline, args.max_requests)


if __name__ == "__main__":
    main()
