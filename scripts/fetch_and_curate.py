#!/usr/bin/env python3
"""
The Margin — Newspaper-Only RSS Collector, Deduplicator & Silent UPSC Triage
Sources: EXCLUSIVELY The Hindu and The Indian Express.
Zero generated prose: stores only cleaned headlines, verbatim RSS decks (or null),
direct article links, and concise UPSC taxonomy tags.
Zero external dependencies (Python 3.10+ stdlib only).
"""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import email.utils
import hashlib
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
OUT_PATH = DATA_DIR / "edition.json"
ARCHIVE_DIR = DATA_DIR / "archive"
ARCHIVE_INDEX_PATH = ARCHIVE_DIR / "index.json"

MAX_AGE_HOURS = 60  # Include last ~2.5 days so early morning/weekend editions stay rich
MAX_TOTAL_STORIES = 30
TARGET_MUST_READ = 12
ARCHIVE_RETENTION_DAYS = 14
RESOLVE_TIMEOUT_SEC = 6
RESOLVE_RETRIES = 2
RESOLVE_WORKERS = 5

# Strictly The Hindu & The Indian Express feeds only
TH_FEEDS = [
    ("Editorial", "https://www.thehindu.com/opinion/editorial/feeder/default.rss", 5),
    ("Lead", "https://www.thehindu.com/opinion/lead/feeder/default.rss", 3),
    ("Economy", "https://www.thehindu.com/business/Economy/feeder/default.rss", 3),
    ("National", "https://www.thehindu.com/news/national/feeder/default.rss", 2),
    ("International", "https://www.thehindu.com/news/international/feeder/default.rss", 2),
    ("Environment", "https://www.thehindu.com/sci-tech/energy-and-environment/feeder/default.rss", 3),
    ("Sci-Tech", "https://www.thehindu.com/sci-tech/feeder/default.rss", 2),
    ("Business", "https://www.thehindu.com/business/feeder/default.rss", 1),
]

# Try official Indian Express RSS first; fall back to site-scoped Google News RSS if 403
IE_DIRECT_FEEDS = [
    ("Editorial", "https://indianexpress.com/section/opinion/editorials/feed/", 5),
    ("Explained", "https://indianexpress.com/section/explained/feed/", 5),
    ("Economy", "https://indianexpress.com/section/business/economy/feed/", 3),
    ("India", "https://indianexpress.com/section/india/feed/", 2),
    ("World", "https://indianexpress.com/section/world/feed/", 2),
    ("Science", "https://indianexpress.com/section/technology/science/feed/", 2),
]

IE_GNEWS_FEEDS = [
    ("Editorial", "https://news.google.com/rss/search?q=site:indianexpress.com/article/opinion/editorials+when:3d&hl=en-IN&gl=IN&ceid=IN:en", 5),
    ("Explained", "https://news.google.com/rss/search?q=site:indianexpress.com/article/explained+when:3d&hl=en-IN&gl=IN&ceid=IN:en", 5),
    ("Columns", "https://news.google.com/rss/search?q=site:indianexpress.com/article/opinion/columns+when:2d&hl=en-IN&gl=IN&ceid=IN:en", 3),
    ("Economy", "https://news.google.com/rss/search?q=site:indianexpress.com/article/business+when:2d&hl=en-IN&gl=IN&ceid=IN:en", 2),
    ("India", "https://news.google.com/rss/search?q=site:indianexpress.com/article/india+when:2d&hl=en-IN&gl=IN&ceid=IN:en", 2),
    ("World", "https://news.google.com/rss/search?q=site:indianexpress.com/article/world+when:2d&hl=en-IN&gl=IN&ceid=IN:en", 2),
]

SPORTS_POLICY_ALLOW = re.compile(
    r"\b(national sports award|khel ratna|arjuna award|dronacharya|sports policy|"
    r"sports governance|olympic bid|commonwealth bid|doping agency|wada|nada|sai\b|"
    r"national sports bill|paralympic policy)\b",
    re.IGNORECASE,
)

# Strict UPSC Hard-Drop Noise Filter
NOISE_PATTERNS = re.compile(
    r"("
    r"\b(?:cricket|ipl|wpl|t20|odi|test match|ranji|bcci selection|fifa|football|premier league|la liga|"
    r"tennis|wimbledon|us open|french open|badminton|hockey match|live score|playing xi|centurion|wicket|"
    r"box office|bollywood|tollywood|kollywood|mollywood|hollywood|ott release|netflix|amazon prime|"
    r"trailer|teaser|movie review|film review|actor|actress|celebrity|wedding|divorce|breakup|"
    r"gta\s*6|video game|gaming|esports|horoscope|astrology|recipe|fashion|beauty|skincare|bigg boss)\b|"
    r"\b(?:stock(?:s)? to watch|stocks to buy|sensex|nifty|share price|target price|dividend alert|"
    r"ipo allotment|ipo subscription|gmp today|closing bell|market wrap|dalal street|"
    r"gold (?:price|rate)|silver (?:price|rate)|petrol (?:price|rate)|diesel (?:price|rate)|"
    r"rupee\s+(?:rises|falls|slips|gains|drops|edges|opens|closes|weakens|strengthens))\b|"
    r"\b(?:murder(?:ed)?|stabbed|robbery|theft|burglary|chain snatch|road accident|crash kills|"
    r"drowns|missing boy|missing girl|suicide|molest|gang[\s-]?rape accused|arrested with|ganja seized|"
    r"smuggling gold|brawl|hit[\s-]?and[\s-]?run|booked for cheating|cyber fraud loses)\b|"
    r"\b(?:pipe(?:line)? leak|water supply disrupted|water cut|power cut|load shedding|"
    r"weather forecast today|traffic advisory|pothole|garbage heap|stray dog|parking row|"
    r"civic body row|ward councillor|metro feeder|rainwater logging)\b|"
    r"\b(?:clat\s*ug|neet\s*pg|admit card|cut[\s-]?off marks|hall ticket|answer key|counselling schedule)\b|"
    r"\b(?:election rally|campaign trail|roadshow|war of words|blame game|seat[\s-]?sharing|"
    r"slams|takes a dig|hits out at|mocks|taunts|flays|lashes out|trade[sd]? barbs|"
    r"liquor\s+policy|liquor\s+lobby|defects to|joins bjp|joins congress|manifesto war)\b|"
    r"\b(?:udf|ldf|bjp|congress|aap|tmc|dmk|sp|bsp|rjd|jdu|ncp|shiv sena)\s+"
    r"(?:supports|slams|attacks|opposes|criticises|blames|accuses|mocks|targets)\b"
    r")",
    re.IGNORECASE,
)

