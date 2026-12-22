#!/usr/bin/env python3
"""
The Margin — Live RSS Collector, Deduplicator & UPSC Classifier
Sources: EXCLUSIVELY The Hindu and The Indian Express.
Zero external dependencies (Python 3.10+ stdlib only).
"""

from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import html
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = ROOT / "data" / "edition.json"

MAX_AGE_HOURS = 60  # Include last ~2.5 days so early morning/weekend editions stay rich
MAX_TOTAL_BRIEFS = 26
TARGET_MUST_READ = 12

# Strictly The Hindu & The Indian Express feeds only
TH_FEEDS = [
    ("Editorial", "https://www.thehindu.com/opinion/editorial/feeder/default.rss", 4),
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
    ("Editorial", "https://indianexpress.com/section/opinion/editorials/feed/", 4),
    ("Explained", "https://indianexpress.com/section/explained/feed/", 4),
    ("Economy", "https://indianexpress.com/section/business/economy/feed/", 3),
    ("India", "https://indianexpress.com/section/india/feed/", 2),
    ("World", "https://indianexpress.com/section/world/feed/", 2),
    ("Science", "https://indianexpress.com/section/technology/science/feed/", 2),
]

IE_GNEWS_FEEDS = [
    ("Editorial", "https://news.google.com/rss/search?q=site:indianexpress.com/article/opinion/editorials+when:3d&hl=en-IN&gl=IN&ceid=IN:en", 4),
    ("Explained", "https://news.google.com/rss/search?q=site:indianexpress.com/article/explained+when:3d&hl=en-IN&gl=IN&ceid=IN:en", 4),
    ("Columns", "https://news.google.com/rss/search?q=site:indianexpress.com/article/opinion/columns+when:2d&hl=en-IN&gl=IN&ceid=IN:en", 3),
    ("Economy", "https://news.google.com/rss/search?q=site:indianexpress.com/article/business+when:2d&hl=en-IN&gl=IN&ceid=IN:en", 2),
    ("India", "https://news.google.com/rss/search?q=site:indianexpress.com/article/india+when:2d&hl=en-IN&gl=IN&ceid=IN:en", 2),
    ("World", "https://news.google.com/rss/search?q=site:indianexpress.com/article/world+when:2d&hl=en-IN&gl=IN&ceid=IN:en", 2),
]

NOISE_PATTERNS = re.compile(
    r"\b("
    r"cricket|ipl|t20|odi|test match|fifa|football|premier league|tennis|wimbledon|badminton|hockey|"
    r"box office|bollywood|tollywood|kollywood|netflix|trailer|teaser|actor|actress|celebrity|wedding|"
    r"gta\s*6|video game|gaming|esports|horoscope|astrology|recipe|fashion|beauty|skincare|"
    r"stock(?:s)? to watch|sensex opens|nifty hits|share price|target price|dividend alert|ipo allotment|"
    r"murder|stabbed|robbery|theft|road accident|drowns|missing boy|suicide|molest|pipe(?:line)? leak|"
    r"water supply disrupted|power cut|weather forecast today|traffic advisory|"
    r"clat\s*ug|neet\s*pg\s*counselling|admit card|cut[\s-]?off marks|hall ticket|answer key|"
    r"rupee\s+(?:rises|falls|slips|gains|drops|edges|opens|closes)\s+\d+\s+paise|"
    r"liquor\s+policy|liquor\s+lobby|\b(?:udf|ldf)\b.*(?:cater|slam|attack|alleges)|"
    r"\b(?:slams|takes a dig|hits out at|mocks|taunts)\b|"
    r"(?:congress|bjp|aap|tmc|dmk|sp|bsp)\s+(?:supports|slams|attacks|opposes|criticises)\b.*,\s*says\b"
    r")\b",
    re.IGNORECASE,
)

