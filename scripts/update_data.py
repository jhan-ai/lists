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
from html import escape
from io import BytesIO
import json
from pathlib import Path
import re
import sys
import threading
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse, urldefrag, parse_qsl, urlencode, urlunparse
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup
from pypdf import PdfReader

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
    identity = (p.netloc.lower().removeprefix("www.") + p.path).rstrip("/")
    if (p.hostname or "").lower().removeprefix("www.") == "kics.or.kr":
        query = dict(parse_qsl(p.query))
        if query.get("seq"):
            identity += "?" + urlencode(sorted((key, value) for key, value in query.items() if key in {"pmode", "smode", "seq"}))
    return identity


def host(url):
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def public_url(url):
    """Remove publisher diagnostic identifiers from stored evidence links."""
    parsed = urlparse(url)
    query = parse_qsl(parsed.query, keep_blank_values=True)
    if any(key == "error" and value == "cookies_not_supported" for key, value in query):
        query = [(key, value) for key, value in query if key not in {"error", "code"}]
        return urlunparse(parsed._replace(query=urlencode(query)))
    return url


def official_link(target, origin):
    """Follow only links published by the source and within vetted domains."""
    if not safe_url(target):
        return False
    if host(target) == host(origin):
        return True
    if target.startswith(("https://silverbullet9.github.io/infocom-2027-cnc/", "https://indsocws-pixel.github.io/doict-indsoc/")):
        return True
    return any(host(target) == domain or host(target).endswith("." + domain)
               for domain in ("comsoc.org", "ieee.org", "vtsociety.org", "sigmobile.org", "sigcomm.org"))


def safe_url(url):
    p = urlparse(url)
    return p.scheme in {"https", "http"} and bool(p.netloc) and not p.username


def exclusion_reason(record, exclusions=None):
    """One configured policy covers discovery, stored evidence and diagnostics."""
    exclusions = exclusions or {}
    publisher = clean(record.get("publisher")).casefold()
    if publisher and publisher in {p.casefold() for p in exclusions.get("publishers", [])}:
        return "publisher"
    urls = [record.get(key, "") for key in ("url", "sourceUrl", "finalUrl")]
    for url in urls:
        domain = host(url if "://" in url else "https://" + url)
        if any(domain == blocked or domain.endswith("." + blocked) for blocked in exclusions.get("domains", [])):
            return "domain"
    journal_identity = lambda value: re.sub(r"[^a-z0-9]", "", clean(value).casefold())
    identities = {journal_identity(clean(record.get(field)).split("·", 1)[0]) for field in ("journal", "name")} - {""}
    for journal in exclusions.get("journals", []):
        names = {journal_identity(value) for value in [journal["name"], *journal.get("aliases", [])]}
        if identities & names:
            return journal["name"]
        for prefix in journal.get("urlPrefixes", []):
            prefix = canonical(prefix)
            if any(canonical(url) == prefix or canonical(url).startswith(prefix + "/") for url in urls):
                return journal["name"]
    text = " ".join(clean(record.get(key)) for key in ("id", "acronym", "name", "title", "url", "sourceUrl", "finalUrl"))
    normalized = " ".join(word for word in re.findall(r"[a-z0-9]+", text.casefold()) if word not in {"on", "of", "and", "the"})
    for conference in exclusions.get("conferences", []):
        acronym = conference["acronym"]
        if re.search(r"(?<![a-z])" + re.escape(acronym) + r"(?:20\d{2})?(?![a-z])", text, re.I):
            return acronym
        for alias in conference.get("aliases", []):
            words = " ".join(word for word in re.findall(r"[a-z0-9]+", alias.casefold()) if word not in {"on", "of", "and", "the"})
            if words and words in normalized:
                return acronym
    return None


def filtered_catalog(catalog, exclusions, now):
    """Remove exclusions from old snapshots too, including failed-run fallback."""
    result = dict(catalog)
    for field in ("conferences", "specialIssues"):
        result[field] = [record for record in catalog.get(field, []) if not exclusion_reason(record, exclusions)]
    sources = []
    for source in catalog.get("sources", []):
        if exclusion_reason(source, exclusions):
            continue
        pages = [page for page in source.get("pages", []) if not exclusion_reason(page, exclusions)]
        if len(pages) != len(source.get("pages", [])):
            urls = {canonical(p["url"]) for p in pages}
            count = sum(canonical(record.get("sourceUrl", "")) in urls or canonical(record.get("url", "")) in urls
                        for field in ("conferences", "specialIssues") for record in result[field])
            source = source_report(source, now, count, pages=pages)
        sources.append(source)
    result["sources"] = sources
    result["closedIssueUrls"] = [url for url in catalog.get("closedIssueUrls", []) if not exclusion_reason({"url": url}, exclusions)]
    result["retiredConferenceKeys"] = [key for key in catalog.get("retiredConferenceKeys", []) if not exclusion_reason({"id": key}, exclusions)]
    return result


def stamp(now):
    return now.astimezone(UTC).isoformat().replace("+00:00", "Z")


def parse_dates(text):
    found = []
    # A KeAi listing misspells the month in an otherwise complete date.
    text = re.sub(r"\bSemptember\b", "September", clean(text), flags=re.I)
    text = re.sub(r"\b(Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\.(?=\s*\d)", r"\1 ", clean(text), flags=re.I)
    text = re.sub(rf"\b(20\d{{2}})\s+({MONTH})\s+(\d{{1,2}})\b", r"\3 \2 \1", clean(text), flags=re.I)
    for m in DATE_RE.finditer(text):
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
    text = re.sub(r"\(\s*(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z.]*\s*\)", "", clean(text), flags=re.I)
    text = re.sub(r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|Mon|Tue|Wed|Thu|Fri|Sat|Sun)\.?(?=\s|[,–—-]|$)", "", text, flags=re.I)
    text = clean(text).replace("–", "-").replace("—", "-").replace("~", "-")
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


def active_until(value, now, date_zone=AOE):
    try:
        if "T" in value:
            expires = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return expires.tzinfo is not None and now < expires
        expires = datetime.combine(date.fromisoformat(value) + timedelta(days=1), time(), date_zone)
        return now < expires
    except (ValueError, TypeError):
        return False


def open_q1_issue(item, now):
    """Match the page's date-only cutoff, preserving explicit zones and times."""
    offsets = {"AOE": -12, "KST": 9, "UTC": 0, "GMT": 0, "EST": -5, "EDT": -4,
               "PST": -8, "PDT": -7, "CET": 1, "CEST": 2}
    offset = offsets.get(clean(item.get("timezone")).upper(), 9)
    return active_until(item.get("deadline"), now, timezone(timedelta(hours=offset)))


def matches_wlan(text):
    return [label for label, expression in KEYWORDS if re.search(expression, text, re.I)]