# High-priority UPSC signal boost (for ranking Must-Read, capped at 12/day)
MUST_READ_SIGNALS = re.compile(
    r"\b("
    r"supreme court|constitutional bench|constitution|article\s+\d+|parliament|"
    r"lok sabha|rajya sabha|bill|act,?\s*\d{4}|ordinance|amendment|"
    r"election commission|\beci\b|\bcag\b|\brbi\b|\bmpc\b|finance commission|niti aayog|"
    r"sebi|irdai|trai|lokpal|cvc|nhrc|ngt|cpcb|"
    r"union cabinet|union scheme|flagship scheme|national policy|"
    r"summit|bilateral|multilateral|brics|quad|g20|g7|asean|unsc|wto|imf|world bank|cop\d+|"
    r"biodiversity|climate|emissions?|net zero|ramsar|wetland|aravalli|western ghats|"
    r"gdp|inflation|cpi|wpi|fiscal deficit|monetary policy|repo rate|gst|tariff|trade agreement|fta|"
    r"isro|drdo|satellite|launch vehicle|quantum|semiconductor|ai governance|biotech|nuclear"
    r")\b",
    re.IGNORECASE,
)

# Concise UPSC taxonomy (strictly GS-1..GS-4 + short topic labels only)
TAXONOMY: dict[str, dict[str, Any]] = {
    "GS-2": {
        "default_topic": "Polity & Governance",
        "keywords": {
            "constitution": 5, "supreme court": 5, "high court": 3, "governor": 4, "lieutenant governor": 4,
            "president": 3, "parliament": 4, "lok sabha": 3, "rajya sabha": 3, "assembly": 3,
            "bill": 4, "act": 3, "amendment": 4, "article": 4, "fundamental right": 5,
            "election commission": 5, "eci": 5, "cag": 5, "finance commission": 5, "niti aayog": 4,
            "federalism": 5, "delimitation": 4, "panchayat": 3, "municipality": 3, "governance": 3,
            "tribunal": 3, "judicial": 3, "cji": 4, "pil": 3, "citizenship": 4, "ordinance": 5,
            "bilateral": 4, "diplomacy": 3, "treaty": 4, "summit": 4, "unsc": 4, "who": 3, "wto": 4,
            "asean": 4, "brics": 4, "quad": 4, "g20": 4, "g7": 4, "indo-pacific": 4, "nato": 3,
            "pakistan": 2, "china": 2, "bangladesh": 3, "nepal": 3, "sri lanka": 3, "myanmar": 3,
            "iran": 3, "israel": 3, "russia": 2, "ukraine": 2, "sanctions": 3, "defence ties": 3,
            "fta": 4, "health": 2, "education": 2, "welfare": 3, "reservation": 4, "minority": 3,
            "tribal": 3, "nutrition": 3, "scheme": 3, "cabinet": 3, "concurrent list": 5,
            "seventh schedule": 5, "state list": 4, "data protection": 4, "privacy": 3,
            "law and order": 3, "nomination": 3, "nominations": 3, "foreigner": 3, "visa": 2,
        },
        "topics": [
            (r"supreme court|high court|cji|judicial|tribunal|bail|verdict|contempt|constitutional bench", "Judiciary & Constitution"),
            (r"governor|lieutenant governor|federal|assembly|parliament|election|eci|delimitation|nomination|ordinance|concurrent list|seventh schedule|ucc\b", "Polity & Federalism"),
            (r"china|pakistan|bangladesh|nepal|sri lanka|myanmar|asean|brics|quad|bilateral|summit|unsc|wto|treaty|embassy|diploma|sanction|iran|israel|russia|ukraine|g20|g7|indo-pacific|nato", "International Relations"),
            (r"health|education|welfare|nutrition|tribal|minority|reservation|child|disability|social justice|scheme", "Social Justice & Welfare"),
        ],
    },
    "GS-3": {
        "default_topic": "Economy & Policy",
        "keywords": {
            "rbi": 5, "monetary policy": 5, "mpc": 5, "repo rate": 5, "inflation": 4, "cpi": 4, "wpi": 4,
            "gdp": 4, "fiscal": 4, "budget": 3, "tax": 3, "gst": 4, "tariff": 3, "trade": 3, "export": 3,
            "import": 2, "fdi": 4, "forex": 4, "npa": 4, "write-off": 4, "irdai": 4, "sebi": 4, "msme": 4,
            "agriculture": 4, "msp": 4, "farmer": 3, "fertiliser": 3, "infrastructure": 3,
            "semiconductor": 4, "manufacturing": 3, "climate": 5, "carbon": 4, "emission": 4,
            "net zero": 5, "renewable": 4, "solar": 3, "hydrogen": 4, "biodiversity": 5, "forest": 3,
            "wildlife": 4, "aravalli": 5, "western ghats": 5, "wetland": 4, "ramsar": 5,
            "pollution": 4, "aqi": 4, "glacier": 4, "cyclone": 3, "flood": 3, "landslide": 3,
            "drought": 3, "heatwave": 4, "ecology": 4, "environment": 4, "species": 4, "conservation": 4,
            "mining": 3, "isro": 5, "drdo": 5, "satellite": 4, "quantum": 4, "ai": 3,
            "artificial intelligence": 4, "cyber": 4, "biotech": 4, "genome": 4, "ccmb": 4,
            "vaccine": 3, "amr": 4, "space": 3, "nuclear": 4, "missile": 4, "defence": 4,
            "border": 3, "insurgency": 4, "naxal": 4, "security": 3, "drone": 3, "terror": 3,
            "energy": 3, "cop": 4, "bank": 2, "credit": 3, "loan": 2,
        },
        "topics": [
            (r"missile|defence|drdo|army|navy|air force|border|security|insurgency|naxal|terror|drone|military|intercept|patriot", "Security & Defence"),
            (r"rbi|mpc|repo rate|inflation|gdp|fiscal|tax|gst|trade|export|fdi|forex|bank|write-off|irdai|sebi|budget|economy|tariff|loan|credit|msme", "Economy & RBI"),
            (r"isro|satellite|quantum|artificial intelligence|\bai\b|cyber|biotech|genome|ccmb|space|science|vaccine|semiconductor|nuclear", "Science & Tech"),
            (r"agriculture|msp|farmer|crop|fertiliser|irrigation|food security", "Agriculture & Rural"),
            (r"climate|carbon|aravalli|forest|wildlife|wetland|ramsar|pollution|aqi|environment|biodiversity|ecology|conservation|mining|species|renewable|hydrogen|net zero|cop", "Environment & Climate"),
        ],
    },
    "GS-1": {
        "default_topic": "History & Society",
        "keywords": {
            "heritage": 4, "archaeolog": 4, "asi": 4, "unesco": 4, "monument": 4, "museum": 3,
            "history": 3, "freedom": 3, "colonial": 4, "inscription": 4, "excavation": 4,
            "culture": 3, "classical language": 5, "handloom": 3, "monsoon": 5, "el nino": 5,
            "iod": 5, "earthquake": 4, "volcano": 4, "river": 3, "delta": 3, "mountain": 3,
            "desert": 3, "migration": 4, "urban": 3, "census": 5, "fertility": 4, "population": 3,
            "ageing": 4, "gender": 3, "caste": 3, "communal": 4, "secular": 4, "slum": 3,
            "poverty": 3, "inequality": 3, "labour": 2, "tribe": 3, "women": 2,
        },
        "topics": [
            (r"heritage|archaeolog|asi|unesco|monument|history|colonial|inscription|excavation|culture|classical|museum", "Art, Culture & History"),
            (r"monsoon|el nino|iod|earthquake|volcano|river|delta|mountain|glacier|cyclone|flood", "Geography & Hazards"),
            (r"census|fertility|population|ageing|migration|gender|caste|urban|secular|inequality|women|poverty", "Society & Demographics"),
        ],
    },
    "GS-4": {
        "default_topic": "Ethics & Governance",
        "keywords": {
            "ethics": 5, "ethical": 4, "integrity": 4, "probity": 5, "corruption": 4,
            "whistleblower": 5, "lokpal": 5, "cvc": 4, "transparency": 4, "accountability": 4,
            "conflict of interest": 5, "compassion": 4, "empathy": 4, "dilemma": 4,
            "public trust": 4, "governance failure": 3, "selection bias": 4, "moral": 4,
            "constitutional morality": 5, "bias": 3, "civic ethics": 4,
        },
        "topics": [
            (r".*", "Ethics & Governance"),
        ],
    },
}

STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "from", "into", "over", "after", "under",
    "amid", "says", "said", "what", "why", "how", "who", "when", "where", "will", "not",
    "are", "was", "were", "has", "have", "had", "been", "being", "more", "than", "new",
    "india", "indian", "govt", "government", "union", "state", "states", "centre", "central",
    "minister", "court", "news", "report", "hindu", "express", "editorial", "explained",
    "opinion", "analysis", "today", "year", "years", "two", "three", "one", "first", "its",
    "his", "her", "their", "about", "against", "between", "around", "near", "onto",
}

TRAILING_SOURCE_RE = re.compile(
    r"\s*[-–|•]\s*(?:The Indian Express|The Hindu|Indian Express|IE Online|Express News Service)\s*$",
    re.IGNORECASE,
)

TRAILING_BOILERPLATE_RE = re.compile(
    r"\s*(?:\|\s*)?(?:Read more|Click here|Also read\s*:|Watch video|Follow us on|Subscribe now|Stay updated)\b.*$",
    re.IGNORECASE,
)

GNEWS_HTML_RE = re.compile(r"<a\s+href=[^>]+>.*?</a>\s*&nbsp;\s*&nbsp;\s*<font[^>]*>.*?</font>", re.IGNORECASE | re.DOTALL)

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def clean_headline(raw: str) -> str:
    """Clean HTML entities and trailing paper suffix only — keep newspaper headline verbatim."""
    if not raw:
        return ""
    text = html.unescape(html.unescape(raw))
    text = re.sub(r"<[^>]+>", " ", text)
    text = text.replace("\u00a0", " ").replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(r"\s+", " ", text).strip()
    text = TRAILING_SOURCE_RE.sub("", text).strip()
    return text


def clean_verbatim_deck(raw: str, headline: str) -> str | None:
    """
    Preserve the newspaper's own RSS description/summary word-for-word ONLY when substantive.
    Returns None if empty, Google News boilerplate, or merely repeats the headline.
    """
    if not raw:
        return None
    # Strip Google News anchor+publisher boilerplate verbatim
    stripped = GNEWS_HTML_RE.sub("", raw)
    # Double-unescape catches &amp;rsquo; / &amp;#39; emitted by feeds
    text = html.unescape(html.unescape(stripped))
    text = re.sub(r"<[^>]+>", " ", text)
    text = text.replace("\u00a0", " ").replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(r"\s+", " ", text).strip()
    text = TRAILING_SOURCE_RE.sub("", text).strip()
    text = TRAILING_BOILERPLATE_RE.sub("", text).strip()

    if not text or len(text) < 35:
        return None

    # Drop generic/boilerplate publisher lines or copies of the headline
    low = text.lower()
    if low.startswith(("follow us", "click here", "subscribe to", "read the full")):
        return None

    d_norm = re.sub(r"[^a-z0-9]", "", low)
    t_norm = re.sub(r"[^a-z0-9]", "", headline.lower())
    if not d_norm or d_norm == t_norm:
        return None
    if t_norm and d_norm.startswith(t_norm) and (len(d_norm) - len(t_norm)) < 32:
        return None
    if t_norm and len(t_norm) > 25 and t_norm in d_norm and (len(d_norm) - len(t_norm)) < 32:
        return None

    return text