# Syllabus taxonomy with weighted UPSC keywords
TAXONOMY: dict[str, dict[str, Any]] = {
    "GS-2": {
        "syllabus": "GS-2 · Polity, Governance & International Relations",
        "why": "Relevant for GS-2 answer writing on constitutional governance, statutory institutions, welfare delivery, or India’s foreign policy priorities. Watch for specific Articles, Acts, tribunals, and bilateral mechanisms mentioned in the source.",
        "mains": "Evaluate the institutional and constitutional implications of this development for India’s governance or external relations. Suggest a pragmatic way forward. (150 words / 10 marks)",
        "keywords": {
            "constitution": 4, "supreme court": 4, "high court": 3, "governor": 4, "lieutenant governor": 4,
            "president": 3, "parliament": 4, "lok sabha": 3, "rajya sabha": 3, "assembly": 3,
            "bill": 3, "amendment": 3, "article": 3, "fundamental right": 4, "election commission": 4,
            "federalism": 4, "delimitation": 4, "panchayat": 3, "municipality": 3, "governance": 3,
            "nominations": 3, "tribunal": 3, "judicial": 3, "cji": 3, "pil": 3, "foreigner": 3,
            "protest": 2, "citizenship": 4, "visa": 2, "bilateral": 3, "diplomacy": 3, "treaty": 3,
            "un": 2, "unsc": 4, "who": 3, "wto": 4, "asean": 4, "brics": 4, "quad": 4, "g20": 4,
            "indo-pacific": 4, "nato": 3, "pakistan": 2, "china": 2, "bangladesh": 3, "nepal": 3,
            "sri lanka": 3, "myanmar": 3, "morocco": 3, "defence ties": 3, "sanctions": 3,
            "health": 2, "education": 2, "welfare": 3, "reservation": 3, "minority": 3,
            "tribal": 3, "women": 2, "nutrition": 3, "scheme": 2, "ministry": 2, "ordinance": 4,
            "cabinet": 3, "concurrent list": 5, "seventh schedule": 5, "state list": 4,
            "data protection": 4, "privacy": 3, "predictability": 2, "rules": 2, "law and order": 3,
        },
        "subtopics": [
            (r"supreme court|high court|cji|judicial|tribunal|bail|verdict|contempt", "GS-2 · Judiciary & Constitutional Law"),
            (r"governor|lieutenant governor|federal|assembly|parliament|election|delimitation|nomination", "GS-2 · Federalism, Legislature & Elections"),
            (r"china|pakistan|bangladesh|nepal|asean|brics|quad|bilateral|unsc|wto|treaty|embassy|diploma|morocco|defence ties|sanction|iran|iraq|russia|ukraine|us\b|europe|tariff", "GS-2 · International Relations"),
            (r"health|education|welfare|nutrition|tribal|minority|reservation|child|disability|social", "GS-2 · Social Justice & Welfare"),
        ],
    },
    "GS-3": {
        "syllabus": "GS-3 · Economy, Environment, Sci-Tech & Security",
        "why": "High-yield GS-3 material linking policy design with measurable data, regulatory mandates, ecological impact, or emerging technologies. Note statutory bodies, targets, and numbers for both Prelims and Mains.",
        "mains": "Examine the key drivers, trade-offs, and policy safeguards needed to address this economic, environmental, or technological issue in India. (150 words / 10 marks)",
        "keywords": {
            "rbi": 4, "monetary policy": 4, "inflation": 4, "cpi": 4, "wpi": 4, "gdp": 4,
            "fiscal": 4, "budget": 3, "tax": 3, "gst": 4, "tariff": 3, "trade": 3, "export": 3,
            "import": 2, "fdi": 4, "bank": 2, "npa": 4, "write-off": 4, "irdai": 4, "sebi": 4,
            "insurance": 2, "rupee": 3, "forex": 4, "msme": 4, "agriculture": 4, "msp": 4,
            "farmer": 3, "fertiliser": 3, "infrastructure": 3, "semiconductor": 4, "manufacturing": 3,
            "climate": 4, "carbon": 4, "emission": 4, "net zero": 4, "renewable": 4, "solar": 3,
            "hydrogen": 4, "biodiversity": 4, "forest": 3, "wildlife": 3, "aravalli": 5,
            "western ghats": 5, "wetland": 4, "ramsar": 5, "pollution": 4, "aqi": 4, "glacier": 4,
            "cyclone": 3, "flood": 3, "landslide": 3, "drought": 3, "heatwave": 4, "ecology": 4,
            "environment": 4, "species": 3, "conservation": 4, "mining": 3, "isro": 5, "satellite": 4,
            "quantum": 4, "ai": 3, "artificial intelligence": 4, "cyber": 4, "biotech": 4, "genome": 4,
            "ccmb": 4, "vaccine": 3, "disease": 2, "amr": 4, "space": 3, "nuclear": 4,
            "missile": 4, "defence": 3, "army": 2, "navy": 2, "air force": 2, "border": 3,
            "insurgency": 4, "naxal": 4, "security": 3, "drone": 3, "terror": 3, "energy": 3,
        },
        "subtopics": [
            (r"missile|defence|army|navy|air force|border|security|insurgency|naxal|terror|drone|military|attack|intercept|patriot", "GS-3 · Security & Defence"),
            (r"rbi|inflation|gdp|fiscal|tax|gst|trade|export|fdi|bank|write-off|irdai|sebi|rupee|budget|economy|tariff|loan|credit", "GS-3 · Indian Economy & Financial Regulation"),
            (r"isro|satellite|quantum|artificial intelligence|\bai\b|cyber|biotech|genome|ccmb|space|science|vaccine|research", "GS-3 · Science & Technology"),
            (r"agriculture|msp|farmer|crop|fertiliser|irrigation|food security", "GS-3 · Agriculture & Rural Economy"),
            (r"climate|carbon|aravalli|forest|wildlife|wetland|ramsar|pollution|aqi|environment|biodiversity|ecology|conservation|mining|species|renewable|hydrogen", "GS-3 · Environment, Ecology & Climate"),
        ],
    },
    "GS-1": {
        "syllabus": "GS-1 · History, Culture, Geography & Society",
        "why": "Connects current events to static GS-1 themes—regional geography, monsoon/hazards, heritage conservation, demographic transitions, urbanisation, or Indian social dynamics.",
        "mains": "Discuss the historical, geographical, or social dimensions underlying this issue and how contemporary policy responds to it. (150 words / 10 marks)",
        "keywords": {
            "heritage": 4, "archaeolog": 4, "asi": 4, "unesco": 4, "monument": 4, "temple": 2,
            "museum": 3, "festival": 2, "history": 3, "freedom": 3, "colonial": 4, "inscription": 4,
            "excavation": 4, "tribe": 3, "culture": 3, "classical language": 5, "handloom": 3,
            "monsoon": 4, "el nino": 5, "iod": 5, "earthquake": 4, "volcano": 4, "river": 3,
            "delta": 3, "mountain": 3, "desert": 3, "migration": 4, "urban": 3, "city": 2,
            "census": 4, "fertility": 4, "population": 3, "ageing": 4, "gender": 3, "caste": 3,
            "communal": 4, "secular": 4, "slum": 3, "poverty": 3, "inequality": 3, "labour": 2,
        },
        "subtopics": [
            (r"heritage|archaeolog|asi|unesco|monument|history|colonial|inscription|excavation|culture|classical", "GS-1 · Art, Culture & History"),
            (r"monsoon|el nino|iod|earthquake|volcano|river|delta|mountain|glacier|cyclone|flood", "GS-1 · Geography & Geophysical Phenomena"),
            (r"census|fertility|population|ageing|migration|gender|caste|urban|secular|inequality|women", "GS-1 · Indian Society & Demographics"),
        ],
    },
    "GS-4": {
        "syllabus": "GS-4 · Ethics, Integrity & Public Service Values",
        "why": "Offers a grounded real-world example or dilemma for GS-4 Ethics theory questions, essays, or administrative case studies—focus on accountability, fairness, and constitutional morality.",
        "mains": "Identify the core ethical dilemmas involved here and discuss how the foundational values of civil services should guide administrative action. (150 words / 10 marks)",
        "keywords": {
            "ethics": 5, "ethical": 4, "integrity": 4, "probity": 5, "corruption": 4,
            "whistleblower": 5, "lokpal": 5, "cvc": 4, "transparency": 4, "accountability": 4,
            "conflict of interest": 5, "compassion": 4, "empathy": 4, "dilemma": 4,
            "public trust": 4, "bribe": 3, "governance failure": 3, "military culture": 4,
            "selection bias": 4, "civic": 3, "moral": 4, "bias": 3,
        },
        "subtopics": [
            (r".*", "GS-4 · Probity, Integrity & Public Values"),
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
    "his", "her", "their", "about", "against", "between", "around", "near", "over", "onto",
}

ENTITY_PATTERNS = [
    (r"\bArticle\s+(\d+[A-Z]?)\b", "Article", "Constitutional provision cited in the report — revise its scope, exceptions, and landmark judgments."),
    (r"\bSection\s+(\d+[A-Z]?)\b", "Section", "Statutory provision referenced — check the parent Act and implementing authority."),
    (r"\b(RBI|MPC|SEBI|IRDAI|TRAI|CVC|CAG|NHRC|EC|ECI|NGT|CPCB|BEE|ISRO|DRDO|CCMB|NITI Aayog|NABARD|IMF|WTO|WHO|UNESCO|UNCLOS|ASEAN|BRICS|QUAD|FATF)\b", "Institution", "Note its statutory vs. constitutional status, parent ministry, mandate, and composition."),
    (r"\b([A-Z][A-Za-z& ]{2,26}\sAct,?\s*(?:\d{4})?)\b", "Legislation", "Key Act mentioned — review its nodal ministry, regulatory body, and recent amendments."),
    (r"\b(Aravalli|Western Ghats|Ladakh|J&K|Lakshadweep|Andaman|Siachen|Sunderbans|Chilika|Loktak|Kaziranga|Morocco|Strait of Hormuz|Red Sea|South China Sea)\b", "Geography / Map", "Mark this location, adjoining borders/water bodies, and ecological or strategic significance."),
]


def clean_text(raw: str) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def strip_source_suffix(title: str) -> str:
    return re.sub(r"\s*[-–|]\s*(The Indian Express|The Hindu|Indian Express)\s*$", "", title, flags=re.IGNORECASE).strip()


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
        return host.endswith("thehindu.com")
    if expected_code == "IE":
        return host.endswith("indianexpress.com")
    return False


def fetch_th_items(now: dt.datetime) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for section, url, boost in TH_FEEDS:
        try:
            root = ET.fromstring(fetch_xml(url))
        except Exception as e:
            print(f"[WARN] TH {section} failed: {e}", file=sys.stderr)
            continue
        for node in root.findall(".//item"):
            title = clean_text(node.findtext("title", ""))
            desc = clean_text(node.findtext("description", ""))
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
    # 1. Try direct official RSS first (works on residential IPs / some runners)
    direct_ok = False
    for section, url, boost in IE_DIRECT_FEEDS:
        try:
            root = ET.fromstring(fetch_xml(url, timeout=8))
            found = 0
            for node in root.findall(".//item"):
                title = strip_source_suffix(clean_text(node.findtext("title", "")))
                desc = clean_text(node.findtext("description", ""))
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
            title = strip_source_suffix(clean_text(node.findtext("title", "")))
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
                "desc": "",  # GNews description only mirrors headline + anchor tag
                "url": link,
                "pub": pub,
            })
    return items