def soup_for(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.select("script:not([type='application/ld+json']), style, nav, footer, del, s, strike, [style*='line-through']"):
        tag.decompose()
    for aside in soup.find_all("aside"):
        description = " ".join([aside.get("id", ""), " ".join(aside.get("class", [])), aside.get("aria-labelledby", ""), aside.get_text(" ", strip=True)])
        if not re.search(r"important\s+dates|deadline|dates-title|date-box", description, re.I):
            aside.decompose()
    return soup


def body_for(soup):
    for region in [*soup.find_all("main"), *soup.find_all("article")]:
        if region is not None and len(clean(region.get_text(" ", strip=True))) >= 40:
            return region
    return soup


def extract_deadlines(soup, source_url, allow_generic_submission=False):
    """Extract labelled submissions; never mistake camera-ready/revisions for CFP."""
    body = soup
    page_heading = " ".join(node.get_text(" ", strip=True) for node in soup.select("title, h1"))
    page_context = source_url + " " + page_heading
    recent_results_page = bool(re.search(r"recent[\s_/-]*results|late[\s_/-]*breaking", source_url + " " + page_heading, re.I))
    wip_page = bool(re.search(r"work[\s_/-]*in[\s_/-]*progress", source_url + " " + page_heading, re.I))
    workshop_page = bool(re.search(r"workshop", source_url + " " + page_heading, re.I))
    pdf_workshop = urlparse(source_url).path.lower().endswith(".pdf") and bool(re.search(r"this workshop|the workshop focuses", body.get_text(" ", strip=True), re.I))
    workshop_page = workshop_page or pdf_workshop
    tutorial_page = bool(re.search(r"tutorial", page_context, re.I))
    proposal_page = bool(re.search(r"proposal|pitch", page_context, re.I))
    artifact_page = bool(re.search(r"artifact", page_context, re.I))
    special_session_page = bool(re.search(r"special[\s_/-]*sessions?", page_context, re.I))
    demo_page = bool(re.search(r"demo|poster", page_context, re.I))
    named_workshop = None
    heading = soup.find("h1")
    if workshop_page and heading:
        title = clean(heading.get_text(" ", strip=True))
        if re.search(r"workshop", title, re.I) and not re.search(r"^call for|^workshops?$", title, re.I):
            named_workshop = re.sub(r"^call for papers\s*[:|–-]?\s*", "", title, flags=re.I)[:140]
    if workshop_page and not named_workshop:
        workshop_path = re.search(r"/(workshop-[^/?#]+)", source_url)
        if workshop_path:
            named_workshop = workshop_path[1].replace("-", " ")[:140]
    if pdf_workshop and not named_workshop:
        for paragraph in soup.find_all("p")[:8]:
            text = clean(paragraph.get_text(" ", strip=True))
            if len(text) > 18 and not parse_dates(text) and not re.search(r"IEEE|VTC20|call for|^scope", text, re.I):
                named_workshop = text[:140]
                break
    # Use the smallest DOM block containing both a milestone and complete date.
    # A flat text stream loses whether the date belongs before or after a label.
    milestone = r"submission|papers?\s+(?:registration|due|deadline)|abstracts?\s+(?:due|deadline|submission|registration)|mandatory\s+registration|proposal.*(?:due|deadline)"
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
        round_context = None
        for preceding in element.find_all_previous(["p", "h2", "h3", "h4"], limit=10):
            heading_text = clean(preceding.get_text(" ", strip=True))
            match = re.search(r"\b(December|June|Summer|Winter|Spring|Fall)\s+(?:submission|round|deadline)\b|\b(Cycle\s+\d+)\b", heading_text, re.I)
            if match and len(heading_text) < 140:
                round_context = (match[1] or match[2]).title()
                break
        section = element.find(["h2", "h3"]) or element.find_previous(["h2", "h3"])
        section_context = clean(section.get_text(" ", strip=True)) if section else ""
        outer_section = element.find_previous("h2")
        if section is not None and section.name == "h3" and outer_section is not None and outer_section is not section:
            section_context += " " + clean(outer_section.get_text(" ", strip=True))
        # A single milestone can wrap its track name over several BR lines
        # (e.g. "Tutorial Proposal / Submission / 3 March 2027"). Keep that
        # bounded block intact; split only genuinely separate milestones.
        if (len(parse_dates(text)) == 1 and len(re.findall(milestone, text, re.I)) == 1
                and not re.search(r"notification|acceptance|publication|camera.ready|final\s+(?:paper|manuscript|submission|information)", text, re.I)):
            fragments = [text]
        else:
            fragments = [clean(BeautifulSoup(piece, "html.parser").get_text(" ", strip=True)) for piece in pieces]
        index = 0
        while index < len(fragments):
            fragment = fragments[index]
            if (re.search(milestone, fragment, re.I) and not parse_dates(fragment) and index + 1 < len(fragments)
                    and parse_dates(fragments[index + 1]) and not re.search(milestone + r"|notification|acceptance|publication", fragments[index + 1], re.I)):
                fragment += " " + fragments[index + 1]
                index += 1
            snippets.append((fragment, round_context, section_context))
            index += 1
    candidates = []
    for snippet, round_context, section_context in snippets:
        if not re.search(milestone, snippet, re.I):
            continue
        if (len(re.findall(r"\bsubmission\b", snippet, re.I)) > 1 and len(parse_dates(snippet)) > 1
                and not re.search(r"extended|firm deadline", snippet, re.I)):
            continue
        # A snippet with two different milestones is ambiguous; use a smaller one.
        if re.search(r"camera.ready|final\s+(?:paper|manuscript|submission|information)|revis(?:ed|ion)|acceptance|notification|publication date|copyright|slides?|presentation\s+(?:material|file)|submission.{0,12}(?:opens|opening)", snippet, re.I):
            continue
        values = parse_dates(snippet)
        if not values:
            continue
        local_context = snippet + " " + section_context
        track_context = local_context + " " + page_context
        if re.search(r"experience[\s_/-]*session", track_context, re.I):
            label = "Experience session paper"
        elif re.search(r"doctoral|dissertation", track_context, re.I):
            label = "Doctoral / Dissertation paper"
        elif special_session_page or re.search(r"special[\s-]*session", local_context, re.I):
            label = "Special session proposal" if re.search(r"proposal", snippet, re.I) else "Special session paper"
        elif artifact_page or re.search(r"artifact", snippet, re.I):
            label = "Artifact submission"
        elif re.search(r"work[\s_/-]*in[\s_/-]*progress", section_context, re.I):
            label = "Work-in-progress paper"
        elif demo_page or re.search(r"demo|poster", local_context, re.I):
            label = "Poster / Demo"
        elif re.search(r"workshop.{0,35}papers?\s+(?:submission|due|deadline)", snippet, re.I):
            label = "Workshop paper"
        elif re.search(r"workshop", section_context, re.I) and re.search(r"paper|manuscript", snippet, re.I):
            label = "Workshop paper"
        elif tutorial_page or re.search(r"tutorial", snippet, re.I):
            label = "Tutorial proposal"
        elif proposal_page and (not workshop_page or not re.search(r"papers?\s+(?:submission|due)|manuscript", snippet, re.I)):
            label = "Workshop proposal" if workshop_page else "Proposal"
        elif re.search(r"recent.results|late.breaking", snippet, re.I) or (recent_results_page and not re.search(r"workshop|tutorial|proposal", snippet, re.I)):
            label = "Recent results paper"
        elif wip_page or re.search(r"work[\s-]*in[\s-]*progress", snippet, re.I):
            label = "Work-in-progress paper"
        elif re.search(r"workshop", snippet, re.I) or (workshop_page and not re.search(r"tutorial|proposal", snippet, re.I)):
            label = "Workshop proposal" if "proposal" in snippet.lower() else "Workshop paper"
        elif re.search(r"tutorial", snippet, re.I):
            label = "Tutorial proposal"
        elif re.search(r"(?:paper|mandatory)\s+registration", snippet, re.I) and not re.search(r"submission", snippet, re.I):
            label = "Abstract registration"
        elif re.search(r"abstract", snippet, re.I):
            label = "Abstract"
        elif re.search(r"demo|poster", snippet, re.I):
            label = "Poster / Demo"
        elif re.search(r"proposal", snippet, re.I):
            label = "Proposal"
        else:
            label = "Paper submission"
        if (label == "Paper submission" and not allow_generic_submission and not re.search(r"paper|manuscript", snippet, re.I)
                and not re.search(r"call.{0,8}papers|\bcfp\b", page_context, re.I)):
            continue
        # Extended dates usually follow the original date in the same block.
        candidate = {"label": label, "date": max(values), "sourceUrl": source_url}
        if re.search(r"\bAoE\b|anywhere on earth", snippet + " " + section_context, re.I):
            candidate["timezone"] = "AoE"
        elif re.search(r"\b(?:all|both)\b.{0,80}(?:deadlines?|dates?).{0,80}(?:\bAoE\b|anywhere on earth)", body.get_text(" ", strip=True), re.I):
            candidate["timezone"] = "AoE"
        if label == "Workshop paper" and named_workshop and not proposal_page:
            candidate["track"] = named_workshop
            candidate["label"] += " (" + named_workshop + ")"
        explicit_time = re.search(r"\b(\d{1,2}):(\d{2})\s*([ap])\.?m\.?\s*(?:US\s+)?(EDT|EST|UTC|GMT)\b", snippet, re.I)
        if explicit_time:
            hour = int(explicit_time[1]) % 12 + (12 if explicit_time[3].lower() == "p" else 0)
            zone = explicit_time[4].upper()
            offset = {"EDT": "-04:00", "EST": "-05:00", "UTC": "+00:00", "GMT": "+00:00"}[zone]
            candidate["date"] += f"T{hour:02d}:{explicit_time[2]}:00{offset}"
            candidate["timezone"] = zone
        round_match = re.search(r"\b(summer|winter|spring|fall|round\s*\d+|cycle\s*\d+)\b", snippet, re.I)
        if round_match or round_context:
            candidate["track"] = round_match[0].title() if round_match else round_context
            candidate["label"] += " (" + candidate["track"] + ("" if candidate["track"].lower().startswith("cycle") else " round") + ")"
        if tentative_deadline(body, snippet, section_context):
            candidate["status"] = "tentative"
        candidates.append((candidate, bool(re.search(r"regular|full(?:/short)?\s+paper|technical\s+paper|symposium", snippet, re.I))))
    specialized = {item["date"] for item, _ in candidates if item["label"] == "Recent results paper"}
    result = {}
    for candidate, explicit_main in candidates:
        label = candidate["label"]
        # An announcement may omit 'recent results' from a generic sentence.
        # Do not let that generic duplicate replace the regular-paper deadline.
        if label == "Paper submission" and candidate["date"] in specialized and not explicit_main:
            continue
        key = (label, candidate.get("track", ""))
        previous = result.get(key)
        if previous is None or candidate["date"] > previous["date"]:
            result[key] = candidate
    return sorted(result.values(), key=lambda d: (d["date"], d["label"]))


def tentative_deadline(body, snippet, section_context):
    """Qualify published dates, not a requested tentative workshop program."""
    modifier = r"(?:proposed|provisional|tentative)"
    explicit_dates = rf"\b{modifier}\s+(?:important\s+)?(?:dates|timeline)\b|\b(?:dates|deadlines)\b[^.!?]{{0,80}}(?:will be confirmed|provisional|tentative)"
    if re.search(explicit_dates, snippet + " " + section_context, re.I):
        return True
    for node in body.find_all(["p", "li", "h2", "h3", "h4", "strong"]):
        text = clean(node.get_text(" ", strip=True))
        if len(text) > 500:
            continue
        if re.search(explicit_dates, text, re.I):
            return True
        # Standalone schedule/timeline headings and an explicit reference
        # timeline qualify dates; "include a tentative schedule" in proposal
        # instructions does not.
        if len(text) < 140 and re.search(
                rf"^(?:important\s+)?(?:dates|timeline|schedule)\s*[:(\-]?\s*{modifier}\b|^{modifier}\s+(?:timeline|schedule)\b", text, re.I):
            return True
        if re.search(r"reference timeline.{0,200}(?:will be confirmed|proposal decision)|(?:following|below).{0,40}reference timeline", text, re.I):
            return True
        if (re.search(r"reference timeline.{0,100}(?:paper|manuscript).{0,50}(?:submission|deadlines)", text, re.I)
                and re.search(r"paper|manuscript", snippet, re.I)):
            following = " ".join(sibling.get_text(" ", strip=True) for sibling in node.find_next_siblings(limit=4))[:1200]
            if re.search(r"will be confirmed", following, re.I):
                return True
    return False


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
    # Current IEEE conference headers publish an ISO interval in one TIME node.
    # Its offset is CMS metadata, so use only the written event calendar dates.
    for element in soup.select('h3 time[datetime*="/"], h4 time[datetime*="/"], .intro time[datetime*="/"]'):
        interval = element["datetime"].split("/")
        if len(interval) == 2:
            start, end = interval[0][:10], interval[1][:10]
            if parse_dates(start) and parse_dates(end) and start[:4] == str(year) and start <= end:
                loc = soup.select_one(".intro h2") or soup.select_one(".conference-location, .event-location, .header-location, .location")
                return new_generic_event(series_name, year, start, end,
                                         clean(loc.get_text(" ", strip=True)) if loc else "To be announced", url, now)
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
    for selector in [".conference-date", ".conference-dates", ".event-date", ".header-date", ".m1-date", ".field-name-field-date-text", ".dates", "header", "#header", "#banner", ".hero", ".jumbotron", "main"]:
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
            loc = soup.select_one(".m1-locate, .field-name-field-address-text") or soup.select_one(".conference-location, .event-location, .header-location, .location")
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


def conference_links(html, url, exclusions=None):
    soup = soup_for(html)
    found = []
    for a in soup.select("article.node--type-event h6 a[href], article.node--type-event h3 a[href]"):
        target = urljoin(url, a["href"])
        if not exclusion_reason({"url": target, "name": a.get_text(" ", strip=True)}, exclusions):
            found.append(target)
    return list(dict.fromkeys(found))


def issue_candidates(html, source, now):
    soup = soup_for(html)
    if source["kind"] in {"nature-calls", "keai-calls"}:
        try:
            from q1_directories import directory_candidates
        except ModuleNotFoundError:
            from scripts.q1_directories import directory_candidates
        return directory_candidates(soup, source, now)
    result, closed = [], []
    if source["kind"] == "monitor-home":
        body = body_for(soup)
        text = clean(body.get_text(" ", strip=True))
        if len(text) < 160 or not re.search(source["identityPattern"], clean(soup.get_text(" ", strip=True)), re.I):
            raise ValueError("Official journal identity and readable information could not be verified")
        # Some official indexes render journal cards outside their MAIN intro.
        # Keep link discovery on the original document; ownership stays bounded
        # by the journal path and the explicitly listed regular-call exclusions.
        for a in soup.select("a[href]"):
            url = urljoin(source["url"], a["href"])
            label = clean(a.get_text(" ", strip=True))
            if (host(url) == host(source["url"]) and canonical(url) != canonical(source["url"])
                    and canonical(url) not in {canonical(regular) for regular in source.get("regularCallUrls", [])}
                    and re.search(source["candidatePathPattern"], urlparse(url).path, re.I)
                    and re.search(r"special\s+(?:issue|section)|call for papers|\bCFP\b", label, re.I)):
                result.append({"url": url, "title": label})
        return list({canonical(item["url"]): item for item in result}.values()), []
    if source["kind"] == "kics-board":
        form = soup.select_one("form#actForm[action]")
        if form is None:
            raise ValueError("Official journal bulletin form was not found")
        target = urlparse(urljoin(source["url"], form["action"]))
        for a in soup.select(".btnTitle[seq]"):
            title = clean(a.get_text(" ", strip=True))
            if not a["seq"].isdigit() or not re.search(r"special\s*issue|특집", title, re.I):
                continue
            query = dict(parse_qsl(target.query)); query["seq"] = a["seq"]
            result.append({"url": urlunparse(target._replace(query=urlencode(query))), "title": title})
        return list({canonical(item["url"]): item for item in result}.values()), []
    if source["kind"] == "direct-cfp":
        heading = soup.find(["h2", "h1"])
        return [{"url": source["url"], "title": clean(heading.get_text(" ", strip=True)) if heading else source["journal"]}], []
    if source["kind"] == "linked-cfp":
        body = soup  # A listing can contain several ARTICLE cards under one section.
        section = source.get("section")
        section_tag = source.get("sectionTag", "h2")
        if source.get("emptyPattern") and re.search(source["emptyPattern"], clean(body.get_text(" ", strip=True)), re.I):
            return [], []
        if section and not any(clean(h.get_text(" ", strip=True)).casefold() == section.casefold() for h in body.find_all(section_tag)):
            raise ValueError("Expected official CFP section was not found; source layout may have changed")
        for a in body.select("a[href]"):
            url = urljoin(source["url"], a["href"])
            if host(url) != host(source["url"]) or not re.search(source["candidatePathPattern"], urlparse(url).path, re.I):
                continue
            heading = a.find_previous(section_tag)
            if section and (not heading or clean(heading.get_text(" ", strip=True)).casefold() != section.casefold()):
                continue
            candidate = {"url": url, "title": clean(a.get_text(" ", strip=True))}
            if not descriptive_issue_title(candidate["title"], source):
                for card in a.parents:
                    if len(clean(card.get_text(" ", strip=True))) > 1400:
                        break
                    title = next((clean(h.get_text(" ", strip=True)) for h in card.find_all(["h3", "h4"])
                                  if descriptive_issue_title(h.get_text(" ", strip=True), source)), None)
                    if title:
                        candidate["title"] = title
                        break
            # The row/card may announce an extension newer than its linked PDF.
            for parent in a.parents:
                if getattr(parent, "name", None) not in {"p", "li", "div", "article"}:
                    continue
                text = clean(parent.get_text(" ", strip=True))
                if len(text) > 1400:
                    break
                dates = parse_dates(text)
                pdf_links = {canonical(urljoin(source["url"], link['href'])) for link in parent.select('a[href]') if urlparse(link['href']).path.lower().endswith('.pdf')}
                if dates and re.search(r"deadline|ends? on", text, re.I) and len(pdf_links) == 1:
                    candidate["deadline"] = dates[-1]
                    candidate["deadlineSourceUrl"] = source["url"]
                    candidate["deadlineExtended"] = bool(re.search(r"extend|extension", text, re.I))
                    break
            if candidate.get("deadline") and not active_until(candidate["deadline"], now):
                closed.append(canonical(url))
            else:
                result.append(candidate)
        return list({canonical(item["url"]): item for item in result if canonical(item["url"]) not in closed}.values()), list(dict.fromkeys(closed))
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
                        result.append({"url": url, "title": clean(a.get_text(" ", strip=True)), "deadline": dates[-1],
                                       "deadlineExtended": bool(re.search(r"extend|extension", text, re.I))})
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
    for heading in body.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p"]):
        if re.search(r"^(?:scope|aims and scope|topics of interest|introduction|special issue information|about this collection|collection overview)[:\s]*$", clean(heading.get_text()), re.I):
            parts = []
            for node in heading.next_siblings:
                if getattr(node, "name", None) and re.fullmatch(r"h[1-6]", node.name):
                    break
                text = node.get_text(" ", strip=True) if hasattr(node, "get_text") else str(node)
                if re.fullmatch(r"(?:guest editors?|important dates|submission guidelines|submission information|manuscript submission)[:\s]*", clean(text), re.I):
                    break
                parts.append(text)
            if clean(" ".join(parts)):
                return clean(" ".join(parts))
    text = clean(body.get_text(" ", strip=True))
    text = re.split(r"(?:Guest Editors?|Guest editor biographies|About the editors|Published Papers|Related collections)", text, flags=re.I)[0]
    return text[:16000]


def descriptive_issue_title(value, source):
    title = re.sub(r"[()]", "", clean(value)).casefold().strip(" :.-")
    if not title or title in {clean(source.get(key)).casefold() for key in ("name", "journal")}:
        return False
    return not re.fullmatch(r"(?:(?:download|view|read|open)\s+)?(?:cfp|pdf|call for papers|special issue|special section)(?:\s+(?:pdf|file|here))?", title, re.I)


def issue_soup(html, source):
    soup = soup_for(html)
    if source.get("contentSelector"):
        content = soup.select_one(source["contentSelector"])
        if content is None:
            raise ValueError("Expected journal CFP content block was not found")
        soup = BeautifulSoup(str(content), "html.parser")
        for attachment in soup.select(".btnDownload"):
            attachment.decompose()
    return soup


def kics_pdf_attachment(html, url):
    """Translate the observed bulletin's published PDF download control."""
    parsed = urlparse(url); query = dict(parse_qsl(parsed.query))
    if host(url) != "kics.or.kr" or query.get("pmode") != "BBBS0000300099" or not query.get("seq", "").isdigit():
        return None
    links = [a for a in soup_for(html).select(".btnDownload[fseq][fnm]")
             if a["fseq"].isdigit() and a["fnm"].lower().endswith(".pdf")]
    if len(links) != 1:
        return None
    action_query = {"pmode": query["pmode"], "smode": "ajax", "fn": "FileDownloadSeq", "bseq": query["seq"]}
    return urlunparse(parsed._replace(query=urlencode(action_query))), {"fileSeq": links[0]["fseq"]}


def research_areas(title, scope, journal=""):
    """Classify the CFP itself, never the journal's name or editor biography."""
    text = re.sub(re.escape(journal), " ", title + " " + scope, flags=re.I) if journal else title + " " + scope
    text = re.sub(r"IEEE Communications Society|Korean Institute of Communications and Information Sciences|Communications Society", " ", text, flags=re.I)
    text = re.sub(r"Nature Communications|Communications (?:AI\s*(?:&|and)\s*Computing|Engineering|Physics|Chemistry|Biology|Medicine|Materials|Earth\s*(?:&|and)\s*Environment)|Springer Nature", " ", text, flags=re.I)
    terms = {
        "communications": [("Communications", r"\b(?:tele)?communications?\b"), ("Wireless", r"\bwireless\b"),
                           ("Cellular / mobile networks", r"\b(?:cellular|mobile)\s+networks?\b"),
                           ("5G / 6G", r"\b[56]G\b"), ("Wireless LAN", r"\b(?:WLAN|wi[\s-]?fi|802\.11)\b"),
                           ("Networking", r"\b(?:packet|computer|optical|satellite|radio|access)\s+networks?\b|\bnetwork(?:ing)?\s+protocols?\b")],
        "digitalTwin": [("Digital twin", r"\bdigital[\s‐‑–-]+twins?\b")],
    }
    found = {area: [label for label, pattern in patterns if re.search(pattern, text, re.I)] for area, patterns in terms.items()}
    if (re.search(r"^(?:Nature|npj)\b|^Scientific Reports$", journal, re.I)
            and found["communications"] == ["Communications"]
            and not re.search(r"\b(?:quantum|optical|radio|wireless|satellite|underwater|semantic|vehicular|secure)\s+communications?\b|\b(?:telecom|bandwidth|modulation|networking)\b|physical[ -]layer", text, re.I)):
        found["communications"] = []
    return [area for area, labels in found.items() if labels], list(dict.fromkeys(label for labels in found.values() for label in labels))


def research_scope(soup):
    scope = re.split(r"\b(?:Submission Guidelines|Guidelines for Submission|Information for Authors|Guest Editors?)\b", issue_scope(soup), flags=re.I)[0]
    return re.split(r"\bEditors(?:\s|:)", scope)[0]


def parse_issue(html, candidate, source, now, topic_mode="wlan"):
    soup = issue_soup(html, source)
    heading = soup.find("h1")
    if source.get("titleSelector"):
        heading = soup.select_one(source["titleSelector"])
    elif source.get("kind") == "direct-cfp":
        heading = next((node for node in soup.find_all("h2") if re.search(r"special (?:issue|section)|collection", node.get_text(" ", strip=True), re.I)), heading)
    title = clean(heading.get_text(" ", strip=True)) if heading else candidate.get("title", "")
    if not descriptive_issue_title(title, source):
        title = candidate.get("title", "")
        if not descriptive_issue_title(title, source) and urlparse(candidate["url"]).path.lower().endswith(".pdf"):
            # Narrow fallback for an explicit PDF heading, never an invented title.
            title = next((clean(p.get_text(" ", strip=True)) for p in soup.find_all("p")[:16]
                          if re.search(r"\bSpecial (?:Issue|Section)\s+(?:on\s+|[:–-]\s*)\S", p.get_text(" ", strip=True), re.I)), "")
        if not descriptive_issue_title(title, source):
            return None
    title = re.sub(r"^(?:Special Issue\s*[-:|]\s*)", "", title, flags=re.I)
    scope = research_scope(soup) if topic_mode == "research" else issue_scope(soup)
    areas, area_keywords = research_areas(title, scope, source["journal"])
    matched = area_keywords if topic_mode == "research" else matches_wlan(title + " " + scope)
    if not matched or not title:
        return None
    if topic_mode == "research" and (re.search(r"special (?:issue|section) proposals?|call for proposals", title, re.I)
                                    or re.search(r"(?:manuscript |paper )?submissions?\s+(?:are\s+)?closed|closed\s+for\s+(?:paper |manuscript )?submissions", scope, re.I)):
        return None
    if topic_mode == "research":
        # Some PDFs place first-review milestones in the same extracted line as
        # the initial submission. Never use that later editorial decision date.
        for element in soup.find_all(["p", "li", "dd"]):
            text = clean(element.get_text(" ", strip=True))
            if re.match(r"^(?:second|third|final)\s+round\s+submissions?\b", text, re.I):
                element.decompose()
                continue
            parts = re.split(r"\b(?:first(?:[- ]round)?|second(?:[- ]round)?|initial)\s+(?:review|decision)\b", text, maxsplit=1, flags=re.I)
            if (len(parts) > 1 and len(parts[0]) < 500 and parse_dates(parts[0])
                    and re.search(r"(?:manuscript|paper)\s+submission", parts[0], re.I)):
                element.clear()
                element.append(parts[0])
        # Inline CFP definition lists (JCN) have dated rows in DD elements.
        # Normalize only this independent view, preserving existing WLAN parsing.
        for element in soup.find_all("dd"):
            element.name = "div"
    deadlines = extract_deadlines(soup, candidate["url"], allow_generic_submission=True)
    paper_dates = [d["date"] for d in deadlines if d["label"] == "Paper submission"]
    # The publisher directory is authoritative for a closed/extended submission.
    deadline = candidate.get("deadline") or (max(paper_dates) if paper_dates else None)
    if not deadline:
        return None
    record = {"id": "si-" + hashlib.sha256(canonical(candidate["url"]).encode()).hexdigest()[:14],
            "title": title, "journal": source["journal"], "publisher": source["publisher"],
            "deadline": deadline, "url": candidate["url"], "sourceUrl": candidate["url"],
            "topics": ["Wireless LAN"], "matchedKeywords": matched, "verifiedAt": stamp(now),
            **({"deadlineSourceUrl": candidate["deadlineSourceUrl"]} if candidate.get("deadlineSourceUrl") else {})}
    if topic_mode == "research":
        record["id"] = "q1-" + record["id"].removeprefix("si-")
        record.update({"areas": areas, "topics": ["Communications" if area == "communications" else "Digital twin" for area in areas]})
        body_deadline = max(paper_dates) if paper_dates else None
        if (candidate.get("deadline") and len(candidate["deadline"]) == 10 and body_deadline
                and body_deadline.startswith(candidate["deadline"] + "T")):
            deadline = body_deadline
            record["deadline"] = deadline
        elif candidate.get("deadline") and body_deadline and candidate["deadline"] != body_deadline and not candidate.get("deadlineExtended"):
            deadline = min(candidate["deadline"], body_deadline)
            record["deadline"] = deadline
            record["deadlineConflict"] = True
            record["deadlineEvidence"] = [{"date": candidate["deadline"], "url": candidate.get("deadlineSourceUrl", source.get("url", candidate["url"])), "origin": "directory"},
                                          {"date": body_deadline, "url": candidate["url"], "origin": "cfp"}]
            record["note"] = f"공식 목록 마감({candidate['deadline']})과 CFP 본문 마감({body_deadline})이 달라 이른 날짜를 표시합니다. 제출 전 공식 공고를 확인하세요."
        restrictions = re.sub(r"not\s+(?:by\s+)?invitation[ -]only", "", title + " " + scope, flags=re.I)
        if re.search(r"extended papers from|by invitation only|invitation.only|only.{0,60}(?:papers presented|accepted papers)", restrictions, re.I):
            record["submissionRestriction"] = "limited"
            record["note"] = (record.get("note", "") + " 해당 학회 논문의 확장본 등 제출 대상이 제한된 공고입니다. 원문의 제출 자격을 확인하세요.").strip()
        chosen = next((item for item in deadlines if item["label"] == "Paper submission" and item["date"] == deadline), {})
        if chosen.get("timezone"):
            record["timezone"] = chosen["timezone"]
    return record


def observe_research_issue(html, candidate, source, fetcher):
    """Reuse a downloaded CFP for the independent research/Q1 view."""
    if not getattr(fetcher, "q1_enabled", False):
        return
    scope = research_scope(issue_soup(html, source))
    record = parse_issue(html, candidate, source, fetcher.now, topic_mode="research")
    areas, keywords = research_areas(candidate.get("title", ""), scope, source["journal"])
    closed = bool(re.search(r"(?:manuscript |paper )?submissions?\s+(?:are\s+)?closed|closed\s+for\s+(?:paper |manuscript )?submissions", scope, re.I))
    unreadable = len(clean(scope)) < 80 and not record
    diagnostic = {"journal": source["journal"], "title": record["title"] if record else candidate.get("title", ""),
                  "url": candidate["url"], "areas": record["areas"] if record else areas,
                  "matchedKeywords": record["matchedKeywords"] if record else keywords,
                  "deadline": record["deadline"] if record else candidate.get("deadline"),
                  "status": "closed" if closed or (record and not open_q1_issue(record, fetcher.now)) else "verified" if record else "unparsed" if areas or unreadable else "not-matched",
                  "checkedAt": stamp(fetcher.now)}
    with fetcher.lock:
        fetcher.q1_candidates.append(diagnostic)
        if record:
            fetcher.q1_fresh.append(record)
        if record or closed or (not areas and not unreadable):
            fetcher.q1_reviewed.add(canonical(candidate["url"]))
        if closed:
            fetcher.q1_closed.add(canonical(candidate["url"]))


class Fetcher:
    def __init__(self, now, max_requests=600):
        self.now = now
        self.max_requests = max_requests
        self.cache = {}
        self.lock = threading.Lock()
        self.requests = 0
        self.final_urls = {}
        self.q1_enabled = False
        self.q1_candidates, self.q1_fresh = [], []
        self.q1_reviewed, self.q1_closed = set(), set()

    def get(self, url, form=None):
        if not safe_url(url):
            raise ValueError("Unsupported URL")
        cache_key = url if form is None else ("POST", url, tuple(sorted(form.items())))
        with self.lock:
            if cache_key in self.cache:
                saved = self.cache[cache_key]
                if isinstance(saved, Exception):
                    raise saved
                return saved
            if self.requests >= self.max_requests:
                raise RuntimeError("Daily request budget reached")
            self.requests += 1
        try:
            req = Request(url, data=urlencode(form).encode("utf-8") if form is not None else None,
                          headers={"User-Agent": "CommunicationsResearchCalendar/1.0 (+https://jhan-ai.github.io/lists/)", "Accept": "text/html,application/xhtml+xml,application/pdf"})
            with urlopen(req, timeout=18) as response:
                kind = response.headers.get("Content-Type", "")
                final_url = public_url(response.geturl())
                raw = response.read(5_000_001)
                if len(raw) > 5_000_000:
                    raise ValueError("Source exceeded page-size limit")
                if "pdf" in kind or raw.startswith(b"%PDF"):
                    reader = PdfReader(BytesIO(raw))
                    if len(reader.pages) > 30:
                        raise ValueError("CFP PDF exceeds 30-page limit")
                    text = "\n".join(page.extract_text() or "" for page in reader.pages)
                    if len(clean(text)) < 40:
                        raise ValueError("Image-only PDF has no extractable CFP text")
                    value = pdf_html(text)
                elif "html" in kind or "text" in kind or "javascript" in kind:
                    value = raw.decode(response.headers.get_content_charset() or "utf-8", errors="replace")
                else:
                    raise ValueError("Unsupported source content type")
                if re.search(r"<title>\s*(?:Just a moment|Access Denied|Attention Required|Robot Check)", value, re.I):
                    raise ValueError("Publisher access restriction")
            with self.lock:
                self.cache[cache_key] = value
                self.final_urls[url] = final_url
            return value
        except (HTTPError, URLError, TimeoutError, ValueError, OSError) as exc:
            with self.lock:
                self.cache[cache_key] = exc
                if isinstance(exc, HTTPError):
                    self.final_urls[url] = public_url(exc.geturl())
            raise

    def post(self, url, form):
        query = dict(parse_qsl(urlparse(url).query))
        # This published form action only downloads a KICS bulletin attachment.
        if (host(url) != "kics.or.kr" or query.get("pmode") != "BBBS0000300099"
                or query.get("smode") != "ajax" or query.get("fn") != "FileDownloadSeq"
                or not query.get("bseq", "").isdigit() or set(form) != {"fileSeq"}
                or not str(form["fileSeq"]).isdigit()):
            raise ValueError("Unsupported public document download form")
        return self.get(url, form=form)


def pdf_html(text):
    """Keep PDF lines local; join a label only with its adjacent date-only line."""
    lines = [clean(line) for line in text.splitlines() if clean(line)]
    # Some official PDFs overlay identical text layers without a separator.
    lines = [line[:len(line) // 2] if len(line) % 2 == 0 and line[:len(line) // 2] == line[len(line) // 2:] else line for line in lines]
    blocks, index = [], 0
    while index < len(lines):
        line = lines[index]
        if (re.search(r"submission|deadline|papers? due", line, re.I) and not parse_dates(line)
                and index + 1 < len(lines) and (parse_dates(lines[index + 1]) or parse_dates(line + " " + lines[index + 1]))
                and len(lines[index + 1]) < 80):
            line += " " + lines[index + 1]
            index += 1
        blocks.append("<p>" + escape(line) + "</p>")
        index += 1
    return "<html><title>" + escape(" ".join(lines[:4])) + "</title><main>" + "".join(blocks) + "</main></html>"


def page_check(url, fetcher, status="ok", optional=False, count=None, message=None):
    return {"url": url, "finalUrl": getattr(fetcher, "final_urls", {}).get(url, url),
            "status": status, "optional": optional,
            **({"recordsFound": count} if count is not None else {}),
            **({"message": message} if message else {})}


def failed_page(url, fetcher, exc, optional=False):
    status = "error"
    if isinstance(exc, HTTPError):
        status = "blocked" if exc.code in {401, 403, 429} else "not-found" if exc.code == 404 else "error"
        if optional and exc.code == 404:
            status = "unannounced"
    elif isinstance(exc, ValueError):
        status = "blocked" if "restriction" in str(exc).lower() else "unparsed"
    elif optional and isinstance(exc, URLError) and re.search(r"name|host|nodename|service|getaddrinfo", str(exc), re.I):
        status = "unannounced"
    return page_check(url, fetcher, status, optional, message=short_error(exc))


def source_report(source, now, count=0, errors=None, pages=None):
    pages = list(pages or [])
    for message in errors or []:
        pages.append({"url": source["url"], "finalUrl": source["url"], "status": "unparsed", "optional": False, "message": message})
    required = [page for page in pages if not page.get("optional")]
    good = [page for page in required if page["status"] == "ok"]
    bad = [page for page in required if page["status"] not in {"ok", "unannounced"}]
    if good and bad:
        status = "partial"
    elif good or (not pages and not errors):
        status = "ok"
    elif bad:
        status = "blocked" if all(page["status"] == "blocked" for page in bad) else "error"
    elif any(page["status"] == "blocked" for page in pages):
        status = "blocked"
    else:
        status = "unannounced"
    selected = next((page for page in good if canonical(page["url"]) == canonical(source["url"])), good[0] if good else None)
    messages = [page.get("message", page["status"]) for page in bad]
    return {"name": source["name"], "url": selected["finalUrl"] if selected else source["url"], "status": status,
            **({"mandatory": True} if source.get("mandatory") else {}),
            **({"sourceType": "journal"} if source.get("sourceType") == "journal" or source.get("journal") else {}),
            **({"journal": source["journal"]} if source.get("journal") else {}),
            **({"discoveryNote": source["discoveryNote"]} if source.get("discoveryNote") else {}),
            "checkedAt": stamp(now), "recordsFound": count, "pages": pages,
            **({"message": "; ".join(messages)[:1000]} if messages else {})}


def cfp_links(html, origin):
    """Navigation is intentionally read from the ORIGINAL DOM, including NAV."""
    soup = BeautifulSoup(html, "html.parser")
    candidates = {}
    for a in soup.select("a[href]"):
        target = urldefrag(urljoin(origin, a["href"]))[0]
        if not official_link(target, origin) or canonical(target) == canonical(origin):
            continue
        label = clean(a.get_text(" ", strip=True))
        text = label + " " + target
        external_workshop = target.startswith(("https://silverbullet9.github.io/infocom-2027-cnc/", "https://indsocws-pixel.github.io/doict-indsoc/"))
        if re.search(r"registration|camera.ready|accepted.papers|presenter|sponsorship|mailto:|submit.*paper.*edas|artifact|proposal.form|template|slides", text, re.I):
            continue
        if re.search(r"/user/(?:login|register)(?:[/?]|$)|[?&]destination=", target, re.I):
            continue
        if (re.fullmatch(r"(?:conference|workshop|author)\s+polic(?:y|ies)", label, re.I)
                or re.search(r"/(?:conference|workshop)[-_]polic(?:y|ies)(?:/|$)", urlparse(target).path, re.I)):
            continue
        if "/events/" in target and not re.search(r"call|\bcfp\b", label, re.I):
            continue
        if not external_workshop and not re.search(r"important.?dates|call.?for|/call-[a-z0-9-]+|call.?papers|call.?symposium|call.?workshop|technical.?papers|work.in.progress|recent.results|late.breaking|/authors/?$|\bworkshops?\b|\bcfp\b", text, re.I):
            continue
        if re.search(r"special[\s_/-]*sessions?", text, re.I):
            family = "special-session"
        elif external_workshop or re.search(r"workshop", text, re.I):
            family = "workshop"
        elif re.search(r"tutorial", text, re.I):
            family = "tutorial"
        elif re.search(r"recent.results|late.breaking", text, re.I):
            family = "recent-results"
        elif re.search(r"work.in.progress", text, re.I):
            family = "work-in-progress"
        elif re.search(r"important.?dates|/authors/?$", text, re.I):
            family = "dates"
        else:
            family = "paper"
        in_navigation = bool(a.find_parent(["nav", "header"])) or any("menu" in " ".join(parent.get("class", [])) for parent in a.parents if hasattr(parent, "get"))
        rank = (0 if in_navigation else 3) + (0 if family == "dates" else 1)
        if target.lower().endswith(".pdf"):
            rank += 1
        key = canonical(target)
        item = {"url": target, "family": family, "rank": rank, "label": label, "navigation": in_navigation,
                "optional": bool(re.search(r"proposal|tutorial", text, re.I)), "externalWorkshop": external_workshop}
        if key not in candidates or rank < candidates[key]["rank"]:
            candidates[key] = item
    return sorted(candidates.values(), key=lambda item: (item["rank"], item["url"]))


def cfp_alias(url):
    """Only this observed stale alias pattern has an equivalent official page."""
    path = urlparse(url).path.rstrip("/").removeprefix("/authors")
    return host(url), path


def enrich_event(event, fetcher):
    if exclusion_reason(event, getattr(fetcher, "exclusions", {})):
        return event, []
    pages, deadlines, refreshed_sources = [], [], []
    url = event["url"]
    queue = [{"url": url, "depth": 0, "family": "home", "navigation": True, "rank": -1}]
    queue.extend({"url": link, "depth": 1, "family": "paper", "navigation": True, "rank": 0}
                 for link in event.get("cfpUrls", []) if official_link(link, url))
    seen, successful_families, attempted_families = set(), set(), {}
    common_workshop_dates = {}
    excluded_families = set(getattr(fetcher, "conference_cfp_exclusions", []))
    home_has_cfp = False
    def wrong_edition(target):
        match = re.search(r"/(?:mobicom|mobihoc|co-next)/(20\d{2})/", target, re.I)
        if match and match[1] != event["startDate"][:4]:
            return True
        usenix = re.search(r"/conference/(?:nsdi|usenixsecurity|osdi)(\d{2})(?:/|$)", target, re.I)
        if usenix and usenix[1] != event["startDate"][2:4]:
            return True
        edition = re.search(r"(20\d{2})(?:[.-]|$)", urlparse(target).hostname or "")
        return bool(edition and edition[1] != event["startDate"][:4])
    while queue and len(seen) < 30:
        item = queue.pop(0)
        target = item["url"]
        if item["family"] in excluded_families or canonical(target) in seen or wrong_edition(target) or exclusion_reason({"url": target}, getattr(fetcher, "exclusions", {})):
            continue
        # Prefer real navigation over duplicate stale announcement aliases.
        if (item["depth"] == 1 and not item["navigation"]
                and any(page["status"] == "ok" and page.get("recordsFound", 0) > 0
                        and cfp_alias(page["finalUrl"]) == cfp_alias(target) for page in pages)):
            continue
        seen.add(canonical(target))
        attempted_families[canonical(target)] = item["family"]
        try:
            html = fetcher.get(target)
            final_url = getattr(fetcher, "final_urls", {}).get(target, target)
            soup = soup_for(html)
            text = clean(body_for(soup).get_text(" ", strip=True))
            if item["depth"] == 0:
                home_has_cfp = bool(re.search(r"submission|call for papers|\bCFP\b", text, re.I) or cfp_links(html, final_url))
            waiting = bool(re.search(r"coming soon|to be announced|will be announced|not yet (?:available|announced)|\bTBA\b|\bTBD\b", text, re.I))
            if len(text) < 60:
                if item["depth"] == 0 and event.get("cfpUrls"):
                    pages.append(page_check(target, fetcher, count=0, message="Dynamic page; followed its published configuration and CFP partials"))
                    continue
                if any(re.search(r"(?:workshop.*schedule|program.*schedule|schedule.*workshop)", image.get("src", "") + " " + image.get("alt", ""), re.I) for image in soup.select("img")):
                    pages.append(page_check(target, fetcher, count=0, message="Published workshop schedule image; this is a program page, not a CFP"))
                    continue
                pages.append(page_check(target, fetcher, "unannounced" if waiting else "unparsed", optional=item.get("optional", False), message="CFP is not yet announced" if waiting else "Page has no usable conference or CFP content"))
                continue
            parsed = extract_deadlines(soup, final_url)
            common = common_workshop_dates.get(canonical(target))
            shared_message = None
            if not parsed and common:
                # The parent already contributes the generic workshop deadline.
                # A scope page corroborates coverage, not a new named CFP/date.
                shared_message = "Common workshop submission deadline is published at " + common["sourceUrl"]
            if item["family"] == "workshop":
                for deadline in parsed:
                    if deadline["label"] == "Paper submission":
                        deadline["label"] = "Workshop paper"
                        if item.get("label") and re.search(r"workshop", item["label"], re.I):
                            deadline["track"] = item["label"][:140]
                            deadline["label"] += " (" + deadline["track"] + ")"
                    if item.get("externalWorkshop") and deadline["label"].startswith("Workshop paper"):
                        deadline["track"] = item.get("label", "Workshop")[:140]
                        deadline["label"] = "Workshop paper (" + deadline["track"] + ")"
            if parsed:
                deadlines.extend(parsed)
                refreshed_sources.append(final_url)
                successful_families.add(item["family"])
            next_links = [link for link in cfp_links(html, final_url) if link["family"] not in excluded_families] if item["depth"] < 2 else []
            if parsed or shared_message or item["depth"] == 0 or next_links:
                status = "ok"
            elif waiting:
                status = "unannounced"
            else:
                status = "unparsed"
            pages.append(page_check(target, fetcher, status, optional=item.get("optional", False), count=len(parsed),
                                    message="No submission dates could be extracted from this CFP page" if status == "unparsed" else shared_message))
            common_date = next((deadline for deadline in parsed if deadline["label"] == "Workshop paper" and not deadline.get("track")), None)
            for link in next_links:
                link["depth"] = item["depth"] + 1
                if item["family"] == "workshop" and link["family"] == "paper" and not link["navigation"]:
                    link["family"] = "workshop"
                    link["label"] = item.get("label", link["label"])
                if common_date and link["family"] == "workshop" and not link["navigation"]:
                    common_workshop_dates[canonical(link["url"])] = common_date
                # Authors/workshops hubs can link individual official CFP pages.
                queue.append(link)
            queue.sort(key=lambda candidate: (candidate["depth"], candidate["rank"], candidate["url"]))
        except Exception as exc:
            pages.append(failed_page(target, fetcher, exc, optional=item.get("optional", False)))
    if any(canonical(candidate["url"]) not in seen and not wrong_edition(candidate["url"]) for candidate in queue):
        pages.append(page_check(url, fetcher, "unparsed", message="Additional linked CFPs remain beyond the 30-page event scan limit"))
    good_urls = [page["finalUrl"] for page in pages if page["status"] == "ok" and page.get("recordsFound", 0) > 0]
    for page in pages:
        if page["status"] == "not-found":
            # The page remains visible in diagnostics; a validated replacement
            # means it does not make the entire source fail.
            if any(cfp_alias(page["url"]) == cfp_alias(good_url) and canonical(page["url"]) != canonical(good_url) for good_url in good_urls):
                page["optional"] = True
                page["message"] = "Superseded stale alias; equivalent official CFP was successfully read"
    by_label = {}
    for item in deadlines:
        if item["date"] > event["startDate"]:
            continue
        key = (item["label"], item.get("track", ""))
        if key not in by_label or item["date"] > by_label[key]["date"]:
            by_label[key] = item
        elif item["date"] == by_label[key]["date"]:
            additions = {field: item[field] for field in ("timezone", "status") if item.get(field) and not by_label[key].get(field)}
            if additions:
                by_label[key] = {**by_label[key], **additions, "sourceUrl": item["sourceUrl"]}
    if by_label:
        if (("Paper submission", "") in by_label and ("Recent results paper", "") in by_label
                and by_label[("Paper submission", "")]["date"] == by_label[("Recent results paper", "")]["date"]):
            del by_label[("Paper submission", "")]
        event["deadlines"] = list(by_label.values())
        event["deadlinesVerifiedAt"] = stamp(fetcher.now)
        event["refreshedDeadlineSources"] = list(dict.fromkeys(refreshed_sources))
        if event.get("requiresAbstractRegistration"):
            registrations = [deadline for deadline in event["deadlines"] if re.search(r"abstract|registration", deadline["label"], re.I)]
            if registrations:
                registration = max(registrations, key=lambda deadline: deadline["date"])
                event["note"] = "논문 제출 전 초록 등록이 필수입니다. " + (
                    "초록 등록이 이미 종료되어 기존 등록자만 논문을 제출할 수 있습니다." if not active_until(registration["date"], fetcher.now)
                    else "초록 등록 마감을 먼저 확인하세요.")
    elif pages and all(page["status"] == "ok" for page in pages):
        if home_has_cfp:
            pages.append(page_check(url, fetcher, "unparsed", message="Conference metadata is available, but the expected submission deadline was not found"))
        else:
            pages[0]["message"] = "Event/program page verified; no public CFP or submission deadline was found in the inspected pages"
            event["submissionStatus"] = "not-published"
    return event, pages


def parse_js_assignments(text):
    """Read simple public configuration literals without executing JavaScript."""
    values = {}
    for match in re.finditer(r"\b(?:var|let|const)\s+(conference_\w+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|(\d+))\s*;", text):
        values[match[1]] = match[2] or match[3] or match[4]
    return values


def conext_event(html, url, year, fetcher):
    soup = BeautifulSoup(html, "html.parser")
    scripts = [urljoin(url, tag["src"]) for tag in soup.select("script[src]")
               if re.search(r"/js/(?:variables|app)\.js(?:\?|$)", urljoin(url, tag["src"]))]
    metadata, cfp_urls, pages, metadata_url = {}, [], [], None
    for script in scripts:
        if host(script) != host(url):
            continue
        content = fetcher.get(script)
        pages.append(page_check(script, fetcher, count=0))
        if "/variables.js" in script:
            metadata = parse_js_assignments(content)
            metadata_url = script
        if "/app.js" in script:
            for match in re.finditer(r"['\"](partials/cfp\.html(?:\?[^'\"]*)?)['\"]", content):
                cfp_urls.append(urljoin(url, match[1]))
    if metadata.get("conference_year") != str(year):
        return None, pages
    span = parse_date_range(metadata.get("conference_dates", ""))
    if not span:
        return None, pages
    event = new_generic_event("ACM CoNEXT", year, *span, metadata.get("conference_location", "To be announced"), url, fetcher.now)
    event["name"] = metadata.get("conference_subtitle") or event["name"]
    event["sourceUrl"] = metadata_url or url
    event["cfpUrls"] = list(dict.fromkeys(cfp_urls))
    if re.search(r"to be confirmed|tentative", metadata.get("conference_dates", ""), re.I):
        event["dateStatus"] = "tentative"
    return event, pages


def short_error(exc):
    if isinstance(exc, HTTPError):
        return f"HTTP {exc.code}"
    return clean(str(exc))[:160]


def collect_directory(source, fetcher):
    results, pages, seen = [], [], set()
    try:
        next_url = source["url"]
        for _ in range(source.get("maxPages", 1)):
            html = fetcher.get(next_url)
            raw_urls = conference_links(html, next_url)
            if not raw_urls:
                raise ValueError("Expected conference cards were not found; source layout may have changed")
            urls = conference_links(html, next_url, getattr(fetcher, "exclusions", {}))
            pages.append(page_check(next_url, fetcher, count=len(urls)))
            page_events = []
            def read_event(url):
                try:
                    event = parse_comsoc_event(fetcher.get(url), url, fetcher.now)
                    if event:
                        if exclusion_reason(event, getattr(fetcher, "exclusions", {})):
                            return None, []
                        detail_pages = [page_check(url, fetcher, count=1)]
                        if active_until(event["endDate"], fetcher.now):
                            event, more_pages = enrich_event(event, fetcher)
                            detail_pages.extend(more_pages)
                        return event, detail_pages
                    return None, [page_check(url, fetcher, "unparsed", message="Conference dates are missing or inconsistent with its edition year")]
                except Exception as exc:
                    return None, [failed_page(url, fetcher, exc)]
            new_urls = [url for url in urls if url not in seen]
            seen.update(new_urls)
            with ThreadPoolExecutor(max_workers=4) as pool:
                for event, detail_pages in pool.map(read_event, new_urls):
                    pages.extend(detail_pages)
                    if event:
                        results.append(event)
                        if active_until(event["endDate"], fetcher.now):
                            page_events.append(event)
            # The directory sorts newest first. Stop once all events are past.
            if urls and not page_events:
                break
            soup = soup_for(html)
            more = soup.select_one(".pager__item--next a[href], .pager__item a[rel='next']")
            if not more:
                more = soup.find("a", string=re.compile(r"Load More Results", re.I))
            if not more:
                break
            next_url = urljoin(next_url, more["href"])
    except Exception as exc:
        pages.append(failed_page(next_url, fetcher, exc))
    return results, source_report(source, fetcher.now, sum(active_until(item["endDate"], fetcher.now) for item in results), pages=pages)


def series_url(source, year):
    return source["url"].format(year=year, year2=str(year)[-2:])


def parse_pdf_event(html, url, source, year, now):
    """Read a dated event heading in a configured official CFP text PDF."""
    paragraphs = [clean(node.get_text(" ", strip=True)) for node in soup_for(html).find_all("p")]
    for index, text in enumerate(paragraphs):
        span = parse_date_range(text)
        context = " ".join(paragraphs[max(0, index - 2):index])
        if not span or span[0][:4] != str(year) or not re.search(r"conference|symposium|workshop", context, re.I):
            continue
        location = paragraphs[index + 1] if index + 1 < len(paragraphs) else "To be announced"
        if len(location) > 160 or parse_dates(location) or re.search(r"call for|deadline", location, re.I):
            location = "To be announced"
        event = new_generic_event(source["name"], year, *span, location, series_url(source, year), now)
        event["sourceUrl"] = url
        event["deadlines"] = extract_deadlines(soup_for(html), url)
        return event
    return None


def collect_series(source, fetcher):
    results, pages = [], []
    known = getattr(fetcher, "known_events", {})
    # Existing verified editions are required sources. The following-year URLs
    # are optional discovery probes and cannot make a working source fail.
    years = range(fetcher.now.year, fetcher.now.year + 3)
    rolling = "{year" not in source["url"]
    for year in ([fetcher.now.year] if rolling else sorted(years, key=lambda y: (canonical(series_url(source, y)) not in known, abs(y - (fetcher.now.year + 1))))):
        url = series_url(source, year)
        old = known.get(canonical(url))
        optional = old is None
        try:
            html = fetcher.get(url)
            if source.get("kind") == "conext-angular":
                event, script_pages = conext_event(html, url, year, fetcher)
                pages.extend(script_pages)
            else:
                event = next((item for y in (years if rolling else [year])
                              if (item := parse_generic_event(html, url, source["name"], y, fetcher.now))), None)
            if event is None and source.get("metadataUrl"):
                metadata_url = source["metadataUrl"].format(year=year, year2=str(year)[-2:])
                try:
                    event = parse_pdf_event(fetcher.get(metadata_url), metadata_url, source, year, fetcher.now)
                    pages.append(page_check(metadata_url, fetcher, "ok" if event else "unparsed", optional=optional, count=int(bool(event)),
                                            message=None if event else "No verified event heading found in the official CFP PDF"))
                except Exception as exc:
                    pages.append(failed_page(metadata_url, fetcher, exc, optional=optional))
            if event is None and old:
                event = dict(old)
                pages.append(page_check(url, fetcher, "unparsed", message="Edition dates could not be independently re-extracted; retained prior verified dates"))
            if event:
                for field in ("requiresAbstractRegistration",):
                    if source.get(field):
                        event[field] = source[field]
                pages.append(page_check(url, fetcher, count=1))
                if active_until(event["endDate"], fetcher.now):
                    event, detail_pages = enrich_event(event, fetcher)
                    pages.extend(detail_pages)
                results.append(event)
            else:
                text = clean(body_for(soup_for(html)).get_text(" ", strip=True))
                status = "unannounced" if optional and (len(text) < 180 or re.search(r"coming soon|under construction|to be announced", text, re.I)) else "unparsed"
                pages.append(page_check(url, fetcher, status, optional=optional,
                                        message="No announced edition dates available" if status == "unannounced" else "No consistent conference date range could be extracted"))
        except Exception as exc:
            pages.append(failed_page(url, fetcher, exc, optional=optional))
    actual = next((item["url"] for item in results if active_until(item["endDate"], fetcher.now)),
                  next((page["finalUrl"] for page in pages if page["status"] == "ok"), series_url(source, fetcher.now.year)))
    return results, source_report({**source, "url": actual}, fetcher.now,
                                 sum(active_until(item["endDate"], fetcher.now) for item in results), pages=pages)


def next_directory_page(html, url):
    soup = BeautifulSoup(html, "html.parser")
    if host(url) == "kics.or.kr" and soup.select_one("form#actForm"):
        parsed = urlparse(url); query = dict(parse_qsl(parsed.query)); current = int(query.get("page", "1"))
        later = sorted({int(a["data-page"]) for a in soup.select("a[data-page]") if a["data-page"].isdigit() and int(a["data-page"]) > current})
        if later:
            query["page"] = str(later[0])
            return urlunparse(parsed._replace(query=urlencode(query)))
        return None
    for link in soup.select("a[href]"):
        label = clean(link.get("aria-label") or link.get_text(" ", strip=True))
        if "next" in link.get("rel", []) or re.fullmatch(r"next(?:\s+page)?|›|»", label, re.I):
            target = urljoin(url, link["href"])
            if host(target) == host(url) and target != url:
                return target
    return None


def collect_journal(source, fetcher):
    results, pages, closed, seen = [], [], [], set()
    try:
        next_url = source["url"]
        checked = 0
        for _ in range(source.get("maxPages", 5)):
            html = fetcher.get(next_url)
            candidates, ended = issue_candidates(html, {**source, "url": next_url}, fetcher.now)
            closed.extend(ended)
            pages.append(page_check(next_url, fetcher, count=len(candidates), message=(
                "Official journal information verified; no special-issue CFP link found on this page" if source["kind"] == "monitor-home" and not candidates
                else source.get("discoveryNote"))))
            for item in candidates:
                if exclusion_reason({**source, **item}, getattr(fetcher, "exclusions", {})):
                    continue
                if canonical(item["url"]) in seen:
                    continue
                if checked >= 80:
                    raise ValueError("Discovery reached its 80-CFP page budget; additional pages remain unchecked")
                seen.add(canonical(item["url"]))
                checked += 1
                try:
                    detail = fetcher.get(item["url"])
                    detail_source = source
                    attachment = kics_pdf_attachment(detail, item["url"]) if source["kind"] == "kics-board" else None
                    if attachment:
                        detail = fetcher.post(*attachment)
                        detail_source = {key: value for key, value in source.items() if key != "contentSelector"}
                    scope_soup = issue_soup(detail, detail_source)
                    scope = issue_scope(scope_soup)
                    if len(clean(scope)) < 120 and scope_soup.find("img"):
                        raise ValueError("Image-only CFP: scope and submission deadline require visual verification")
                    observe_research_issue(detail, item, detail_source, fetcher)
                    record = parse_issue(detail, item, detail_source, fetcher.now)
                    matched = matches_wlan(scope)
                    if not record and matched:
                        raise ValueError("WLAN scope matched, but an issue title and initial manuscript deadline could not both be verified")
                    pages.append(page_check(item["url"], fetcher, count=int(bool(record)),
                                            message="Verified the official PDF attached to this bulletin" if attachment else None))
                    if record:
                        if active_until(record["deadline"], fetcher.now):
                            results.append(record)
                        else:
                            closed.append(canonical(record["url"]))
                except Exception as exc:
                    pages.append(failed_page(item["url"], fetcher, exc))
            more = None if source["kind"] == "monitor-home" else next_directory_page(html, next_url)
            if not more:
                next_url = None
                break
            next_url = more
        if next_url:
            pages.append(page_check(next_url, fetcher, "unparsed", message="More directory pages exist beyond the configured scan limit"))
    except Exception as exc:
        pages.append(failed_page(next_url or source["url"], fetcher, exc))
    for index_url in source.get("additionalIndexes", []):
        descriptor = {key: value for key, value in source.items() if key != "additionalIndexes"}
        descriptor.update({"url": index_url, "regularCallUrls": [source["url"], *source.get("regularCallUrls", [])]})
        extra, report, ended = collect_journal(descriptor, fetcher)
        results.extend(extra)
        pages.extend(report["pages"])
        closed.extend(ended)
    results = list({canonical(item["url"]): item for item in results}.values())
    return results, source_report(source, fetcher.now, len(results), pages=pages), closed


def normalize_timezone_fields(record):
    """Omit legacy placeholders while retaining timezones backed by evidence."""
    normalized = dict(record)
    for field in ("timezone", "deadlineTimezone"):
        if clean(normalized.get(field)).casefold() == "unspecified":
            normalized.pop(field)
    if "deadlines" in normalized:
        normalized["deadlines"] = [normalize_timezone_fields(item) for item in normalized["deadlines"]]
    return normalized


def merge_records(seed, previous, fresh, field, now, closed=(), exclusions=None):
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
    def deadline_key(item):
        label = item["label"]
        for pattern, category in [(r"camera.ready|final|최종", "final"), (r"revis|수정", "revision"),
                                  (r"experience.session", "experience-session"), (r"doctoral|dissertation", "doctoral"),
                                  (r"special.session", "special-session"),
                                  (r"recent.results|late.breaking", "recent-results"), (r"work.in.progress", "work-in-progress"),
                                  (r"workshop|워크[숍샵]", "workshop"), (r"tutorial|튜토리얼", "tutorial"),
                                  (r"abstract|초록", "abstract"), (r"demo|poster|데모|포스터", "poster"),
                                  (r"paper|manuscript|논문|원고", "paper")]:
            if re.search(pattern, label, re.I):
                track = item.get("track") or " ".join(re.findall(r"\([^)]*\)|\b(?:summer|winter|spring|fall|round\s*\d+)\b", label, re.I))
                track = track.lower()
                return category + ("-proposal" if re.search(r"proposal|제안", label, re.I) else "") + track
        return label.lower()
    for record in [*seed.get(field, []), *previous.get(field, [])]:
        if not exclusion_reason(record, exclusions):
            merged[key(record)] = {**record}
    for record in fresh:
        if exclusion_reason(record, exclusions):
            continue
        k = key(record)
        old = merged.get(k, {})
        new = {**old, **record}
        if field == "conferences":
            # Directory discovery should not erase a verified venue or deadlines.
            if record.get("location") == "To be announced" and old.get("location"):
                new["location"] = old["location"]
            refreshed = {canonical(url) for url in record.get("refreshedDeadlineSources", [])}
            old_deadlines = [d for d in old.get("deadlines", []) if not d.get("sharedDeadline")]
            deadline_map = {deadline_key(d): d for d in old_deadlines if canonical(d.get("sourceUrl", "")) not in refreshed}
            for item in record.get("deadlines", []):
                if item.get("sharedDeadline"):
                    continue
                item = dict(item)
                prior = next((d for d in old_deadlines if deadline_key(d) == deadline_key(item)), None)
                if "timezone" not in item and prior and prior.get("timezone") and clean(prior["timezone"]).casefold() != "unspecified":
                    item["timezone"] = prior["timezone"]
                deadline_map[deadline_key(item)] = item
            new["deadlines"] = sorted(deadline_map.values(), key=lambda d: (d["date"], d["label"]))
            if record.get("deadlinesVerifiedAt") and "ComSoc에 게시된 날짜" in new.get("note", ""):
                new.pop("note", None)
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
    fresh_keys = {key(record) for record in fresh if not exclusion_reason(record, exclusions)}
    output = []
    for k, record in merged.items():
        expires = record.get("endDate") if field == "conferences" else record.get("deadline")
        retired_key = "|".join(event_identity(record)) if field == "conferences" else canonical(record.get("url", ""))
        if not active_until(expires, now) or retired_key in closed:
            continue
        if k not in fresh_keys:
            record["stale"] = True
        if field == "conferences":
            # Retire legacy scope-page clones even if their source is unavailable
            # this run; the directly published common deadline remains intact.
            record["deadlines"] = [d for d in record.get("deadlines", []) if not d.get("sharedDeadline")]
        output.append(normalize_timezone_fields(record))
    return sorted(output, key=lambda r: (r.get("startDate", r.get("deadline", "")), r.get("name", r.get("title", ""))))


def read_json(path):
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig") as file:
        return json.load(file)


def journal_key(name):
    return re.sub(r"[^a-z0-9]", "", clean(name).casefold())


def verified_q1_ranks(data):
    ranks = {}
    for item in data.get("journals", []):
        if (item.get("quartile") != "Q1" or isinstance(item.get("jif"), bool)
                or not isinstance(item.get("jif"), (int, float)) or item["jif"] <= 0
                or not item.get("category") or not safe_url(item.get("evidenceUrl", ""))
                or not isinstance(data.get("jifYear"), int) or not isinstance(data.get("jcrEdition"), int)):
            continue
        rank = {key: item[key] for key in ("jif", "quartile", "category", "evidenceUrl", "evidenceLabel", "rank", "categoryEvidenceUrl", "quartileEvidenceUrl", "additionalEvidenceUrls") if key in item}
        rank.update({"jifYear": data["jifYear"], "jcrEdition": data["jcrEdition"]})
        for name in [item["journal"], *item.get("aliases", [])]:
            ranks[journal_key(name)] = rank
    return ranks


def refresh_research_seeds(config, previous, seed, fetcher, closed):
    reports = []
    known = {canonical(item["url"]): item for item in [*seed.get("issues", []), *previous.get("q1Issues", [])]
             if item.get("url") and not exclusion_reason(item, fetcher.exclusions)}
    for key, old in known.items():
        if key in closed or key in fetcher.q1_reviewed or any(canonical(item["url"]) == key for item in fetcher.q1_candidates):
            continue
        descriptor = next((entry for entry in config["journalDirectories"] if journal_key(entry.get("journal")) == journal_key(old["journal"])), {})
        source = {"name": old["journal"] + " · " + old["title"], "journal": old["journal"],
                  "publisher": old.get("publisher", descriptor.get("publisher", "")), "url": old["url"]}
        source.update({field: descriptor[field] for field in ("kind", "contentSelector", "titleSelector") if field in descriptor})
        try:
            html = fetcher.get(old["url"])
            attachment = kics_pdf_attachment(html, old["url"]) if source.get("kind") == "kics-board" else None
            if attachment:
                html = fetcher.post(*attachment)
                source.pop("contentSelector", None)
            soup = issue_soup(html, source)
            if len(clean(issue_scope(soup))) < 120 and soup.find("img"):
                raise ValueError("Image-only CFP: previous verified evidence retained")
            observe_research_issue(html, {"url": old["url"], "title": old["title"]}, source, fetcher)
            observation = fetcher.q1_candidates[-1]
            if observation["status"] == "unparsed":
                raise ValueError("Could not verify an initial submission deadline; previous evidence retained")
            pages = [page_check(old["url"], fetcher, count=int(observation["status"] == "verified"))]
        except Exception as exc:
            pages = [failed_page(old["url"], fetcher, exc)]
        reports.append(source_report(source, fetcher.now, sum(page.get("recordsFound", 0) for page in pages), pages=pages))
    return reports


def build_q1_catalog(config, previous, seed, ranks_data, fetcher, closed, reports, offline=False):
    ranks = verified_q1_ranks(ranks_data)
    # A verified topic change/closure must remove saved evidence. A failed read
    # keeps its original verifiedAt until the previously known deadline expires.
    preferred_journals = {canonical(item["url"]): item["journal"] for item in [*seed.get("issues", []), *previous.get("q1Issues", [])] if item.get("url") and item.get("journal")}
    fresh_by_identity = {}
    for item in sorted(fetcher.q1_fresh, key=lambda record: (canonical(record["url"]), journal_key(record["journal"]))):
        key = canonical(item["url"])
        if key not in fresh_by_identity or item["journal"] == preferred_journals.get(key):
            fresh_by_identity[key] = dict(item)
    for key, item in fresh_by_identity.items():
        if key in preferred_journals:
            item["journal"] = preferred_journals[key]
    fresh = list(fresh_by_identity.values())
    reviewed = fetcher.q1_reviewed
    positive = {canonical(item["url"]) for item in fresh if open_q1_issue(item, fetcher.now)}
    retired = (set(previous.get("closedQ1IssueUrls", [])) | set(closed) | fetcher.q1_closed | (reviewed - positive)) - positive
    for item in fresh:
        if not open_q1_issue(item, fetcher.now):
            retired.add(canonical(item["url"]))
    candidates_seed = [{**item, "id": item.get("id") or "q1-" + hashlib.sha256(canonical(item["url"]).encode()).hexdigest()[:14]}
                       for item in seed.get("issues", []) if item.get("verifiedAt") and item.get("areas") and item.get("url")]
    merged = merge_records({"q1Issues": candidates_seed}, previous, fresh, "q1Issues", fetcher.now, retired, fetcher.exclusions)
    fresh_by_url = {canonical(item["url"]): item for item in fresh}
    for item in merged:
        latest = fresh_by_url.get(canonical(item["url"]))
        if latest:
            for field in ("deadlineConflict", "deadlineEvidence", "submissionRestriction", "timezone"):
                if field not in latest:
                    item.pop(field, None)
            if "note" not in latest and any(marker in item.get("note", "") for marker in ("공식 목록 마감(", "제출 대상이 제한된 공고")):
                item.pop("note", None)
    output = []
    for item in merged:
        rank = ranks.get(journal_key(item.get("journal")))
        if not rank or not item.get("areas") or not open_q1_issue(item, fetcher.now):
            continue
        item["jcr"] = rank
        item["areas"] = [area for area in item["areas"] if area in {"communications", "digitalTwin"}]
        item.pop("scopeSummary", None)
        summary = seed.get("scopeSummaries", {}).get(item["url"])
        if summary and "digitalTwin" in item["areas"]:
            item["scopeSummary"] = summary
        if item["areas"]:
            output.append(item)
    distinct = {}
    for item in output:
        title = re.sub(r"^(?:call for papers\s*[:–-]?\s*)?(?:special (?:issue|section)\s*(?:on\s+|[:–-]\s*))?", "", item["title"], flags=re.I)
        identity = (journal_key(item["journal"]), journal_key(title))
        old = distinct.get(identity)
        if (old is None or (not item.get("stale") and old.get("stale"))
                or (bool(item.get("stale")) == bool(old.get("stale")) and item.get("verifiedAt", "") > old.get("verifiedAt", ""))):
            distinct[identity] = item
    output = sorted(distinct.values(), key=lambda item: (item["deadline"], item["journal"], item["title"]))
    monitored = {entry["journal"] for entry in config["journalDirectories"] if not exclusion_reason(entry, fetcher.exclusions)}
    monitored.update(item["journal"] for item in candidates_seed if not exclusion_reason(item, fetcher.exclusions))
    sources = [report for report in reports if report.get("journal") and journal_key(report["journal"]) in ranks]
    diagnostics = list({canonical(item["url"]): item for item in fetcher.q1_candidates}.values())
    directories = {journal_key(entry["journal"]) for entry in config["journalDirectories"]
                   if entry.get("journal") and not exclusion_reason(entry, fetcher.exclusions)}
    coverage = {"jifYear": ranks_data.get("jifYear"), "jcrEdition": ranks_data.get("jcrEdition"),
                "individualCallsOnly": sorted(name for name in monitored if journal_key(name) in ranks and journal_key(name) not in directories),
                "checkedOn": ranks_data.get("checkedOn"), "generatedAt": stamp(fetcher.now),
                "rankedJournals": sorted(name for name in monitored if journal_key(name) in ranks),
                "journalsWithoutVerifiedQ1": sorted(name for name in monitored if journal_key(name) not in ranks),
                "candidateCount": len(diagnostics), "matchingOpenCount": len(output), "sources": sources,
                "unparsedCandidates": [item for item in diagnostics if item["status"] == "unparsed" and journal_key(item["journal"]) in ranks],
                "mode": "saved-evidence" if offline else "official-source-registry",
                "note": "공식 CFP의 제목·모집 범위와 확인된 JCR Q1 자료를 결합합니다. 접근 실패 시 기존 확인 자료를 마감까지 유지하며 검증일을 표시합니다."}
    return output, coverage, sorted(retired), diagnostics


def run(now, offline=False, max_requests=600, output=None):
    config = read_json(ROOT / "config" / "sources.json")
    exclusions = config.get("exclusions", {})
    seed = filtered_catalog(read_json(ROOT / "data" / "seed.json"), exclusions, now)
    previous = filtered_catalog(read_json(ROOT / "data" / "catalog.json"), exclusions, now)
    conferences, issues, reports = [], [], []
    closed = list(previous.get("closedIssueUrls", []))
    retired_conferences = set(previous.get("retiredConferenceKeys", []))
    closed_this_run = set()
    fetcher = Fetcher(now, max_requests)
    fetcher.q1_enabled = True
    # Fake fetchers used by existing offline tests need the same audit state.
    fetcher.q1_candidates, fetcher.q1_fresh = [], []
    fetcher.q1_reviewed, fetcher.q1_closed = set(), set()
    fetcher.exclusions = exclusions
    fetcher.conference_cfp_exclusions = config.get("conferenceCfpExclusions", [])
    fetcher.known_events = {canonical(item["url"]): item for item in [*seed.get("conferences", []), *previous.get("conferences", [])]}
    if not offline:
        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = {}
            for src in config["conferenceDirectories"]:
                if exclusion_reason(src, exclusions):
                    continue
                futures[pool.submit(collect_directory, src, fetcher)] = "conferences"
            for src in config["conferenceSeries"]:
                if exclusion_reason(src, exclusions):
                    continue
                futures[pool.submit(collect_series, src, fetcher)] = "conferences"
            for src in config["journalDirectories"]:
                if exclusion_reason(src, exclusions):
                    continue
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
            refreshed, detail_pages = enrich_event({**old}, fetcher)
            if refreshed.get("deadlinesVerifiedAt") == stamp(now):
                refreshed["verifiedAt"] = stamp(now)
                conferences.append(refreshed)
            reports.append(source_report({"name": old["acronym"], "url": old["url"]}, now,
                                         int(refreshed.get("deadlinesVerifiedAt") == stamp(now)), pages=detail_pages))
        # Refresh manually verified CFPs as well, so extensions on sources whose
        # discovery pages are unavailable can still be detected.
        known = {canonical(item["url"]): item for item in [*seed.get("specialIssues", []), *previous.get("specialIssues", [])]}
        for old in known.values():
            if canonical(old["url"]) in closed_this_run or any(canonical(i["url"]) == canonical(old["url"]) for i in issues):
                continue
            source = {"name": old["journal"] + " · " + old["title"], "journal": old["journal"], "publisher": old["publisher"], "url": old["url"]}
            descriptor = next((entry for entry in config["journalDirectories"] if entry.get("journal") == old["journal"]), {})
            source.update({key: descriptor[key] for key in ("kind", "contentSelector", "titleSelector") if key in descriptor})
            try:
                html = fetcher.get(old["url"])
                attachment = kics_pdf_attachment(html, old["url"]) if source.get("kind") == "kics-board" else None
                if attachment:
                    html = fetcher.post(*attachment)
                    source.pop("contentSelector", None)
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
                reports.append(source_report(source, now, int(bool(item)), pages=[page_check(old["url"], fetcher, count=int(bool(item)))]))
            except Exception as exc:
                reports.append(source_report(source, now, 0, pages=[failed_page(old["url"], fetcher, exc)]))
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
    active_conf = merge_records(seed, previous, conferences, "conferences", now, retired_conferences, exclusions)
    active_issues = merge_records(seed, previous, issues, "specialIssues", now, closed, exclusions)
    q1_seed = read_json(ROOT / "data" / "q1-seed.json")
    q1_reports = [] if offline else refresh_research_seeds(config, previous, q1_seed, fetcher, closed)
    q1_issues, q1_coverage, q1_closed, q1_diagnostics = build_q1_catalog(
        config, previous, q1_seed, read_json(ROOT / "config" / "jcr-journals.json"), fetcher, closed,
        [*reports, *q1_reports], offline)
    successful = any(report["status"] in {"ok", "partial"} for report in reports) and not offline
    # 'lastSuccessfulUpdate' means all configured sources succeeded. A partial
    # refresh has its own timestamp so a failed publisher cannot look healthy.
    complete = bool(reports) and all(report["status"] in {"ok", "unannounced"} for report in reports) and not offline
    catalog = {"schemaVersion": 1, "generatedAt": stamp(now), "exclusions": exclusions,
               "lastSuccessfulUpdate": stamp(now) if complete else previous.get("lastSuccessfulUpdate"),
               "lastPartialUpdate": stamp(now) if successful else previous.get("lastPartialUpdate"),
               "conferences": active_conf, "specialIssues": active_issues,
               "q1Issues": q1_issues, "q1Coverage": q1_coverage, "closedQ1IssueUrls": q1_closed,
               "closedIssueUrls": closed,
               "retiredConferenceKeys": sorted(retired_conferences),
               "sources": sorted(reports, key=lambda item: (item["name"], item["url"])),
               "stats": {"conferences": len(active_conf), "specialIssues": len(active_issues),
                         "sourcesOk": sum(r["status"] == "ok" for r in reports),
                         "sourcesFailed": sum(r["status"] in {"partial", "blocked", "error"} for r in reports),
                         "sourcesPartial": sum(r["status"] == "partial" for r in reports),
                         "sourcesBlocked": sum(r["status"] == "blocked" for r in reports),
                         "sourcesUnannounced": sum(r["status"] == "unannounced" for r in reports),
                         "requests": fetcher.requests},
               "coverage": {"mode": "official-source-registry", "allInternet": False,
                            "keywords": [label for label, _ in KEYWORDS],
                            "dateOnlyDisplayTimezone": "Asia/Seoul", "retentionDateOnlyTimezone": "UTC-12:00",
                            "note": "등록된 공식 출처와 연결된 CFP·텍스트 PDF를 정기 수집합니다. 접근 제한·스캔 PDF·구조 변경·탐색 한도로 누락될 수 있으며 실패 시 이전 확인 자료를 유지합니다."}}
    (ROOT / "data").mkdir(exist_ok=True)
    target = Path(output) if output else ROOT / "data" / "catalog.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(target)
    if output and ".cache" in target.parts:
        audit = target.parent / "q1-candidates.json"
        audit.write_text(json.dumps({"generatedAt": stamp(now), "candidates": q1_diagnostics, "issues": fetcher.q1_fresh,
                                    "sources": q1_coverage["sources"]}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {len(active_conf)} conferences / {len(active_issues)} special issues; {catalog['stats']['sourcesFailed']} source warnings.")
    return catalog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--as-of", help="UTC date or ISO datetime, for reproducible checks")
    parser.add_argument("--max-requests", type=int, default=600)
    parser.add_argument("--output", help="Write an audit catalog here instead of publishing data/catalog.json")
    args = parser.parse_args()
    now = datetime.fromisoformat(args.as_of.replace("Z", "+00:00")) if args.as_of else datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    run(now, args.offline, args.max_requests, args.output)


if __name__ == "__main__":
    main()