def parse_pubdate(raw: str) -> dt.datetime | None:
    if not raw:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(IST)
    except Exception:
        return None


def format_ist_label(ts: dt.datetime | None) -> str:
    if not ts:
        return ""
    day_time = ts.strftime("%d %b, %I:%M %p IST")
    # Strip leading zero from hour only (e.g. "23 Dec, 08:55 AM IST" -> "23 Dec, 8:55 AM IST")
    return re.sub(r", 0(\d:)", r", \1", day_time)


def fetch_xml(url: str, timeout: int = 12) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; TheMarginUPSC/1.0; +https://github.com/)",
            "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def host_allowed(url: str, expected_code: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    if expected_code == "TH":
        return host == "thehindu.com" or host.endswith(".thehindu.com")
    if expected_code == "IE":
        return host == "indianexpress.com" or host.endswith(".indianexpress.com")
    return False


def resolve_google_news_url(gnews_url: str, timeout: int = RESOLVE_TIMEOUT_SEC) -> str:
    """
    Resolve a Google News RSS redirect URL to its direct indianexpress.com article URL
    using Python stdlib only. Falls back safely to the original URL on any error/timeout.
    """
    parsed = urlparse(gnews_url)
    host = (parsed.hostname or "").lower()
    if host_allowed(gnews_url, "IE"):
        return gnews_url
    if not host.endswith("news.google.com") or "/articles/" not in parsed.path:
        return gnews_url

    article_id = parsed.path.rstrip("/").split("/")[-1]
    if not article_id:
        return gnews_url

    for attempt in range(RESOLVE_RETRIES):
        try:
            req = urllib.request.Request(
                gnews_url,
                headers={"User-Agent": BROWSER_UA, "Accept": "text/html,application/xhtml+xml"},
            )
            with urllib.request.urlopen(req, timeout=timeout + attempt * 2) as resp:
                final_url = resp.geturl()
                if host_allowed(final_url, "IE"):
                    return final_url
                body = resp.read().decode("utf-8", errors="ignore")

            ts_match = re.search(r'data-n-a-ts="(\d+)"', body)
            sg_match = re.search(r'data-n-a-sg="([^"]+)"', body)
            if not (ts_match and sg_match):
                continue

            inner = [
                "garturlreq",
                [
                    ["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1],
                    "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0,
                ],
                article_id,
                int(ts_match.group(1)),
                sg_match.group(1),
            ]
            payload = [[["Fbv4je", json.dumps(inner), None, "generic"]]]
            data = urllib.parse.urlencode({"f.req": json.dumps(payload)}).encode("utf-8")
            breq = urllib.request.Request(
                "https://news.google.com/_/DotsSplashUi/data/batchexecute",
                data=data,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                    "User-Agent": BROWSER_UA,
                },
                method="POST",
            )
            with urllib.request.urlopen(breq, timeout=timeout + attempt * 2) as bresp:
                bres = bresp.read().decode("utf-8", errors="ignore")

            for line in bres.splitlines():
                if "garturlres" in line:
                    outer = json.loads(line)
                    result = json.loads(outer[0][2])
                    if isinstance(result, list) and len(result) > 1 and isinstance(result[1], str):
                        candidate = result[1].strip()
                        if candidate.startswith(("https://", "http://")) and host_allowed(candidate, "IE"):
                            return candidate
        except Exception:
            continue
    return gnews_url


def fetch_th_items(now: dt.datetime) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for section, url, boost in TH_FEEDS:
        try:
            root = ET.fromstring(fetch_xml(url))
        except Exception as e:
            print(f"[WARN] TH {section} failed: {e}", file=sys.stderr)
            continue
        for node in root.findall(".//item"):
            title = clean_headline(node.findtext("title", ""))
            deck = clean_verbatim_deck(node.findtext("description", ""), title)
            link = (node.findtext("link", "") or "").strip()
            pub = parse_pubdate(node.findtext("pubDate", ""))
            if not title or len(title) < 18 or not host_allowed(link, "TH"):
                continue
            if pub and (now - pub).total_seconds() > MAX_AGE_HOURS * 3600:
                continue
            items.append({
                "source_code": "TH",
                "source_name": "The Hindu",
                "section": section,
                "section_boost": boost,
                "title": title,
                "deck": deck,
                "url": link,
                "pub": pub,
            })
    return items


def fetch_ie_items(now: dt.datetime) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    direct_ok = False
    for section, url, boost in IE_DIRECT_FEEDS:
        try:
            root = ET.fromstring(fetch_xml(url, timeout=8))
            found = 0
            for node in root.findall(".//item"):
                title = clean_headline(node.findtext("title", ""))
                deck = clean_verbatim_deck(node.findtext("description", ""), title)
                link = (node.findtext("link", "") or "").strip()
                pub = parse_pubdate(node.findtext("pubDate", ""))
                if not title or len(title) < 18 or not host_allowed(link, "IE"):
                    continue
                if pub and (now - pub).total_seconds() > MAX_AGE_HOURS * 3600:
                    continue
                items.append({
                    "source_code": "IE",
                    "source_name": "The Indian Express",
                    "section": section,
                    "section_boost": boost,
                    "title": title,
                    "deck": deck,
                    "url": link,
                    "pub": pub,
                })
                found += 1
            if found > 0:
                direct_ok = True
        except Exception:
            break

    if direct_ok:
        print(f"[INFO] IE direct RSS succeeded ({len(items)} raw items)")
        return items

    print("[INFO] IE direct RSS returned 403/unavailable; using Google News RSS scoped strictly to indianexpress.com")
    for section, url, boost in IE_GNEWS_FEEDS:
        try:
            root = ET.fromstring(fetch_xml(url, timeout=12))
        except Exception as e:
            print(f"[WARN] IE GNews {section} failed: {e}", file=sys.stderr)
            continue
        for node in root.findall(".//item"):
            src_el = node.find("source")
            src_url = (src_el.attrib.get("url", "") if src_el is not None else "").strip()
            if not host_allowed(src_url, "IE"):
                continue  # Strict guarantee: Indian Express ONLY
            title = clean_headline(node.findtext("title", ""))
            deck = clean_verbatim_deck(node.findtext("description", ""), title)
            link = (node.findtext("link", "") or "").strip()
            pub = parse_pubdate(node.findtext("pubDate", ""))
            if not title or len(title) < 20 or not link:
                continue
            if pub and (now - pub).total_seconds() > MAX_AGE_HOURS * 3600:
                continue
            items.append({
                "source_code": "IE",
                "source_name": "The Indian Express",
                "section": section,
                "section_boost": boost,
                "title": title,
                "deck": deck,
                "url": link,
                "pub": pub,
            })
    return items


