#!/usr/bin/env python3
"""
The Margin — Live RSS Collector, Deduplicator & UPSC Classifier
Sources: EXCLUSIVELY The Hindu and The Indian Express.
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
MAX_TOTAL_BRIEFS = 26
TARGET_MUST_READ = 12
ARCHIVE_RETENTION_DAYS = 14
RESOLVE_TIMEOUT_SEC = 5
RESOLVE_WORKERS = 4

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
    # Sports match scores / entertainment / lifestyle
    r"\b(?:cricket|ipl|wpl|t20|odi|test match|ranji|bcci selection|fifa|football|premier league|la liga|"
    r"tennis|wimbledon|us open|french open|badminton|hockey match|live score|playing xi|centurion|wicket|"
    r"box office|bollywood|tollywood|kollywood|mollywood|hollywood|ott release|netflix|amazon prime|"
    r"trailer|teaser|movie review|film review|actor|actress|celebrity|wedding|divorce|breakup|"
    r"gta\s*6|video game|gaming|esports|horoscope|astrology|recipe|fashion|beauty|skincare|bigg boss)\b|"
    # Daily market tickers / commodity prices
    r"\b(?:stock(?:s)? to watch|stocks to buy|sensex|nifty|share price|target price|dividend alert|"
    r"ipo allotment|ipo subscription|gmp today|closing bell|market wrap|dalal street|"
    r"gold (?:price|rate)|silver (?:price|rate)|petrol (?:price|rate)|diesel (?:price|rate)|"
    r"rupee\s+(?:rises|falls|slips|gains|drops|edges|opens|closes|weakens|strengthens))\b|"
    # Routine crime / accidents
    r"\b(?:murder(?:ed)?|stabbed|robbery|theft|burglary|chain snatch|road accident|crash kills|"
    r"drowns|missing boy|missing girl|suicide|molest|gang[\s-]?rape accused|arrested with|ganja seized|"
    r"smuggling gold|brawl|hit[\s-]?and[\s-]?run|booked for cheating|cyber fraud loses)\b|"
    # Hyper-local civic squabbles
    r"\b(?:pipe(?:line)? leak|water supply disrupted|water cut|power cut|load shedding|"
    r"weather forecast today|traffic advisory|pothole|garbage heap|stray dog|parking row|"
    r"civic body row|ward councillor|metro feeder|rainwater logging)\b|"
    # Exam coaching / admit cards
    r"\b(?:clat\s*ug|neet\s*pg|admit card|cut[\s-]?off marks|hall ticket|answer key|counselling schedule)\b|"
    # Party-political rhetoric / rallies / blame games
    r"\b(?:election rally|campaign trail|roadshow|war of words|blame game|seat[\s-]?sharing|"
    r"slams|takes a dig|hits out at|mocks|taunts|flays|lashes out|trade[sd]? barbs|"
    r"liquor\s+policy|liquor\s+lobby|defects to|joins bjp|joins congress|manifesto war)\b|"
    r"\b(?:udf|ldf|bjp|congress|aap|tmc|dmk|sp|bsp|rjd|jdu|ncp|shiv sena)\s+"
    r"(?:supports|slams|attacks|opposes|criticises|blames|accuses|mocks|targets)\b"
    r")",
    re.IGNORECASE,
)

# High-priority UPSC signal boost (for capping Must-Read at 10-12/day)
MUST_READ_SIGNALS = re.compile(
    r"\b("
    r"supreme court|constitutional bench|constitution|article\s+\d+|parliament|"
    r"lok sabha|rajya sabha|bill|act,?\s*\d{4}|ordinance|amendment|"
    r"election commission|\beci\b|\bcag\b|\brbi\b|\bmpc\b|finance commission|niti aayog|"
    r"sebi|irdai|trai|lokpal|cvc|nhrc|ngt|cpcb|"
    r"union cabinet|pm[\s-]|union scheme|flagship scheme|national policy|"
    r"summit|bilateral|multilateral|brics|quad|g20|g7|asean|unsc|wto|imf|world bank|cop\d+|"
    r"biodiversity|climate|emissions?|net zero|ramsar|wetland|aravalli|western ghats|"
    r"gdp|inflation|cpi|wpi|fiscal deficit|monetary policy|repo rate|gst|tariff|trade agreement|fta|"
    r"isro|drdo|satellite|launch vehicle|quantum|semiconductor|ai governance|biotech|nuclear"
    r")\b",
    re.IGNORECASE,
)

# Syllabus taxonomy with weighted UPSC keywords (strictly GS-1..GS-4)
TAXONOMY: dict[str, dict[str, Any]] = {
    "GS-2": {
        "syllabus": "GS-2 · Polity, Governance & International Relations",
        "why": "High-yield GS-2 issue linking constitutional governance, statutory bodies, welfare delivery, or India's foreign policy. Track exact Articles, Acts, committees, and institutional mandates.",
        "mains": "Evaluate the constitutional and institutional implications of this development for India's governance or external relations. Suggest a balanced way forward. (150 words / 10 marks)",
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
        "subtopics": [
            (r"supreme court|high court|cji|judicial|tribunal|bail|verdict|contempt|constitutional bench", "GS-2 · Judiciary & Constitutional Law"),
            (r"governor|lieutenant governor|federal|assembly|parliament|election|eci|delimitation|nomination|ordinance|concurrent list|seventh schedule", "GS-2 · Federalism, Legislature & Constitutional Bodies"),
            (r"china|pakistan|bangladesh|nepal|sri lanka|myanmar|asean|brics|quad|bilateral|summit|unsc|wto|treaty|embassy|diploma|sanction|iran|israel|russia|ukraine|g20|g7|indo-pacific|nato", "GS-2 · International Relations & Multilateralism"),
            (r"health|education|welfare|nutrition|tribal|minority|reservation|child|disability|social justice|scheme", "GS-2 · Social Justice, Welfare & Governance"),
        ],
    },
    "GS-3": {
        "syllabus": "GS-3 · Economy, Environment, Sci-Tech & Security",
        "why": "Core GS-3 material connecting policy choices to macro indicators, regulatory mandates, ecological balance, emerging technologies, or internal security.",
        "mains": "Critically examine the key drivers, trade-offs, and institutional safeguards required to address this economic, environmental, or technological challenge in India. (150 words / 10 marks)",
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
        "subtopics": [
            (r"missile|defence|drdo|army|navy|air force|border|security|insurgency|naxal|terror|drone|military|intercept|patriot", "GS-3 · Internal Security & Defence"),
            (r"rbi|mpc|repo rate|inflation|gdp|fiscal|tax|gst|trade|export|fdi|forex|bank|write-off|irdai|sebi|budget|economy|tariff|loan|credit|msme", "GS-3 · Indian Economy & Financial Regulation"),
            (r"isro|satellite|quantum|artificial intelligence|\bai\b|cyber|biotech|genome|ccmb|space|science|vaccine|semiconductor|nuclear", "GS-3 · Science, Technology & Innovation"),
            (r"agriculture|msp|farmer|crop|fertiliser|irrigation|food security", "GS-3 · Agriculture & Rural Economy"),
            (r"climate|carbon|aravalli|forest|wildlife|wetland|ramsar|pollution|aqi|environment|biodiversity|ecology|conservation|mining|species|renewable|hydrogen|net zero|cop", "GS-3 · Environment, Ecology & Climate Change"),
        ],
    },
    "GS-1": {
        "syllabus": "GS-1 · History, Culture, Geography & Society",
        "why": "Links current affairs to static GS-1 foundations—heritage conservation, monsoon and geophysical phenomena, demographic shifts, urbanisation, or Indian society.",
        "mains": "Discuss the historical, geographical, or social dimensions underlying this development and how contemporary policy addresses them. (150 words / 10 marks)",
        "keywords": {
            "heritage": 4, "archaeolog": 4, "asi": 4, "unesco": 4, "monument": 4, "museum": 3,
            "history": 3, "freedom": 3, "colonial": 4, "inscription": 4, "excavation": 4,
            "culture": 3, "classical language": 5, "handloom": 3, "monsoon": 5, "el nino": 5,
            "iod": 5, "earthquake": 4, "volcano": 4, "river": 3, "delta": 3, "mountain": 3,
            "desert": 3, "migration": 4, "urban": 3, "census": 5, "fertility": 4, "population": 3,
            "ageing": 4, "gender": 3, "caste": 3, "communal": 4, "secular": 4, "slum": 3,
            "poverty": 3, "inequality": 3, "labour": 2, "tribe": 3, "women": 2,
        },
        "subtopics": [
            (r"heritage|archaeolog|asi|unesco|monument|history|colonial|inscription|excavation|culture|classical|museum", "GS-1 · Art, Culture & Modern History"),
            (r"monsoon|el nino|iod|earthquake|volcano|river|delta|mountain|glacier|cyclone|flood", "GS-1 · Geography & Geophysical Phenomena"),
            (r"census|fertility|population|ageing|migration|gender|caste|urban|secular|inequality|women|poverty", "GS-1 · Indian Society & Demographics"),
        ],
    },
    "GS-4": {
        "syllabus": "GS-4 · Ethics, Integrity & Public Service Values",
        "why": "Provides a concrete real-world governance dilemma for GS-4 Ethics theory, essays, or case studies—focus on probity, accountability, and constitutional morality.",
        "mains": "Discuss the core ethical dilemmas raised by this issue and how foundational civil service values should guide public decision-making. (150 words / 10 marks)",
        "keywords": {
            "ethics": 5, "ethical": 4, "integrity": 4, "probity": 5, "corruption": 4,
            "whistleblower": 5, "lokpal": 5, "cvc": 4, "transparency": 4, "accountability": 4,
            "conflict of interest": 5, "compassion": 4, "empathy": 4, "dilemma": 4,
            "public trust": 4, "governance failure": 3, "selection bias": 4, "moral": 4,
            "constitutional morality": 5, "bias": 3, "civic ethics": 4,
        },
        "subtopics": [
            (r".*", "GS-4 · Probity, Integrity & Public Service Ethics"),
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

ENTITY_PATTERNS = [
    (r"\bArticle\s+(\d+[A-Z]?)\b", "Article", "Constitutional provision cited — revise its scope, exceptions, and landmark judgments."),
    (r"\bSection\s+(\d+[A-Z]?)\b", "Section", "Statutory provision referenced — check the parent Act and implementing authority."),
    (r"\b(RBI|MPC|SEBI|IRDAI|TRAI|CVC|CAG|NHRC|ECI|NGT|CPCB|BEE|ISRO|DRDO|CCMB|NITI Aayog|NABARD|IMF|WTO|WHO|UNESCO|UNCLOS|ASEAN|BRICS|QUAD|FATF|Finance Commission)\b", "Institution", "Revise constitutional vs. statutory status, parent ministry, mandate, and composition."),
    (r"\b([A-Z][A-Za-z& ]{2,26}\sAct,?\s*(?:\d{4})?)\b", "Legislation", "Key Act referenced — review nodal ministry, regulatory mechanism, and recent amendments."),
    (r"\b(Aravalli|Western Ghats|Ladakh|J&K|Lakshadweep|Andaman|Siachen|Sunderbans|Chilika|Loktak|Kaziranga|Morocco|Strait of Hormuz|Red Sea|South China Sea|Persian Gulf|Kuwait|Bangladesh|Myanmar)\b", "Geography / Map", "Locate on map — note adjoining borders, water bodies, and ecological or strategic significance."),
]

BOILERPLATE_PATTERNS = [
    re.compile(r"\b(?:read more|click here|also read|watch video|follow us on|subscribe now|stay updated)\b.*$", re.IGNORECASE),
    re.compile(r"\s*[-–|•]\s*(?:The Indian Express|The Hindu|Indian Express|Express News Service|PTI|ANI|Reuters)\s*$", re.IGNORECASE),
    re.compile(r"\s*\|\s*[^|]{0,30}News\s*$", re.IGNORECASE),
]

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def clean_text(raw: str) -> str:
    if not raw:
        return ""
    # Double-unescape catches &amp;rsquo; / &amp;#39; emitted by Google News RSS
    text = html.unescape(html.unescape(raw))
    text = re.sub(r"<[^>]+>", " ", text)
    text = text.replace("\u00a0", " ").replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(r"\s+", " ", text).strip()
    for pat in BOILERPLATE_PATTERNS:
        text = pat.sub("", text).strip()
    return text.strip(" -–|·•")


def strip_source_suffix(title: str) -> str:
    cleaned = clean_text(title)
    cleaned = re.sub(
        r"\s*[-–|]\s*(?:The Indian Express|The Hindu|Indian Express|IE Online|Opinion|Explained)\s*$",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()
    return cleaned


def is_boilerplate_desc(desc: str, title: str) -> bool:
    if not desc or len(desc) < 28:
        return True
    d_norm = re.sub(r"[^a-z0-9]", "", desc.lower())
    t_norm = re.sub(r"[^a-z0-9]", "", title.lower())
    if not d_norm or d_norm == t_norm:
        return True
    # Google News often echoes the headline plus publisher name
    if t_norm and d_norm.startswith(t_norm) and len(d_norm) - len(t_norm) < 28:
        return True
    return False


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
    return ts.strftime("%d %b, %I:%M %p IST")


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

    try:
        req = urllib.request.Request(
            gnews_url,
            headers={"User-Agent": BROWSER_UA, "Accept": "text/html,application/xhtml+xml"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            final_url = resp.geturl()
            if host_allowed(final_url, "IE"):
                return final_url
            body = resp.read().decode("utf-8", errors="ignore")

        ts_match = re.search(r'data-n-a-ts="(\d+)"', body)
        sg_match = re.search(r'data-n-a-sg="([^"]+)"', body)
        if not (ts_match and sg_match):
            return gnews_url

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
        with urllib.request.urlopen(breq, timeout=timeout) as bresp:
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
        pass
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
            title = strip_source_suffix(node.findtext("title", ""))
            desc = clean_text(node.findtext("description", ""))
            if is_boilerplate_desc(desc, title):
                desc = ""
            link = (node.findtext("link", "") or "").strip()
            pub = parse_pubdate(node.findtext("pubDate", ""))
            if not title or len(title) < 18 or not host_allowed(link, "TH"):
                continue
            if pub and (now - pub).total_seconds() > MAX_AGE_HOURS * 3600:
                continue
            items.append({
                "source_code": "TH",
                "source_label": f"The Hindu · {section}",
                "section": section,
                "section_boost": boost,
                "title": title,
                "desc": desc,
                "url": link,
                "pub": pub,
            })
    return items


def fetch_ie_items(now: dt.datetime) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    # 1. Try direct official RSS first
    direct_ok = False
    for section, url, boost in IE_DIRECT_FEEDS:
        try:
            root = ET.fromstring(fetch_xml(url, timeout=8))
            found = 0
            for node in root.findall(".//item"):
                title = strip_source_suffix(node.findtext("title", ""))
                desc = clean_text(node.findtext("description", ""))
                if is_boilerplate_desc(desc, title):
                    desc = ""
                link = (node.findtext("link", "") or "").strip()
                pub = parse_pubdate(node.findtext("pubDate", ""))
                if not title or len(title) < 18 or not host_allowed(link, "IE"):
                    continue
                if pub and (now - pub).total_seconds() > MAX_AGE_HOURS * 3600:
                    continue
                items.append({
                    "source_code": "IE",
                    "source_label": f"Indian Express · {section}",
                    "section": section,
                    "section_boost": boost,
                    "title": title,
                    "desc": desc,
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

    # 2. Fallback: official Google News RSS strictly scoped to site:indianexpress.com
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
            title = strip_source_suffix(node.findtext("title", ""))
            raw_desc = clean_text(node.findtext("description", ""))
            desc = "" if is_boilerplate_desc(raw_desc, title) else raw_desc
            link = (node.findtext("link", "") or "").strip()
            pub = parse_pubdate(node.findtext("pubDate", ""))
            if not title or len(title) < 20 or not link:
                continue
            if pub and (now - pub).total_seconds() > MAX_AGE_HOURS * 3600:
                continue
            items.append({
                "source_code": "IE",
                "source_label": f"Indian Express · {section}",
                "section": section,
                "section_boost": boost,
                "title": title,
                "desc": desc,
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
    desc_low = item["desc"].lower()
    text = f"{item['title']} {item['desc']}"
    is_editorial_or_exp = item["section"] in ("Editorial", "Explained", "Lead", "Columns")

    # Hard drop UPSC noise unless it's clearly national sports policy/awards
    if NOISE_PATTERNS.search(text) and not SPORTS_POLICY_ALLOW.search(text):
        return None

    low = text.lower()
    scores: dict[str, int] = {}
    matched_kws: list[str] = []

    for paper, cfg in TAXONOMY.items():
        p_score = 0
        for kw, w in cfg["keywords"].items():
            pat = r"\b" + re.escape(kw) + r"\b"
            in_title = bool(re.search(pat, title_low))
            in_desc = bool(desc_low and re.search(pat, desc_low))
            if in_title:
                p_score += w + (1 if w >= 3 else 0)
                if kw not in matched_kws:
                    matched_kws.append(kw.title())
            elif in_desc:
                p_score += w
                if kw not in matched_kws:
                    matched_kws.append(kw.title())
        scores[paper] = p_score

    best_paper = max(scores, key=scores.get)
    raw_kw_score = scores[best_paper]
    # Fair parity bonus for IE Google News items that lack a snippet paragraph
    missing_desc_bonus = 2 if (not item["desc"] and is_editorial_or_exp) else 0
    must_read_bonus = 3 if MUST_READ_SIGNALS.search(title_low) else (1 if MUST_READ_SIGNALS.search(low) else 0)
    total_score = raw_kw_score + item["section_boost"] + missing_desc_bonus + must_read_bonus

    # Strict gate: drop low-signal fluff that lacks exam relevance
    if raw_kw_score < 2 and item["section"] not in ("Editorial", "Explained"):
        return None
    if item["section"] in ("National", "India", "Business", "World") and raw_kw_score < 4:
        return None
    if raw_kw_score == 0:
        best_paper = "GS-2"

    # Refine subtopic (prefer headline match over incidental description words)
    syllabus = TAXONOMY[best_paper]["syllabus"]
    matched_sub = False
    for pat, sub in TAXONOMY[best_paper]["subtopics"]:
        if re.search(pat, title_low):
            syllabus = sub
            matched_sub = True
            break
    if not matched_sub:
        for pat, sub in TAXONOMY[best_paper]["subtopics"]:
            if re.search(pat, low):
                syllabus = sub
                break

    tags: list[str] = []
    if item["section"] in ("Editorial", "Lead", "Columns"):
        tags.append("Editorial")
    if item["section"] == "Explained":
        tags.append("Explained")
    if re.search(
        r"\b(article|section|act|scheme|index|species|ramsar|wetland|gi tag|isro|drdo|satellite|"
        r"aravalli|western ghats|rbi|mpc|committee|commission|concurrent list|gst|cag|eci|niti aayog|unesco)\b",
        low,
    ):
        tags.append("Prelims")

    return {
        **item,
        "paper": best_paper,
        "syllabus": syllabus,
        "tags": tags,
        "score": total_score,
        "raw_kw_score": raw_kw_score,
        "keywords": matched_kws[:4] or [best_paper, item["section"]],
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


def deduplicate_and_merge(scored: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(
        scored,
        key=lambda x: (x["score"], bool(x["desc"]), x["pub"].timestamp() if x["pub"] else 0),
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
            if not any(a["url"] == art["url"] for a in matched_cluster["articles"]):
                if art["source_code"] not in matched_cluster["source_codes"]:
                    matched_cluster["articles"].append(art)
                    matched_cluster["source_codes"].add(art["source_code"])
                    matched_cluster["primary"]["score"] += 5  # Strong cross-paper signal
                    if not matched_cluster["primary"]["desc"] and art["desc"]:
                        matched_cluster["primary"]["desc"] = art["desc"]
                    matched_cluster["tokens"] |= art["tokens"]
                    for t in art["tags"]:
                        if t not in matched_cluster["primary"]["tags"]:
                            matched_cluster["primary"]["tags"].append(t)
    return clusters


def extract_prelims(text: str) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for pattern, kind, hint in ENTITY_PATTERNS:
        for m in re.finditer(pattern, text):
            val = m.group(0).strip(" ,.;:")
            if len(val) < 2 or val.lower() in seen:
                continue
            seen.add(val.lower())
            found.append({"k": f"{kind}: {val}", "v": hint})
            if len(found) >= 4:
                return found
    return found


_ABBREV_END = re.compile(
    r"(?:\b(?:Mr|Ms|Mrs|Dr|Prof|Sen|Rep|Gov|Pres|Gen|Col|Capt|Sgt|St|Sr|Jr|No|Rs|vs|etc|e\.g|i\.e|govt|dept|approx|Jan|Feb|Mar|Apr|Aug|Sept|Sep|Oct|Nov|Dec|[A-Z])|\b[A-Z]\.[A-Z])\.$",
    re.IGNORECASE,
)


def split_sentences(text: str) -> list[str]:
    """Split RSS snippet into clean sentences without breaking on abbreviations like Mr., U.S., govt."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p.strip()]
    if not parts:
        return []
    merged: list[str] = []
    for part in parts:
        if merged and _ABBREV_END.search(merged[-1]):
            merged[-1] = f"{merged[-1]} {part}"
        else:
            merged.append(part)
    out = []
    for s in merged:
        s = s.strip()
        if len(s) > 18:
            if s[-1] not in ".!?…":
                s += "."
            out.append(s)
    return out


