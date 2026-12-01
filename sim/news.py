"""Free match research: recent headlines from Google News RSS (no API key needed)."""
import html
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

RSS = "https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"


def _fetch(query):
    url = RSS.format(q=urllib.parse.quote(query))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (betting-sim)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def _clean(text):
    text = re.sub(r"<[^>]+>", " ", html.unescape(text or ""))
    return re.sub(r"\s+", " ", text).strip()


def match_news(home, away, sport, max_items=18):
    """Headlines from the last week about this match and both teams' news. Never raises."""
    word = "cricket" if sport == "Cricket" else "football"
    queries = [f'"{home}" "{away}" when:7d',
               f'"{home}" {word} team news injury when:7d',
               f'"{away}" {word} team news injury when:7d']
    items, seen = [], set()
    for q in queries:
        try:
            root = ET.fromstring(_fetch(q))
        except Exception as e:   # network, rate limit, bad XML: research with what we have
            print(f"News fetch failed for {q!r}: {e}")
            continue
        for it in root.iter("item"):
            title = _clean(it.findtext("title"))
            key = title.lower()[:90]
            if not title or key in seen:
                continue
            seen.add(key)
            try:
                when = parsedate_to_datetime(it.findtext("pubDate")).strftime("%d %b")
            except Exception:
                when = ""
            items.append({"title": title, "link": (it.findtext("link") or "").strip(),
                          "source": _clean(it.findtext("source")), "date": when,
                          "snippet": _clean(it.findtext("description"))[:300]})
            if len(items) >= max_items:
                return items
    return items