def resolve_selected_ie_links(clusters: list[dict[str, Any]]) -> tuple[int, int]:
    """Resolve Google News redirect URLs only for the final selected IE articles."""
    targets: list[dict[str, Any]] = []
    for cl in clusters:
        for art in cl["articles"]:
            if art["source_code"] == "IE" and "news.google.com" in art["url"]:
                targets.append(art)

    if not targets:
        return 0, 0

    resolved_ok = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=RESOLVE_WORKERS) as pool:
        future_map = {pool.submit(resolve_google_news_url, art["url"]): art for art in targets}
        for fut in concurrent.futures.as_completed(future_map):
            art = future_map[fut]
            try:
                new_url = fut.result()
                if host_allowed(new_url, "IE"):
                    art["url"] = new_url
                    resolved_ok += 1
            except Exception:
                pass
    return resolved_ok, len(targets)


def tokenize(text: str) -> set[str]:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", text.lower())
    out = set()
    for tok in cleaned.split():
        if len(tok) < 3 or tok in STOPWORDS:
            continue
        for suf in ("ations", "ation", "ments", "ment", "ings", "ing", "ies", "ers", "ed", "es", "s"):
            if len(tok) > len(suf) + 3 and tok.endswith(suf):
                tok = tok[:-len(suf)]
                break
        out.add(tok)
    return out


def score_article(item: dict[str, Any]) -> dict[str, Any] | None:
    title_low = item["title"].lower()
    deck_low = (item["deck"] or "").lower()
    text = f"{item['title']} {item['deck'] or ''}"
    is_editorial_or_exp = item["section"] in ("Editorial", "Explained", "Lead", "Columns")

    if NOISE_PATTERNS.search(text) and not SPORTS_POLICY_ALLOW.search(text):
        return None

    scores: dict[str, int] = {}
    for paper, cfg in TAXONOMY.items():
        p_score = 0
        for kw, w in cfg["keywords"].items():
            pat = r"\b" + re.escape(kw) + r"\b"
            if re.search(pat, title_low):
                p_score += w + (1 if w >= 3 else 0)
            elif deck_low and re.search(pat, deck_low):
                p_score += w
        scores[paper] = p_score

    best_paper = max(scores, key=scores.get)
    raw_kw_score = scores[best_paper]
    missing_deck_bonus = 2 if (not item["deck"] and is_editorial_or_exp) else 0
    must_read_bonus = 3 if MUST_READ_SIGNALS.search(title_low) else (1 if MUST_READ_SIGNALS.search(text.lower()) else 0)
    total_score = raw_kw_score + item["section_boost"] + missing_deck_bonus + must_read_bonus

    if raw_kw_score < 2 and item["section"] not in ("Editorial", "Explained"):
        return None
    if item["section"] in ("National", "India", "Business", "World") and raw_kw_score < 4:
        return None
    if raw_kw_score == 0:
        best_paper = "GS-2"

    topic = TAXONOMY[best_paper]["default_topic"]
    matched_topic = False
    for pat, label in TAXONOMY[best_paper]["topics"]:
        if re.search(pat, title_low):
            topic = label
            matched_topic = True
            break
    if not matched_topic:
        for pat, label in TAXONOMY[best_paper]["topics"]:
            if re.search(pat, text.lower()):
                topic = label
                break

    tags: list[str] = []
    if item["section"] in ("Editorial", "Lead", "Columns"):
        tags.append("Editorial")
    if item["section"] == "Explained":
        tags.append("Explained")
    if re.search(
        r"\b(article|section|act|scheme|index|species|ramsar|wetland|gi tag|isro|drdo|satellite|"
        r"aravalli|western ghats|rbi|mpc|committee|commission|concurrent list|gst|cag|eci|niti aayog|unesco)\b",
        text.lower(),
    ):
        tags.append("Prelims")

    uid = hashlib.sha1(f"{item['source_code']}:{item['title']}".encode("utf-8")).hexdigest()[:12]
    return {
        **item,
        "id": uid,
        "paper": best_paper,
        "topic": topic,
        "tags": tags,
        "score": total_score,
        "raw_kw_score": raw_kw_score,
        "tokens": tokenize(item["title"]),
    }


def similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter < 3:
        return 0.0
    union = len(a | b)
    jaccard = inter / union
    contain = inter / min(len(a), len(b))
    return max(jaccard, contain * 0.78)


def merge_two_clusters(target: dict[str, Any], incoming: dict[str, Any]) -> None:
    for art in incoming["articles"]:
        if not any(a["url"] == art["url"] for a in target["articles"]):
            if art["source_code"] not in target["source_codes"]:
                target["articles"].append(art)
                target["source_codes"].add(art["source_code"])
                target["primary"]["score"] += 5
                # If the primary lacks a verbatim RSS deck, borrow the other paper's verbatim RSS deck
                if not target["primary"].get("deck") and art.get("deck"):
                    target["primary"]["deck"] = art["deck"]
                target["tokens"] |= art["tokens"]
                for t in art["tags"]:
                    if t not in target["primary"]["tags"]:
                        target["primary"]["tags"].append(t)