def tokenize(text: str) -> set[str]:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", text.lower())
    out = set()
    for tok in cleaned.split():
        if len(tok) < 3 or tok in STOPWORDS:
            continue
        # Light stemming for better cross-paper matching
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
    # Hard drop obvious non-UPSC noise unless it's a core Editorial/Explained
    if NOISE_PATTERNS.search(text) and not (item["section"] in ("Editorial", "Explained") and not re.search(r"rupee\s+(?:rises|falls)|gta\s*6|cricket|ipl|bollywood", title_low)):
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
    # Fair boost for GNews IE items which do not include a summary paragraph
    missing_desc_bonus = 2 if (not item["desc"] and is_editorial_or_exp) else 0
    total_score = raw_kw_score + item["section_boost"] + missing_desc_bonus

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
    if re.search(r"\b(article|section|act|scheme|index|species|ramsar|wetland|gi tag|isro|satellite|aravalli|western ghats|rbi|mpc|committee|commission|concurrent list|gst)\b", low):
        tags.append("Prelims")

    return {
        **item,
        "paper": best_paper,
        "syllabus": syllabus,
        "tags": tags,
        "score": total_score,
        "raw_kw_score": raw_kw_score,
        "keywords": matched_kws[:5] or [best_paper, item["section"]],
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
    # Sort strongest first so best headline becomes canonical
    ordered = sorted(scored, key=lambda x: (x["score"], bool(x["desc"]), x["pub"].timestamp() if x["pub"] else 0), reverse=True)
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
            # Keep unique source links (avoid duplicating identical URL)
            if not any(a["url"] == art["url"] for a in matched_cluster["articles"]):
                # Prefer adding the other paper OR a richer description
                if art["source_code"] not in matched_cluster["source_codes"]:
                    matched_cluster["articles"].append(art)
                    matched_cluster["source_codes"].add(art["source_code"])
                    matched_cluster["primary"]["score"] += 5  # Strong cross-paper signal!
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


def build_brief(cluster: dict[str, Any], is_must_read: bool) -> dict[str, Any]:
    p = cluster["primary"]
    arts = cluster["articles"]
    paper = p["paper"]
    cfg = TAXONOMY[paper]

    combined_text = " ".join(filter(None, [p["title"], p["desc"]]))
    desc = p["desc"].strip()

    # Clean, strictly factual summary bullets (no invented facts!)
    bullets: list[str] = []
    if desc:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", desc) if len(s.strip()) > 15]
        bullets.extend(sentences[:3])
    if not bullets:
        bullets.append(p["title"])
    if len(arts) > 1:
        bullets.append("Covered by both The Hindu and The Indian Express — compare the editorial angle and factual framing across both links above.")
    else:
        src_name = "The Hindu" if p["source_code"] == "TH" else "The Indian Express"
        bullets.append(f"Open the original {src_name} ({p['section']}) report above for full figures, official statements, and background context.")

    hook = desc if desc else f"{p['syllabus']} — curated from {p['source_label']}."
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
        "prelims": extract_prelims(combined_text),
        "mainsQ": cfg["mains"],
        "keywords": p["keywords"],
    }


GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1/interactions"
ALLOWED_PAPERS = {"GS-1", "GS-2", "GS-3", "GS-4", "Prelims"}
ALLOWED_TAGS = {"Editorial", "Explained", "Prelims"}


def extract_interaction_text(payload: dict[str, Any]) -> str:
    """Extract final model_output text from a v1 Interactions API REST response."""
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
    Uses headline + public RSS summary only (never scrapes paywalled bodies).
    Falls back safely per brief if any field is missing or invalid.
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
                        "paper": {"type": "string", "enum": ["GS-1", "GS-2", "GS-3", "GS-4", "Prelims"]},
                        "syllabus": {"type": "string"},
                        "tags": {
                            "type": "array",
                            "items": {"type": "string", "enum": ["Editorial", "Explained", "Prelims"]},
                        },
                        "hook": {"type": "string"},
                        "bullets": {"type": "array", "items": {"type": "string"}},
                        "why": {"type": "string"},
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
                    "required": ["id", "paper", "syllabus", "bullets", "why", "mainsQ", "keywords"],
                },
            }
        },
        "required": ["items"],
    }

    system_instruction = (
        "You are a concise, accurate UPSC CSE current affairs editor curating ONLY "
        "The Hindu and The Indian Express RSS metadata (headline + lead summary). "
        "RULES: Never invent breaking-news figures, dates, quotes, or verdicts not present in the input. "
        "You MAY add well-established static UPSC syllabus background (constitutional Articles, Acts, "
        "committees, statutory bodies, geographic concepts). Keep language crisp, calm, and exam-ready: "
        "2-3 short bullets, 1-2 line 'why', 2-4 static prelims pointers, one 150-word Mains question, "
        "and 4-5 answer-writing keywords per item. Return valid JSON matching the schema."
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

    with urllib.request.urlopen(req, timeout=60) as resp:
        raw_resp = json.loads(resp.read().decode("utf-8"))

    text = extract_interaction_text(raw_resp)
    if not text:
        raise ValueError("Empty model_output text from Gemini API")

    parsed = json.loads(text)
    by_id = {item["id"]: item for item in (parsed.get("items") or []) if isinstance(item, dict) and item.get("id")}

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
        keywords = [str(k).strip() for k in (ai.get("keywords") or []) if str(k).strip()][:5]

        updated.append({
            **b,
            "paper": paper,
            "syllabus": str(ai.get("syllabus") or b["syllabus"]).strip()[:96],
            "tags": tags,
            "hook": str(ai.get("hook") or b["hook"]).strip()[:160],
            "bullets": bullets if bullets else b["bullets"],
            "why": str(ai.get("why") or b["why"]).strip(),
            "prelims": prelims if prelims else b["prelims"],
            "mainsQ": str(ai.get("mainsQ") or b["mainsQ"]).strip(),
            "keywords": keywords if keywords else b["keywords"],
            "aiEnriched": True,
        })
        enriched_count += 1

    return updated, enriched_count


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
    clusters.sort(key=lambda c: (len(c["source_codes"]) > 1, c["primary"]["score"], c["primary"]["pub"].timestamp() if c["primary"]["pub"] else 0), reverse=True)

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

    th_count = sum(1 for c in selected if "TH" in c["source_codes"])
    ie_count = sum(1 for c in selected if "IE" in c["source_codes"])

    briefs = [
        build_brief(cl, is_must_read=(idx < TARGET_MUST_READ))
        for idx, cl in enumerate(selected)
    ]

    ai_enriched = 0
    if api_key:
        print(f"[INFO] Enriching {len(briefs)} briefs via Gemini ({GEMINI_MODEL})...")
        try:
            briefs, ai_enriched = enrich_with_gemini(briefs, api_key)
            print(f"[INFO] AI enrichment succeeded for {ai_enriched}/{len(briefs)} briefs")
        except Exception as e:
            print(f"[WARN] AI enrichment failed ({type(e).__name__}); keeping rule-based briefs", file=sys.stderr)
    elif use_ai_flag:
        print("[WARN] --ai passed without GEMINI_API_KEY; keeping rule-based briefs", file=sys.stderr)

    merged_count = sum(1 for b in briefs if len(b["sources"]) > 1)
    by_paper: dict[str, int] = {}
    for b in briefs:
        by_paper[b["paper"]] = by_paper.get(b["paper"], 0) + 1

    mode_label = "AI-enriched UPSC triage" if ai_enriched > 0 else "rule-based UPSC syllabus triage"
    edition = {
        "editionLabel": f"Live · {now.strftime('%d %b %Y, %I:%M %p IST')}",
        "generatedAt": now.isoformat(),
        "sources": ["The Hindu", "The Indian Express"],
        "aiEnriched": ai_enriched > 0,
        "stats": {
            "total": len(briefs),
            "mustRead": sum(1 for b in briefs if b["priority"] == "must-read"),
            "mergedDuplicates": merged_count,
            "withTheHindu": th_count,
            "withIndianExpress": ie_count,
            "aiEnriched": ai_enriched,
            "byPaper": by_paper,
        },
        "note": f"Curated exclusively from official The Hindu & The Indian Express feeds using {mode_label}. No paywalled text is scraped — tap source badges to read full articles.",
        "briefs": briefs,
    }

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(edition, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, OUT_PATH)

    print(f"[DONE] Wrote {len(briefs)} briefs ({merged_count} merged TH+IE, {ai_enriched} AI-enriched) -> {OUT_PATH}")
    print(f"[DONE] Split -> TH: {th_count}, IE: {ie_count}, Papers: {by_paper}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