def build_brief(cluster: dict[str, Any], is_must_read: bool) -> dict[str, Any]:
    p = cluster["primary"]
    arts = cluster["articles"]
    paper = p["paper"]
    cfg = TAXONOMY[paper]

    combined_text = " ".join(filter(None, [p["title"], p["desc"]]))
    desc = p["desc"].strip()

    # Strictly grounded 3 crisp bullets (never invent dates/figures)
    bullets: list[str] = []
    if desc:
        bullets.extend(split_sentences(desc)[:2])
    if not bullets:
        bullets.append(p["title"])

    bullets.append(f"Syllabus anchor: {p['syllabus']}.")

    if len(arts) > 1:
        bullets.append("Covered by both The Hindu and The Indian Express — compare institutional framing and arguments across both original links.")
    else:
        src_name = "The Hindu" if p["source_code"] == "TH" else "The Indian Express"
        bullets.append(f"Read the original {src_name} ({p['section']}) piece for full official data, statements, and context.")

    bullets = bullets[:3]

    prelims_items = extract_prelims(combined_text)
    if prelims_items:
        prelims_hook = f"{prelims_items[0]['k']} — {prelims_items[0]['v']}"
    else:
        prelims_hook = f"Map this headline to static {paper} concepts ({p['syllabus'].split('·')[-1].strip()}) and verify the nodal ministry or treaty."

    if desc:
        hook = desc
    else:
        src_name = "The Hindu" if p["source_code"] == "TH" else "The Indian Express"
        hook = f"{p['syllabus']} — {src_name} {p['section']} brief. Open original for full report."
    if len(hook) > 155:
        hook = hook[:152].rsplit(" ", 1)[0] + "…"

    uid_src = f"{p['source_code']}:{p['title']}"
    bid = hashlib.sha1(uid_src.encode("utf-8")).hexdigest()[:12]

    sources = [
        {
            "code": a["source_code"],
            "label": a["source_label"],
            "url": a["url"],
        }
        for a in arts
    ]

    return {
        "id": bid,
        "title": p["title"],
        "hook": hook,
        "paper": paper,
        "tags": p["tags"],
        "priority": "must-read" if is_must_read else "good",
        "readMins": 3 if len(sources) > 1 or "Editorial" in p["tags"] or "Explained" in p["tags"] else 2,
        "syllabus": p["syllabus"],
        "publishedLabel": format_ist_label(p["pub"]),
        "publishedIso": p["pub"].isoformat() if p["pub"] else "",
        "score": p["score"],
        "sources": sources,
        "bullets": bullets,
        "why": cfg["why"],
        "prelimsHook": prelims_hook,
        "prelims": prelims_items,
        "mainsQ": cfg["mains"],
        "keywords": p["keywords"][:4],
    }