def deduplicate_and_merge(scored: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(
        scored,
        key=lambda x: (x["score"], bool(x["deck"]), x["pub"].timestamp() if x["pub"] else 0),
        reverse=True,
    )
    clusters: list[dict[str, Any]] = []

    for art in ordered:
        matched_cluster = None
        for cl in clusters:
            if similarity(art["tokens"], cl["tokens"]) >= 0.44:
                matched_cluster = cl
                break
        if matched_cluster is None:
            clusters.append({
                "primary": art,
                "articles": [art],
                "tokens": set(art["tokens"]),
                "source_codes": {art["source_code"]},
            })
        else:
            merge_two_clusters(matched_cluster, {"articles": [art], "tokens": art["tokens"]})
    return clusters


# Silent Gemini AI Triage ONLY (never generates, rewrites, or paraphrases article prose)
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
GEMINI_ENDPOINT = os.environ.get("GEMINI_ENDPOINT", "https://generativelanguage.googleapis.com/v1/interactions").strip()
ALLOWED_PAPERS = {"GS-1", "GS-2", "GS-3", "GS-4"}
ALLOWED_TAGS = {"Editorial", "Explained", "Prelims"}


def extract_interaction_text(payload: dict[str, Any]) -> str:
    if isinstance(payload.get("output_text"), str) and payload["output_text"].strip():
        return payload["output_text"].strip()
    steps = payload.get("steps") or []
    for step in reversed(steps):
        if step.get("type") == "model_output":
            texts = [
                item.get("text", "")
                for item in (step.get("content") or [])
                if item.get("type") == "text" and isinstance(item.get("text"), str)
            ]
            if texts:
                return "".join(texts).strip()
    return ""


def ai_triage_clusters(clusters: list[dict[str, Any]], api_key: str) -> tuple[list[dict[str, Any]], int, int]:
    """
    Silent AI triage ONLY: drops noise, ranks Must-Read, verifies cross-paper duplicates,
    and assigns GS-1..GS-4 + short topic labels. NEVER alters headlines or RSS decks.
    Returns (triaged_clusters, dropped_count, merged_extra_count).
    """
    compact_input = [
        {
            "id": cl["primary"]["id"],
            "title": cl["primary"]["title"],
            "deck": (cl["primary"]["deck"] or "")[:240],
            "sources": [{"code": a["source_code"], "section": a["section"]} for a in cl["articles"]],
            "currentPaper": cl["primary"]["paper"],
            "currentTopic": cl["primary"]["topic"],
        }
        for cl in clusters
    ]

    schema = {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "keep": {"type": "boolean"},
                        "mustRead": {"type": "boolean"},
                        "paper": {"type": "string", "enum": ["GS-1", "GS-2", "GS-3", "GS-4"]},
                        "topic": {"type": "string"},
                        "tags": {
                            "type": "array",
                            "items": {"type": "string", "enum": ["Editorial", "Explained", "Prelims"]},
                        },
                        "duplicateOf": {"type": "string"},
                    },
                    "required": ["id", "keep", "mustRead", "paper", "topic"],
                },
            }
        },
        "required": ["items"],
    }

    system_instruction = (
        "You are a silent UPSC CSE news triage classifier for The Hindu and The Indian Express. "
        "DO NOT write, summarize, paraphrase, or generate any prose. Return ONLY classification metadata. "
        "Set keep=false for non-UPSC noise: party-political rhetoric/rallies/blame games, routine crime/accidents, "
        "celebrity/entertainment/sports match scores (unless national policy/awards), daily market/rupee/gold tickers, "
        "and hyper-local civic squabbles with no national policy dimension. "
        "Set mustRead=true for ONLY the top 10-12 highest-yield stories (SC/Constitutional rulings, Parliament Bills/Acts, "
        "ECI/CAG/RBI MPC/Finance Commission/NITI Aayog, major Union schemes, key IR summits, climate/biodiversity treaties, "
        "core macro/fiscal/trade shifts, ISRO/DRDO milestones, top Editorials/Explained). "
        "Assign paper strictly from GS-1, GS-2, GS-3, GS-4. "
        "Assign topic as a concise 2-4 word syllabus label only (e.g. 'Polity & Federalism', 'Economy & RBI', 'International Relations'). "
        "If two items cover the exact same news event across TH and IE, set duplicateOf to the stronger item's id (else empty string)."
    )

    body = {
        "model": GEMINI_MODEL,
        "store": False,
        "system_instruction": system_instruction,
        "input": json.dumps(compact_input, ensure_ascii=False),
        "response_format": {
            "type": "text",
            "mime_type": "application/json",
            "schema": schema,
        },
    }

    req = urllib.request.Request(
        GEMINI_ENDPOINT,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=75) as resp:
            raw_resp = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", errors="ignore")[:240].replace("\n", " ")
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code}: {detail or e.reason}") from e

    text = extract_interaction_text(raw_resp)
    if not text:
        raise ValueError("Empty model_output text from Gemini API")

    parsed = json.loads(text)
    by_id = {
        item["id"]: item
        for item in (parsed.get("items") or [])
        if isinstance(item, dict) and item.get("id")
    }
    if not by_id:
        raise ValueError("Gemini triage returned 0 matching item IDs")

    cluster_map = {cl["primary"]["id"]: cl for cl in clusters}
    dropped = 0
    merged_extra = 0
    kept_clusters: list[dict[str, Any]] = []
    consumed: set[str] = set()

    # First pass: handle AI-verified cross-paper duplicates
    for cl in clusters:
        cid = cl["primary"]["id"]
        ai = by_id.get(cid)
        if not ai:
            continue
        if ai.get("keep") is False:
            continue
        dup_id = str(ai.get("duplicateOf") or "").strip()
        if dup_id and dup_id != cid and dup_id in cluster_map and dup_id not in consumed and cid not in consumed:
            target = cluster_map[dup_id]
            target_ai = by_id.get(dup_id)
            if not target_ai or target_ai.get("keep") is not False:
                if cl["source_codes"].isdisjoint(target["source_codes"]):
                    merge_two_clusters(target, cl)
                    consumed.add(cid)
                    merged_extra += 1

    # Second pass: apply triage tags & keep/drop
    for cl in clusters:
        cid = cl["primary"]["id"]
        if cid in consumed:
            continue
        ai = by_id.get(cid)
        if ai:
            if ai.get("keep") is False:
                dropped += 1
                continue
            p = cl["primary"]
            if ai.get("paper") in ALLOWED_PAPERS:
                p["paper"] = ai["paper"]
            raw_topic = str(ai.get("topic") or "").strip()
            # Guard against long prose slipping into topic tag
            if raw_topic and len(raw_topic) <= 36 and len(raw_topic.split()) <= 5:
                p["topic"] = raw_topic
            if isinstance(ai.get("tags"), list):
                cleaned_tags = list(dict.fromkeys(
                    [t for t in ai["tags"] if t in ALLOWED_TAGS]
                    + [t for t in p["tags"] if t in ("Editorial", "Explained")]
                ))
                p["tags"] = cleaned_tags
            p["ai_must_read"] = bool(ai.get("mustRead"))
        kept_clusters.append(cl)

    return kept_clusters, dropped, merged_extra


