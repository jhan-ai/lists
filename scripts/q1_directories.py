"""Public calls for papers on the Nature and KeAi journal sites."""
from datetime import date, timedelta, timezone
import re
from urllib.parse import urljoin, urlparse


# Screening uses only the title and editorial summary of a listing. The
# collector then reads the actual call to classify it and confirm its scope.
SUBJECT = re.compile(
    r"\b(?:digital[\s‐‑–-]+twins?|wireless|telecommunications?|networking|"
    r"5G|6G|Wi[\s-]?Fi|WLAN|IoT|IIoT|internet of things|V2X|"
    r"(?:optical|mobile|satellite|cellular|vehicular|radio|quantum|semantic|underwater|"
    r"machine.to.machine|free.space|lightwave|secure|terrestrial|network|vehicle.to.everything)"
    r"[\s-]+(?:access|communications?|networks?|transmission|connectivity)|"
    r"antennas?|radio.frequency|spectrum sharing|signal transmission|"
    r"smart (?:manufacturing|factories|grids?|infrastructure|cities)|"
    r"industry [45]\.0|edge computing|cyber[\s-]physical|predictive maintenance|"
    r"industrial automation|intelligent transportation|virtual replicas?)\b", re.I)


def text(node):
    return " ".join(node.stripped_strings) if node else ""


def directory_candidates(soup, source, now):
    # Import at call time to share the collector's date and URL normalisation
    # when invoked either as a script or as a package.
    if __package__:
        from .update_data import canonical, parse_dates
    else:
        from update_data import canonical, parse_dates
    listing = source["url"]
    origin = urlparse(listing)
    nature = source["kind"] == "nature-calls"
    cards = (soup.select('[data-test="collection-list"] article') if nature else
             [card for card in soup.select('div.panel') if card.select_one('h3.article-title a[href]')])
    if not cards:
        if re.search(r"no (?:current |open )?(?:calls for papers|collections)", text(soup), re.I):
            return [], []
        raise ValueError("No readable journal CFP cards found in the official directory")
    result, closed = {}, set()
    today = now.astimezone(timezone(timedelta(hours=9))).date()
    for card in cards:
        link = card.select_one('a[data-test="link-title"][href]' if nature else 'h3.article-title a[href]')
        if not link or not text(link):
            continue
        url = urljoin(listing, link["href"])
        target = urlparse(url)
        if target.scheme != "https" or target.netloc != origin.netloc:
            continue
        if nature:
            if not re.fullmatch(r"/collections/[a-zA-Z0-9_-]+/?", target.path):
                continue
            if source.get("screenSummary") and not SUBJECT.search(text(link) + " " + text(card.select_one('[data-test="description"]'))):
                continue
            status = text(card.select_one('[data-test="status"]'))
            dates = parse_dates(text(card.select_one('[data-test="end-date"]')))
        else:
            if not target.path.startswith(origin.path.rstrip("/") + "/") or target.path.rstrip("/") == origin.path.rstrip("/"):
                continue
            status = text(card.select_one("p.article-abstract"))
            dates = parse_dates(status) if re.search(r"submission[s]? deadline", status, re.I) else []
        key = canonical(url)
        if re.search(r"\bclosed\b|no longer accepting", status, re.I):
            closed.add(key)
            continue
        # Read recent KeAi detail pages even when an older index date remains.
        # A revision or camera-ready date must never replace an initial call.
        if dates and date.fromisoformat(dates[-1]) < today - timedelta(days=1 if nature else 365):
            closed.add(key)
            continue
        item = {"url": url, "title": text(link)}
        if nature and dates:
            item.update({"deadline": dates[-1], "deadlineSourceUrl": listing})
        result[key] = item
    return [row for key, row in result.items() if key not in closed], sorted(closed)