# Gemini REST API (verified live: v1/interactions + gemini-3.5-flash-lite with structured JSON output)
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
GEMINI_ENDPOINT = os.environ.get("GEMINI_ENDPOINT", "https://generativelanguage.googleapis.com/v1/interactions").strip()
ALLOWED_PAPERS = {"GS-1", "GS-2", "GS-3", "GS-4"}
ALLOWED_TAGS = {"Editorial", "Explained", "Prelims"}


def extract_interaction_text(payload: dict[str, Any]) -> str:
    """Extract final text from a Gemini Interactions API REST response."""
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


def enrich_with_gemini(briefs: list[dict[str, Any]], api_key: str) -> tuple[list[dict[str, Any]], int]:
    """
    Enrich rule-curated RSS briefs using the Gemini v1 Interactions API.
    Uses headline + public RSS snippet only (never scrapes paywalled bodies).
    Raises descriptive errors on HTTP/API failure so callers never fail silently.
    """
    compact_input = [
        {
            "id": b["id"],
            "title": b["title"],
            "summary": b["hook"],
            "sources": [s["label"] for s in b["sources"]],
            "currentPaper": b["paper"],
            "currentTags": b["tags"],
        }
        for b in briefs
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
                        "paper": {"type": "string", "enum": ["GS-1", "GS-2", "GS-3", "GS-4"]},
                        "syllabus": {"type": "string"},
                        "tags": {
                            "type": "array",
                            "items": {"type": "string", "enum": ["Editorial", "Explained", "Prelims"]},
                        },
                        "hook": {"type": "string"},
                        "bullets": {"type": "array", "items": {"type": "string"}},
                        "why": {"type": "string"},
                        "prelimsHook": {"type": "string"},
                        "prelims": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "k": {"type": "string"},
                                    "v": {"type": "string"},
                                },
                                "required": ["k", "v"],
                            },
                        },
                        "mainsQ": {"type": "string"},
                        "keywords": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["id", "paper", "syllabus", "bullets", "why", "prelimsHook", "mainsQ", "keywords"],
                },
            }
        },
        "required": ["items"],
    }

    system_instruction = (
        "You are a strict, accurate UPSC CSE current affairs editor curating ONLY "
        "The Hindu and The Indian Express RSS metadata (headline + RSS snippet). "
        "GROUNDING RULE: Never invent news figures, dates, quotes, verdicts, or events not in the input. "
        "You may link to established static UPSC syllabus knowledge (constitutional Articles, Acts, "
        "statutory/constitutional bodies, committees, species, treaties, geographic locations). "
        "TAGGING RUBRIC: Assign primary paper strictly as GS-1 (History, Culture, Society, Geography), "
        "GS-2 (Polity, Governance, Social Justice, IR), GS-3 (Economy, Agriculture, Environment, Sci-Tech, Security), "
        "or GS-4 (Ethics/Governance dilemmas). Secondary tags only from: Prelims, Editorial, Explained. "
        "EXAM-READY OUTPUT per item: "
        "(1) exactly 3 crisp bullet takeaways grounded in the headline/snippet, "
        "(2) 1 exact syllabus micro-topic line (e.g. 'GS-2 · Federalism & Governor'), "
        "(3) 1 crisp 'prelimsHook' naming the key body, species, location, report, or constitutional provision to revise (plus 1-3 'prelims' k/v pointers), "
        "(4) 1-2 line 'why' explaining exam relevance, "
        "(5) 1 'mainsQ' practice question using UPSC directives (Discuss / Critically examine / Evaluate), "
        "(6) 3-4 concise answer-writing 'keywords'. "
        "Return valid JSON strictly matching the schema."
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

    updated: list[dict[str, Any]] = []
    enriched_count = 0
    for b in briefs:
        ai = by_id.get(b["id"])
        if not ai:
            updated.append(b)
            continue
        paper = ai.get("paper") if ai.get("paper") in ALLOWED_PAPERS else b["paper"]
        tags = list(dict.fromkeys([t for t in (ai.get("tags") or b["tags"]) if t in ALLOWED_TAGS]))
        bullets = [str(x).strip() for x in (ai.get("bullets") or []) if str(x).strip()][:3]
        prelims = [
            {"k": str(p.get("k", "")).strip(), "v": str(p.get("v", "")).strip()}
            for p in (ai.get("prelims") or [])
            if isinstance(p, dict) and str(p.get("k", "")).strip() and str(p.get("v", "")).strip()
        ][:4]
        prelims_hook = str(ai.get("prelimsHook") or b.get("prelimsHook") or "").strip()
        keywords = [str(k).strip() for k in (ai.get("keywords") or []) if str(k).strip()][:4]

        updated.append({
            **b,
            "paper": paper,
            "syllabus": str(ai.get("syllabus") or b["syllabus"]).strip()[:96],
            "tags": tags,
            "hook": str(ai.get("hook") or b["hook"]).strip()[:160],
            "bullets": bullets if bullets else b["bullets"],
            "why": str(ai.get("why") or b["why"]).strip(),
            "prelimsHook": prelims_hook,
            "prelims": prelims if prelims else b["prelims"],
            "mainsQ": str(ai.get("mainsQ") or b["mainsQ"]).strip(),
            "keywords": keywords if keywords else b["keywords"],
            "aiEnriched": True,
        })
        enriched_count += 1

    return updated, enriched_count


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
        stats = snap.get("stats") or {}
        entries.append({
            "date": date_str,
            "label": f_date.strftime("%d %b %Y"),
            "editionLabel": snap.get("editionLabel", f_date.strftime("%d %b %Y")),
            "total": int(stats.get("total", len(snap.get("briefs") or []))),
            "mustRead": int(
                stats.get(
                    "mustRead",
                    sum(1 for b in (snap.get("briefs") or []) if b.get("priority") == "must-read"),
                )
            ),
            "enrichment_mode": snap.get("enrichment_mode", "ai" if snap.get("aiEnriched") else "rules"),
            "generated_at_ist": snap.get("generated_at_ist", ""),
        })

    # Enforce strict newest-first order and hard cap of 14 files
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
    use_ai_flag = "--ai" in sys.argv
    no_ai_flag = "--no-ai" in sys.argv
    api_key = "" if no_ai_flag else os.environ.get("GEMINI_API_KEY", "").strip()

    print(f"[INFO] Fetching live feeds at {now.strftime('%d %b %Y, %I:%M %p IST')}...")

    th_items = fetch_th_items(now)
    ie_items = fetch_ie_items(now)
    print(f"[INFO] Raw items -> TH: {len(th_items)}, IE: {len(ie_items)}")

    scored: list[dict[str, Any]] = []
    for item in th_items + ie_items:
        s = score_article(item)
        if s:
            scored.append(s)

    print(f"[INFO] UPSC-relevant items after noise filter -> {len(scored)}")

    clusters = deduplicate_and_merge(scored)
    clusters.sort(
        key=lambda c: (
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
    for cl in merged_cls[:MAX_TOTAL_BRIEFS]:
        selected.append(cl)

    ti = 0
    ii = 0
    while len(selected) < MAX_TOTAL_BRIEFS and (ti < len(th_only) or ii < len(ie_only)):
        if ti < len(th_only):
            selected.append(th_only[ti])
            ti += 1
        if len(selected) >= MAX_TOTAL_BRIEFS:
            break
        if ii < len(ie_only):
            selected.append(ie_only[ii])
            ii += 1

    # Resolve Google News redirect URLs for final selected IE items only
    ie_resolved, ie_attempted = resolve_selected_ie_links(selected)
    if ie_attempted:
        print(f"[INFO] IE direct URL resolution -> {ie_resolved}/{ie_attempted} resolved")

    th_count = sum(1 for c in selected if "TH" in c["source_codes"])
    ie_count = sum(1 for c in selected if "IE" in c["source_codes"])

    # Assign Must-Read to top scoring items capped at TARGET_MUST_READ (12/day)
    briefs = [
        build_brief(cl, is_must_read=(idx < TARGET_MUST_READ))
        for idx, cl in enumerate(selected)
    ]

    ai_enriched = 0
    last_error = "none"
    if api_key:
        print(f"[INFO] Enriching {len(briefs)} briefs via Gemini ({GEMINI_MODEL} @ {GEMINI_ENDPOINT})...")
        try:
            briefs, ai_enriched = enrich_with_gemini(briefs, api_key)
            if ai_enriched == 0:
                last_error = "Gemini returned 0 matching brief IDs"
        except Exception as e:
            last_error = f"{type(e).__name__}: {e}"
            print(f"[WARN] AI enrichment failed ({last_error}); keeping rule-based briefs", file=sys.stderr)
    elif use_ai_flag:
        last_error = "--ai passed without GEMINI_API_KEY"
        print(f"[WARN] {last_error}; keeping rule-based briefs", file=sys.stderr)
    else:
        last_error = "GEMINI_API_KEY not set"

    rule_fallback = len(briefs) - ai_enriched
    enrichment_mode = "ai" if ai_enriched > 0 else "rules"
    print(f"[SUMMARY] AI enriched: {ai_enriched}/{len(briefs)} | Rule fallback: {rule_fallback} | Last error: {last_error}")

    merged_count = sum(1 for b in briefs if len(b["sources"]) > 1)
    by_paper: dict[str, int] = {}
    for b in briefs:
        by_paper[b["paper"]] = by_paper.get(b["paper"], 0) + 1

    generated_at_ist = now.strftime("%d %b %Y, %I:%M %p IST")
    time_short_ist = now.strftime("%I:%M %p IST").lstrip("0")
    mode_label = "AI-enriched UPSC triage" if enrichment_mode == "ai" else "rule-based UPSC syllabus triage"

    edition = {
        "editionLabel": f"Live · {generated_at_ist}",
        "editionDate": now.date().isoformat(),
        "generatedAt": now.isoformat(),
        "generated_at_ist": generated_at_ist,
        "updatedTimeIst": time_short_ist,
        "enrichment_mode": enrichment_mode,
        "enrichment_model": GEMINI_MODEL if enrichment_mode == "ai" else "",
        "aiEnriched": enrichment_mode == "ai",
        "sources": ["The Hindu", "The Indian Express"],
        "stats": {
            "total": len(briefs),
            "mustRead": sum(1 for b in briefs if b["priority"] == "must-read"),
            "mergedDuplicates": merged_count,
            "withTheHindu": th_count,
            "withIndianExpress": ie_count,
            "ieDirectResolved": ie_resolved,
            "ieGnewsAttempted": ie_attempted,
            "aiEnriched": ai_enriched,
            "ruleFallback": rule_fallback,
            "byPaper": by_paper,
        },
        "note": (
            f"Curated exclusively from official The Hindu & The Indian Express feeds using {mode_label}. "
            "No paywalled text is scraped — tap source badges to read full articles."
        ),
        "briefs": briefs,
    }

    atomic_write_json(OUT_PATH, edition)
    snapshot_path, pruned = update_archive(now, edition)

    print(f"[DONE] Wrote {len(briefs)} briefs ({merged_count} merged TH+IE, mode={enrichment_mode}) -> {OUT_PATH}")
    print(f"[DONE] Archive snapshot -> {snapshot_path} (pruned {pruned} old file(s))")
    print(f"[DONE] Split -> TH: {th_count}, IE: {ie_count}, Papers: {by_paper}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