def build_story(cluster: dict[str, Any], is_must_read: bool) -> dict[str, Any]:
    p = cluster["primary"]
    arts = cluster["articles"]

    tags: list[str] = []
    if is_must_read:
        tags.append("Must-Read")
    for t in p["tags"]:
        if t in ALLOWED_TAGS and t not in tags:
            tags.append(t)

    sources = [
        {
            "code": a["source_code"],
            "name": a["source_name"],
            "section": a["section"],
            "url": a["url"],
            "publishedIso": a["pub"].isoformat() if a["pub"] else "",
            "publishedLabel": format_ist_label(a["pub"]),
        }
        for a in arts
    ]

    return {
        "id": p["id"],
        "title": p["title"],
        "deck": p["deck"] if p.get("deck") else None,
        "paper": p["paper"],
        "topic": p["topic"],
        "tags": tags,
        "priority": "must-read" if is_must_read else "standard",
        "publishedIso": p["pub"].isoformat() if p["pub"] else "",
        "publishedLabel": format_ist_label(p["pub"]),
        "score": p["score"],
        "sources": sources,
    }


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def update_archive(now: dt.datetime, edition: dict[str, Any]) -> tuple[Path, int]:
    """Save today's IST snapshot, prune archives older than 14 days, rebuild archive/index.json."""
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    today_date = now.date()
    today_str = today_date.isoformat()
    snapshot_path = ARCHIVE_DIR / f"{today_str}.json"
    atomic_write_json(snapshot_path, edition)

    cutoff = today_date - dt.timedelta(days=ARCHIVE_RETENTION_DAYS - 1)
    pruned = 0
    date_re = re.compile(r"^(\d{4}-\d{2}-\d{2})\.json$")
    entries: list[dict[str, Any]] = []

    for f in sorted(ARCHIVE_DIR.iterdir(), reverse=True):
        m = date_re.match(f.name)
        if not m:
            continue
        date_str = m.group(1)
        try:
            f_date = dt.date.fromisoformat(date_str)
        except ValueError:
            continue
        if f_date < cutoff:
            try:
                f.unlink()
                pruned += 1
            except OSError:
                pass
            continue
        try:
            snap = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        stories_list = snap.get("stories") or snap.get("briefs") or []
        stats = snap.get("stats") or {}
        entries.append({
            "date": date_str,
            "label": f_date.strftime("%d %b %Y"),
            "editionLabel": snap.get("editionLabel", f_date.strftime("%d %b %Y")),
            "total": int(stats.get("total", len(stories_list))),
            "mustRead": int(
                stats.get(
                    "mustRead",
                    sum(1 for s in stories_list if s.get("priority") == "must-read"),
                )
            ),
            "triage_mode": snap.get("triage_mode", snap.get("enrichment_mode", "rules")),
            "generated_at_ist": snap.get("generated_at_ist", ""),
        })

    entries.sort(key=lambda x: x["date"], reverse=True)
    for overflow in entries[ARCHIVE_RETENTION_DAYS:]:
        try:
            (ARCHIVE_DIR / f"{overflow['date']}.json").unlink()
            pruned += 1
        except OSError:
            pass
    entries = entries[:ARCHIVE_RETENTION_DAYS]

    index_payload = {
        "updatedAt": now.isoformat(),
        "retentionDays": ARCHIVE_RETENTION_DAYS,
        "dates": entries,
    }
    atomic_write_json(ARCHIVE_INDEX_PATH, index_payload)
    return snapshot_path, pruned


def main() -> int:
    now = dt.datetime.now(IST)
    no_ai_flag = "--no-ai" in sys.argv
    api_key = "" if no_ai_flag else os.environ.get("GEMINI_API_KEY", "").strip()

    print(f"[INFO] Fetching live feeds at {now.strftime('%d %b %Y, %I:%M %p IST')}...")

    th_items = fetch_th_items(now)
    ie_items = fetch_ie_items(now)
    print(f"[INFO] Raw items -> TH: {len(th_items)}, IE: {len(ie_items)}")
    if not th_items and not ie_items:
        print("[ERROR] Both The Hindu and The Indian Express returned 0 items; keeping previous edition.", file=sys.stderr)
        return 1

    scored: list[dict[str, Any]] = []
    for item in th_items + ie_items:
        s = score_article(item)
        if s:
            scored.append(s)

    print(f"[INFO] UPSC-relevant items after rule filter -> {len(scored)}")

    clusters = deduplicate_and_merge(scored)
    clusters.sort(
        key=lambda c: (
            len(c["source_codes"]) > 1,
            c["primary"]["score"],
            c["primary"]["pub"].timestamp() if c["primary"]["pub"] else 0,
        ),
        reverse=True,
    )

    # Pre-select top balanced pool for optional silent AI triage
    triage_mode = "rules"
    last_error = "none"
    ai_dropped = 0
    ai_merged = 0
    if api_key:
        pool = clusters[:48]
        print(f"[INFO] Running silent AI triage on {len(pool)} clusters via Gemini ({GEMINI_MODEL})...")
        try:
            clusters, ai_dropped, ai_merged = ai_triage_clusters(pool, api_key)
            triage_mode = "ai"
        except Exception as e:
            last_error = f"{type(e).__name__}: {e}"
            print(f"[WARN] AI triage failed ({last_error}); keeping rule-based triage", file=sys.stderr)
    else:
        last_error = "GEMINI_API_KEY not set"

    # Re-sort: dual-paper merged first, AI mustRead flag if active, score, recency
    clusters.sort(
        key=lambda c: (
            bool(c["primary"].get("ai_must_read")) if triage_mode == "ai" else False,
            len(c["source_codes"]) > 1,
            c["primary"]["score"],
            c["primary"]["pub"].timestamp() if c["primary"]["pub"] else 0,
        ),
        reverse=True,
    )

    # Balanced selection: merged TH+IE first, then interleave TH and IE evenly
    merged_cls = [c for c in clusters if len(c["source_codes"]) > 1]
    th_only = [c for c in clusters if c["source_codes"] == {"TH"}]
    ie_only = [c for c in clusters if c["source_codes"] == {"IE"}]

    selected: list[dict[str, Any]] = []
    for cl in merged_cls[:MAX_TOTAL_STORIES]:
        selected.append(cl)

    ti = 0
    ii = 0
    while len(selected) < MAX_TOTAL_STORIES and (ti < len(th_only) or ii < len(ie_only)):
        if ti < len(th_only):
            selected.append(th_only[ti])
            ti += 1
        if len(selected) >= MAX_TOTAL_STORIES:
            break
        if ii < len(ie_only):
            selected.append(ie_only[ii])
            ii += 1

    # Re-apply final Must-Read ranking (cap strictly at TARGET_MUST_READ = 12)
    selected.sort(
        key=lambda c: (
            bool(c["primary"].get("ai_must_read")) if triage_mode == "ai" else False,
            len(c["source_codes"]) > 1,
            c["primary"]["score"],
            c["primary"]["pub"].timestamp() if c["primary"]["pub"] else 0,
        ),
        reverse=True,
    )

    # Resolve Google News redirect URLs to direct indianexpress.com URLs
    ie_resolved, ie_attempted = resolve_selected_ie_links(selected)
    if ie_attempted:
        print(f"[INFO] IE direct URL resolution -> {ie_resolved}/{ie_attempted} resolved")

    if triage_mode == "ai" and any(c["primary"].get("ai_must_read") for c in selected):
        must_count = 0
        stories = []
        for cl in selected:
            want_must = bool(cl["primary"].get("ai_must_read")) and must_count < TARGET_MUST_READ
            if want_must:
                must_count += 1
            stories.append(build_story(cl, is_must_read=want_must))
        # Ensure minimum 10 Must-Reads if AI returned fewer
        if must_count < 10:
            for st in stories:
                if st["priority"] != "must-read" and must_count < min(10, len(stories)):
                    st["priority"] = "must-read"
                    if "Must-Read" not in st["tags"]:
                        st["tags"].insert(0, "Must-Read")
                    must_count += 1
    else:
        stories = [
            build_story(cl, is_must_read=(idx < TARGET_MUST_READ))
            for idx, cl in enumerate(selected)
        ]

    merged_count = sum(1 for s in stories if len(s["sources"]) > 1)
    th_count = sum(1 for s in stories if any(src["code"] == "TH" for src in s["sources"]))
    ie_count = sum(1 for s in stories if any(src["code"] == "IE" for src in s["sources"]))
    deck_count = sum(1 for s in stories if s["deck"])
    must_total = sum(1 for s in stories if s["priority"] == "must-read")
    by_paper: dict[str, int] = {}
    for s in stories:
        by_paper[s["paper"]] = by_paper.get(s["paper"], 0) + 1

    generated_at_ist = now.strftime("%d %b %Y, %I:%M %p IST")
    time_short_ist = now.strftime("%I:%M %p IST").lstrip("0")

    print(
        f"[SUMMARY] Triage mode: {triage_mode} | Stories: {len(stories)} | Must-Read: {must_total} | "
        f"Merged TH+IE: {merged_count} | AI dropped: {ai_dropped} | AI merged: {ai_merged} | Last error: {last_error}"
    )

    edition = {
        "editionLabel": f"{now.strftime('%d %b %Y')} · {time_short_ist}",
        "editionDate": now.date().isoformat(),
        "generatedAt": now.isoformat(),
        "generated_at_ist": generated_at_ist,
        "updatedTimeIst": time_short_ist,
        "triage_mode": triage_mode,
        "triage_model": GEMINI_MODEL if triage_mode == "ai" else "",
        "sources": ["The Hindu", "The Indian Express"],
        "stats": {
            "total": len(stories),
            "mustRead": must_total,
            "mergedDuplicates": merged_count,
            "withTheHindu": th_count,
            "withIndianExpress": ie_count,
            "withDeck": deck_count,
            "ieDirectResolved": ie_resolved,
            "ieGnewsAttempted": ie_attempted,
            "byPaper": by_paper,
        },
        "stories": stories,
    }

    atomic_write_json(OUT_PATH, edition)
    snapshot_path, pruned = update_archive(now, edition)

    print(f"[DONE] Wrote {len(stories)} verbatim newspaper stories ({deck_count} with deck, {merged_count} merged TH+IE) -> {OUT_PATH}")
    print(f"[DONE] Archive snapshot -> {snapshot_path} (pruned {pruned} old file(s))")
    print(f"[DONE] Split -> TH: {th_count}, IE: {ie_count}, Papers: {by_paper}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
