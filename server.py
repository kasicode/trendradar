from flask import Flask, request, jsonify, send_file
import anthropic
import os
import json
import re
import time
from datetime import datetime
from xml.etree import ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from bs4 import BeautifulSoup

# ── Database setup ────────────────────────────────────────────────────────────

DATABASE_URL = os.environ.get("DATABASE_URL")

if DATABASE_URL:
    import psycopg2
    from psycopg2.extras import RealDictCursor
    def get_db():
        return psycopg2.connect(DATABASE_URL)
    def db_cursor(conn):
        return conn.cursor(cursor_factory=RealDictCursor)
    PLACEHOLDER = "%s"
    PK_DEF = "SERIAL PRIMARY KEY"
else:
    import sqlite3
    DB_PATH = os.environ.get("DB_PATH", "trentradar.db")
    def get_db():
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        return conn
    def db_cursor(conn):
        return conn.cursor()
    PLACEHOLDER = "?"
    PK_DEF = "INTEGER PRIMARY KEY AUTOINCREMENT"

def init_db():
    conn = get_db()
    cur = db_cursor(conn)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS saved_trends (
            id """ + PK_DEF + """,
            name TEXT NOT NULL,
            desc TEXT,
            momentum TEXT,
            signals TEXT,
            source_labels TEXT,
            source_links TEXT,
            format_hint TEXT,
            tag TEXT,
            region TEXT,
            saved_at TEXT NOT NULL
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS idea_feedback (
            id """ + PK_DEF + """,
            market TEXT NOT NULL,
            title TEXT NOT NULL,
            logline TEXT,
            hook TEXT,
            channel TEXT,
            trend_basis TEXT,
            vote INTEGER NOT NULL,
            reason TEXT,
            created_at TEXT NOT NULL
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS research_radar (
            id """ + PK_DEF + """,
            market TEXT NOT NULL,
            day TEXT NOT NULL,
            language TEXT NOT NULL,
            payload TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.commit()
    cur.close()
    conn.close()

init_db()

# ── Scraping helpers ──────────────────────────────────────────────────────────

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept-Language": "nl-NL,nl;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

def safe_get(url, timeout=7):
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        r.raise_for_status()
        return BeautifulSoup(r.text, "html.parser")
    except Exception as e:
        print("[scraper] Failed {}: {}".format(url, e))
        return None

def scrape_nu():
    items = []
    try:
        soup = safe_get("https://www.nu.nl")
        if soup:
            seen = set()
            for a in soup.select("h2 a, h3 a, .item__title a")[:20]:
                title = a.get_text(strip=True)
                href = a.get("href", "")
                if title and len(title) > 20 and title not in seen:
                    url = href if href.startswith("http") else "https://www.nu.nl" + href
                    items.append({"title": title, "url": url, "source": "NU.nl"})
                    seen.add(title)
    except Exception as e:
        print("[nu.nl] {}".format(e))
    return items[:6]

def scrape_ad():
    items = []
    try:
        soup = safe_get("https://www.ad.nl")
        if soup:
            seen = set()
            for a in soup.select("h2 a, h3 a, .article__title a")[:20]:
                title = a.get_text(strip=True)
                href = a.get("href", "")
                if title and len(title) > 20 and title not in seen:
                    url = href if href.startswith("http") else "https://www.ad.nl" + href
                    items.append({"title": title, "url": url, "source": "AD.nl"})
                    seen.add(title)
    except Exception as e:
        print("[ad.nl] {}".format(e))
    return items[:6]

def scrape_volkskrant():
    items = []
    try:
        soup = safe_get("https://www.volkskrant.nl/meest-gelezen")
        if soup:
            seen = set()
            for a in soup.select("h2 a, h3 a, .teaser__title a, article a")[:20]:
                title = a.get_text(strip=True)
                href = a.get("href", "")
                if title and len(title) > 20 and title not in seen:
                    url = href if href.startswith("http") else "https://www.volkskrant.nl" + href
                    items.append({"title": title, "url": url, "source": "de Volkskrant"})
                    seen.add(title)
    except Exception as e:
        print("[volkskrant] {}".format(e))
    return items[:6]

def scrape_parool():
    items = []
    try:
        soup = safe_get("https://www.parool.nl/meest-gelezen")
        if soup:
            seen = set()
            for a in soup.select("h2 a, h3 a, .teaser__title a, article a")[:20]:
                title = a.get_text(strip=True)
                href = a.get("href", "")
                if title and len(title) > 20 and title not in seen:
                    url = href if href.startswith("http") else "https://www.parool.nl" + href
                    items.append({"title": title, "url": url, "source": "Het Parool"})
                    seen.add(title)
    except Exception as e:
        print("[parool] {}".format(e))
    return items[:6]

def scrape_libelle():
    items = []
    try:
        soup = safe_get("https://www.libelle.nl")
        if soup:
            seen = set()
            for a in soup.select("h2 a, h3 a, .article-title a, .card__title a")[:20]:
                title = a.get_text(strip=True)
                href = a.get("href", "")
                if title and len(title) > 20 and title not in seen:
                    url = href if href.startswith("http") else "https://www.libelle.nl" + href
                    items.append({"title": title, "url": url, "source": "Libelle"})
                    seen.add(title)
    except Exception as e:
        print("[libelle] {}".format(e))
    return items[:6]

def scrape_linda():
    items = []
    try:
        soup = safe_get("https://www.linda.nl")
        if soup:
            seen = set()
            for a in soup.select("h2 a, h3 a, .article__title a, .card-title a")[:20]:
                title = a.get_text(strip=True)
                href = a.get("href", "")
                if title and len(title) > 20 and title not in seen:
                    url = href if href.startswith("http") else "https://www.linda.nl" + href
                    items.append({"title": title, "url": url, "source": "Linda.nl"})
                    seen.add(title)
    except Exception as e:
        print("[linda] {}".format(e))
    return items[:6]

def scrape_rtl():
    items = []
    try:
        soup = safe_get("https://www.rtlnieuws.nl")
        if soup:
            seen = set()
            for a in soup.select("h2 a, h3 a, .article-title a, .card__title a")[:20]:
                title = a.get_text(strip=True)
                href = a.get("href", "")
                if title and len(title) > 20 and title not in seen:
                    url = href if href.startswith("http") else "https://www.rtlnieuws.nl" + href
                    items.append({"title": title, "url": url, "source": "RTL Nieuws"})
                    seen.add(title)
    except Exception as e:
        print("[rtl] {}".format(e))
    return items[:6]

def scrape_reddit_hot(subreddit):
    items = []
    try:
        r = requests.get(
            "https://www.reddit.com/r/{}/hot.json?limit=8".format(subreddit),
            headers={"User-Agent": "Trentradar/1.0"},
            timeout=7
        )
        data = r.json()
        for post in data["data"]["children"]:
            p = post["data"]
            if not p.get("stickied") and p.get("title"):
                items.append({
                    "title": p["title"],
                    "url": "https://www.reddit.com" + p["permalink"],
                    "source": "r/{}".format(subreddit),
                    "type": "reddit"
                })
    except Exception as e:
        print("[reddit/{}] {}".format(subreddit, e))
    return items[:5]

_gtrends_cache = {"data": [], "fetched_at": 0}

def scrape_google_trends_nl():
    if time.time() - _gtrends_cache["fetched_at"] < 1800:
        return _gtrends_cache["data"]
    items = []
    try:
        r = requests.get(
            "https://trends.google.com/trends/trendingsearches/daily/rss?geo=NL",
            headers=HEADERS, timeout=8
        )
        root = ET.fromstring(r.content)
        ns = {"ht": "https://trends.google.com/trends/trendingsearches/daily"}
        for item in root.findall(".//item")[:12]:
            title_el = item.find("title")
            traffic_el = item.find("ht:approx_traffic", ns)
            title = title_el.text.strip() if title_el is not None and title_el.text else ""
            traffic = traffic_el.text.strip() if traffic_el is not None and traffic_el.text else ""
            if title:
                search_url = "https://trends.google.com/trends/explore?q=" + requests.utils.quote(title) + "&geo=NL"
                items.append({
                    "title": title + (" (" + traffic + " searches)" if traffic else ""),
                    "url": search_url,
                    "source": "Google Trends NL",
                    "type": "trends"
                })
    except Exception as e:
        print("[google trends] {}".format(e))
    _gtrends_cache["data"] = items
    _gtrends_cache["fetched_at"] = time.time()
    return items

def gather_all_headlines(region="nl"):
    all_items = []
    subreddits = ["Netherlands", "europe", "psychology", "TrueOffMyChest"]
    if region != "nl":
        subreddits = ["worldnews", "europe", "sociology", "psychology"]
    scrapers = [scrape_nu, scrape_ad, scrape_volkskrant, scrape_parool,
                scrape_libelle, scrape_linda, scrape_rtl, scrape_google_trends_nl]
    scrapers += [lambda s=s: scrape_reddit_hot(s) for s in subreddits]
    with ThreadPoolExecutor(max_workers=12) as executor:
        futures = {executor.submit(fn): fn for fn in scrapers}
        for future in as_completed(futures, timeout=15):
            try:
                result = future.result()
                if result:
                    all_items.extend(result)
            except Exception as e:
                print("[parallel error] {}".format(e))
    return all_items

_research_cache = {"data": [], "fetched_at": 0}

def scrape_rss(url, source_name, source_type="research", limit=5):
    items = []
    try:
        r = requests.get(url, headers=HEADERS, timeout=8)
        root = ET.fromstring(r.content)
        for item in root.findall(".//item")[:limit]:
            title_el = item.find("title")
            link_el = item.find("link")
            desc_el = item.find("description")
            pub_el = item.find("pubDate")
            title = (title_el.text or "").strip()
            link = (link_el.text or "").strip()
            desc = re.sub(r"<[^>]+>", "", (desc_el.text or ""))[:180].strip()
            pub = (pub_el.text or "")[:16].strip()
            if title and link:
                items.append({"title": title, "url": link, "desc": desc, "pub": pub, "source": source_name, "type": source_type})
    except Exception as e:
        print("[rss/{}] {}".format(source_name, e))
    return items

def scrape_scp():
    items = []
    try:
        soup = safe_get("https://www.scp.nl/publicaties")
        if soup:
            for article in soup.select("article, .publication-item, .search-result")[:6]:
                a = article.select_one("a[href]")
                title_el = article.select_one("h2, h3, .title")
                desc_el = article.select_one("p, .description, .summary")
                if a and title_el:
                    title = title_el.get_text(strip=True)
                    href = a.get("href", "")
                    url = href if href.startswith("http") else "https://www.scp.nl" + href
                    desc = desc_el.get_text(strip=True)[:180] if desc_el else ""
                    if len(title) > 10:
                        items.append({"title": title, "url": url, "desc": desc, "pub": "", "source": "SCP", "type": "research"})
    except Exception as e:
        print("[scp] {}".format(e))
    return items[:5]

def gather_research():
    if time.time() - _research_cache["fetched_at"] < 3600:
        return _research_cache["data"]
    feeds = [
        ("https://www.cbs.nl/nl-nl/rss/artikelen", "CBS Statistiek", "research"),
        ("https://www.pewresearch.org/feed/", "Pew Research", "research"),
        ("https://reutersinstitute.politics.ox.ac.uk/rss.xml", "Reuters Institute", "research"),
        ("https://hbr.org/rss/topic/culture", "Harvard Business Review", "research"),
        ("https://newsroom.spotify.com/feed/", "Spotify Newsroom", "culture"),
        ("https://newsroom.tiktok.com/en-us/rss", "TikTok Newsroom", "culture"),
    ]
    tasks = [scrape_scp] + [lambda u=u, n=n, t=t: scrape_rss(u, n, t, 4) for u, n, t in feeds]
    all_items = []
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(fn): fn for fn in tasks}
        for future in as_completed(futures, timeout=20):
            try:
                result = future.result()
                if result:
                    all_items.extend(result)
            except Exception as e:
                print("[research parallel error] {}".format(e))
    _research_cache["data"] = all_items
    _research_cache["fetched_at"] = time.time()
    return all_items

# ── Google Sheets format database ────────────────────────────────────────────

SHEET_ID = os.environ.get("SHEET_ID", "19eLYb8yPn9v10Rg-cZUkU-JFi2DjCdSb8CuuXMCgeqc")
_formats_cache = {"data": [], "fetched_at": 0}

def get_formats_from_sheet():
    """Fetch formats from Google Sheets using service account credentials."""
    if time.time() - _formats_cache["fetched_at"] < 1800:
        return _formats_cache["data"]
    try:
        import gspread
        from google.oauth2.service_account import Credentials
        creds_json = os.environ.get("GOOGLE_CREDENTIALS_JSON")
        if not creds_json:
            print("[sheets] No GOOGLE_CREDENTIALS_JSON env var found")
            return []
        creds_dict = json.loads(creds_json)
        scopes = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
        creds = Credentials.from_service_account_info(creds_dict, scopes=scopes)
        gc = gspread.authorize(creds)
        sheet = gc.open_by_key(SHEET_ID).sheet1
        rows = sheet.get_all_records()
        formats = []
        for row in rows:
            title = str(row.get("Title", "") or row.get("title", "")).strip()
            synopsis = str(row.get("Synopsis", "") or row.get("synopsis", "")).strip()
            genre = str(row.get("Genre", "") or row.get("genre", "")).strip()
            tags = str(row.get("Tags", "") or row.get("tags", "")).strip()
            topic = str(row.get("Topic", "") or row.get("topic", "")).strip()
            if title:
                formats.append({
                    "title": title,
                    "synopsis": synopsis[:300],
                    "genre": genre,
                    "tags": tags,
                    "topic": topic
                })
        _formats_cache["data"] = formats
        _formats_cache["fetched_at"] = time.time()
        print("[sheets] Loaded {} formats".format(len(formats)))
        return formats
    except Exception as e:
        print("[sheets] Error: {}".format(e))
        return []

def match_formats_to_trend(trend_name, trend_desc, formats):
    """Use Claude to find matching formats for a trend."""
    if not formats:
        return []
    try:
        # Send up to 60 formats to Claude for matching
        sample = formats[:60]
        format_list = "\n".join([
            "{}. {} | Genre: {} | Topic: {} | Synopsis: {}".format(
                i+1, f["title"], f["genre"], f["topic"], f["synopsis"][:150]
            ) for i, f in enumerate(sample)
        ])
        anthropic_client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
        message = anthropic_client.messages.create(
            model=MODEL,
            max_tokens=600,
            messages=[{
                "role": "user",
                "content": (
                    "You are a TV format analyst. Given this cultural trend and a list of TV formats, "
                    "identify the 1-3 formats that are most thematically related to the trend.\n\n"
                    "Trend: {}\n{}\n\n"
                    "Format database:\n{}\n\n"
                    "Return ONLY a JSON object starting with {{ ending with }}:\n"
                    "{{\"matches\":[{{\"title\":\"Format title\",\"reason\":\"One sentence why this matches the trend\"}}]}}\n"
                    "Return an empty matches array if nothing is relevant. Max 3 matches."
                ).format(trend_name, trend_desc, format_list)
            }]
        )
        text = message.content[0].text
        cleaned = text.replace("```json\n", "").replace("```\n", "").replace("```", "").strip()
        match = re.search(r'\{[\s\S]*\}', cleaned)
        if match:
            result = json.loads(match.group(0))
            # Enrich matches with full format data
            matches = result.get("matches", [])
            enriched = []
            for m in matches:
                full = next((f for f in formats if f["title"].lower() == m["title"].lower()), None)
                enriched.append({
                    "title": m["title"],
                    "reason": m.get("reason", ""),
                    "genre": full["genre"] if full else "",
                    "topic": full["topic"] if full else "",
                    "synopsis": full["synopsis"][:150] if full else ""
                })
            return enriched
    except Exception as e:
        print("[match_formats] {}".format(e))
    return []

# ── Flask app ─────────────────────────────────────────────────────────────────

app = Flask(__name__, template_folder=".")
MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))

# HTML stored as base64 to avoid file path issues on Railway
_HTML_B64 = (
    "PCFET0NUWVBFIGh0bWw+CjxodG1sIGxhbmc9Im5sIj4KPGhlYWQ+CjxtZXRhIGNoYXJzZXQ9IlVU"
    "Ri04Ij4KPG1ldGEgbmFtZT0idmlld3BvcnQiIGNvbnRlbnQ9IndpZHRoPWRldmljZS13aWR0aCwg"
    "aW5pdGlhbC1zY2FsZT0xLjAiPgo8dGl0bGU+VHJlbnRyYWRhcjwvdGl0bGU+CjxsaW5rIGhyZWY9"
    "Imh0dHBzOi8vZm9udHMuZ29vZ2xlYXBpcy5jb20vY3NzMj9mYW1pbHk9SW50ZXI6d2dodEAzMDA7"
    "NDAwOzUwMDs2MDA7NzAwJmRpc3BsYXk9c3dhcCIgcmVsPSJzdHlsZXNoZWV0Ij4KPHN0eWxlPgoq"
    "LCAqOjpiZWZvcmUsICo6OmFmdGVyIHsgYm94LXNpemluZzogYm9yZGVyLWJveDsgbWFyZ2luOiAw"
    "OyBwYWRkaW5nOiAwOyB9Cjpyb290IHsKICAtLWJnOiAjMGYxMTE3OyAtLXNpZGViYXI6ICMxNjFi"
    "Mjc7IC0tY2FyZDogIzFhMjAzNTsgLS1jYXJkMjogIzFlMjY0MDsgLS1ib3JkZXI6IHJnYmEoMjU1"
    "LDI1NSwyNTUsMC4wOCk7CiAgLS1ib3JkZXIyOiByZ2JhKDI1NSwyNTUsMjU1LDAuMTIpOyAtLXRl"
    "eHQ6ICNlMmU4ZjA7IC0tbXV0ZWQ6ICM3MTgwOTY7CiAgLS1hY2NlbnQ6ICM3YzNhZWQ7IC0tYWNj"
    "ZW50MjogI2E4NTVmNzsgLS1ncmVlbjogIzEwYjk4MTsgLS1hbWJlcjogI2Y1OWUwYjsKICAtLWJs"
    "dWU6ICMzYjgyZjY7IC0tcmVkOiAjZWY0NDQ0OyAtLXBpbms6ICNlYzQ4OTk7IC0tZ2xvdzogcmdi"
    "YSgxMjQsNTgsMjM3LDAuMTUpOwp9CmJvZHkgeyBmb250LWZhbWlseTogJ0ludGVyJywgLWFwcGxl"
    "LXN5c3RlbSwgc2Fucy1zZXJpZjsgYmFja2dyb3VuZDogdmFyKC0tYmcpOyBjb2xvcjogdmFyKC0t"
    "dGV4dCk7IG1pbi1oZWlnaHQ6IDEwMHZoOyBkaXNwbGF5OiBmbGV4OyB9Cgouc2lkZWJhciB7IHdp"
    "ZHRoOiAyMjBweDsgbWluLWhlaWdodDogMTAwdmg7IGJhY2tncm91bmQ6IHZhcigtLXNpZGViYXIp"
    "OyBib3JkZXItcmlnaHQ6IDFweCBzb2xpZCB2YXIoLS1ib3JkZXIpOyBkaXNwbGF5OiBmbGV4OyBm"
    "bGV4LWRpcmVjdGlvbjogY29sdW1uOyBmbGV4LXNocmluazogMDsgcG9zaXRpb246IGZpeGVkOyB0"
    "b3A6IDA7IGxlZnQ6IDA7IGJvdHRvbTogMDsgei1pbmRleDogMTAwOyB9Ci5zaWRlYmFyLWxvZ28g"
    "eyBwYWRkaW5nOiAyMnB4IDE4cHggMThweDsgYm9yZGVyLWJvdHRvbTogMXB4IHNvbGlkIHZhcigt"
    "LWJvcmRlcik7IH0KLnNpZGViYXItbG9nbyAubmFtZSB7IGZvbnQtc2l6ZTogMTVweDsgZm9udC13"
    "ZWlnaHQ6IDcwMDsgY29sb3I6ICNmZmY7IGxldHRlci1zcGFjaW5nOiAtMC4zcHg7IH0KLnNpZGVi"
    "YXItbG9nbyAudGFnbGluZSB7IGZvbnQtc2l6ZTogOXB4OyBjb2xvcjogdmFyKC0tbXV0ZWQpOyBt"
    "YXJnaW4tdG9wOiAzcHg7IGxldHRlci1zcGFjaW5nOiAwLjVweDsgdGV4dC10cmFuc2Zvcm06IHVw"
    "cGVyY2FzZTsgfQouc2lkZWJhci1zZWN0aW9uIHsgcGFkZGluZzogMTZweCAxMHB4IDhweDsgfQou"
    "c2lkZWJhci1zZWN0aW9uLWxhYmVsIHsgZm9udC1zaXplOiA5cHg7IGZvbnQtd2VpZ2h0OiA2MDA7"
    "IGNvbG9yOiB2YXIoLS1tdXRlZCk7IHRleHQtdHJhbnNmb3JtOiB1cHBlcmNhc2U7IGxldHRlci1z"
    "cGFjaW5nOiAxcHg7IHBhZGRpbmc6IDAgOHB4OyBtYXJnaW4tYm90dG9tOiA2cHg7IH0KLm5hdi1p"
    "dGVtIHsgZGlzcGxheTogZmxleDsgYWxpZ24taXRlbXM6IGNlbnRlcjsgZ2FwOiAxMHB4OyBwYWRk"
    "aW5nOiA5cHggMTBweDsgYm9yZGVyLXJhZGl1czogOHB4OyBmb250LXNpemU6IDEzcHg7IGZvbnQt"
    "d2VpZ2h0OiA1MDA7IGNvbG9yOiB2YXIoLS1tdXRlZCk7IGN1cnNvcjogcG9pbnRlcjsgdHJhbnNp"
    "dGlvbjogYWxsIDAuMTVzOyBtYXJnaW4tYm90dG9tOiAycHg7IH0KLm5hdi1pdGVtOmhvdmVyIHsg"
    "YmFja2dyb3VuZDogcmdiYSgyNTUsMjU1LDI1NSwwLjA1KTsgY29sb3I6IHZhcigtLXRleHQpOyB9"
    "Ci5uYXYtaXRlbS5hY3RpdmUgeyBiYWNrZ3JvdW5kOiB2YXIoLS1nbG93KTsgY29sb3I6ICNmZmY7"
    "IH0KLm5hdi1kb3QgeyB3aWR0aDogN3B4OyBoZWlnaHQ6IDdweDsgYm9yZGVyLXJhZGl1czogNTAl"
    "OyBiYWNrZ3JvdW5kOiByZ2JhKDI1NSwyNTUsMjU1LDAuMTUpOyBmbGV4LXNocmluazogMDsgfQou"
    "bmF2LWl0ZW0uYWN0aXZlIC5uYXYtZG90IHsgYmFja2dyb3VuZDogdmFyKC0tYWNjZW50Mik7IGJv"
    "eC1zaGFkb3c6IDAgMCA4cHggdmFyKC0tYWNjZW50Mik7IH0KLnNpZGViYXItc291cmNlcyB7IHBh"
    "ZGRpbmc6IDEycHg7IGJvcmRlci10b3A6IDFweCBzb2xpZCB2YXIoLS1ib3JkZXIpOyBtYXJnaW4t"
    "dG9wOiBhdXRvOyB9Ci5zaWRlYmFyLXNvdXJjZXMtbGFiZWwgeyBmb250LXNpemU6IDlweDsgZm9u"
    "dC13ZWlnaHQ6IDYwMDsgY29sb3I6IHZhcigtLW11dGVkKTsgdGV4dC10cmFuc2Zvcm06IHVwcGVy"
    "Y2FzZTsgbGV0dGVyLXNwYWNpbmc6IDFweDsgbWFyZ2luLWJvdHRvbTogOHB4OyB9Ci5zcmMtcGls"
    "bCB7IGRpc3BsYXk6IGlubGluZS1mbGV4OyBhbGlnbi1pdGVtczogY2VudGVyOyBmb250LXNpemU6"
    "IDEwcHg7IHBhZGRpbmc6IDNweCA4cHg7IGJvcmRlci1yYWRpdXM6IDIwcHg7IGJvcmRlcjogMXB4"
    "IHNvbGlkIHZhcigtLWJvcmRlcjIpOyBjb2xvcjogdmFyKC0tbXV0ZWQpOyBjdXJzb3I6IGRlZmF1"
    "bHQ7IG1hcmdpbjogMnB4OyB9Ci5zcmMtcGlsbC5vbiB7IGJvcmRlci1jb2xvcjogcmdiYSgxNiwx"
    "ODUsMTI5LDAuNCk7IGNvbG9yOiB2YXIoLS1ncmVlbik7IGJhY2tncm91bmQ6IHJnYmEoMTYsMTg1"
    "LDEyOSwwLjA4KTsgfQoKLm1haW4geyBtYXJnaW4tbGVmdDogMjIwcHg7IGZsZXg6IDE7IG1pbi1o"
    "ZWlnaHQ6IDEwMHZoOyBkaXNwbGF5OiBmbGV4OyBmbGV4LWRpcmVjdGlvbjogY29sdW1uOyB9Ci50"
    "b3BiYXIgeyBoZWlnaHQ6IDU4cHg7IGJhY2tncm91bmQ6IHZhcigtLXNpZGViYXIpOyBib3JkZXIt"
    "Ym90dG9tOiAxcHggc29saWQgdmFyKC0tYm9yZGVyKTsgZGlzcGxheTogZmxleDsgYWxpZ24taXRl"
    "bXM6IGNlbnRlcjsganVzdGlmeS1jb250ZW50OiBzcGFjZS1iZXR3ZWVuOyBwYWRkaW5nOiAwIDI0"
    "cHg7IHBvc2l0aW9uOiBzdGlja3k7IHRvcDogMDsgei1pbmRleDogNTA7IH0KLnRvcGJhci10aXRs"
    "ZSB7IGZvbnQtc2l6ZTogMTRweDsgZm9udC13ZWlnaHQ6IDYwMDsgY29sb3I6ICNmZmY7IH0KLnRv"
    "cGJhci1yaWdodCB7IGRpc3BsYXk6IGZsZXg7IGdhcDogOHB4OyBhbGlnbi1pdGVtczogY2VudGVy"
    "OyB9Ci5zZWwgeyBmb250LXNpemU6IDEycHg7IHBhZGRpbmc6IDZweCAxMHB4OyBib3JkZXItcmFk"
    "aXVzOiA4cHg7IGJvcmRlcjogMXB4IHNvbGlkIHZhcigtLWJvcmRlcjIpOyBiYWNrZ3JvdW5kOiB2"
    "YXIoLS1jYXJkKTsgY29sb3I6IHZhcigtLXRleHQpOyBjdXJzb3I6IHBvaW50ZXI7IG91dGxpbmU6"
    "IG5vbmU7IH0KLnNjYW4tYnRuIHsgZm9udC1zaXplOiAxMnB4OyBmb250LXdlaWdodDogNjAwOyBw"
    "YWRkaW5nOiA4cHggMjBweDsgYm9yZGVyLXJhZGl1czogOHB4OyBib3JkZXI6IG5vbmU7IGJhY2tn"
    "cm91bmQ6IGxpbmVhci1ncmFkaWVudCgxMzVkZWcsIHZhcigtLWFjY2VudCksIHZhcigtLWFjY2Vu"
    "dDIpKTsgY29sb3I6ICNmZmY7IGN1cnNvcjogcG9pbnRlcjsgYm94LXNoYWRvdzogMCAwIDIwcHgg"
    "cmdiYSgxMjQsNTgsMjM3LDAuMzUpOyB0cmFuc2l0aW9uOiBhbGwgMC4yczsgfQouc2Nhbi1idG46"
    "aG92ZXIgeyBib3gtc2hhZG93OiAwIDAgMzBweCByZ2JhKDEyNCw1OCwyMzcsMC41NSk7IHRyYW5z"
    "Zm9ybTogdHJhbnNsYXRlWSgtMXB4KTsgfQouc2Nhbi1idG46ZGlzYWJsZWQgeyBvcGFjaXR5OiAw"
    "LjU7IGN1cnNvcjogbm90LWFsbG93ZWQ7IHRyYW5zZm9ybTogbm9uZTsgfQoKLmNvbnRlbnQgeyBw"
    "YWRkaW5nOiAyMHB4IDI0cHg7IGZsZXg6IDE7IH0KLnN0YXR1cy1iYXIgeyBkaXNwbGF5OiBmbGV4"
    "OyBhbGlnbi1pdGVtczogY2VudGVyOyBnYXA6IDEycHg7IGZvbnQtc2l6ZTogMTFweDsgY29sb3I6"
    "IHZhcigtLW11dGVkKTsgbWFyZ2luLWJvdHRvbTogMTRweDsgZmxleC13cmFwOiB3cmFwOyB9Ci5z"
    "dGF0dXMtZG90IHsgd2lkdGg6IDZweDsgaGVpZ2h0OiA2cHg7IGJvcmRlci1yYWRpdXM6IDUwJTsg"
    "YmFja2dyb3VuZDogdmFyKC0tZ3JlZW4pOyBib3gtc2hhZG93OiAwIDAgNnB4IHZhcigtLWdyZWVu"
    "KTsgZmxleC1zaHJpbms6IDA7IH0KLnN0YXR1cy1kb3Quc2Nhbm5pbmcgeyBiYWNrZ3JvdW5kOiB2"
    "YXIoLS1hbWJlcik7IGJveC1zaGFkb3c6IDAgMCA2cHggdmFyKC0tYW1iZXIpOyBhbmltYXRpb246"
    "IGJsaW5rIDFzIGluZmluaXRlOyB9CkBrZXlmcmFtZXMgYmxpbmsgeyAwJSwxMDAle29wYWNpdHk6"
    "MX01MCV7b3BhY2l0eTowLjN9IH0KLnByb2dyZXNzLWJhciB7IGhlaWdodDogMnB4OyBiYWNrZ3Jv"
    "dW5kOiB2YXIoLS1ib3JkZXIpOyBib3JkZXItcmFkaXVzOiAycHg7IG1hcmdpbi1ib3R0b206IDE4"
    "cHg7IG92ZXJmbG93OiBoaWRkZW47IH0KLnByb2dyZXNzLWZpbGwgeyBoZWlnaHQ6IDJweDsgYmFj"
    "a2dyb3VuZDogbGluZWFyLWdyYWRpZW50KDkwZGVnLCB2YXIoLS1hY2NlbnQpLCB2YXIoLS1hY2Nl"
    "bnQyKSk7IHdpZHRoOiAwJTsgdHJhbnNpdGlvbjogd2lkdGggMC40czsgYm9yZGVyLXJhZGl1czog"
    "MnB4OyB9CgouZ3JpZC0zIHsgZGlzcGxheTogZ3JpZDsgZ3JpZC10ZW1wbGF0ZS1jb2x1bW5zOiAx"
    "ZnIgMWZyIDFmcjsgZ2FwOiAxNnB4OyBhbGlnbi1pdGVtczogc3RhcnQ7IH0KQG1lZGlhIChtYXgt"
    "d2lkdGg6IDExMDBweCkgeyAuZ3JpZC0zIHsgZ3JpZC10ZW1wbGF0ZS1jb2x1bW5zOiAxZnIgMWZy"
    "OyB9IH0KQG1lZGlhIChtYXgtd2lkdGg6IDcwMHB4KSB7IC5ncmlkLTMgeyBncmlkLXRlbXBsYXRl"
    "LWNvbHVtbnM6IDFmcjsgfSAuc2lkZWJhciB7IGRpc3BsYXk6IG5vbmU7IH0gLm1haW4geyBtYXJn"
    "aW4tbGVmdDogMDsgfSB9CgouY2FyZCB7IGJhY2tncm91bmQ6IHZhcigtLWNhcmQpOyBib3JkZXI6"
    "IDFweCBzb2xpZCB2YXIoLS1ib3JkZXIpOyBib3JkZXItcmFkaXVzOiAxMnB4OyBvdmVyZmxvdzog"
    "aGlkZGVuOyB9Ci5jYXJkLWhlYWRlciB7IGRpc3BsYXk6IGZsZXg7IGFsaWduLWl0ZW1zOiBjZW50"
    "ZXI7IGp1c3RpZnktY29udGVudDogc3BhY2UtYmV0d2VlbjsgcGFkZGluZzogMTJweCAxNnB4OyBi"
    "b3JkZXItYm90dG9tOiAxcHggc29saWQgdmFyKC0tYm9yZGVyKTsgfQouY2FyZC10aXRsZSB7IGZv"
    "bnQtc2l6ZTogMTBweDsgZm9udC13ZWlnaHQ6IDYwMDsgY29sb3I6IHZhcigtLW11dGVkKTsgdGV4"
    "dC10cmFuc2Zvcm06IHVwcGVyY2FzZTsgbGV0dGVyLXNwYWNpbmc6IDAuOHB4OyB9Ci5jYXJkLWJv"
    "ZHkgeyBwYWRkaW5nOiAwIDE2cHggNHB4OyB9CgoudGFicyB7IGRpc3BsYXk6IGZsZXg7IGJvcmRl"
    "ci1ib3R0b206IG5vbmU7IH0KLnRhYi1idG4geyBmb250LXNpemU6IDEycHg7IGZvbnQtd2VpZ2h0"
    "OiA1MDA7IHBhZGRpbmc6IDAgMTRweCAwIDA7IGN1cnNvcjogcG9pbnRlcjsgY29sb3I6IHZhcigt"
    "LW11dGVkKTsgYm9yZGVyOiBub25lOyBiYWNrZ3JvdW5kOiBub25lOyBib3JkZXItYm90dG9tOiAy"
    "cHggc29saWQgdHJhbnNwYXJlbnQ7IHBhZGRpbmctYm90dG9tOiAxMnB4OyBtYXJnaW4tYm90dG9t"
    "OiAtMXB4OyB0cmFuc2l0aW9uOiBhbGwgMC4xNXM7IH0KLnRhYi1idG4uYWN0aXZlIHsgY29sb3I6"
    "ICNmZmY7IGJvcmRlci1ib3R0b20tY29sb3I6IHZhcigtLWFjY2VudDIpOyB9Ci50YWItYnRuOmhv"
    "dmVyOm5vdCguYWN0aXZlKSB7IGNvbG9yOiB2YXIoLS10ZXh0KTsgfQoKLnRyZW5kLWl0ZW0geyBw"
    "YWRkaW5nOiAxNHB4IDA7IGJvcmRlci1ib3R0b206IDFweCBzb2xpZCB2YXIoLS1ib3JkZXIpOyB9"
    "Ci50cmVuZC1pdGVtOmxhc3QtY2hpbGQgeyBib3JkZXItYm90dG9tOiBub25lOyB9Ci50cmVuZC1y"
    "b3cxIHsgZGlzcGxheTogZmxleDsgYWxpZ24taXRlbXM6IGZsZXgtc3RhcnQ7IGp1c3RpZnktY29u"
    "dGVudDogc3BhY2UtYmV0d2VlbjsgZ2FwOiAxMHB4OyBtYXJnaW4tYm90dG9tOiA2cHg7IH0KLnRy"
    "ZW5kLW5hbWUgeyBmb250LXNpemU6IDE0cHg7IGZvbnQtd2VpZ2h0OiA2MDA7IGNvbG9yOiAjZmZm"
    "OyBsaW5lLWhlaWdodDogMS4zOyB9Ci5iYWRnZSB7IGZvbnQtc2l6ZTogOXB4OyBmb250LXdlaWdo"
    "dDogNjAwOyBwYWRkaW5nOiAzcHggOHB4OyBib3JkZXItcmFkaXVzOiAyMHB4OyB3aGl0ZS1zcGFj"
    "ZTogbm93cmFwOyBmbGV4LXNocmluazogMDsgdGV4dC10cmFuc2Zvcm06IHVwcGVyY2FzZTsgbGV0"
    "dGVyLXNwYWNpbmc6IDAuNHB4OyB9Ci5iLXJpc2luZyB7IGJhY2tncm91bmQ6IHJnYmEoMTYsMTg1"
    "LDEyOSwwLjEyKTsgY29sb3I6IHZhcigtLWdyZWVuKTsgYm9yZGVyOiAxcHggc29saWQgcmdiYSgx"
    "NiwxODUsMTI5LDAuMjUpOyB9Ci5iLWVtZXJnaW5nIHsgYmFja2dyb3VuZDogcmdiYSgyNDUsMTU4"
    "LDExLDAuMTIpOyBjb2xvcjogdmFyKC0tYW1iZXIpOyBib3JkZXI6IDFweCBzb2xpZCByZ2JhKDI0"
    "NSwxNTgsMTEsMC4yNSk7IH0KLmItZXN0YWJsaXNoZWQgeyBiYWNrZ3JvdW5kOiByZ2JhKDU5LDEz"
    "MCwyNDYsMC4xMik7IGNvbG9yOiB2YXIoLS1ibHVlKTsgYm9yZGVyOiAxcHggc29saWQgcmdiYSg1"
    "OSwxMzAsMjQ2LDAuMjUpOyB9Ci5iLXNoaWZ0aW5nIHsgYmFja2dyb3VuZDogcmdiYSgyMzYsNzIs"
    "MTUzLDAuMTIpOyBjb2xvcjogdmFyKC0tcGluayk7IGJvcmRlcjogMXB4IHNvbGlkIHJnYmEoMjM2"
    "LDcyLDE1MywwLjI1KTsgfQoudHJlbmQtZGVzYyB7IGZvbnQtc2l6ZTogMTJweDsgY29sb3I6IHZh"
    "cigtLW11dGVkKTsgbGluZS1oZWlnaHQ6IDEuNjsgbWFyZ2luLWJvdHRvbTogNnB4OyB9Ci50cmVu"
    "ZC1zaWduYWxzIHsgZm9udC1zaXplOiAxMXB4OyBjb2xvcjogcmdiYSgyNTUsMjU1LDI1NSwwLjMp"
    "OyBsaW5lLWhlaWdodDogMS41OyBtYXJnaW4tYm90dG9tOiA4cHg7IH0KLnRyZW5kLWFjdGlvbnMg"
    "eyBkaXNwbGF5OiBmbGV4OyBnYXA6IDZweDsgYWxpZ24taXRlbXM6IGNlbnRlcjsganVzdGlmeS1j"
    "b250ZW50OiBzcGFjZS1iZXR3ZWVuOyBmbGV4LXdyYXA6IHdyYXA7IH0KLmNoaXBzIHsgZGlzcGxh"
    "eTogZmxleDsgZ2FwOiA0cHg7IGZsZXgtd3JhcDogd3JhcDsgfQouY2hpcCB7IGZvbnQtc2l6ZTog"
    "OXB4OyBwYWRkaW5nOiAycHggN3B4OyBib3JkZXItcmFkaXVzOiAyMHB4OyBiYWNrZ3JvdW5kOiBy"
    "Z2JhKDI1NSwyNTUsMjU1LDAuMDUpOyBjb2xvcjogdmFyKC0tbXV0ZWQpOyBib3JkZXI6IDFweCBz"
    "b2xpZCB2YXIoLS1ib3JkZXIpOyB9Ci5hY3QtYnRuIHsgZm9udC1zaXplOiAxMHB4OyBwYWRkaW5n"
    "OiA0cHggMTBweDsgYm9yZGVyLXJhZGl1czogNnB4OyBib3JkZXI6IDFweCBzb2xpZCB2YXIoLS1i"
    "b3JkZXIyKTsgYmFja2dyb3VuZDogdHJhbnNwYXJlbnQ7IGNvbG9yOiB2YXIoLS1tdXRlZCk7IGN1"
    "cnNvcjogcG9pbnRlcjsgdHJhbnNpdGlvbjogYWxsIDAuMTVzOyB9Ci5hY3QtYnRuOmhvdmVyIHsg"
    "YmFja2dyb3VuZDogcmdiYSgyNTUsMjU1LDI1NSwwLjA2KTsgY29sb3I6IHZhcigtLXRleHQpOyB9"
    "Ci5hY3QtYnRuLnNhdmVkIHsgYm9yZGVyLWNvbG9yOiByZ2JhKDE2LDE4NSwxMjksMC40KTsgY29s"
    "b3I6IHZhcigtLWdyZWVuKTsgYmFja2dyb3VuZDogcmdiYSgxNiwxODUsMTI5LDAuMSk7IH0KLmV4"
    "cGFuZC1ib3ggeyBkaXNwbGF5OiBub25lOyBtYXJnaW4tdG9wOiAxMHB4OyBib3JkZXItdG9wOiAx"
    "cHggc29saWQgdmFyKC0tYm9yZGVyKTsgcGFkZGluZy10b3A6IDEwcHg7IH0KLnNvdXJjZS1saW5r"
    "IHsgZGlzcGxheTogZmxleDsgYWxpZ24taXRlbXM6IGZsZXgtc3RhcnQ7IGdhcDogOHB4OyBwYWRk"
    "aW5nOiA2cHggMDsgYm9yZGVyLWJvdHRvbTogMXB4IHNvbGlkIHZhcigtLWJvcmRlcik7IHRleHQt"
    "ZGVjb3JhdGlvbjogbm9uZTsgY29sb3I6IGluaGVyaXQ7IH0KLnNvdXJjZS1saW5rOmxhc3QtY2hp"
    "bGQgeyBib3JkZXItYm90dG9tOiBub25lOyB9Ci5zb3VyY2UtbGluazpob3ZlciAuc2wtdGl0bGUg"
    "eyBjb2xvcjogdmFyKC0tYWNjZW50Mik7IH0KLnNsLWljb24geyBmb250LXNpemU6IDhweDsgZm9u"
    "dC13ZWlnaHQ6IDcwMDsgY29sb3I6ICNmZmY7IGJvcmRlci1yYWRpdXM6IDRweDsgcGFkZGluZzog"
    "MnB4IDVweDsgZmxleC1zaHJpbms6IDA7IG1hcmdpbi10b3A6IDJweDsgfQouc2wtcmVkZGl0IHsg"
    "YmFja2dyb3VuZDogI0UyNEI0QTsgfSAuc2wtbmV3cyB7IGJhY2tncm91bmQ6IHZhcigtLWJsdWUp"
    "OyB9IC5zbC10cmVuZHMgeyBiYWNrZ3JvdW5kOiB2YXIoLS1ncmVlbik7IH0gLnNsLWxpZmVzdHls"
    "ZSB7IGJhY2tncm91bmQ6IHZhcigtLWFtYmVyKTsgfQouc2wtdGl0bGUgeyBmb250LXNpemU6IDEx"
    "cHg7IGNvbG9yOiB2YXIoLS10ZXh0KTsgbGluZS1oZWlnaHQ6IDEuNDsgfQouc2wtc291cmNlIHsg"
    "Zm9udC1zaXplOiAxMHB4OyBjb2xvcjogdmFyKC0tbXV0ZWQpOyBtYXJnaW4tdG9wOiAxcHg7IH0K"
    "LmhpbnQtYm94IHsgZGlzcGxheTogbm9uZTsgbWFyZ2luLXRvcDogMTBweDsgYm9yZGVyLXRvcDog"
    "MXB4IHNvbGlkIHZhcigtLWJvcmRlcik7IHBhZGRpbmctdG9wOiAxMHB4OyBmb250LXNpemU6IDEy"
    "cHg7IGZvbnQtc3R5bGU6IGl0YWxpYzsgY29sb3I6IHZhcigtLWFjY2VudDIpOyBsaW5lLWhlaWdo"
    "dDogMS41OyB9CgouaGVhZGxpbmUtaXRlbSB7IGRpc3BsYXk6IGZsZXg7IGdhcDogOHB4OyBwYWRk"
    "aW5nOiA3cHggMDsgYm9yZGVyLWJvdHRvbTogMXB4IHNvbGlkIHZhcigtLWJvcmRlcik7IH0KLmhl"
    "YWRsaW5lLWl0ZW06bGFzdC1jaGlsZCB7IGJvcmRlci1ib3R0b206IG5vbmU7IH0KLmgtZG90IHsg"
    "d2lkdGg6IDVweDsgaGVpZ2h0OiA1cHg7IGJvcmRlci1yYWRpdXM6IDUwJTsgbWFyZ2luLXRvcDog"
    "NnB4OyBmbGV4LXNocmluazogMDsgfQouaC10aXRsZSB7IGZvbnQtc2l6ZTogMTJweDsgY29sb3I6"
    "IHZhcigtLXRleHQpOyBsaW5lLWhlaWdodDogMS40OyB9Ci5oLWxpbmsgeyBmb250LXNpemU6IDEw"
    "cHg7IGNvbG9yOiB2YXIoLS1hY2NlbnQyKTsgdGV4dC1kZWNvcmF0aW9uOiBub25lOyBkaXNwbGF5"
    "OiBibG9jazsgbWFyZ2luLXRvcDogMnB4OyB9Ci5oLWxpbms6aG92ZXIgeyB0ZXh0LWRlY29yYXRp"
    "b246IHVuZGVybGluZTsgfQouc3JjLWdyb3VwIHsgZm9udC1zaXplOiA5cHg7IGZvbnQtd2VpZ2h0"
    "OiA2MDA7IGNvbG9yOiB2YXIoLS1tdXRlZCk7IHRleHQtdHJhbnNmb3JtOiB1cHBlcmNhc2U7IGxl"
    "dHRlci1zcGFjaW5nOiAwLjhweDsgcGFkZGluZzogOHB4IDAgNHB4OyB9CgoucmVzZWFyY2gtaXRl"
    "bSB7IHBhZGRpbmc6IDEwcHggMDsgYm9yZGVyLWJvdHRvbTogMXB4IHNvbGlkIHZhcigtLWJvcmRl"
    "cik7IH0KLnJlc2VhcmNoLWl0ZW06bGFzdC1jaGlsZCB7IGJvcmRlci1ib3R0b206IG5vbmU7IH0K"
    "LnJlc2VhcmNoLXRpdGxlIHsgZm9udC1zaXplOiAxMnB4OyBmb250LXdlaWdodDogNTAwOyBjb2xv"
    "cjogdmFyKC0tdGV4dCk7IGxpbmUtaGVpZ2h0OiAxLjQ7IG1hcmdpbi1ib3R0b206IDRweDsgfQou"
    "cmVzZWFyY2gtdGl0bGUgYSB7IGNvbG9yOiBpbmhlcml0OyB0ZXh0LWRlY29yYXRpb246IG5vbmU7"
    "IH0KLnJlc2VhcmNoLXRpdGxlIGE6aG92ZXIgeyBjb2xvcjogdmFyKC0tYWNjZW50Mik7IH0KLnJl"
    "c2VhcmNoLWRlc2MgeyBmb250LXNpemU6IDExcHg7IGNvbG9yOiB2YXIoLS1tdXRlZCk7IGxpbmUt"
    "aGVpZ2h0OiAxLjU7IG1hcmdpbi1ib3R0b206IDVweDsgfQoucmVzZWFyY2gtbWV0YSB7IGRpc3Bs"
    "YXk6IGZsZXg7IGdhcDogNnB4OyB9Ci5yLXNyYyB7IGZvbnQtc2l6ZTogOXB4OyBwYWRkaW5nOiAy"
    "cHggN3B4OyBib3JkZXItcmFkaXVzOiAyMHB4OyBiYWNrZ3JvdW5kOiByZ2JhKDE2LDE4NSwxMjks"
    "MC4wOCk7IGNvbG9yOiB2YXIoLS1ncmVlbik7IGJvcmRlcjogMXB4IHNvbGlkIHJnYmEoMTYsMTg1"
    "LDEyOSwwLjIpOyB9Ci5yLXR5cGUgeyBmb250LXNpemU6IDlweDsgcGFkZGluZzogMnB4IDdweDsg"
    "Ym9yZGVyLXJhZGl1czogMjBweDsgYmFja2dyb3VuZDogcmdiYSgyNTUsMjU1LDI1NSwwLjA0KTsg"
    "Y29sb3I6IHZhcigtLW11dGVkKTsgfQoKLnNhdmVkLWl0ZW0geyBkaXNwbGF5OiBmbGV4OyBhbGln"
    "bi1pdGVtczogY2VudGVyOyBqdXN0aWZ5LWNvbnRlbnQ6IHNwYWNlLWJldHdlZW47IHBhZGRpbmc6"
    "IDdweCAwOyBib3JkZXItYm90dG9tOiAxcHggc29saWQgdmFyKC0tYm9yZGVyKTsgfQouc2F2ZWQt"
    "aXRlbTpsYXN0LWNoaWxkIHsgYm9yZGVyLWJvdHRvbTogbm9uZTsgfQouc2F2ZWQtbmFtZSB7IGZv"
    "bnQtc2l6ZTogMTJweDsgY29sb3I6IHZhcigtLXRleHQpOyBmbGV4OiAxOyB9Ci50YWctaW5wdXQg"
    "eyBmb250LXNpemU6IDEwcHg7IGJvcmRlcjogMXB4IHNvbGlkIHZhcigtLWJvcmRlcjIpOyBib3Jk"
    "ZXItcmFkaXVzOiA2cHg7IHBhZGRpbmc6IDNweCA4cHg7IGJhY2tncm91bmQ6IHJnYmEoMjU1LDI1"
    "NSwyNTUsMC4wNCk7IGNvbG9yOiB2YXIoLS1tdXRlZCk7IHdpZHRoOiA3MHB4OyBvdXRsaW5lOiBu"
    "b25lOyB9Ci50YWctaW5wdXQ6OnBsYWNlaG9sZGVyIHsgY29sb3I6IHJnYmEoMjU1LDI1NSwyNTUs"
    "MC4xNSk7IH0KLmdlbi1idG4geyB3aWR0aDogMTAwJTsgbWFyZ2luLXRvcDogMTBweDsgcGFkZGlu"
    "ZzogOXB4OyBib3JkZXItcmFkaXVzOiA4cHg7IGJvcmRlcjogMXB4IHNvbGlkIHJnYmEoMTY4LDg1"
    "LDI0NywwLjMpOyBiYWNrZ3JvdW5kOiByZ2JhKDEyNCw1OCwyMzcsMC4xKTsgY29sb3I6IHZhcigt"
    "LWFjY2VudDIpOyBmb250LXNpemU6IDEycHg7IGZvbnQtd2VpZ2h0OiA1MDA7IGN1cnNvcjogcG9p"
    "bnRlcjsgdHJhbnNpdGlvbjogYWxsIDAuMTVzOyB9Ci5nZW4tYnRuOmhvdmVyIHsgYmFja2dyb3Vu"
    "ZDogcmdiYSgxMjQsNTgsMjM3LDAuMik7IH0KCi5mb3JtYXQtaXRlbSB7IHBhZGRpbmc6IDEycHgg"
    "MDsgYm9yZGVyLWJvdHRvbTogMXB4IHNvbGlkIHZhcigtLWJvcmRlcik7IH0KLmZvcm1hdC1pdGVt"
    "Omxhc3QtY2hpbGQgeyBib3JkZXItYm90dG9tOiBub25lOyB9Ci5mb3JtYXQtdGl0bGUgeyBmb250"
    "LXNpemU6IDEzcHg7IGZvbnQtd2VpZ2h0OiA2MDA7IGNvbG9yOiAjZmZmOyBtYXJnaW4tYm90dG9t"
    "OiA0cHg7IH0KLmZvcm1hdC1sb2dsaW5lIHsgZm9udC1zaXplOiAxMnB4OyBjb2xvcjogdmFyKC0t"
    "bXV0ZWQpOyBsaW5lLWhlaWdodDogMS41OyBtYXJnaW4tYm90dG9tOiA2cHg7IH0KLmZvcm1hdC1o"
    "b29rIHsgZm9udC1zaXplOiAxMXB4OyBjb2xvcjogcmdiYSgxNjgsODUsMjQ3LDAuNzUpOyBmb250"
    "LXN0eWxlOiBpdGFsaWM7IG1hcmdpbi10b3A6IDVweDsgfQouZGV2LWJ0biB7IGRpc3BsYXk6IGlu"
    "bGluZS1ibG9jazsgZm9udC1zaXplOiAxMHB4OyBwYWRkaW5nOiA0cHggMTBweDsgYm9yZGVyLXJh"
    "ZGl1czogNnB4OyBib3JkZXI6IDFweCBzb2xpZCByZ2JhKDE2LDE4NSwxMjksMC40KTsgYmFja2dy"
    "b3VuZDogcmdiYSgxNiwxODUsMTI5LDAuMDgpOyBjb2xvcjogdmFyKC0tZ3JlZW4pOyBjdXJzb3I6"
    "IHBvaW50ZXI7IG1hcmdpbi10b3A6IDhweDsgdHJhbnNpdGlvbjogYWxsIDAuMTVzOyB9Ci5kZXYt"
    "YnRuOmhvdmVyIHsgYmFja2dyb3VuZDogcmdiYSgxNiwxODUsMTI5LDAuMTUpOyB9CgouYXJjaGl2"
    "ZS1sYXlvdXQgeyBkaXNwbGF5OiBncmlkOyBncmlkLXRlbXBsYXRlLWNvbHVtbnM6IDE3MHB4IDFm"
    "cjsgZ2FwOiAyMHB4OyB9CkBtZWRpYSAobWF4LXdpZHRoOiA3MDBweCkgeyAuYXJjaGl2ZS1sYXlv"
    "dXQgeyBncmlkLXRlbXBsYXRlLWNvbHVtbnM6IDFmcjsgfSB9Ci5kYXRlLWl0ZW0geyBwYWRkaW5n"
    "OiA3cHggMTBweDsgYm9yZGVyLXJhZGl1czogOHB4OyBjdXJzb3I6IHBvaW50ZXI7IGZvbnQtc2l6"
    "ZTogMTJweDsgY29sb3I6IHZhcigtLW11dGVkKTsgbWFyZ2luLWJvdHRvbTogMnB4OyBkaXNwbGF5"
    "OiBmbGV4OyBhbGlnbi1pdGVtczogY2VudGVyOyBqdXN0aWZ5LWNvbnRlbnQ6IHNwYWNlLWJldHdl"
    "ZW47IHRyYW5zaXRpb246IGFsbCAwLjE1czsgfQouZGF0ZS1pdGVtOmhvdmVyIHsgYmFja2dyb3Vu"
    "ZDogcmdiYSgyNTUsMjU1LDI1NSwwLjA1KTsgY29sb3I6IHZhcigtLXRleHQpOyB9Ci5kYXRlLWl0"
    "ZW0uYWN0aXZlIHsgYmFja2dyb3VuZDogdmFyKC0tZ2xvdyk7IGNvbG9yOiAjZmZmOyB9Ci5kYXRl"
    "LWNvdW50IHsgZm9udC1zaXplOiAxMHB4OyBvcGFjaXR5OiAwLjU7IH0KLmFyY2gtaXRlbSB7IHBh"
    "ZGRpbmc6IDEycHggMDsgYm9yZGVyLWJvdHRvbTogMXB4IHNvbGlkIHZhcigtLWJvcmRlcik7IH0K"
    "LmFyY2gtaXRlbTpsYXN0LWNoaWxkIHsgYm9yZGVyLWJvdHRvbTogbm9uZTsgfQouYXJjaC1uYW1l"
    "IHsgZm9udC1zaXplOiAxM3B4OyBmb250LXdlaWdodDogNjAwOyBjb2xvcjogI2ZmZjsgfQouYXJj"
    "aC1tZXRhIHsgZm9udC1zaXplOiAxMHB4OyBjb2xvcjogdmFyKC0tbXV0ZWQpOyBtYXJnaW46IDNw"
    "eCAwIDVweDsgfQouYXJjaC1kZXNjIHsgZm9udC1zaXplOiAxMnB4OyBjb2xvcjogdmFyKC0tbXV0"
    "ZWQpOyBsaW5lLWhlaWdodDogMS41OyB9Ci5hcmNoLWxpbmsgeyBmb250LXNpemU6IDEwcHg7IGNv"
    "bG9yOiB2YXIoLS1hY2NlbnQyKTsgdGV4dC1kZWNvcmF0aW9uOiBub25lOyBkaXNwbGF5OiBibG9j"
    "azsgbWFyZ2luLXRvcDogM3B4OyB9Ci5hcmNoLWxpbms6aG92ZXIgeyB0ZXh0LWRlY29yYXRpb246"
    "IHVuZGVybGluZTsgfQoKLnNlY3Rpb24tZ2FwIHsgbWFyZ2luLXRvcDogMTRweDsgfQouZW1wdHkg"
    "eyB0ZXh0LWFsaWduOiBjZW50ZXI7IHBhZGRpbmc6IDJyZW07IGNvbG9yOiB2YXIoLS1tdXRlZCk7"
    "IGZvbnQtc2l6ZTogMTJweDsgfQouZXJyYm94IHsgYmFja2dyb3VuZDogcmdiYSgyMzksNjgsNjgs"
    "MC4wOCk7IGJvcmRlcjogMXB4IHNvbGlkIHJnYmEoMjM5LDY4LDY4LDAuMjUpOyBib3JkZXItcmFk"
    "aXVzOiA4cHg7IHBhZGRpbmc6IDEwcHggMTRweDsgZm9udC1zaXplOiAxMnB4OyBjb2xvcjogI2Zj"
    "YTVhNTsgbWFyZ2luLWJvdHRvbTogMTZweDsgfQoubG9hZGVyIHsgZGlzcGxheTogaW5saW5lLWJs"
    "b2NrOyB3aWR0aDogMTBweDsgaGVpZ2h0OiAxMHB4OyBib3JkZXI6IDEuNXB4IHNvbGlkIHZhcigt"
    "LWJvcmRlcjIpOyBib3JkZXItdG9wLWNvbG9yOiB2YXIoLS1hY2NlbnQyKTsgYm9yZGVyLXJhZGl1"
    "czogNTAlOyBhbmltYXRpb246IHNwaW4gMC43cyBsaW5lYXIgaW5maW5pdGU7IHZlcnRpY2FsLWFs"
    "aWduOiBtaWRkbGU7IG1hcmdpbi1yaWdodDogNXB4OyB9CkBrZXlmcmFtZXMgc3BpbiB7IHRvIHsg"
    "dHJhbnNmb3JtOiByb3RhdGUoMzYwZGVnKTsgfSB9Ci5mYi1yb3cgeyBkaXNwbGF5OmZsZXg7IGFs"
    "aWduLWl0ZW1zOmNlbnRlcjsgZ2FwOjZweDsgbWFyZ2luLXRvcDoxMHB4OyBmbGV4LXdyYXA6d3Jh"
    "cDsgfQouZmItYnRuIHsgYmFja2dyb3VuZDogcmdiYSgyNTUsMjU1LDI1NSwwLjA1KTsgYm9yZGVy"
    "OjFweCBzb2xpZCB2YXIoLS1ib3JkZXIpOyBib3JkZXItcmFkaXVzOjhweDsgcGFkZGluZzo0cHgg"
    "MTBweDsgY3Vyc29yOnBvaW50ZXI7IGZvbnQtc2l6ZToxNHB4OyBmaWx0ZXI6Z3JheXNjYWxlKDEp"
    "OyBvcGFjaXR5Oi43NTsgfQouZmItYnRuOmhvdmVyIHsgb3BhY2l0eToxOyB9Ci5mYi1idG4ub24g"
    "eyBmaWx0ZXI6bm9uZTsgb3BhY2l0eToxOyBib3JkZXItY29sb3I6IHZhcigtLWFjY2VudDIpOyBi"
    "YWNrZ3JvdW5kOiByZ2JhKDEyNCw1OCwyMzcsMC4xOCk7IH0KLmZiLW5vdGUgeyBmb250LXNpemU6"
    "MTFweDsgY29sb3I6dmFyKC0tbXV0ZWQpOyB9Ci5mYi1yZWFzb25zIHsgZGlzcGxheTpmbGV4OyBn"
    "YXA6NnB4OyBmbGV4LXdyYXA6d3JhcDsgd2lkdGg6MTAwJTsgbWFyZ2luLXRvcDo2cHg7IH0KLmZi"
    "LWNoaXAgeyBmb250LXNpemU6MTFweDsgcGFkZGluZzozcHggOXB4OyBib3JkZXItcmFkaXVzOjEy"
    "cHg7IGJvcmRlcjoxcHggc29saWQgdmFyKC0tYm9yZGVyKTsgYmFja2dyb3VuZDpyZ2JhKDI1NSwy"
    "NTUsMjU1LDAuMDQpOyBjb2xvcjp2YXIoLS10ZXh0KTsgY3Vyc29yOnBvaW50ZXI7IH0KLmZiLWNo"
    "aXA6aG92ZXIgeyBib3JkZXItY29sb3I6IHZhcigtLWFjY2VudDIpOyB9Ci5mYi1vdGhlciB7IGZv"
    "bnQtc2l6ZToxMXB4OyBwYWRkaW5nOjRweCA5cHg7IGJvcmRlci1yYWRpdXM6OHB4OyBib3JkZXI6"
    "MXB4IHNvbGlkIHZhcigtLWJvcmRlcjIpOyBiYWNrZ3JvdW5kOnJnYmEoMjU1LDI1NSwyNTUsMC4w"
    "NCk7IGNvbG9yOnZhcigtLXRleHQpOyBvdXRsaW5lOm5vbmU7IG1pbi13aWR0aDoxNjBweDsgfQo8"
    "L3N0eWxlPgo8L2hlYWQ+Cjxib2R5PgoKPGRpdiBjbGFzcz0ic2lkZWJhciI+CiAgPGRpdiBjbGFz"
    "cz0ic2lkZWJhci1sb2dvIj4KICAgIDxkaXYgY2xhc3M9Im5hbWUiPlRyZW50cmFkYXI8L2Rpdj4K"
    "ICAgIDxkaXYgY2xhc3M9InRhZ2xpbmUiPkN1bHR1cmFsIHNpZ25hbCBpbnRlbGxpZ2VuY2U8L2Rp"
    "dj4KICA8L2Rpdj4KICA8ZGl2IGNsYXNzPSJzaWRlYmFyLXNlY3Rpb24iPgogICAgPGRpdiBjbGFz"
    "cz0ic2lkZWJhci1zZWN0aW9uLWxhYmVsIj5WaWV3czwvZGl2PgogICAgPGRpdiBjbGFzcz0ibmF2"
    "LWl0ZW0gYWN0aXZlIiBpZD0ibmF2LWQiIG9uY2xpY2s9InN3aXRjaFZpZXcoJ2Rhc2hib2FyZCcp"
    "Ij4KICAgICAgPHNwYW4gY2xhc3M9Im5hdi1kb3QiPjwvc3Bhbj4gRGFzaGJvYXJkCiAgICA8L2Rp"
    "dj4KICAgIDxkaXYgY2xhc3M9Im5hdi1pdGVtIiBpZD0ibmF2LWEiIG9uY2xpY2s9InN3aXRjaFZp"
    "ZXcoJ2FyY2hpdmUnKSI+CiAgICAgIDxzcGFuIGNsYXNzPSJuYXYtZG90Ij48L3NwYW4+IEFyY2hp"
    "dmUKICAgIDwvZGl2PgogIDwvZGl2PgogIDxkaXYgY2xhc3M9InNpZGViYXItc291cmNlcyI+CiAg"
    "ICA8ZGl2IGNsYXNzPSJzaWRlYmFyLXNvdXJjZXMtbGFiZWwiPkFjdGl2ZSBzb3VyY2VzPC9kaXY+"
    "CiAgICA8ZGl2IGlkPSJzcmMtcGlsbHMiPjwvZGl2PgogIDwvZGl2Pgo8L2Rpdj4KCjxkaXYgY2xh"
    "c3M9Im1haW4iPgogIDxkaXYgY2xhc3M9InRvcGJhciI+CiAgICA8ZGl2IGNsYXNzPSJ0b3BiYXIt"
    "dGl0bGUiIGlkPSJwYWdlLXRpdGxlIj5EYXNoYm9hcmQ8L2Rpdj4KICAgIDxkaXYgY2xhc3M9InRv"
    "cGJhci1yaWdodCIgaWQ9InNjYW4tY29udHJvbHMiPgogICAgICA8c2VsZWN0IGNsYXNzPSJzZWwi"
    "IGlkPSJyZWdpb24tc2VsIiBvbmNoYW5nZT0ib25NYXJrZXRDaGFuZ2UoKSI+PC9zZWxlY3Q+CiAg"
    "ICAgIDxzZWxlY3QgY2xhc3M9InNlbCIgaWQ9Imxhbmctc2VsIiB0aXRsZT0iT3V0cHV0IGxhbmd1"
    "YWdlIj4KICAgICAgICA8b3B0aW9uIHZhbHVlPSJlbiI+T3V0cHV0OiBFbmdsaXNoPC9vcHRpb24+"
    "CiAgICAgICAgPG9wdGlvbiB2YWx1ZT0ibG9jYWwiPk91dHB1dDogbG9jYWwgbGFuZ3VhZ2U8L29w"
    "dGlvbj4KICAgICAgPC9zZWxlY3Q+CiAgICAgIDxzZWxlY3QgY2xhc3M9InNlbCIgaWQ9Imhvcml6"
    "b24tc2VsIj4KICAgICAgICA8b3B0aW9uIHZhbHVlPSJlbWVyZ2luZyI+RW1lcmdpbmc8L29wdGlv"
    "bj4KICAgICAgICA8b3B0aW9uIHZhbHVlPSJyaXNpbmciPlJpc2luZzwvb3B0aW9uPgogICAgICAg"
    "IDxvcHRpb24gdmFsdWU9ImFsbCI+QWxsIHNpZ25hbHM8L29wdGlvbj4KICAgICAgPC9zZWxlY3Q+"
    "CiAgICAgIDxidXR0b24gY2xhc3M9InNjYW4tYnRuIiBpZD0iZ2VuLXRvcCIgb25jbGljaz0iZ2Vu"
    "ZXJhdGVGb3JtYXRzKCkiIGRpc2FibGVkIHN0eWxlPSJiYWNrZ3JvdW5kOnJnYmEoMTYsMTg1LDEy"
    "OSwwLjE1KTtjb2xvcjp2YXIoLS1ncmVlbik7Ym9yZGVyOjFweCBzb2xpZCByZ2JhKDE2LDE4NSwx"
    "MjksMC40KTtvcGFjaXR5Oi41Ij5HZW5lcmF0ZSBmb3JtYXQgaWRlYXMgKDApPC9idXR0b24+CiAg"
    "ICAgIDxidXR0b24gY2xhc3M9InNjYW4tYnRuIiBpZD0ic2Nhbi1idG4iIG9uY2xpY2s9InJ1blNj"
    "YW4oKSI+U2NhbiBub3c8L2J1dHRvbj4KICAgIDwvZGl2PgogIDwvZGl2PgoKICA8ZGl2IGNsYXNz"
    "PSJjb250ZW50Ij4KICAgIDxkaXYgaWQ9InZpZXctZGFzaGJvYXJkIj4KICAgICAgPGRpdiBjbGFz"
    "cz0ic3RhdHVzLWJhciI+CiAgICAgICAgPGRpdiBjbGFzcz0ic3RhdHVzLWRvdCIgaWQ9InN0YXR1"
    "cy1kb3QiPjwvZGl2PgogICAgICAgIDxzcGFuIGlkPSJzdGF0dXMtdGV4dCI+UmVhZHkgdG8gc2Nh"
    "bjwvc3Bhbj4KICAgICAgICA8c3BhbiBpZD0iaGVhZGxpbmUtY291bnQiIHN0eWxlPSJjb2xvcjpy"
    "Z2JhKDI1NSwyNTUsMjU1LDAuMikiPjwvc3Bhbj4KICAgICAgPC9kaXY+CiAgICAgIDxkaXYgY2xh"
    "c3M9InByb2dyZXNzLWJhciI+PGRpdiBjbGFzcz0icHJvZ3Jlc3MtZmlsbCIgaWQ9InByb2dyZXNz"
    "LWZpbGwiPjwvZGl2PjwvZGl2PgogICAgICA8ZGl2IGlkPSJlcnItYm94Ij48L2Rpdj4KCiAgICAg"
    "IDxkaXYgY2xhc3M9ImdyaWQtMyI+CiAgICAgICAgPGRpdj4KICAgICAgICAgIDxkaXYgY2xhc3M9"
    "ImNhcmQiPgogICAgICAgICAgICA8ZGl2IGNsYXNzPSJjYXJkLWhlYWRlciIgc3R5bGU9InBhZGRp"
    "bmctYm90dG9tOjAiPgogICAgICAgICAgICAgIDxkaXYgY2xhc3M9InRhYnMiPgogICAgICAgICAg"
    "ICAgICAgPGJ1dHRvbiBjbGFzcz0idGFiLWJ0biBhY3RpdmUiIGlkPSJ0YWItdCIgb25jbGljaz0i"
    "c3dpdGNoVGFiKCd0cmVuZHMnKSI+Q3VsdHVyYWwgdHJlbmRzPC9idXR0b24+CiAgICAgICAgICAg"
    "ICAgICA8YnV0dG9uIGNsYXNzPSJ0YWItYnRuIiBpZD0idGFiLWYiIG9uY2xpY2s9InN3aXRjaFRh"
    "YignZm9ybWF0cycpIj5Gb3JtYXQgaWRlYXM8L2J1dHRvbj4KICAgICAgICAgICAgICA8L2Rpdj4K"
    "ICAgICAgICAgICAgPC9kaXY+CiAgICAgICAgICAgIDxkaXYgY2xhc3M9ImNhcmQtYm9keSI+CiAg"
    "ICAgICAgICAgICAgPGRpdiBpZD0icGFuZS10cmVuZHMiPjxkaXYgaWQ9InRyZW5kcy1saXN0Ij48"
    "ZGl2IGNsYXNzPSJlbXB0eSI+UHJlc3MgIlNjYW4gbm93IiB0byBkZXRlY3QgdHJlbmRzLjwvZGl2"
    "PjwvZGl2PjwvZGl2PgogICAgICAgICAgICAgIDxkaXYgaWQ9InBhbmUtZm9ybWF0cyIgc3R5bGU9"
    "ImRpc3BsYXk6bm9uZSI+CiAgICAgICAgICAgICAgICA8ZGl2IGlkPSJmb3JtYXRzLWxpc3QiPjxk"
    "aXYgY2xhc3M9ImVtcHR5Ij5TYXZlIHRyZW5kcywgdGhlbiBnZW5lcmF0ZSBmb3JtYXQgaWRlYXMu"
    "PC9kaXY+PC9kaXY+CiAgICAgICAgICAgICAgPC9kaXY+CiAgICAgICAgICAgIDwvZGl2PgogICAg"
    "ICAgICAgPC9kaXY+CiAgICAgICAgPC9kaXY+CgogICAgICAgIDxkaXY+CiAgICAgICAgICA8ZGl2"
    "IGNsYXNzPSJjYXJkIj4KICAgICAgICAgICAgPGRpdiBjbGFzcz0iY2FyZC1oZWFkZXIiPjxkaXYg"
    "Y2xhc3M9ImNhcmQtdGl0bGUiIGlkPSJyYWRhci10aXRsZSI+UmVzZWFyY2ggcmFkYXIgJm1kYXNo"
    "OyBuZXcgc3R1ZGllczwvZGl2PjxidXR0b24gY2xhc3M9InNjYW4tYnRuIiBzdHlsZT0icGFkZGlu"
    "Zzo0cHggMTBweDtmb250LXNpemU6MTFweCIgb25jbGljaz0ibG9hZFJhZGFyKHRydWUpIj5TY2Fu"
    "IHN0dWRpZXM8L2J1dHRvbj48L2Rpdj4KICAgICAgICAgICAgPGRpdiBjbGFzcz0iY2FyZC1ib2R5"
    "Ij48ZGl2IGlkPSJyZXNlYXJjaC1mZWVkIj48ZGl2IGNsYXNzPSJlbXB0eSI+UmVzZWFyY2ggbG9h"
    "ZHMgd2hlbiB5b3Ugc2Nhbi48L2Rpdj48L2Rpdj48L2Rpdj4KICAgICAgICAgIDwvZGl2PgogICAg"
    "ICAgIDwvZGl2PgoKICAgICAgICA8ZGl2PgogICAgICAgICAgPGRpdiBjbGFzcz0iY2FyZCIgc3R5"
    "bGU9Im1hcmdpbi1ib3R0b206MTZweCI+CiAgICAgICAgICAgIDxkaXYgY2xhc3M9ImNhcmQtaGVh"
    "ZGVyIj48ZGl2IGNsYXNzPSJjYXJkLXRpdGxlIj5TYXZlZCB0cmVuZHM8L2Rpdj48L2Rpdj4KICAg"
    "ICAgICAgICAgPGRpdiBjbGFzcz0iY2FyZC1ib2R5Ij4KICAgICAgICAgICAgICA8ZGl2IGlkPSJz"
    "YXZlZC1saXN0IiBzdHlsZT0ibWF4LWhlaWdodDozNHZoO292ZXJmbG93LXk6YXV0byI+PGRpdiBj"
    "bGFzcz0iZW1wdHkiPk5vIHNhdmVkIHRyZW5kcyB5ZXQuPC9kaXY+PC9kaXY+CiAgICAgICAgICAg"
    "ICAgPGRpdiBpZD0iZ2VuLXJvdyIgc3R5bGU9ImRpc3BsYXk6bm9uZSI+PGJ1dHRvbiBjbGFzcz0i"
    "Z2VuLWJ0biIgb25jbGljaz0iZ2VuZXJhdGVGb3JtYXRzKCkiPkdlbmVyYXRlIGZvcm1hdCBpZGVh"
    "cyAmcmFycjs8L2J1dHRvbj48L2Rpdj4KICAgICAgICAgICAgPC9kaXY+CiAgICAgICAgICA8L2Rp"
    "dj4KICAgICAgICAgIDxkaXYgY2xhc3M9ImNhcmQiPgogICAgICAgICAgICA8ZGl2IGNsYXNzPSJj"
    "YXJkLWhlYWRlciI+PGRpdiBjbGFzcz0iY2FyZC10aXRsZSI+TGl2ZSBoZWFkbGluZXM8L2Rpdj48"
    "L2Rpdj4KICAgICAgICAgICAgPGRpdiBjbGFzcz0iY2FyZC1ib2R5Ij48ZGl2IGlkPSJzaWduYWwt"
    "ZmVlZCI+PGRpdiBjbGFzcz0iZW1wdHkiPkhlYWRsaW5lcyBhcHBlYXIgYWZ0ZXIgc2Nhbm5pbmcu"
    "PC9kaXY+PC9kaXY+PC9kaXY+CiAgICAgICAgICA8L2Rpdj4KICAgICAgICA8L2Rpdj4KICAgICAg"
    "PC9kaXY+CgogICAgPC9kaXY+CgogICAgPGRpdiBpZD0idmlldy1hcmNoaXZlIiBzdHlsZT0iZGlz"
    "cGxheTpub25lIj4KICAgICAgPGRpdiBpZD0iYXJjaGl2ZS1lcnIiPjwvZGl2PgogICAgICA8ZGl2"
    "IGNsYXNzPSJjYXJkIiBzdHlsZT0ibWFyZ2luLWJvdHRvbToxNnB4Ij4KICAgICAgICA8ZGl2IGNs"
    "YXNzPSJjYXJkLWhlYWRlciI+PGRpdiBjbGFzcz0iY2FyZC10aXRsZSI+VHJlbmQgYXJjaGl2ZTwv"
    "ZGl2PjxkaXYgaWQ9ImFyY2gtdG90YWwiIHN0eWxlPSJmb250LXNpemU6MTFweDtjb2xvcjp2YXIo"
    "LS1tdXRlZCkiPjwvZGl2PjwvZGl2PgogICAgICAgIDxkaXYgY2xhc3M9ImNhcmQtYm9keSIgc3R5"
    "bGU9InBhZGRpbmc6MTRweCAxNnB4Ij4KICAgICAgICAgIDxkaXYgc3R5bGU9ImRpc3BsYXk6Zmxl"
    "eDtnYXA6MTBweDthbGlnbi1pdGVtczpjZW50ZXI7ZmxleC13cmFwOndyYXAiPgogICAgICAgICAg"
    "ICA8aW5wdXQgaWQ9ImFyY2gtcSIgdHlwZT0idGV4dCIgcGxhY2Vob2xkZXI9IlNlYXJjaCB3b3Jk"
    "cywgb3IgZGVzY3JpYmUgYSBjb25jZXB0IGZvciBzbWFydCBzZWFyY2guLi4iCiAgICAgICAgICAg"
    "ICAgc3R5bGU9ImZsZXg6MTttaW4td2lkdGg6MjIwcHg7Zm9udC1zaXplOjEzcHg7cGFkZGluZzo5"
    "cHggMTRweDtib3JkZXItcmFkaXVzOjhweDtib3JkZXI6MXB4IHNvbGlkIHZhcigtLWJvcmRlcjIp"
    "O2JhY2tncm91bmQ6cmdiYSgyNTUsMjU1LDI1NSwwLjA0KTtjb2xvcjp2YXIoLS10ZXh0KTtvdXRs"
    "aW5lOm5vbmUiCiAgICAgICAgICAgICAgb25pbnB1dD0iYXJjaERlYm91bmNlKCkiIG9ua2V5ZG93"
    "bj0iaWYoZXZlbnQua2V5PT09J0VudGVyJylhcmNoU21hcnQoKSIgLz4KICAgICAgICAgICAgPGJ1"
    "dHRvbiBjbGFzcz0ic2Nhbi1idG4iIG9uY2xpY2s9ImFyY2hTbWFydCgpIj5TbWFydCBzZWFyY2g8"
    "L2J1dHRvbj4KICAgICAgICAgICAgPGJ1dHRvbiBjbGFzcz0ic2Nhbi1idG4iIHN0eWxlPSJiYWNr"
    "Z3JvdW5kOnJnYmEoMjU1LDI1NSwyNTUsMC4wOCkiIG9uY2xpY2s9ImFyY2hJbnNwaXJlKCkiPklu"
    "c3BpcmUgbWU8L2J1dHRvbj4KICAgICAgICAgIDwvZGl2PgogICAgICAgICAgPGRpdiBzdHlsZT0i"
    "ZGlzcGxheTpmbGV4O2dhcDo4cHg7ZmxleC13cmFwOndyYXA7bWFyZ2luLXRvcDoxMnB4Ij4KICAg"
    "ICAgICAgICAgPHNlbGVjdCBjbGFzcz0ic2VsIiBpZD0iYXJjaC1tYXJrZXQiIG9uY2hhbmdlPSJh"
    "cmNoTG9hZCh0cnVlKSI+PC9zZWxlY3Q+CiAgICAgICAgICAgIDxzZWxlY3QgY2xhc3M9InNlbCIg"
    "aWQ9ImFyY2gtbW9tZW50dW0iIG9uY2hhbmdlPSJhcmNoTG9hZCh0cnVlKSI+CiAgICAgICAgICAg"
    "ICAgPG9wdGlvbiB2YWx1ZT0iIj5BbGwgbW9tZW50dW08L29wdGlvbj48b3B0aW9uIHZhbHVlPSJl"
    "bWVyZ2luZyI+RW1lcmdpbmc8L29wdGlvbj48b3B0aW9uIHZhbHVlPSJyaXNpbmciPlJpc2luZzwv"
    "b3B0aW9uPjxvcHRpb24gdmFsdWU9ImVzdGFibGlzaGVkIj5Fc3RhYmxpc2hlZDwvb3B0aW9uPjxv"
    "cHRpb24gdmFsdWU9InNoaWZ0aW5nIj5TaGlmdGluZzwvb3B0aW9uPgogICAgICAgICAgICA8L3Nl"
    "bGVjdD4KICAgICAgICAgICAgPHNlbGVjdCBjbGFzcz0ic2VsIiBpZD0iYXJjaC10YWciIG9uY2hh"
    "bmdlPSJhcmNoTG9hZCh0cnVlKSI+PG9wdGlvbiB2YWx1ZT0iIj5BbGwgdGFnczwvb3B0aW9uPjwv"
    "c2VsZWN0PgogICAgICAgICAgICA8c2VsZWN0IGNsYXNzPSJzZWwiIGlkPSJhcmNoLXNvcnQiIG9u"
    "Y2hhbmdlPSJhcmNoTG9hZCh0cnVlKSI+PG9wdGlvbiB2YWx1ZT0ibmV3Ij5OZXdlc3QgZmlyc3Q8"
    "L29wdGlvbj48b3B0aW9uIHZhbHVlPSJvbGQiPk9sZGVzdCBmaXJzdDwvb3B0aW9uPjxvcHRpb24g"
    "dmFsdWU9InJhbmRvbSI+U2h1ZmZsZTwvb3B0aW9uPjwvc2VsZWN0PgogICAgICAgICAgPC9kaXY+"
    "CiAgICAgICAgPC9kaXY+CiAgICAgIDwvZGl2PgogICAgICA8ZGl2IGlkPSJhcmNoLWxpc3QiPjxk"
    "aXYgY2xhc3M9ImVtcHR5Ij5Mb2FkaW5nLi4uPC9kaXY+PC9kaXY+CiAgICAgIDxkaXYgaWQ9ImFy"
    "Y2gtbW9yZSIgc3R5bGU9InRleHQtYWxpZ246Y2VudGVyO21hcmdpbjoxNHB4IDAiPjwvZGl2Pgog"
    "ICAgPC9kaXY+CiAgPC9kaXY+CjwvZGl2PgoKPHNjcmlwdD4KdmFyIHNhdmVkID0gW107CnZhciB0"
    "cmVuZHMgPSBbXTsKCmZ1bmN0aW9uIHN3aXRjaFZpZXcodikgewogIGRvY3VtZW50LmdldEVsZW1l"
    "bnRCeUlkKCd2aWV3LWRhc2hib2FyZCcpLnN0eWxlLmRpc3BsYXkgPSB2ID09PSAnZGFzaGJvYXJk"
    "JyA/ICcnIDogJ25vbmUnOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCd2aWV3LWFyY2hpdmUn"
    "KS5zdHlsZS5kaXNwbGF5ID0gdiA9PT0gJ2FyY2hpdmUnID8gJycgOiAnbm9uZSc7CiAgZG9jdW1l"
    "bnQuZ2V0RWxlbWVudEJ5SWQoJ3NjYW4tY29udHJvbHMnKS5zdHlsZS5kaXNwbGF5ID0gdiA9PT0g"
    "J2Rhc2hib2FyZCcgPyAnJyA6ICdub25lJzsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnbmF2"
    "LWQnKS5jbGFzc05hbWUgPSAnbmF2LWl0ZW0nICsgKHYgPT09ICdkYXNoYm9hcmQnID8gJyBhY3Rp"
    "dmUnIDogJycpOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCduYXYtYScpLmNsYXNzTmFtZSA9"
    "ICduYXYtaXRlbScgKyAodiA9PT0gJ2FyY2hpdmUnID8gJyBhY3RpdmUnIDogJycpOwogIGRvY3Vt"
    "ZW50LmdldEVsZW1lbnRCeUlkKCdwYWdlLXRpdGxlJykudGV4dENvbnRlbnQgPSB2ID09PSAnZGFz"
    "aGJvYXJkJyA/ICdEYXNoYm9hcmQnIDogJ0FyY2hpdmUnOwogIGlmICh2ID09PSAnYXJjaGl2ZScp"
    "IGxvYWRBcmNoaXZlKCk7Cn0KCmZ1bmN0aW9uIHN3aXRjaFRhYih0KSB7CiAgZG9jdW1lbnQuZ2V0"
    "RWxlbWVudEJ5SWQoJ3BhbmUtdHJlbmRzJykuc3R5bGUuZGlzcGxheSA9IHQgPT09ICd0cmVuZHMn"
    "ID8gJycgOiAnbm9uZSc7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3BhbmUtZm9ybWF0cycp"
    "LnN0eWxlLmRpc3BsYXkgPSB0ID09PSAnZm9ybWF0cycgPyAnJyA6ICdub25lJzsKICBkb2N1bWVu"
    "dC5nZXRFbGVtZW50QnlJZCgndGFiLXQnKS5jbGFzc05hbWUgPSAndGFiLWJ0bicgKyAodCA9PT0g"
    "J3RyZW5kcycgPyAnIGFjdGl2ZScgOiAnJyk7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3Rh"
    "Yi1mJykuY2xhc3NOYW1lID0gJ3RhYi1idG4nICsgKHQgPT09ICdmb3JtYXRzJyA/ICcgYWN0aXZl"
    "JyA6ICcnKTsKfQoKZnVuY3Rpb24gc2hvd0Vycihtc2cpIHsgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5"
    "SWQoJ2Vyci1ib3gnKS5pbm5lckhUTUwgPSAnPGRpdiBjbGFzcz0iZXJyYm94Ij48c3Ryb25nPkVy"
    "cm9yOjwvc3Ryb25nPiAnICsgbXNnICsgJzwvZGl2Pic7IH0KZnVuY3Rpb24gY2xlYXJFcnIoKSB7"
    "IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdlcnItYm94JykuaW5uZXJIVE1MID0gJyc7IH0KZnVu"
    "Y3Rpb24gc2V0UHJvZ3Jlc3MocCkgeyBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgncHJvZ3Jlc3Mt"
    "ZmlsbCcpLnN0eWxlLndpZHRoID0gcCArICclJzsgfQpmdW5jdGlvbiBzZXRTY2FubmluZyhvbikg"
    "eyBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnc3RhdHVzLWRvdCcpLmNsYXNzTmFtZSA9ICdzdGF0"
    "dXMtZG90JyArIChvbiA/ICcgc2Nhbm5pbmcnIDogJycpOyB9CgpmdW5jdGlvbiBydW5TY2FuKCkg"
    "ewogIGNsZWFyRXJyKCk7CiAgdmFyIGJ0biA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdzY2Fu"
    "LWJ0bicpOwogIGJ0bi5kaXNhYmxlZCA9IHRydWU7IGJ0bi50ZXh0Q29udGVudCA9ICdTY2Fubmlu"
    "Zy4uLic7CiAgc2V0UHJvZ3Jlc3MoMTApOyBzZXRTY2FubmluZyh0cnVlKTsKICBkb2N1bWVudC5n"
    "ZXRFbGVtZW50QnlJZCgnc3RhdHVzLXRleHQnKS5pbm5lckhUTUwgPSAnPHNwYW4gY2xhc3M9Imxv"
    "YWRlciI+PC9zcGFuPkZldGNoaW5nIGxpdmUgaGVhZGxpbmVzLi4uJzsKICBkb2N1bWVudC5nZXRF"
    "bGVtZW50QnlJZCgnaGVhZGxpbmUtY291bnQnKS50ZXh0Q29udGVudCA9ICcnOwogIGRvY3VtZW50"
    "LmdldEVsZW1lbnRCeUlkKCd0cmVuZHMtbGlzdCcpLmlubmVySFRNTCA9ICc8ZGl2IGNsYXNzPSJl"
    "bXB0eSI+PHNwYW4gY2xhc3M9ImxvYWRlciI+PC9zcGFuPkZldGNoaW5nIGhlYWRsaW5lcy4uLjwv"
    "ZGl2Pic7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3NpZ25hbC1mZWVkJykuaW5uZXJIVE1M"
    "ID0gJzxkaXYgY2xhc3M9ImVtcHR5Ij48c3BhbiBjbGFzcz0ibG9hZGVyIj48L3NwYW4+TG9hZGlu"
    "Zy4uLjwvZGl2Pic7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3Jlc2VhcmNoLWZlZWQnKS5p"
    "bm5lckhUTUwgPSAnPGRpdiBjbGFzcz0iZW1wdHkiPjxzcGFuIGNsYXNzPSJsb2FkZXIiPjwvc3Bh"
    "bj5Mb2FkaW5nIHJlc2VhcmNoLi4uPC9kaXY+JzsKCiAgdmFyIHJlZ2lvbiA9IGRvY3VtZW50Lmdl"
    "dEVsZW1lbnRCeUlkKCdyZWdpb24tc2VsJykudmFsdWU7CiAgdmFyIGhvcml6b24gPSBkb2N1bWVu"
    "dC5nZXRFbGVtZW50QnlJZCgnaG9yaXpvbi1zZWwnKS52YWx1ZTsKCiAgZmV0Y2goJy9zY3JhcGUn"
    "LCB7IG1ldGhvZDogJ1BPU1QnLCBoZWFkZXJzOiB7ICdDb250ZW50LVR5cGUnOiAnYXBwbGljYXRp"
    "b24vanNvbicgfSwgYm9keTogSlNPTi5zdHJpbmdpZnkoeyBtYXJrZXQ6IHJlZ2lvbiB9KSB9KQog"
    "IC50aGVuKGZ1bmN0aW9uKHIpIHsgcmV0dXJuIHIuanNvbigpOyB9KQogIC50aGVuKGZ1bmN0aW9u"
    "KGQpIHsKICAgIHZhciBoZWFkbGluZXMgPSBkLml0ZW1zIHx8IFtdOwogICAgaWYgKGQuc291cmNl"
    "cykgeyB2YXIgZGVhZCA9IE9iamVjdC5rZXlzKGQuc291cmNlcykuZmlsdGVyKGZ1bmN0aW9uKGsp"
    "IHsgcmV0dXJuIGQuc291cmNlc1trXSA9PT0gMCB8fCB0eXBlb2YgZC5zb3VyY2VzW2tdID09PSAn"
    "c3RyaW5nJzsgfSk7IGlmIChkZWFkLmxlbmd0aCkgY29uc29sZS53YXJuKCdTb3VyY2VzIHdpdGgg"
    "bm8gaXRlbXM6JywgZGVhZC5qb2luKCcsICcpKTsgfQogICAgc2V0UHJvZ3Jlc3MoNDApOwogICAg"
    "aWYgKGQuZXJyb3IpIHsKICAgICAgc2hvd0luZm8oJ1NjcmFwZXIgbm90ZTogJyArIGQuZXJyb3Ig"
    "KyAnIOKAlCBzeW50aGVzaXppbmcgdHJlbmRzIGZyb20gQUkga25vd2xlZGdlIGluc3RlYWQuJyk7"
    "CiAgICB9CiAgICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnaGVhZGxpbmUtY291bnQnKS50ZXh0"
    "Q29udGVudCA9IGhlYWRsaW5lcy5sZW5ndGggKyAnIGhlYWRsaW5lcyc7CiAgICByZW5kZXJIZWFk"
    "bGluZXMoaGVhZGxpbmVzKTsKICAgIGxvYWRSZXNlYXJjaCgpOwogICAgcmV0dXJuIHN5bnRoZXNp"
    "emVUcmVuZHMoaGVhZGxpbmVzLCByZWdpb24sIGhvcml6b24pOwogIH0pCiAgLnRoZW4oZnVuY3Rp"
    "b24oKSB7IGJ0bi5kaXNhYmxlZCA9IGZhbHNlOyBidG4udGV4dENvbnRlbnQgPSAnU2NhbiBub3cn"
    "OyBzZXRTY2FubmluZyhmYWxzZSk7IH0pCiAgLmNhdGNoKGZ1bmN0aW9uKGUpIHsKICAgIHNob3dF"
    "cnIoJ1NjYW4gZmFpbGVkOiAnICsgZS5tZXNzYWdlKTsKICAgIGRvY3VtZW50LmdldEVsZW1lbnRC"
    "eUlkKCdzdGF0dXMtdGV4dCcpLnRleHRDb250ZW50ID0gJ1NjYW4gZmFpbGVkLic7CiAgICBkb2N1"
    "bWVudC5nZXRFbGVtZW50QnlJZCgndHJlbmRzLWxpc3QnKS5pbm5lckhUTUwgPSAnPGRpdiBjbGFz"
    "cz0iZW1wdHkiPlNlZSBlcnJvciBhYm92ZS48L2Rpdj4nOwogICAgc2V0UHJvZ3Jlc3MoMCk7IHNl"
    "dFNjYW5uaW5nKGZhbHNlKTsKICAgIGJ0bi5kaXNhYmxlZCA9IGZhbHNlOyBidG4udGV4dENvbnRl"
    "bnQgPSAnU2NhbiBub3cnOwogIH0pOwp9Cgp2YXIgTUFSS0VUUyA9IHsKICBOTDogeyBuYW1lOiAn"
    "TmV0aGVybGFuZHMnLCBsYW5nOiAnRHV0Y2gnLCBhZGo6ICdEdXRjaCcsIGxvY2FsZTogJ25sLU5M"
    "JywgY2hhbm5lbHM6ICdOUE8xLCBSVEw0LCBTQlM2LCBWaWRlb2xhbmQsIE5ldGZsaXggTkwnLCBz"
    "b3VyY2VzOiBbJ05VLm5sJywnQUQubmwnLCdWb2xrc2tyYW50JywnUGFyb29sJywnVHJvdXcnLCdM"
    "aWJlbGxlJywnTGluZGEubmwnLCdSVEwnLCdOT1MnLCdHb29nbGUgTmV3cyBOTCcsJ0dvb2dsZSBU"
    "cmVuZHMgTkwnXSB9LAogIE5POiB7IG5hbWU6ICdOb3J3YXknLCBsYW5nOiAnTm9yd2VnaWFuJywg"
    "YWRqOiAnTm9yd2VnaWFuJywgbG9jYWxlOiAnbmItTk8nLCBjaGFubmVsczogJ05SSzEsIFRWIDIs"
    "IFRWTm9yZ2UsIERpc2NvdmVyeSsgTm9yd2F5LCBOZXRmbGl4IE5PJywgc291cmNlczogWydOUksn"
    "LCdWRycsJ0RhZ2JsYWRldCcsJ0dvb2dsZSBOZXdzIE5PJywnR29vZ2xlIFRyZW5kcyBOTyddIH0s"
    "CiAgU0U6IHsgbmFtZTogJ1N3ZWRlbicsIGxhbmc6ICdTd2VkaXNoJywgYWRqOiAnU3dlZGlzaCcs"
    "IGxvY2FsZTogJ3N2LVNFJywgY2hhbm5lbHM6ICdTVlQxLCBUVjQsIEthbmFsIDUsIFZpYXBsYXks"
    "IE5ldGZsaXggU0UnLCBzb3VyY2VzOiBbJ1NWVCBOeWhldGVyJywnQWZ0b25ibGFkZXQnLCdFeHBy"
    "ZXNzZW4nLCdETicsJ0dvb2dsZSBOZXdzIFNFJywnR29vZ2xlIFRyZW5kcyBTRSddIH0sCiAgREs6"
    "IHsgbmFtZTogJ0Rlbm1hcmsnLCBsYW5nOiAnRGFuaXNoJywgYWRqOiAnRGFuaXNoJywgbG9jYWxl"
    "OiAnZGEtREsnLCBjaGFubmVsczogJ0RSMSwgVFYgMiwgS2FuYWwgNSwgRGlzY292ZXJ5KyBEZW5t"
    "YXJrLCBOZXRmbGl4IERLJywgc291cmNlczogWydEUiBOeWhlZGVyJywnUG9saXRpa2VuJywnQlQn"
    "LCdHb29nbGUgTmV3cyBESycsJ0dvb2dsZSBUcmVuZHMgREsnXSB9LAogIEZJOiB7IG5hbWU6ICdG"
    "aW5sYW5kJywgbGFuZzogJ0Zpbm5pc2gnLCBhZGo6ICdGaW5uaXNoJywgbG9jYWxlOiAnZmktRkkn"
    "LCBjaGFubmVsczogJ1lsZSBUVjEsIE1UVjMsIE5lbG9uZW4sIFJ1dXR1LCBOZXRmbGl4IEZJJywg"
    "c291cmNlczogWydZbGUgVXV0aXNldCcsJ0hlbHNpbmdpbiBTYW5vbWF0JywnSWx0YS1TYW5vbWF0"
    "JywnSWx0YWxlaHRpJywnR29vZ2xlIE5ld3MgRkknLCdHb29nbGUgVHJlbmRzIEZJJ10gfSwKICBQ"
    "TDogeyBuYW1lOiAnUG9sYW5kJywgbGFuZzogJ1BvbGlzaCcsIGFkajogJ1BvbGlzaCcsIGxvY2Fs"
    "ZTogJ3BsLVBMJywgY2hhbm5lbHM6ICdUVk4sIFBvbHNhdCwgVFZQMSwgUGxheWVyLCBOZXRmbGl4"
    "IFBMJywgc291cmNlczogWydPbmV0JywnV1AnLCdJbnRlcmlhJywnVFZOMjQnLCdHb29nbGUgTmV3"
    "cyBQTCcsJ0dvb2dsZSBUcmVuZHMgUEwnXSB9LAogIEJFOiB7IG5hbWU6ICdCZWxnaXVtJywgbGFu"
    "ZzogJ0R1dGNoIGFuZCBGcmVuY2gnLCBhZGo6ICdCZWxnaWFuIChGbGVtaXNoIGFuZCBXYWxsb29u"
    "KScsIGxvY2FsZTogJ25sLUJFJywgY2hhbm5lbHM6ICdWUlQsIFZUTSwgUGxheTQsIFJUQkYsIFJU"
    "TC1UVkksIFN0cmVhbXosIE5ldGZsaXggQkUnLCBzb3VyY2VzOiBbJ1ZSVCBOV1MnLCdITE4nLCdS"
    "VEJGJywnTGUgU29pcicsJ0dvb2dsZSBOZXdzIE5MLUJFJywnR29vZ2xlIE5ld3MgRlItQkUnLCdH"
    "b29nbGUgVHJlbmRzIEJFJ10gfQp9Owp2YXIgY3VycmVudE1hcmtldCA9ICdOTCc7CmZ1bmN0aW9u"
    "IGluaXRNYXJrZXRzKCkgewogIHZhciBzZWwgPSBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgncmVn"
    "aW9uLXNlbCcpOyB2YXIgaHRtbCA9ICcnOwogIE9iamVjdC5rZXlzKE1BUktFVFMpLmZvckVhY2go"
    "ZnVuY3Rpb24oaykgeyBodG1sICs9ICc8b3B0aW9uIHZhbHVlPSInICsgayArICciPicgKyBNQVJL"
    "RVRTW2tdLm5hbWUgKyAnPC9vcHRpb24+JzsgfSk7CiAgc2VsLmlubmVySFRNTCA9IGh0bWw7CiAg"
    "dHJ5IHsgdmFyIG0gPSBsb2NhbFN0b3JhZ2UuZ2V0SXRlbSgndHJlbnRyYWRhci1tYXJrZXQnKTsg"
    "aWYgKG0gJiYgTUFSS0VUU1ttXSkgc2VsLnZhbHVlID0gbTsgfSBjYXRjaCAoZSkge30KICBvbk1h"
    "cmtldENoYW5nZSgpOwp9CmZ1bmN0aW9uIG9uTWFya2V0Q2hhbmdlKCkgewogIGN1cnJlbnRNYXJr"
    "ZXQgPSBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgncmVnaW9uLXNlbCcpLnZhbHVlOwogIHRyeSB7"
    "IGxvY2FsU3RvcmFnZS5zZXRJdGVtKCd0cmVudHJhZGFyLW1hcmtldCcsIGN1cnJlbnRNYXJrZXQp"
    "OyB9IGNhdGNoIChlKSB7fQogIHZhciBodG1sID0gJyc7CiAgTUFSS0VUU1tjdXJyZW50TWFya2V0"
    "XS5zb3VyY2VzLmZvckVhY2goZnVuY3Rpb24ocykgeyBodG1sICs9ICc8c3BhbiBjbGFzcz0ic3Jj"
    "LXBpbGwgb24iPicgKyBzICsgJzwvc3Bhbj4nOyB9KTsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJ"
    "ZCgnc3JjLXBpbGxzJykuaW5uZXJIVE1MID0gaHRtbDsKICBpZiAod2luZG93LnJhZGFyUmVhZHkp"
    "IGxvYWRSYWRhcihmYWxzZSk7Cn0KZnVuY3Rpb24gb3V0TGFuZygpIHsKICB2YXIgbSA9IE1BUktF"
    "VFNbY3VycmVudE1hcmtldF07CiAgcmV0dXJuIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdsYW5n"
    "LXNlbCcpLnZhbHVlID09PSAnbG9jYWwnID8gbS5sYW5nIDogJ0VuZ2xpc2gnOwp9CgpmdW5jdGlv"
    "biBzeW50aGVzaXplVHJlbmRzKGhlYWRsaW5lcywgcmVnaW9uLCBob3Jpem9uKSB7CiAgZG9jdW1l"
    "bnQuZ2V0RWxlbWVudEJ5SWQoJ3N0YXR1cy10ZXh0JykuaW5uZXJIVE1MID0gJzxzcGFuIGNsYXNz"
    "PSJsb2FkZXIiPjwvc3Bhbj5TeW50aGVzaXppbmcgdHJlbmRzLi4uJzsKICBzZXRQcm9ncmVzcyg2"
    "NSk7CiAgdmFyIGhlYWRsaW5lVGV4dCA9IGhlYWRsaW5lcy5sZW5ndGgKICAgID8gaGVhZGxpbmVz"
    "Lm1hcChmdW5jdGlvbihoKSB7IHJldHVybiAnLSBbJyArIGguc291cmNlICsgJ10gJyArIGgudGl0"
    "bGUgKyAnICgnICsgaC51cmwgKyAnKSc7IH0pLmpvaW4oJ1xuJykKICAgIDogJyhObyBsaXZlIGhl"
    "YWRsaW5lcyAtIHVzZSB0cmFpbmluZyBrbm93bGVkZ2UgZm9yICcgKyBNQVJLRVRTW3JlZ2lvbl0u"
    "YWRqICsgJyBjdWx0dXJhbCB0cmVuZHMpJzsKICB2YXIgaG9yaXpvbk1hcCA9IHsgZW1lcmdpbmc6"
    "ICdlbWVyZ2luZyAod2VhayBzaWduYWxzKScsIHJpc2luZzogJ3Jpc2luZyAoZ3Jvd2luZyBtb21l"
    "bnR1bSknLCBhbGw6ICdhbGwgbW9tZW50dW0gc3RhZ2VzJyB9OwogIHZhciBNID0gTUFSS0VUU1ty"
    "ZWdpb25dOwogIHZhciBwcm9tcHQgPSBbCiAgICAnWW91IGFyZSBhIGN1bHR1cmFsIHRyZW5kIGFu"
    "YWx5c3QgZm9yIGFuIHVuc2NyaXB0ZWQgVFYgZm9ybWF0IGRldmVsb3BtZW50IHRlYW0gdGhhdCBk"
    "ZXZlbG9wcyByZWFsaXR5IGFuZCBlbnRlcnRhaW5tZW50IGZvcm1hdHMsIGN1cnJlbnRseSBmb2N1"
    "c2VkIG9uIHRoZSAnICsgTS5hZGogKyAnIG1hcmtldCAoJyArIE0ubmFtZSArICcpLicsCiAgICAn"
    "JywgJ1JlYWwgaGVhZGxpbmVzIGZldGNoZWQgTk9XIGZyb20gJyArIE0ubmFtZSArICcgbmV3cyBz"
    "aXRlcyBhbmQgR29vZ2xlIFRyZW5kcyAoaGVhZGxpbmVzIGFyZSBpbiAnICsgTS5sYW5nICsgJyk6"
    "JywgJycsCiAgICBoZWFkbGluZVRleHQsICcnLAogICAgJ0lkZW50aWZ5ICcgKyAoaG9yaXpvbk1h"
    "cFtob3Jpem9uXSB8fCAnZW1lcmdpbmcnKSArICcgaHVtYW4gYW5kIGN1bHR1cmFsIHRyZW5kcyBm"
    "b3IgJyArIE0uYWRqICsgJyBjb250ZXh0LicsCiAgICAnV3JpdGUgQUxMIG91dHB1dCB0ZXh0IChu"
    "YW1lLCBkZXNjLCBzaWduYWxzLCBmb3JtYXRIaW50KSBpbiAnICsgb3V0TGFuZygpICsgJy4gS2Vl"
    "cCBzb3VyY2VMaW5rcyB0aXRsZXMgZXhhY3RseSBhcyBpbiB0aGUgaGVhZGxpbmUgbGlzdCAob3Jp"
    "Z2luYWwgbGFuZ3VhZ2UpLicsCiAgICAnJywKICAgICdJTVBPUlRBTlQg4oCUIEZvY3VzIGFyZWFz"
    "ICh1c2UgdGhlc2UgYXMgdHJlbmQgZXZpZGVuY2UpOicsCiAgICAnSHVtYW4gY29ubmVjdGlvbiwg"
    "aWRlbnRpdHksIGJlbG9uZ2luZywgbG9uZWxpbmVzcywgcmVsYXRpb25zaGlwcywgbGlmZXN0eWxl"
    "LCB3b3JrIGN1bHR1cmUsIGFnaW5nLCB5b3V0aCwgZmFtaWx5IGR5bmFtaWNzLCB0ZWNobm9sb2d5"
    "XCdzIGVtb3Rpb25hbCBpbXBhY3QsIG1vbmV5IGFuZCBjbGFzcywgaGVhbHRoIGFuZCBib2R5LCBk"
    "YXRpbmcgYW5kIGxvdmUsIGZyaWVuZHNoaXAsIGhvdXNpbmcsIGxlaXN1cmUsIGNyZWF0aXZpdHks"
    "IHNwaXJpdHVhbGl0eSwgZm9vZCBhbmQgY29uc3VtcHRpb24gaGFiaXRzLicsCiAgICAnJywKICAg"
    "ICdJTVBPUlRBTlQg4oCUIFN0cmljdCBleGNsdXNpb25zIChuZXZlciB1c2UgdGhlc2UgYXMgdHJl"
    "bmQgZXZpZGVuY2UsIHNraXAgdGhlc2UgaGVhZGxpbmVzIGVudGlyZWx5KTonLAogICAgJ0hhcmQg"
    "cG9saXRpY2FsIG5ld3MsIGVsZWN0aW9uIHJlc3VsdHMsIGdvdmVybm1lbnQgcG9saWN5IGRlYmF0"
    "ZXMsIHdhciwgYXJtZWQgY29uZmxpY3QsIHRlcnJvcmlzbSwgYXR0YWNrcywgYm9tYmluZ3MsIHNo"
    "b290aW5ncywgbXVyZGVycywgY3JpbWUsIGRpc2FzdGVycywgYWNjaWRlbnRzLCBmbG9vZHMsIGVh"
    "cnRocXVha2VzLCBkZWF0aCB0b2xscywgYWJ1c2UsIHNleHVhbCB2aW9sZW5jZSwgZXh0cmVtZSB2"
    "aW9sZW5jZSwgY291cnQgY2FzZXMsIGxlZ2FsIHByb2NlZWRpbmdzLCBzYW5jdGlvbnMsIGRpcGxv"
    "bWF0aWMgZGlzcHV0ZXMuJywKICAgICcnLAogICAgJ0lmIGEgaGVhZGxpbmUgaXMgYWJvdXQgYW4g"
    "ZXhjbHVkZWQgdG9waWMsIGlnbm9yZSBpdCBjb21wbGV0ZWx5IOKAlCBkbyBub3QgdXNlIGl0IGFz"
    "IGV2aWRlbmNlIGV2ZW4gaW5kaXJlY3RseS4nLAogICAgJ0lmIGEgaHVtYW4gdHJlbmQgKGUuZy4g"
    "YW54aWV0eSwgc29saWRhcml0eSwgZGlzdHJ1c3QpIGlzIHZpc2libGUgQkVISU5EIGEgcG9saXRp"
    "Y2FsIG9yIGNyaW1lIGhlYWRsaW5lLCB5b3UgbWF5IHJlZmVyZW5jZSB0aGUgdW5kZXJseWluZyBo"
    "dW1hbiBwYXR0ZXJuIOKAlCBidXQgbmV2ZXIgdGhlIGV2ZW50IGl0c2VsZi4nLAogICAgJ0lmIHRo"
    "ZXJlIGFyZSBub3QgZW5vdWdoIG5vbi1leGNsdWRlZCBoZWFkbGluZXMgdG8gc3VwcG9ydCA1IHRy"
    "ZW5kcywgZ2VuZXJhdGUgZmV3ZXIgdHJlbmRzIHJhdGhlciB0aGFuIHVzaW5nIGV4Y2x1ZGVkIHRv"
    "cGljcy4nLAogICAgJycsCiAgICAnUmVmZXJlbmNlIGFjdHVhbCBub24tZXhjbHVkZWQgaGVhZGxp"
    "bmVzIGZyb20gdGhlIGxpc3QgYXMgZXZpZGVuY2UuIFVzZSBhY3R1YWwgVVJMcyBwcm92aWRlZC4n"
    "LCAnJywKICAgICdSZXR1cm4gT05MWSBhIEpTT04gb2JqZWN0LCBzdGFydGluZyB3aXRoIHsgYW5k"
    "IGVuZGluZyB3aXRoIH06JywKICAgICd7InRyZW5kcyI6W3sibmFtZSI6IlRyZW5kIG5hbWUgMy01"
    "IHdvcmRzIiwibW9tZW50dW0iOiJyaXNpbmd8ZW1lcmdpbmd8ZXN0YWJsaXNoZWR8c2hpZnRpbmci"
    "LCJkZXNjIjoiVHdvIHNlbnRlbmNlcyBmb3IgYSBUViBmb3JtYXQgZGV2ZWxvcGVyLiIsInNpZ25h"
    "bHMiOiJUd28gc3BlY2lmaWMgb2JzZXJ2YXRpb25zIGZyb20gdGhlIGhlYWRsaW5lcy4iLCJzb3Vy"
    "Y2VMYWJlbHMiOlsiTlUubmwiLCJSZWRkaXQiXSwic291cmNlTGlua3MiOlt7InRpdGxlIjoiRXhh"
    "Y3QgaGVhZGxpbmUgdGl0bGUiLCJ1cmwiOiJodHRwczovL2V4YWN0LXVybC1mcm9tLWxpc3QiLCJz"
    "b3VyY2UiOiJOVS5ubCIsInR5cGUiOiJuZXdzIn1dLCJmb3JtYXRIaW50IjoiT25lLWxpbmUgdW5z"
    "Y3JpcHRlZCBUViBmb3JtYXQgYW5nbGUuIn1dfScsCiAgICAnJywgJ0dlbmVyYXRlIHVwIHRvIDUg"
    "dHJlbmRzLiBPbmx5IHVzZSBVUkxzIGZyb20gbm9uLWV4Y2x1ZGVkIGhlYWRsaW5lcyBhYm92ZS4n"
    "CiAgXS5qb2luKCdcbicpOwogIHJldHVybiBmZXRjaCgnL2NoYXQnLCB7IG1ldGhvZDogJ1BPU1Qn"
    "LCBoZWFkZXJzOiB7ICdDb250ZW50LVR5cGUnOiAnYXBwbGljYXRpb24vanNvbicgfSwgYm9keTog"
    "SlNPTi5zdHJpbmdpZnkoeyBtYXhfdG9rZW5zOiA0MDAwLCBtZXNzYWdlczogW3sgcm9sZTogJ3Vz"
    "ZXInLCBjb250ZW50OiBwcm9tcHQgfV0gfSkgfSkKICAudGhlbihmdW5jdGlvbihyKSB7CiAgICBp"
    "ZiAoIXIub2spIHRocm93IG5ldyBFcnJvcignU2VydmVyIGVycm9yICcgKyByLnN0YXR1cyArICcg"
    "b24gL2NoYXQg4oCUIGNoZWNrIFJhaWx3YXkgbG9ncycpOwogICAgdmFyIGN0ID0gci5oZWFkZXJz"
    "LmdldCgnY29udGVudC10eXBlJykgfHwgJyc7CiAgICBpZiAoY3QuaW5kZXhPZignanNvbicpID09"
    "PSAtMSkgdGhyb3cgbmV3IEVycm9yKCdOb24tSlNPTiByZXNwb25zZSBmcm9tIC9jaGF0IChzdGF0"
    "dXMgJyArIHIuc3RhdHVzICsgJyknKTsKICAgIHJldHVybiByLmpzb24oKTsKICB9KQogIC50aGVu"
    "KGZ1bmN0aW9uKGNkKSB7CiAgICBpZiAoY2QuZXJyb3IpIHRocm93IG5ldyBFcnJvcignQ2xhdWRl"
    "IEFQSSBlcnJvcjogJyArIGNkLmVycm9yKTsKICAgIHZhciBibG9ja3MgPSBjZC5jb250ZW50IHx8"
    "IFtdOyB2YXIgdGV4dCA9ICcnOwogICAgZm9yICh2YXIgaSA9IDA7IGkgPCBibG9ja3MubGVuZ3Ro"
    "OyBpKyspIHsgaWYgKGJsb2Nrc1tpXS50eXBlID09PSAndGV4dCcpIHRleHQgKz0gYmxvY2tzW2ld"
    "LnRleHQ7IH0KICAgIHZhciBjbGVhbmVkID0gdGV4dC5yZXBsYWNlKC9gYGBqc29uXG4/L2csICcn"
    "KS5yZXBsYWNlKC9gYGBcbj8vZywgJycpLnRyaW0oKTsKICAgIHZhciBtYXRjaCA9IGNsZWFuZWQu"
    "bWF0Y2goL1x7W1xzXFNdKlx9Lyk7CiAgICBpZiAoIW1hdGNoKSB0aHJvdyBuZXcgRXJyb3IoJ05v"
    "IEpTT04gaW4gcmVzcG9uc2UnKTsKICAgIHZhciByZXN1bHQgPSBKU09OLnBhcnNlKG1hdGNoWzBd"
    "KTsKICAgIGlmICghcmVzdWx0LnRyZW5kcyB8fCAhcmVzdWx0LnRyZW5kcy5sZW5ndGgpIHRocm93"
    "IG5ldyBFcnJvcignTm8gdHJlbmRzIGluIHJlc3BvbnNlJyk7CiAgICB0cmVuZHMgPSByZXN1bHQu"
    "dHJlbmRzOyBzZXRQcm9ncmVzcygxMDApOyByZW5kZXJUcmVuZHMocmVnaW9uKTsKICAgIHZhciBu"
    "b3cgPSBuZXcgRGF0ZSgpLnRvTG9jYWxlVGltZVN0cmluZyhNQVJLRVRTW3JlZ2lvbl0ubG9jYWxl"
    "LCB7IGhvdXI6ICcyLWRpZ2l0JywgbWludXRlOiAnMi1kaWdpdCcgfSk7CiAgICBkb2N1bWVudC5n"
    "ZXRFbGVtZW50QnlJZCgnc3RhdHVzLXRleHQnKS50ZXh0Q29udGVudCA9ICdMYXN0IHNjYW46ICcg"
    "KyBub3cgKyAnIFx1MjAxNCAnICsgaGVhZGxpbmVzLmxlbmd0aCArICcgaGVhZGxpbmVzJzsKICB9"
    "KTsKfQoKZnVuY3Rpb24gc3JjQ29sb3Ioc3JjKSB7CiAgc3JjID0gKHNyYyB8fCAnJykudG9Mb3dl"
    "ckNhc2UoKTsKICBpZiAoc3JjLmluZGV4T2YoJ3JlZGRpdCcpID4gLTEpIHJldHVybiAnI0UyNEI0"
    "QSc7CiAgaWYgKHNyYy5pbmRleE9mKCdnb29nbGUnKSA+IC0xKSByZXR1cm4gJyMxMGI5ODEnOwog"
    "IGlmIChzcmMgPT09ICdsaWJlbGxlJyB8fCBzcmMgPT09ICdsaW5kYS5ubCcpIHJldHVybiAnI2Y1"
    "OWUwYic7CiAgcmV0dXJuICcjM2I4MmY2JzsKfQoKZnVuY3Rpb24gcmVuZGVySGVhZGxpbmVzKGhl"
    "YWRsaW5lcykgewogIHZhciBlbCA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdzaWduYWwtZmVl"
    "ZCcpOwogIGlmICghaGVhZGxpbmVzLmxlbmd0aCkgeyBlbC5pbm5lckhUTUwgPSAnPGRpdiBjbGFz"
    "cz0iZW1wdHkiPk5vIGhlYWRsaW5lcyBmZXRjaGVkLjwvZGl2Pic7IHJldHVybjsgfQogIHZhciBi"
    "eVNvdXJjZSA9IHt9OyB2YXIgc291cmNlT3JkZXIgPSBbXTsKICBmb3IgKHZhciBpID0gMDsgaSA8"
    "IGhlYWRsaW5lcy5sZW5ndGg7IGkrKykgewogICAgdmFyIHNyYyA9IGhlYWRsaW5lc1tpXS5zb3Vy"
    "Y2U7CiAgICBpZiAoIWJ5U291cmNlW3NyY10pIHsgYnlTb3VyY2Vbc3JjXSA9IFtdOyBzb3VyY2VP"
    "cmRlci5wdXNoKHNyYyk7IH0KICAgIGJ5U291cmNlW3NyY10ucHVzaChoZWFkbGluZXNbaV0pOwog"
    "IH0KICB2YXIgaHRtbCA9ICcnOwogIGZvciAodmFyIHMgPSAwOyBzIDwgc291cmNlT3JkZXIubGVu"
    "Z3RoOyBzKyspIHsKICAgIHZhciBzcmMgPSBzb3VyY2VPcmRlcltzXTsKICAgIGh0bWwgKz0gJzxk"
    "aXYgY2xhc3M9InNyYy1ncm91cCI+JyArIHNyYyArICc8L2Rpdj4nOwogICAgdmFyIGl0ZW1zID0g"
    "YnlTb3VyY2Vbc3JjXS5zbGljZSgwLCAzKTsKICAgIGZvciAodmFyIGogPSAwOyBqIDwgaXRlbXMu"
    "bGVuZ3RoOyBqKyspIHsKICAgICAgdmFyIGggPSBpdGVtc1tqXTsKICAgICAgaHRtbCArPSAnPGRp"
    "diBjbGFzcz0iaGVhZGxpbmUtaXRlbSI+PGRpdiBjbGFzcz0iaC1kb3QiIHN0eWxlPSJiYWNrZ3Jv"
    "dW5kOicgKyBzcmNDb2xvcihzcmMpICsgJyI+PC9kaXY+PGRpdj48ZGl2IGNsYXNzPSJoLXRpdGxl"
    "Ij4nICsgaC50aXRsZSArICc8L2Rpdj4nOwogICAgICBpZiAoaC51cmwpIGh0bWwgKz0gJzxhIGNs"
    "YXNzPSJoLWxpbmsiIGhyZWY9IicgKyBoLnVybCArICciIHRhcmdldD0iX2JsYW5rIj5sZWVzIG1l"
    "ZXI8L2E+JzsKICAgICAgaHRtbCArPSAnPC9kaXY+PC9kaXY+JzsKICAgIH0KICB9CiAgZWwuaW5u"
    "ZXJIVE1MID0gaHRtbDsKfQoKZnVuY3Rpb24gcmVuZGVyVHJlbmRzKHJlZ2lvbikgewogIHZhciBl"
    "bCA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCd0cmVuZHMtbGlzdCcpOwogIGlmICghdHJlbmRz"
    "Lmxlbmd0aCkgeyBlbC5pbm5lckhUTUwgPSAnPGRpdiBjbGFzcz0iZW1wdHkiPk5vIHRyZW5kcyBk"
    "ZXRlY3RlZC48L2Rpdj4nOyByZXR1cm47IH0KICB2YXIgaHRtbCA9ICcnOwogIGZvciAodmFyIGkg"
    "PSAwOyBpIDwgdHJlbmRzLmxlbmd0aDsgaSsrKSB7CiAgICB2YXIgdCA9IHRyZW5kc1tpXTsgdmFy"
    "IGlzU2F2ZWQgPSBmYWxzZTsKICAgIGZvciAodmFyIHMgPSAwOyBzIDwgc2F2ZWQubGVuZ3RoOyBz"
    "KyspIHsgaWYgKHNhdmVkW3NdLm5hbWUgPT09IHQubmFtZSkgeyBpc1NhdmVkID0gdHJ1ZTsgYnJl"
    "YWs7IH0gfQogICAgdmFyIG1jTWFwID0geyByaXNpbmc6ICdiLXJpc2luZycsIGVtZXJnaW5nOiAn"
    "Yi1lbWVyZ2luZycsIGVzdGFibGlzaGVkOiAnYi1lc3RhYmxpc2hlZCcsIHNoaWZ0aW5nOiAnYi1z"
    "aGlmdGluZycgfTsKICAgIHZhciBtYyA9IG1jTWFwW3QubW9tZW50dW1dIHx8ICdiLWVtZXJnaW5n"
    "JzsKICAgIHZhciBsaW5rcyA9IHQuc291cmNlTGlua3MgfHwgW107IHZhciBsaW5rc0h0bWwgPSAn"
    "JzsKICAgIGZvciAodmFyIGwgPSAwOyBsIDwgbGlua3MubGVuZ3RoOyBsKyspIHsKICAgICAgdmFy"
    "IGxrID0gbGlua3NbbF07CiAgICAgIHZhciBjbHNNYXAgPSB7IHJlZGRpdDogJ3NsLXJlZGRpdCcs"
    "IG5ld3M6ICdzbC1uZXdzJywgdHJlbmRzOiAnc2wtdHJlbmRzJywgbGlmZXN0eWxlOiAnc2wtbGlm"
    "ZXN0eWxlJyB9OwogICAgICB2YXIgbGJsTWFwID0geyByZWRkaXQ6ICdSJywgbmV3czogJ04nLCB0"
    "cmVuZHM6ICdHJywgbGlmZXN0eWxlOiAnTCcgfTsKICAgICAgbGlua3NIdG1sICs9ICc8YSBjbGFz"
    "cz0ic291cmNlLWxpbmsiIGhyZWY9IicgKyBsay51cmwgKyAnIiB0YXJnZXQ9Il9ibGFuayI+PHNw"
    "YW4gY2xhc3M9InNsLWljb24gJyArIChjbHNNYXBbbGsudHlwZV0gfHwgJ3NsLW5ld3MnKSArICci"
    "PicgKyAobGJsTWFwW2xrLnR5cGVdIHx8ICdOJykgKyAnPC9zcGFuPjxkaXY+PGRpdiBjbGFzcz0i"
    "c2wtdGl0bGUiPicgKyBsay50aXRsZSArICc8L2Rpdj48ZGl2IGNsYXNzPSJzbC1zb3VyY2UiPicg"
    "KyBsay5zb3VyY2UgKyAnPC9kaXY+PC9kaXY+PC9hPic7CiAgICB9CiAgICB2YXIgY2hpcHMgPSAn"
    "JzsgdmFyIHNsID0gdC5zb3VyY2VMYWJlbHMgfHwgW107CiAgICBmb3IgKHZhciBjID0gMDsgYyA8"
    "IHNsLmxlbmd0aDsgYysrKSBjaGlwcyArPSAnPHNwYW4gY2xhc3M9ImNoaXAiPicgKyBzbFtjXSAr"
    "ICc8L3NwYW4+JzsKICAgIGh0bWwgKz0gJzxkaXYgY2xhc3M9InRyZW5kLWl0ZW0iIGlkPSJ0Yy0n"
    "ICsgaSArICciPic7CiAgICBodG1sICs9ICc8ZGl2IGNsYXNzPSJ0cmVuZC1yb3cxIj48ZGl2IGNs"
    "YXNzPSJ0cmVuZC1uYW1lIj4nICsgdC5uYW1lICsgJzwvZGl2PjxzcGFuIGNsYXNzPSJiYWRnZSAn"
    "ICsgbWMgKyAnIj4nICsgdC5tb21lbnR1bSArICc8L3NwYW4+PC9kaXY+JzsKICAgIGh0bWwgKz0g"
    "JzxkaXYgY2xhc3M9InRyZW5kLWRlc2MiPicgKyB0LmRlc2MgKyAnPC9kaXY+JzsKICAgIGh0bWwg"
    "Kz0gJzxkaXYgY2xhc3M9InRyZW5kLXNpZ25hbHMiPicgKyB0LnNpZ25hbHMgKyAnPC9kaXY+JzsK"
    "ICAgIGh0bWwgKz0gJzxkaXYgY2xhc3M9InRyZW5kLWFjdGlvbnMiPjxkaXYgY2xhc3M9ImNoaXBz"
    "Ij4nICsgY2hpcHMgKyAnPC9kaXY+PGRpdiBzdHlsZT0iZGlzcGxheTpmbGV4O2dhcDo1cHgiPic7"
    "CiAgICBpZiAobGlua3MubGVuZ3RoKSBodG1sICs9ICc8YnV0dG9uIGNsYXNzPSJhY3QtYnRuIiBv"
    "bmNsaWNrPSJ0b2dnbGVCb3goXCdzcmMtJyArIGkgKyAnXCcpIj5zb3VyY2VzPC9idXR0b24+JzsK"
    "ICAgIGlmICh0LmZvcm1hdEhpbnQpIGh0bWwgKz0gJzxidXR0b24gY2xhc3M9ImFjdC1idG4iIG9u"
    "Y2xpY2s9InRvZ2dsZUJveChcJ2hpbnQtJyArIGkgKyAnXCcpIj5mb3JtYXQ8L2J1dHRvbj4nOwog"
    "ICAgaHRtbCArPSAnPGJ1dHRvbiBjbGFzcz0iYWN0LWJ0bicgKyAoaXNTYXZlZCA/ICcgc2F2ZWQn"
    "IDogJycpICsgJyIgaWQ9InNiLScgKyBpICsgJyIgb25jbGljaz0iZG9TYXZlKCcgKyBpICsgJyxc"
    "JycgKyByZWdpb24gKyAnXCcpIj4nICsgKGlzU2F2ZWQgPyAnc2F2ZWQnIDogJ3NhdmUnKSArICc8"
    "L2J1dHRvbj4nOwogICAgaHRtbCArPSAnPC9kaXY+PC9kaXY+JzsKICAgIGh0bWwgKz0gJzxkaXYg"
    "Y2xhc3M9ImV4cGFuZC1ib3giIGlkPSJzcmMtJyArIGkgKyAnIj4nICsgKGxpbmtzSHRtbCB8fCAn"
    "PGRpdiBzdHlsZT0iZm9udC1zaXplOjExcHg7Y29sb3I6dmFyKC0tbXV0ZWQpIj5ObyBzb3VyY2Ug"
    "bGlua3MuPC9kaXY+JykgKyAnPC9kaXY+JzsKICAgIGh0bWwgKz0gJzxkaXYgY2xhc3M9ImhpbnQt"
    "Ym94IiBpZD0iaGludC0nICsgaSArICciPicgKyAodC5mb3JtYXRIaW50IHx8ICcnKSArICc8L2Rp"
    "dj4nOwogICAgaHRtbCArPSAnPC9kaXY+JzsKICB9CiAgZWwuaW5uZXJIVE1MID0gaHRtbDsKfQoK"
    "ZnVuY3Rpb24gdG9nZ2xlQm94KGlkKSB7CiAgdmFyIGVsID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5"
    "SWQoaWQpOwogIGlmIChlbCkgZWwuc3R5bGUuZGlzcGxheSA9IGVsLnN0eWxlLmRpc3BsYXkgPT09"
    "ICdibG9jaycgPyAnbm9uZScgOiAnYmxvY2snOwp9CgpmdW5jdGlvbiBkb1NhdmUoaSwgcmVnaW9u"
    "KSB7CiAgdmFyIHQgPSB0cmVuZHNbaV07CiAgZm9yICh2YXIgcyA9IDA7IHMgPCBzYXZlZC5sZW5n"
    "dGg7IHMrKykgeyBpZiAoc2F2ZWRbc10ubmFtZSA9PT0gdC5uYW1lKSByZXR1cm47IH0KICBzYXZl"
    "ZC5wdXNoKHsgbmFtZTogdC5uYW1lLCBkZXNjOiB0LmRlc2MsIHRhZzogJycgfSk7CiAgZG9jdW1l"
    "bnQuZ2V0RWxlbWVudEJ5SWQoJ3NiLScgKyBpKS50ZXh0Q29udGVudCA9ICdzYXZlZCc7CiAgZG9j"
    "dW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3NiLScgKyBpKS5jbGFzc0xpc3QuYWRkKCdzYXZlZCcpOwog"
    "IHJlbmRlclNhdmVkKCk7CiAgZmV0Y2goJy9hcmNoaXZlL3NhdmUnLCB7IG1ldGhvZDogJ1BPU1Qn"
    "LCBoZWFkZXJzOiB7ICdDb250ZW50LVR5cGUnOiAnYXBwbGljYXRpb24vanNvbicgfSwgYm9keTog"
    "SlNPTi5zdHJpbmdpZnkoeyBuYW1lOiB0Lm5hbWUsIGRlc2M6IHQuZGVzYywgbW9tZW50dW06IHQu"
    "bW9tZW50dW0sIHNpZ25hbHM6IHQuc2lnbmFscywgc291cmNlX2xhYmVsczogdC5zb3VyY2VMYWJl"
    "bHMgfHwgW10sIHNvdXJjZV9saW5rczogdC5zb3VyY2VMaW5rcyB8fCBbXSwgZm9ybWF0X2hpbnQ6"
    "IHQuZm9ybWF0SGludCwgdGFnOiAnJywgcmVnaW9uOiByZWdpb24gfHwgJ05MJyB9KSB9KQogIC5j"
    "YXRjaChmdW5jdGlvbihlKSB7IGNvbnNvbGUuZXJyb3IoJ2FyY2hpdmUgc2F2ZSBmYWlsZWQnLCBl"
    "KTsgfSk7Cn0KCmZ1bmN0aW9uIHJlbmRlclNhdmVkKCkgewogIHZhciBlbCA9IGRvY3VtZW50Lmdl"
    "dEVsZW1lbnRCeUlkKCdzYXZlZC1saXN0Jyk7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2dl"
    "bi1yb3cnKS5zdHlsZS5kaXNwbGF5ID0gc2F2ZWQubGVuZ3RoID8gJycgOiAnbm9uZSc7CiAgdmFy"
    "IGd0ID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2dlbi10b3AnKTsgZ3QudGV4dENvbnRlbnQg"
    "PSAnR2VuZXJhdGUgZm9ybWF0IGlkZWFzICgnICsgc2F2ZWQubGVuZ3RoICsgJyknOyBndC5kaXNh"
    "YmxlZCA9ICFzYXZlZC5sZW5ndGg7IGd0LnN0eWxlLm9wYWNpdHkgPSBzYXZlZC5sZW5ndGggPyAx"
    "IDogLjU7CiAgaWYgKCFzYXZlZC5sZW5ndGgpIHsgZWwuaW5uZXJIVE1MID0gJzxkaXYgY2xhc3M9"
    "ImVtcHR5Ij5ObyBzYXZlZCB0cmVuZHMgeWV0LjwvZGl2Pic7IHJldHVybjsgfQogIHZhciBodG1s"
    "ID0gJyc7CiAgZm9yICh2YXIgaSA9IDA7IGkgPCBzYXZlZC5sZW5ndGg7IGkrKykgewogICAgdmFy"
    "IHQgPSBzYXZlZFtpXTsKICAgIGh0bWwgKz0gJzxkaXYgY2xhc3M9InNhdmVkLWl0ZW0iPjxkaXYg"
    "Y2xhc3M9InNhdmVkLW5hbWUiPicgKyB0Lm5hbWUgKyAnPC9kaXY+JzsKICAgIGh0bWwgKz0gJzxk"
    "aXYgc3R5bGU9ImRpc3BsYXk6ZmxleDtnYXA6NnB4O2FsaWduLWl0ZW1zOmNlbnRlciI+PGlucHV0"
    "IGNsYXNzPSJ0YWctaW5wdXQiIHBsYWNlaG9sZGVyPSJ0YWcuLi4iIHZhbHVlPSInICsgdC50YWcg"
    "KyAnIiBvbmlucHV0PSJzYXZlZFsnICsgaSArICddLnRhZz10aGlzLnZhbHVlIi8+JzsKICAgIGh0"
    "bWwgKz0gJzxzcGFuIHN0eWxlPSJjdXJzb3I6cG9pbnRlcjtmb250LXNpemU6MTFweDtjb2xvcjp2"
    "YXIoLS1tdXRlZCkiIG9uY2xpY2s9InNhdmVkLnNwbGljZSgnICsgaSArICcsMSk7cmVuZGVyU2F2"
    "ZWQoKSI+JiN4MjcxNTs8L3NwYW4+PC9kaXY+PC9kaXY+JzsKICB9CiAgZWwuaW5uZXJIVE1MID0g"
    "aHRtbDsKfQoKdmFyIGdlbmVyYXRlZEZvcm1hdHMgPSBbXTsKCnZhciBmYlN0YXRlID0ge307CmZ1"
    "bmN0aW9uIGZiU2VuZChpLCB2b3RlLCByZWFzb24pIHsKICB2YXIgZiA9IGdlbmVyYXRlZEZvcm1h"
    "dHNbaV07IGlmICghZikgcmV0dXJuOwogIGZiU3RhdGVbaV0gPSB7IHZvdGU6IHZvdGUsIHJlYXNv"
    "bjogcmVhc29uIHx8ICcnIH07CiAgZmV0Y2goJy9mZWVkYmFjay9mb3JtYXQnLCB7IG1ldGhvZDog"
    "J1BPU1QnLCBoZWFkZXJzOiB7ICdDb250ZW50LVR5cGUnOiAnYXBwbGljYXRpb24vanNvbicgfSwg"
    "Ym9keTogSlNPTi5zdHJpbmdpZnkoeyBtYXJrZXQ6IGN1cnJlbnRNYXJrZXQsIHRpdGxlOiBmLnRp"
    "dGxlLCBsb2dsaW5lOiBmLmxvZ2xpbmUsIGhvb2s6IGYuaG9vaywgY2hhbm5lbDogZi5jaGFubmVs"
    "LCB0cmVuZEJhc2lzOiBmLnRyZW5kQmFzaXMsIHZvdGU6IHZvdGUsIHJlYXNvbjogcmVhc29uIHx8"
    "ICcnIH0pIH0pLmNhdGNoKGZ1bmN0aW9uKCkge30pOwp9CmZ1bmN0aW9uIGZiVm90ZShpLCB2b3Rl"
    "KSB7CiAgdmFyIHJvdyA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdmYi0nICsgaSk7IGlmICgh"
    "cm93KSByZXR1cm47CiAgdmFyIGN1ciA9IGZiU3RhdGVbaV0gJiYgZmJTdGF0ZVtpXS52b3RlOwog"
    "IHZhciBidG5zID0gcm93LnF1ZXJ5U2VsZWN0b3JBbGwoJy5mYi1idG4nKTsKICB2YXIgb2xkID0g"
    "cm93LnF1ZXJ5U2VsZWN0b3IoJy5mYi1yZWFzb25zJyk7IGlmIChvbGQpIG9sZC5yZW1vdmUoKTsK"
    "ICBpZiAoY3VyID09PSB2b3RlKSB7IGZiU2VuZChpLCAwKTsgZGVsZXRlIGZiU3RhdGVbaV07IGJ0"
    "bnNbMF0uY2xhc3NMaXN0LnJlbW92ZSgnb24nKTsgYnRuc1sxXS5jbGFzc0xpc3QucmVtb3ZlKCdv"
    "bicpOyBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnZmJuLScgKyBpKS50ZXh0Q29udGVudCA9ICcn"
    "OyByZXR1cm47IH0KICBidG5zWzBdLmNsYXNzTGlzdC50b2dnbGUoJ29uJywgdm90ZSA9PT0gMSk7"
    "IGJ0bnNbMV0uY2xhc3NMaXN0LnRvZ2dsZSgnb24nLCB2b3RlID09PSAtMSk7CiAgZmJTZW5kKGks"
    "IHZvdGUpOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdmYm4tJyArIGkpLnRleHRDb250ZW50"
    "ID0gdm90ZSA9PT0gMSA/ICdUaGFua3MsIG5vdGVkLiBDbGljayBhZ2FpbiB0byB1bmRvLicgOiAn"
    "Tm90ZWQuIFdoeSBub3Q/IChvcHRpb25hbCknOwogIGlmICh2b3RlID09PSAtMSkgewogICAgdmFy"
    "IHJlYXNvbnMgPSBbJ1RvbyBnZW5lcmljJywgJ05vdCBmb3IgdGhpcyBtYXJrZXQnLCAnVG9vIGNv"
    "bXBsZXggb3IgZXhwZW5zaXZlJywgJ0FscmVhZHkgZXhpc3RzJywgJ05vdCB1bnNjcmlwdGVkIGVu"
    "b3VnaCddOwogICAgdmFyIGh0bWwgPSAnPGRpdiBjbGFzcz0iZmItcmVhc29ucyI+JzsKICAgIHJl"
    "YXNvbnMuZm9yRWFjaChmdW5jdGlvbihyKSB7IGh0bWwgKz0gJzxzcGFuIGNsYXNzPSJmYi1jaGlw"
    "IiBvbmNsaWNrPSJmYlJlYXNvbignICsgaSArICcsdGhpcy50ZXh0Q29udGVudCkiPicgKyByICsg"
    "Jzwvc3Bhbj4nOyB9KTsKICAgIGh0bWwgKz0gJzxpbnB1dCBjbGFzcz0iZmItb3RoZXIiIHBsYWNl"
    "aG9sZGVyPSJPdGhlciByZWFzb24sIHByZXNzIEVudGVyIiBvbmtleWRvd249ImlmKGV2ZW50Lmtl"
    "eT09PVwnRW50ZXJcJylmYlJlYXNvbignICsgaSArICcsdGhpcy52YWx1ZSkiLz48L2Rpdj4nOwog"
    "ICAgcm93Lmluc2VydEFkamFjZW50SFRNTCgnYmVmb3JlZW5kJywgaHRtbCk7CiAgfQp9CmZ1bmN0"
    "aW9uIGZiUmVhc29uKGksIHJlYXNvbikgewogIHJlYXNvbiA9IChyZWFzb24gfHwgJycpLnRyaW0o"
    "KTsgaWYgKCFyZWFzb24pIHJldHVybjsKICBmYlNlbmQoaSwgLTEsIHJlYXNvbik7CiAgdmFyIHJv"
    "dyA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdmYi0nICsgaSk7IHZhciByID0gcm93LnF1ZXJ5"
    "U2VsZWN0b3IoJy5mYi1yZWFzb25zJyk7IGlmIChyKSByLnJlbW92ZSgpOwogIGRvY3VtZW50Lmdl"
    "dEVsZW1lbnRCeUlkKCdmYm4tJyArIGkpLnRleHRDb250ZW50ID0gJ05vdGVkOiAnICsgcmVhc29u"
    "Owp9CgpmdW5jdGlvbiBnZW5lcmF0ZUZvcm1hdHMoKSB7CiAgaWYgKCFzYXZlZC5sZW5ndGgpIHJl"
    "dHVybjsKICBmYlN0YXRlID0ge307IHN3aXRjaFRhYignZm9ybWF0cycpOyB3aW5kb3cuc2Nyb2xs"
    "VG8oeyB0b3A6IDAsIGJlaGF2aW9yOiAnc21vb3RoJyB9KTsKICBkb2N1bWVudC5nZXRFbGVtZW50"
    "QnlJZCgnZm9ybWF0cy1saXN0JykuaW5uZXJIVE1MID0gJzxkaXYgY2xhc3M9ImVtcHR5Ij48c3Bh"
    "biBjbGFzcz0ibG9hZGVyIj48L3NwYW4+UmVhZGluZyB5b3VyIGNhdGFsb2d1ZSAmYW1wOyBnZW5l"
    "cmF0aW5nIGlkZWFzLi4uPC9kaXY+JzsKICBmZXRjaCgnL2dlbmVyYXRlLWZvcm1hdHMnLCB7CiAg"
    "ICBtZXRob2Q6ICdQT1NUJywKICAgIGhlYWRlcnM6IHsgJ0NvbnRlbnQtVHlwZSc6ICdhcHBsaWNh"
    "dGlvbi9qc29uJyB9LAogICAgYm9keTogSlNPTi5zdHJpbmdpZnkoeyB0cmVuZHM6IHNhdmVkLCBt"
    "YXJrZXQ6IGN1cnJlbnRNYXJrZXQsIGxhbmd1YWdlOiBvdXRMYW5nKCkgfSkKICB9KQogIC50aGVu"
    "KGZ1bmN0aW9uKHIpIHsgcmV0dXJuIHIuanNvbigpOyB9KQogIC50aGVuKGZ1bmN0aW9uKHJlc3Vs"
    "dCkgewogICAgaWYgKHJlc3VsdC5lcnJvcikgdGhyb3cgbmV3IEVycm9yKHJlc3VsdC5lcnJvcik7"
    "CiAgICB2YXIgZm9ybWF0cyA9IHJlc3VsdC5mb3JtYXRzIHx8IFtdOwogICAgaWYgKCFmb3JtYXRz"
    "Lmxlbmd0aCkgdGhyb3cgbmV3IEVycm9yKCdObyBmb3JtYXRzIHJldHVybmVkJyk7CiAgICBnZW5l"
    "cmF0ZWRGb3JtYXRzID0gZm9ybWF0czsKICAgIHZhciBodG1sID0gJyc7CiAgICBmb3IgKHZhciBp"
    "ID0gMDsgaSA8IGZvcm1hdHMubGVuZ3RoOyBpKyspIHsKICAgICAgdmFyIGYgPSBmb3JtYXRzW2ld"
    "OwogICAgICBodG1sICs9ICc8ZGl2IGNsYXNzPSJmb3JtYXQtaXRlbSI+JzsKICAgICAgaHRtbCAr"
    "PSAnPGRpdiBjbGFzcz0iZm9ybWF0LXRpdGxlIj4nICsgZi50aXRsZSArICc8L2Rpdj4nOwogICAg"
    "ICBodG1sICs9ICc8ZGl2IGNsYXNzPSJmb3JtYXQtbG9nbGluZSI+JyArIGYubG9nbGluZSArICc8"
    "L2Rpdj4nOwogICAgICBodG1sICs9ICc8ZGl2IHN0eWxlPSJkaXNwbGF5OmZsZXg7Z2FwOjZweDtm"
    "bGV4LXdyYXA6d3JhcDttYXJnaW4tdG9wOjVweCI+JzsKICAgICAgaHRtbCArPSAnPHNwYW4gY2xh"
    "c3M9ImNoaXAiPicgKyBmLmNoYW5uZWwgKyAnPC9zcGFuPic7CiAgICAgIGh0bWwgKz0gJzxzcGFu"
    "IGNsYXNzPSJjaGlwIj4nICsgZi50cmVuZEJhc2lzICsgJzwvc3Bhbj4nOwogICAgICBodG1sICs9"
    "ICc8L2Rpdj4nOwogICAgICBpZiAoZi5ob29rKSBodG1sICs9ICc8ZGl2IGNsYXNzPSJmb3JtYXQt"
    "aG9vayI+IicgKyBmLmhvb2sgKyAnIjwvZGl2Pic7CiAgICAgIGlmIChmLndoeU5ldykgaHRtbCAr"
    "PSAnPGRpdiBzdHlsZT0iZm9udC1zaXplOjExcHg7Y29sb3I6dmFyKC0tZ3JlZW4pO21hcmdpbi10"
    "b3A6NXB4O2ZvbnQtc3R5bGU6aXRhbGljIj4nICsgZi53aHlOZXcgKyAnPC9kaXY+JzsKICAgICAg"
    "aHRtbCArPSAnPGRpdiBjbGFzcz0iZmItcm93IiBpZD0iZmItJyArIGkgKyAnIj48YnV0dG9uIGNs"
    "YXNzPSJmYi1idG4iIG9uY2xpY2s9ImZiVm90ZSgnICsgaSArICcsMSkiIHRpdGxlPSJHb29kIGlk"
    "ZWEiPiYjMTI4MDc3OzwvYnV0dG9uPjxidXR0b24gY2xhc3M9ImZiLWJ0biIgb25jbGljaz0iZmJW"
    "b3RlKCcgKyBpICsgJywtMSkiIHRpdGxlPSJOb3QgZm9yIHVzIj4mIzEyODA3ODs8L2J1dHRvbj48"
    "c3BhbiBjbGFzcz0iZmItbm90ZSIgaWQ9ImZibi0nICsgaSArICciPjwvc3Bhbj48L2Rpdj4nOwog"
    "ICAgICBodG1sICs9ICc8L2Rpdj4nOwogICAgfQogICAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQo"
    "J2Zvcm1hdHMtbGlzdCcpLmlubmVySFRNTCA9IGh0bWw7CiAgfSkKICAuY2F0Y2goZnVuY3Rpb24o"
    "ZSkgewogICAgc2hvd0VycignRm9ybWF0IGdlbmVyYXRpb24gZmFpbGVkOiAnICsgZS5tZXNzYWdl"
    "KTsKICAgIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdmb3JtYXRzLWxpc3QnKS5pbm5lckhUTUwg"
    "PSAnPGRpdiBjbGFzcz0iZW1wdHkiPkZhaWxlZC48L2Rpdj4nOwogIH0pOwp9CgpmdW5jdGlvbiBs"
    "b2FkUmVzZWFyY2goKSB7IGxvYWRSYWRhcihmYWxzZSk7IH0KdmFyIHJhZGFyU2VxID0gMDsKZnVu"
    "Y3Rpb24gbG9hZFJhZGFyKGZvcmNlKSB7CiAgdmFyIHNlcSA9ICsrcmFkYXJTZXEsIG0gPSBNQVJL"
    "RVRTW2N1cnJlbnRNYXJrZXRdLCBlbCA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdyZXNlYXJj"
    "aC1mZWVkJyk7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3JhZGFyLXRpdGxlJykudGV4dENv"
    "bnRlbnQgPSAnUmVzZWFyY2ggcmFkYXIgXHUyMDE0ICcgKyBtLm5hbWU7CiAgZWwuaW5uZXJIVE1M"
    "ID0gJzxkaXYgY2xhc3M9ImVtcHR5Ij48c3BhbiBjbGFzcz0ibG9hZGVyIj48L3NwYW4+U2VhcmNo"
    "aW5nIGZvciBuZXcgc3R1ZGllcyBpbiAnICsgbS5uYW1lICsgJy4uLjwvZGl2Pic7CiAgZmV0Y2go"
    "Jy9yZXNlYXJjaC1yYWRhcicsIHsgbWV0aG9kOiAnUE9TVCcsIGhlYWRlcnM6IHsgJ0NvbnRlbnQt"
    "VHlwZSc6ICdhcHBsaWNhdGlvbi9qc29uJyB9LCBib2R5OiBKU09OLnN0cmluZ2lmeSh7IG1hcmtl"
    "dDogY3VycmVudE1hcmtldCwgbGFuZ3VhZ2U6IG91dExhbmcoKSwgZm9yY2U6ICEhZm9yY2UgfSkg"
    "fSkKICAudGhlbihmdW5jdGlvbihyKSB7IHJldHVybiByLmpzb24oKTsgfSkKICAudGhlbihmdW5j"
    "dGlvbihkKSB7IGlmIChzZXEgPT09IHJhZGFyU2VxKSByZW5kZXJSZXNlYXJjaChkLml0ZW1zIHx8"
    "IFtdLCBkLmVycm9yKTsgfSkKICAuY2F0Y2goZnVuY3Rpb24oKSB7IGlmIChzZXEgPT09IHJhZGFy"
    "U2VxKSBlbC5pbm5lckhUTUwgPSAnPGRpdiBjbGFzcz0iZW1wdHkiPkNvdWxkIG5vdCBsb2FkIHJl"
    "c2VhcmNoLjwvZGl2Pic7IH0pOwp9CgpmdW5jdGlvbiByZW5kZXJSZXNlYXJjaChpdGVtcywgZXJy"
    "KSB7CiAgdmFyIGVsID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3Jlc2VhcmNoLWZlZWQnKTsK"
    "ICBpZiAoIWl0ZW1zLmxlbmd0aCkgeyBlbC5pbm5lckhUTUwgPSAnPGRpdiBjbGFzcz0iZW1wdHki"
    "PicgKyAoZXJyID8gJ1Jlc2VhcmNoIHNjYW4gZmFpbGVkOiAnICsgZXNjKGVycikgOiAnTm8gbmV3"
    "IHN0dWRpZXMgZm91bmQuIFRyeSAiU2NhbiBzdHVkaWVzIi4nKSArICc8L2Rpdj4nOyByZXR1cm47"
    "IH0KICB2YXIgaHRtbCA9ICcnOwogIGZvciAodmFyIGkgPSAwOyBpIDwgaXRlbXMubGVuZ3RoOyBp"
    "KyspIHsKICAgIHZhciBpdCA9IGl0ZW1zW2ldOwogICAgaHRtbCArPSAnPGRpdiBjbGFzcz0icmVz"
    "ZWFyY2gtaXRlbSI+PGRpdiBjbGFzcz0icmVzZWFyY2gtdGl0bGUiPjxhIGhyZWY9IicgKyBlc2Mo"
    "aXQudXJsKSArICciIHRhcmdldD0iX2JsYW5rIiByZWw9Im5vb3BlbmVyIj4nICsgZXNjKGl0LnRp"
    "dGxlKSArICc8L2E+PC9kaXY+JzsKICAgIGlmIChpdC5maW5kaW5nKSBodG1sICs9ICc8ZGl2IGNs"
    "YXNzPSJyZXNlYXJjaC1kZXNjIj4nICsgZXNjKGl0LmZpbmRpbmcpICsgJzwvZGl2Pic7CiAgICBo"
    "dG1sICs9ICc8ZGl2IGNsYXNzPSJyZXNlYXJjaC1tZXRhIj48c3BhbiBjbGFzcz0ici1zcmMiPicg"
    "KyBlc2MoaXQuc291cmNlKSArICc8L3NwYW4+PHNwYW4gY2xhc3M9InItdHlwZSI+JyArIGVzYyhp"
    "dC5kYXRlKSArICc8L3NwYW4+PC9kaXY+PC9kaXY+JzsKICB9CiAgZWwuaW5uZXJIVE1MID0gaHRt"
    "bDsKfQoKdmFyIGFyY2hPZmZzZXQgPSAwLCBhcmNoVGltZXIgPSBudWxsLCBhcmNoTW9kZSA9ICds"
    "aXN0JzsKZnVuY3Rpb24gZXNjKHgpIHsgcmV0dXJuIFN0cmluZyh4ID09IG51bGwgPyAnJyA6IHgp"
    "LnJlcGxhY2UoLyYvZywnJmFtcDsnKS5yZXBsYWNlKC88L2csJyZsdDsnKS5yZXBsYWNlKC8+L2cs"
    "JyZndDsnKS5yZXBsYWNlKC8iL2csJyZxdW90OycpOyB9CmZ1bmN0aW9uIGFyY2hEZWJvdW5jZSgp"
    "IHsgY2xlYXJUaW1lb3V0KGFyY2hUaW1lcik7IGFyY2hUaW1lciA9IHNldFRpbWVvdXQoZnVuY3Rp"
    "b24oKSB7IGFyY2hMb2FkKHRydWUpOyB9LCAzNTApOyB9CmZ1bmN0aW9uIGFyY2hDYXJkKHQpIHsK"
    "ICB2YXIgbWNNYXAgPSB7IHJpc2luZzogJ2ItcmlzaW5nJywgZW1lcmdpbmc6ICdiLWVtZXJnaW5n"
    "JywgZXN0YWJsaXNoZWQ6ICdiLWVzdGFibGlzaGVkJywgc2hpZnRpbmc6ICdiLXNoaWZ0aW5nJyB9"
    "OwogIHZhciBodG1sID0gJzxkaXYgY2xhc3M9ImFyY2gtaXRlbSIgaWQ9ImFjLScgKyB0LmlkICsg"
    "JyI+JzsKICBodG1sICs9ICc8ZGl2IHN0eWxlPSJkaXNwbGF5OmZsZXg7YWxpZ24taXRlbXM6Y2Vu"
    "dGVyO2dhcDo4cHg7bWFyZ2luLWJvdHRvbTozcHg7ZmxleC13cmFwOndyYXAiPjxkaXYgY2xhc3M9"
    "ImFyY2gtbmFtZSI+JyArIGVzYyh0Lm5hbWUpICsgJzwvZGl2Pic7CiAgaHRtbCArPSAnPHNwYW4g"
    "Y2xhc3M9ImJhZGdlICcgKyAobWNNYXBbdC5tb21lbnR1bV0gfHwgJ2ItZW1lcmdpbmcnKSArICci"
    "PicgKyBlc2ModC5tb21lbnR1bSB8fCAnJykgKyAnPC9zcGFuPic7CiAgaHRtbCArPSAnPHNwYW4g"
    "Y2xhc3M9ImNoaXAiPicgKyBlc2MoKE1BUktFVFNbdC5tYXJrZXRdIHx8IHt9KS5uYW1lIHx8IHQu"
    "bWFya2V0KSArICc8L3NwYW4+PC9kaXY+JzsKICBodG1sICs9ICc8ZGl2IGNsYXNzPSJhcmNoLW1l"
    "dGEiPicgKyBlc2MoKHQuc2F2ZWRfYXQgfHwgJycpLnNsaWNlKDAsIDEwKSkgKyAnPC9kaXY+JzsK"
    "ICBodG1sICs9ICc8ZGl2IGNsYXNzPSJhcmNoLWRlc2MiPicgKyBlc2ModC5kZXNjKSArICc8L2Rp"
    "dj4nOwogIGlmICh0LnJlbGV2YW5jZSkgaHRtbCArPSAnPGRpdiBzdHlsZT0iZm9udC1zaXplOjEx"
    "cHg7Y29sb3I6dmFyKC0tYWNjZW50Mik7Zm9udC1zdHlsZTppdGFsaWM7bWFyZ2luLXRvcDo0cHgi"
    "PicgKyBlc2ModC5yZWxldmFuY2UpICsgJzwvZGl2Pic7CiAgaWYgKHQuc2lnbmFscykgaHRtbCAr"
    "PSAnPGRpdiBzdHlsZT0iZm9udC1zaXplOjExcHg7Y29sb3I6dmFyKC0tbXV0ZWQpO21hcmdpbi10"
    "b3A6NnB4Ij48c3Ryb25nPlNpZ25hbHM6PC9zdHJvbmc+ICcgKyBlc2ModC5zaWduYWxzKSArICc8"
    "L2Rpdj4nOwogIGlmICh0LmZvcm1hdF9oaW50KSBodG1sICs9ICc8ZGl2IHN0eWxlPSJmb250LXNp"
    "emU6MTFweDtjb2xvcjp2YXIoLS1ncmVlbik7bWFyZ2luLXRvcDo2cHg7Zm9udC1zdHlsZTppdGFs"
    "aWMiPkZvcm1hdCBhbmdsZTogJyArIGVzYyh0LmZvcm1hdF9oaW50KSArICc8L2Rpdj4nOwogIHZh"
    "ciBsaW5rcyA9IHQubGlua3MgfHwgW107CiAgZm9yICh2YXIgbCA9IDA7IGwgPCBsaW5rcy5sZW5n"
    "dGggJiYgbCA8IDQ7IGwrKykgeyBodG1sICs9ICc8YSBjbGFzcz0iYXJjaC1saW5rIiBocmVmPSIn"
    "ICsgZXNjKGxpbmtzW2xdLnVybCkgKyAnIiB0YXJnZXQ9Il9ibGFuayIgcmVsPSJub29wZW5lciI+"
    "JyArIGVzYyhsaW5rc1tsXS50aXRsZSkgKyAnPC9hPic7IH0KICBodG1sICs9ICc8ZGl2IHN0eWxl"
    "PSJkaXNwbGF5OmZsZXg7Z2FwOjhweDthbGlnbi1pdGVtczpjZW50ZXI7bWFyZ2luLXRvcDo4cHgi"
    "PjxpbnB1dCBjbGFzcz0idGFnLWlucHV0IiBwbGFjZWhvbGRlcj0iYWRkIHRhZy4uLiIgdmFsdWU9"
    "IicgKyBlc2ModC50YWcpICsgJyIgb25jaGFuZ2U9ImFyY2hTZXRUYWcoJyArIHQuaWQgKyAnLHRo"
    "aXMudmFsdWUpIi8+JzsKICBodG1sICs9ICc8c3BhbiBzdHlsZT0iY3Vyc29yOnBvaW50ZXI7Zm9u"
    "dC1zaXplOjExcHg7Y29sb3I6dmFyKC0tbXV0ZWQpIiBvbmNsaWNrPSJhcmNoRGVsZXRlKCcgKyB0"
    "LmlkICsgJykiPmRlbGV0ZTwvc3Bhbj48L2Rpdj48L2Rpdj4nOwogIHJldHVybiBodG1sOwp9CmZ1"
    "bmN0aW9uIGFyY2hQYXJhbXMoKSB7CiAgdmFyIHAgPSBbXTsKICB2YXIgcSA9IGRvY3VtZW50Lmdl"
    "dEVsZW1lbnRCeUlkKCdhcmNoLXEnKS52YWx1ZS50cmltKCk7CiAgaWYgKHEpIHAucHVzaCgncT0n"
    "ICsgZW5jb2RlVVJJQ29tcG9uZW50KHEpKTsKICBbJ21hcmtldCcsJ21vbWVudHVtJywndGFnJywn"
    "c29ydCddLmZvckVhY2goZnVuY3Rpb24oaykgeyB2YXIgdiA9IGRvY3VtZW50LmdldEVsZW1lbnRC"
    "eUlkKCdhcmNoLScgKyBrKS52YWx1ZTsgaWYgKHYpIHAucHVzaChrICsgJz0nICsgZW5jb2RlVVJJ"
    "Q29tcG9uZW50KHYpKTsgfSk7CiAgcmV0dXJuIHA7Cn0KZnVuY3Rpb24gYXJjaExvYWQocmVzZXQp"
    "IHsKICBhcmNoTW9kZSA9ICdsaXN0JzsKICBpZiAocmVzZXQpIGFyY2hPZmZzZXQgPSAwOwogIHZh"
    "ciBlbCA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdhcmNoLWxpc3QnKTsKICBpZiAocmVzZXQp"
    "IGVsLmlubmVySFRNTCA9ICc8ZGl2IGNsYXNzPSJlbXB0eSI+PHNwYW4gY2xhc3M9ImxvYWRlciI+"
    "PC9zcGFuPjwvZGl2Pic7CiAgZmV0Y2goJy9hcmNoaXZlL2xpc3Q/JyArIGFyY2hQYXJhbXMoKS5j"
    "b25jYXQoWydsaW1pdD0zMCcsICdvZmZzZXQ9JyArIGFyY2hPZmZzZXRdKS5qb2luKCcmJykpCiAg"
    "LnRoZW4oZnVuY3Rpb24ocikgeyByZXR1cm4gci5qc29uKCk7IH0pCiAgLnRoZW4oZnVuY3Rpb24o"
    "ZCkgewogICAgYXJjaEZhY2V0cyhkLmZhY2V0cyB8fCB7fSk7CiAgICB2YXIgdHMgPSBkLnRyZW5k"
    "cyB8fCBbXTsKICAgIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdhcmNoLXRvdGFsJykudGV4dENv"
    "bnRlbnQgPSBkLnRvdGFsICsgJyB0cmVuZHMnOwogICAgdmFyIGh0bWwgPSAnJzsKICAgIGZvciAo"
    "dmFyIGkgPSAwOyBpIDwgdHMubGVuZ3RoOyBpKyspIGh0bWwgKz0gYXJjaENhcmQodHNbaV0pOwog"
    "ICAgaWYgKHJlc2V0KSBlbC5pbm5lckhUTUwgPSBodG1sIHx8ICc8ZGl2IGNsYXNzPSJlbXB0eSI+"
    "Tm8gdHJlbmRzIG1hdGNoLiBTYXZlIHRyZW5kcyBmcm9tIHRoZSBkYXNoYm9hcmQgdG8gYnVpbGQg"
    "dGhlIGFyY2hpdmUuPC9kaXY+JzsKICAgIGVsc2UgZWwuaW5zZXJ0QWRqYWNlbnRIVE1MKCdiZWZv"
    "cmVlbmQnLCBodG1sKTsKICAgIGFyY2hPZmZzZXQgKz0gdHMubGVuZ3RoOwogICAgZG9jdW1lbnQu"
    "Z2V0RWxlbWVudEJ5SWQoJ2FyY2gtbW9yZScpLmlubmVySFRNTCA9IGFyY2hPZmZzZXQgPCBkLnRv"
    "dGFsID8gJzxidXR0b24gY2xhc3M9InNjYW4tYnRuIiBvbmNsaWNrPSJhcmNoTG9hZChmYWxzZSki"
    "PkxvYWQgbW9yZTwvYnV0dG9uPicgOiAnJzsKICB9KQogIC5jYXRjaChmdW5jdGlvbihlKSB7IGRv"
    "Y3VtZW50LmdldEVsZW1lbnRCeUlkKCdhcmNoaXZlLWVycicpLmlubmVySFRNTCA9ICc8ZGl2IGNs"
    "YXNzPSJlcnJib3giPkNvdWxkIG5vdCBsb2FkIGFyY2hpdmU6ICcgKyBlLm1lc3NhZ2UgKyAnPC9k"
    "aXY+JzsgfSk7Cn0KZnVuY3Rpb24gYXJjaEZhY2V0cyhmKSB7CiAgdmFyIG1zID0gZG9jdW1lbnQu"
    "Z2V0RWxlbWVudEJ5SWQoJ2FyY2gtbWFya2V0JyksIHRnID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5"
    "SWQoJ2FyY2gtdGFnJyk7CiAgdmFyIG12ID0gbXMudmFsdWUsIHR2ID0gdGcudmFsdWU7CiAgdmFy"
    "IG1oID0gJzxvcHRpb24gdmFsdWU9IiI+QWxsIG1hcmtldHM8L29wdGlvbj4nOwogIE9iamVjdC5r"
    "ZXlzKE1BUktFVFMpLmZvckVhY2goZnVuY3Rpb24oaykgeyBtaCArPSAnPG9wdGlvbiB2YWx1ZT0i"
    "JyArIGsgKyAnIj4nICsgTUFSS0VUU1trXS5uYW1lICsgJyAoJyArICgoZi5tYXJrZXRzIHx8IHt9"
    "KVtrXSB8fCAwKSArICcpPC9vcHRpb24+JzsgfSk7CiAgbXMuaW5uZXJIVE1MID0gbWg7IG1zLnZh"
    "bHVlID0gbXY7CiAgdmFyIHRoID0gJzxvcHRpb24gdmFsdWU9IiI+QWxsIHRhZ3M8L29wdGlvbj4n"
    "OwogIE9iamVjdC5rZXlzKGYudGFncyB8fCB7fSkuc29ydCgpLmZvckVhY2goZnVuY3Rpb24oaykg"
    "eyB0aCArPSAnPG9wdGlvbiB2YWx1ZT0iJyArIGVzYyhrKSArICciPicgKyBlc2MoaykgKyAnICgn"
    "ICsgZi50YWdzW2tdICsgJyk8L29wdGlvbj4nOyB9KTsKICB0Zy5pbm5lckhUTUwgPSB0aDsgdGcu"
    "dmFsdWUgPSB0djsKfQpmdW5jdGlvbiBhcmNoU21hcnQoKSB7CiAgdmFyIHEgPSBkb2N1bWVudC5n"
    "ZXRFbGVtZW50QnlJZCgnYXJjaC1xJykudmFsdWUudHJpbSgpOwogIGlmICghcSkgcmV0dXJuIGFy"
    "Y2hMb2FkKHRydWUpOwogIGFyY2hNb2RlID0gJ3NtYXJ0JzsKICB2YXIgZWwgPSBkb2N1bWVudC5n"
    "ZXRFbGVtZW50QnlJZCgnYXJjaC1saXN0Jyk7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2Fy"
    "Y2gtbW9yZScpLmlubmVySFRNTCA9ICcnOwogIGVsLmlubmVySFRNTCA9ICc8ZGl2IGNsYXNzPSJl"
    "bXB0eSI+PHNwYW4gY2xhc3M9ImxvYWRlciI+PC9zcGFuPlNtYXJ0IHNlYXJjaC4uLjwvZGl2Pic7"
    "CiAgZmV0Y2goJy9hcmNoaXZlL3NlYXJjaCcsIHsgbWV0aG9kOiAnUE9TVCcsIGhlYWRlcnM6IHsg"
    "J0NvbnRlbnQtVHlwZSc6ICdhcHBsaWNhdGlvbi9qc29uJyB9LCBib2R5OiBKU09OLnN0cmluZ2lm"
    "eSh7IHF1ZXJ5OiBxLCBtYXJrZXQ6IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdhcmNoLW1hcmtl"
    "dCcpLnZhbHVlIH0pIH0pCiAgLnRoZW4oZnVuY3Rpb24ocikgeyByZXR1cm4gci5qc29uKCk7IH0p"
    "CiAgLnRoZW4oZnVuY3Rpb24oZCkgewogICAgaWYgKGQuZXJyb3IpIHRocm93IG5ldyBFcnJvcihk"
    "LmVycm9yKTsKICAgIHZhciBycyA9IGQucmVzdWx0cyB8fCBbXTsKICAgIGRvY3VtZW50LmdldEVs"
    "ZW1lbnRCeUlkKCdhcmNoLXRvdGFsJykudGV4dENvbnRlbnQgPSBycy5sZW5ndGggKyAnIHNtYXJ0"
    "IG1hdGNoZXMnOwogICAgdmFyIGh0bWwgPSAnJzsKICAgIGZvciAodmFyIGkgPSAwOyBpIDwgcnMu"
    "bGVuZ3RoOyBpKyspIGh0bWwgKz0gYXJjaENhcmQocnNbaV0pOwogICAgZWwuaW5uZXJIVE1MID0g"
    "aHRtbCB8fCAnPGRpdiBjbGFzcz0iZW1wdHkiPk5vdGhpbmcgcmVsZXZhbnQgZm91bmQgZm9yICIn"
    "ICsgZXNjKHEpICsgJyIuPC9kaXY+JzsKICB9KQogIC5jYXRjaChmdW5jdGlvbihlKSB7IGVsLmlu"
    "bmVySFRNTCA9ICc8ZGl2IGNsYXNzPSJlbXB0eSI+U2VhcmNoIGZhaWxlZDogJyArIGVzYyhlLm1l"
    "c3NhZ2UpICsgJzwvZGl2Pic7IH0pOwp9CmZ1bmN0aW9uIGFyY2hJbnNwaXJlKCkgeyBkb2N1bWVu"
    "dC5nZXRFbGVtZW50QnlJZCgnYXJjaC1zb3J0JykudmFsdWUgPSAncmFuZG9tJzsgZG9jdW1lbnQu"
    "Z2V0RWxlbWVudEJ5SWQoJ2FyY2gtcScpLnZhbHVlID0gJyc7IGFyY2hMb2FkKHRydWUpOyB9CmZ1"
    "bmN0aW9uIGFyY2hTZXRUYWcoaWQsIHRhZykgewogIGZldGNoKCcvYXJjaGl2ZS90YWcnLCB7IG1l"
    "dGhvZDogJ1BPU1QnLCBoZWFkZXJzOiB7ICdDb250ZW50LVR5cGUnOiAnYXBwbGljYXRpb24vanNv"
    "bicgfSwgYm9keTogSlNPTi5zdHJpbmdpZnkoeyBpZDogaWQsIHRhZzogdGFnIH0pIH0pLmNhdGNo"
    "KGZ1bmN0aW9uKCkge30pOwp9CmZ1bmN0aW9uIGFyY2hEZWxldGUoaWQpIHsKICBpZiAoIWNvbmZp"
    "cm0oJ0RlbGV0ZSB0aGlzIHRyZW5kIGZyb20gdGhlIGFyY2hpdmU/JykpIHJldHVybjsKICBmZXRj"
    "aCgnL2FyY2hpdmUvZGVsZXRlJywgeyBtZXRob2Q6ICdQT1NUJywgaGVhZGVyczogeyAnQ29udGVu"
    "dC1UeXBlJzogJ2FwcGxpY2F0aW9uL2pzb24nIH0sIGJvZHk6IEpTT04uc3RyaW5naWZ5KHsgaWQ6"
    "IGlkIH0pIH0pCiAgLnRoZW4oZnVuY3Rpb24oKSB7IHZhciBlID0gZG9jdW1lbnQuZ2V0RWxlbWVu"
    "dEJ5SWQoJ2FjLScgKyBpZCk7IGlmIChlKSBlLnJlbW92ZSgpOyB9KTsKfQpmdW5jdGlvbiBsb2Fk"
    "QXJjaGl2ZSgpIHsgYXJjaExvYWQodHJ1ZSk7IH0KaW5pdE1hcmtldHMoKTsKd2luZG93LnJhZGFy"
    "UmVhZHkgPSB0cnVlOwo8L3NjcmlwdD4KPC9ib2R5Pgo8L2h0bWw+Cg=="
)

@app.route("/")
def index():
    import base64
    return base64.b64decode(_HTML_B64).decode()

SCRAPER_URL = os.environ.get("SCRAPER_URL", "https://web-production-3d190.up.railway.app")

@app.route("/scrape", methods=["POST"])
def scrape():
    body = request.json or {}
    region = body.get("region", "NL")
    try:
        r = requests.post(
            SCRAPER_URL + "/scrape",
            json={"market": region, "region": region},
            headers={"Content-Type": "application/json"},
            timeout=25
        )
        # Check we actually got JSON back
        content_type = r.headers.get("content-type", "")
        if "json" not in content_type:
            print("[scraper proxy] Non-JSON response: {} {}".format(r.status_code, r.text[:100]))
            return jsonify({"items": [], "count": 0, "error": "Scraper returned non-JSON (status {})".format(r.status_code)})
        return jsonify(r.json())
    except requests.exceptions.Timeout:
        print("[scraper proxy] Timeout")
        return jsonify({"items": [], "count": 0, "error": "Scraper timed out"})
    except Exception as e:
        print("[scraper proxy error] {}".format(e))
        return jsonify({"items": [], "count": 0, "error": str(e)})


RADAR_MARKETS = {
    "NL": ("the Netherlands", "Dutch", "CBS, SCP, Motivaction, I&O Research, Ipsos I&O, EenVandaag Opiniepanel, plus lifestyle media such as LINDA., Libelle, Cosmopolitan.nl, VKmag, Grazia and Men's Health NL"),
    "NO": ("Norway", "Norwegian", "SSB, NRK, VG, Opinion, Norstat, Ipsos Norway, YouGov Norway, lifestyle media such as KK, Dagbladet and Aftenposten"),
    "SE": ("Sweden", "Swedish", "SCB, SOM-institutet, Novus, Kantar Sifo, Ipsos Sweden, YouGov Sweden, lifestyle media such as Aftonbladet, Expressen, Elle and Femina"),
    "DK": ("Denmark", "Danish", "Danmarks Statistik, Epinion, Voxmeter, Norstat, YouGov Denmark, Ugebladet, Berlingske, BT and DR"),
    "FI": ("Finland", "Finnish", "Tilastokeskus, Taloustutkimus, Kantar TNS, Yle, Helsingin Sanomat, Ilta-Sanomat, Me Naiset and Suomen Kuvalehti"),
    "PL": ("Poland", "Polish", "GUS, CBOS, IBRiS, Ipsos Polska, Kantar Polska, United Surveys, Onet, WP, Wysokie Obcasy and Interia"),
    "BE": ("Belgium", "Dutch and French", "Statbel, Sciensano surveys on lifestyle, imec digimeter, Ipsos Belgium, Indiville, VRT NWS, HLN, Het Nieuwsblad, RTBF, La Libre and Femmes d'aujourd'hui"),
}

def _radar_cached(market, day, language):
    conn = get_db()
    cur = db_cursor(conn)
    cur.execute("SELECT payload FROM research_radar WHERE market = " + PLACEHOLDER + " AND day = " + PLACEHOLDER + " AND language = " + PLACEHOLDER + " ORDER BY id DESC",
                (market, day, language))
    row = cur.fetchone()
    cur.close()
    conn.close()
    if row:
        try:
            return json.loads(dict(row)["payload"])
        except Exception:
            return None
    return None

@app.route("/research-radar", methods=["POST"])
def research_radar():
    """Recently published studies/surveys for one market, found via web search. Cached per market/day/language."""
    body = request.json or {}
    market = str(body.get("market") or "NL").upper()
    if market not in RADAR_MARKETS:
        market = "NL"
    language = str(body.get("language") or "English")[:40]
    force = bool(body.get("force"))
    day = datetime.now().strftime("%Y-%m-%d")
    if not force:
        cached = _radar_cached(market, day, language)
        if cached is not None:
            return jsonify({"items": cached, "market": market, "cached": True})
    country, local_lang, outlets = RADAR_MARKETS[market]
    prompt = (
        "You are a research scout for an unscripted TV format development team. Use web search to find studies, surveys, "
        "reports and statistics about {country} that were published in the last 14 days (today is {day}). "
        "Search in {local_lang} as well as English. Good sources include: {outlets}. Non-scientific sources (polls, "
        "PR surveys reported by media, magazine studies) are fine.\n\n"
        "Scope: how people live and feel, such as safety, money, happiness, relationships, family, work, loneliness, hobbies, "
        "pets, habits, quirky correlations and generational differences. Skip purely political, medical or academic-technical publications, "
        "and anything about crime, war or disasters. Prefer items a creative could turn into a format idea.\n\n"
        "Find 6 to 10 items. For each give the headline finding with concrete numbers, the publisher/source, the publication date and the URL of the page you found it on. "
        "Never invent items or URLs: only report what you actually found. Write title and finding in {out_lang}.\n\n"
        "Return ONLY a JSON object starting with {{ and ending with }}:\n"
        "{{\"items\":[{{\"title\":\"Short headline\",\"finding\":\"One or two sentences with the key numbers\",\"source\":\"Publisher or researcher\",\"date\":\"YYYY-MM-DD or as published\",\"url\":\"https://...\"}}]}}"
    ).format(country=country, day=day, local_lang=local_lang, outlets=outlets, out_lang=language)
    try:
        messages = [{"role": "user", "content": prompt}]
        text = ""
        for _ in range(3):
            resp = client.messages.create(
                model=MODEL,
                max_tokens=4000,
                tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 8}],
                messages=messages,
            )
            text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
            if resp.stop_reason == "pause_turn":
                messages = [{"role": "user", "content": prompt}, {"role": "assistant", "content": resp.content}]
                continue
            break
        cleaned = text.replace("```json", "").replace("```", "")
        data = None
        decoder = json.JSONDecoder()
        starts = [m.start() for m in re.finditer(r'\{\s*"items"', cleaned)] or [m.start() for m in re.finditer(r'\{', cleaned)]
        for st in starts:
            try:
                data, _ = decoder.raw_decode(cleaned[st:])
                break
            except ValueError:
                continue
        if not isinstance(data, dict):
            print("[research-radar] unparsable output: {}".format(text[:300]))
            return jsonify({"items": [], "market": market, "error": "Could not read the search result, try Scan studies again"})
        items = []
        for it in data.get("items", []):
            if it.get("title") and str(it.get("url", "")).startswith("http"):
                items.append({k: str(it.get(k) or "")[:400] for k in ("title", "finding", "source", "date", "url")})
        if items:
            conn = get_db()
            cur = db_cursor(conn)
            cur.execute("INSERT INTO research_radar (market, day, language, payload, created_at) VALUES (" + ",".join([PLACEHOLDER] * 5) + ")",
                        (market, day, language, json.dumps(items), datetime.now().strftime("%Y-%m-%d %H:%M")))
            conn.commit()
            cur.close()
            conn.close()
        return jsonify({"items": items, "market": market, "cached": False})
    except Exception as e:
        print("[research-radar] {}".format(e))
        return jsonify({"items": [], "market": market, "error": str(e)})

@app.route("/research")
def research():
    items = gather_research()
    return jsonify({"items": items, "count": len(items)})

@app.route("/formats-db")
def formats_db():
    """Return all formats from the Google Sheet."""
    formats = get_formats_from_sheet()
    return jsonify({"formats": formats, "count": len(formats)})

@app.route("/match-trend", methods=["POST"])
def match_trend():
    """Find matching formats from the database for a given trend."""
    body = request.json or {}
    trend_name = body.get("name", "")
    trend_desc = body.get("desc", "")
    formats = get_formats_from_sheet()
    if not formats:
        return jsonify({"matches": [], "error": "Could not load format database"})
    matches = match_formats_to_trend(trend_name, trend_desc, formats)
    return jsonify({"matches": matches})


@app.route("/feedback/format", methods=["POST"])
def feedback_format():
    """Store a thumbs up/down (+ optional reason) on a generated format idea. One vote per idea per market."""
    b = request.json or {}
    title = str(b.get("title") or "").strip()[:200]
    vote = 1 if b.get("vote") == 1 else (-1 if b.get("vote") == -1 else 0)
    market = str(b.get("market") or "NL").upper()[:2]
    if not title:
        return jsonify({"error": "No title"}), 400
    conn = get_db()
    cur = db_cursor(conn)
    cur.execute("DELETE FROM idea_feedback WHERE market = " + PLACEHOLDER + " AND title = " + PLACEHOLDER, (market, title))
    if vote:
        cur.execute("INSERT INTO idea_feedback (market, title, logline, hook, channel, trend_basis, vote, reason, created_at) VALUES (" + ",".join([PLACEHOLDER] * 9) + ")",
                    (market, title, str(b.get("logline") or "")[:400], str(b.get("hook") or "")[:400], str(b.get("channel") or "")[:120],
                     str(b.get("trendBasis") or "")[:300], vote, str(b.get("reason") or "")[:300], datetime.now().strftime("%Y-%m-%d %H:%M")))
    conn.commit()
    cur.close()
    conn.close()
    return jsonify({"status": "ok"})

def feedback_context(market):
    """Build a prompt section from past thumbs up/down, market-specific first."""
    try:
        conn = get_db()
        cur = db_cursor(conn)
        cur.execute("SELECT * FROM idea_feedback ORDER BY id DESC LIMIT 400")
        rows = [dict(r) for r in cur.fetchall()]
        cur.close()
        conn.close()
    except Exception as e:
        print("[feedback] {}".format(e))
        return ""
    if not rows:
        return ""
    rows.sort(key=lambda r: 0 if r["market"] == market else 1)
    liked = [r for r in rows if r["vote"] == 1][:10]
    disliked = [r for r in rows if r["vote"] == -1][:10]
    def line(r):
        out = '- "{}": {}'.format(r["title"], r.get("logline") or "")
        if r["market"] != market:
            out += " [{}]".format(r["market"])
        if r.get("reason"):
            out += " (reason: {})".format(r["reason"])
        return out
    txt = "\n\nTEAM FEEDBACK ON EARLIER IDEAS (learn from it; never repeat these ideas):\n"
    if liked:
        txt += "Ideas the team LIKED (what qualities do they share? aim for that quality, with new ideas):\n" + "\n".join(line(r) for r in liked) + "\n"
    if disliked:
        txt += "Ideas the team DISLIKED (avoid these patterns and the stated reasons):\n" + "\n".join(line(r) for r in disliked) + "\n"
    return txt

@app.route("/generate-formats", methods=["POST"])
def generate_formats():
    """Generate format ideas using saved trends + catalogue context."""
    body = request.json or {}
    saved_trends = body.get("trends", [])
    if not saved_trends:
        return jsonify({"error": "No trends provided"})
    MARKET_INFO = {
        "NL": ("the Netherlands", "NPO1, RTL4, SBS6, Videoland, Netflix NL"),
        "NO": ("Norway", "NRK1, TV 2, TVNorge, Discovery+, Netflix NO"),
        "SE": ("Sweden", "SVT1, TV4, Kanal 5, Viaplay, Netflix SE"),
        "DK": ("Denmark", "DR1, TV 2, Kanal 5, Discovery+, Netflix DK"),
        "FI": ("Finland", "Yle TV1, MTV3, Nelonen, Ruutu, Netflix FI"),
        "PL": ("Poland", "TVN, Polsat, TVP1, Player, Netflix PL"),
        "BE": ("Belgium", "VRT, VTM, Play4, RTBF, RTL-TVI, Streamz, Netflix BE"),
    }
    market_code = str(body.get("market") or "NL").upper()
    market_name, market_channels = MARKET_INFO.get(market_code, MARKET_INFO["NL"])
    out_language = str(body.get("language") or "English")[:40]

    # Load catalogue for context
    formats = get_formats_from_sheet()

    # Build catalogue summary for Claude
    catalogue_context = ""
    if formats:
        # Genre distribution
        genres = {}
        topics = []
        for f in formats:
            g = f.get("genre", "").strip()
            if g:
                genres[g] = genres.get(g, 0) + 1
            t = f.get("topic", "").strip()
            if t:
                topics.append(t)
        genre_summary = ", ".join(["{} ({})".format(g, c) for g, c in sorted(genres.items(), key=lambda x: -x[1])[:8]])
        # Sample of existing titles + synopses
        sample = formats[:40]
        catalogue_sample = "\n".join([
            "- {} [{}]: {}".format(f["title"], f["genre"], f["synopsis"][:100])
            for f in sample if f["title"]
        ])
        catalogue_context = (
            "\n\nYour existing format catalogue context ({} formats):\n"
            "Genre breakdown: {}\n\n"
            "Sample of existing formats:\n{}\n\n"
            "Use this catalogue to:\n"
            "1. Understand the team's style, tone and genre preferences\n"
            "2. Avoid duplicating concepts already in the catalogue\n"
            "3. Identify genuine white spaces and fresh angles\n"
            "4. Generate ideas that feel like they belong in this catalogue"
        ).format(len(formats), genre_summary, catalogue_sample)

    # Build trend list
    trend_list = "\n".join([
        "{}. \"{}\": {}{}".format(
            i+1, t.get("name",""), t.get("desc",""),
            " [tag: {}]".format(t.get("tag")) if t.get("tag") else ""
        )
        for i, t in enumerate(saved_trends)
    ])

    prompt = (
        "You are a senior unscripted TV format developer. Target market: {market} (typical channels: {channels})."
        "{}"
        "\n\nGenerate first format ideas inspired by these cultural trends spotted in {market} media today:\n\n{}\n\n"
        "Write all output text in {language}.\n\n"
        "Return ONLY a JSON object starting with {{ ending with }}:\n"
        "{{\"formats\":[{{\"title\":\"Format title\",\"logline\":\"One punchy sentence.\","
        "\"trendBasis\":\"Which trend(s)\",\"hook\":\"What makes this emotionally compelling for Dutch audience?\","
        "\"channel\":\"a fitting local broadcaster or streamer\",\"whyNew\":\"One sentence on why this fills a gap in the catalogue\"}}]}}\n\n"
        "Generate exactly 3 specific, pitchable format concepts. Make them feel fresh and distinct from the existing catalogue."
    ).format(catalogue_context, trend_list, market=market_name, channels=market_channels, language=out_language) + feedback_context(market_code)

    try:
        message = client.messages.create(
            model=MODEL,
            max_tokens=1400,
            messages=[{"role": "user", "content": prompt}]
        )
        text = message.content[0].text
        cleaned = text.replace("```json\n", "").replace("```\n", "").replace("```", "").strip()
        match = re.search(r'\{[\s\S]*\}', cleaned)
        if not match:
            return jsonify({"error": "No JSON in response"})
        result = json.loads(match.group(0))
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)})

@app.route("/chat", methods=["POST"])
def chat():
    body = request.json
    message = client.messages.create(
        model=MODEL,
        max_tokens=body.get("max_tokens", 2500),
        messages=body.get("messages", [])
    )
    return jsonify({"content": [{"type": "text", "text": message.content[0].text}]})

@app.route("/archive/save", methods=["POST"])
def archive_save():
    body = request.json
    conn = get_db()
    cur = db_cursor(conn)
    ph = ",".join([PLACEHOLDER] * 10)
    cur.execute(
        "INSERT INTO saved_trends (name, desc, momentum, signals, source_labels, source_links, format_hint, tag, region, saved_at) VALUES (" + ph + ")",
        (body.get("name"), body.get("desc"), body.get("momentum"), body.get("signals"),
         json.dumps(body.get("source_labels", [])), json.dumps(body.get("source_links", [])),
         body.get("format_hint"), body.get("tag", ""), body.get("region", "NL"),
         datetime.now().strftime("%Y-%m-%d %H:%M"))
    )
    conn.commit()
    cur.close()
    conn.close()
    return jsonify({"status": "ok"})

@app.route("/archive/dates")
def archive_dates():
    conn = get_db()
    cur = db_cursor(conn)
    cur.execute("SELECT substr(saved_at, 1, 10) as date, COUNT(*) as count FROM saved_trends GROUP BY date ORDER BY date DESC")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return jsonify({"dates": [{"date": r["date"], "count": r["count"]} for r in rows]})

@app.route("/archive/by-date")
def archive_by_date():
    date = request.args.get("date", "")
    conn = get_db()
    cur = db_cursor(conn)
    cur.execute("SELECT * FROM saved_trends WHERE substr(saved_at, 1, 10) = " + PLACEHOLDER + " ORDER BY saved_at DESC", (date,))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return jsonify({"trends": [dict(r) for r in rows]})


def _market_of(t):
    r = (t.get("region") or "NL").upper()
    return r if r in ("NL","NO","SE","DK","FI","PL","BE") else "NL"

@app.route("/archive/list")
def archive_list():
    """Browse/filter the whole archive: keyword, market, momentum, tag, sort, paging."""
    q = (request.args.get("q") or "").strip().lower()
    market = (request.args.get("market") or "").upper()
    momentum = (request.args.get("momentum") or "").lower()
    tag = (request.args.get("tag") or "").strip().lower()
    sort = request.args.get("sort") or "new"
    limit = min(int(request.args.get("limit") or 30), 100)
    offset = int(request.args.get("offset") or 0)
    conn = get_db()
    cur = db_cursor(conn)
    cur.execute("SELECT * FROM saved_trends ORDER BY saved_at DESC")
    rows = [dict(r) for r in cur.fetchall()]
    cur.close()
    conn.close()
    for t in rows:
        t["market"] = _market_of(t)
        try:
            t["links"] = json.loads(t.get("source_links") or "[]")
        except Exception:
            t["links"] = []
    facets = {"markets": {}, "momentum": {}, "tags": {}}
    for t in rows:
        facets["markets"][t["market"]] = facets["markets"].get(t["market"], 0) + 1
        m = (t.get("momentum") or "").lower()
        if m:
            facets["momentum"][m] = facets["momentum"].get(m, 0) + 1
        tg = (t.get("tag") or "").strip()
        if tg:
            facets["tags"][tg] = facets["tags"].get(tg, 0) + 1
    def keep(t):
        if market and t["market"] != market: return False
        if momentum and (t.get("momentum") or "").lower() != momentum: return False
        if tag and (t.get("tag") or "").strip().lower() != tag: return False
        if q:
            blob = " ".join(str(t.get(k) or "") for k in ("name","desc","signals","format_hint","tag")).lower()
            if not all(w in blob for w in q.split()): return False
        return True
    rows = [t for t in rows if keep(t)]
    if sort == "old":
        rows.sort(key=lambda t: t.get("saved_at") or "")
    elif sort == "random":
        import random
        random.shuffle(rows)
    total = len(rows)
    out = []
    for t in rows[offset:offset+limit]:
        out.append({k: t.get(k) for k in ("id","name","desc","momentum","signals","format_hint","tag","saved_at","market","links")})
    return jsonify({"trends": out, "total": total, "facets": facets})

@app.route("/archive/tag", methods=["POST"])
def archive_tag():
    body = request.json or {}
    conn = get_db()
    cur = db_cursor(conn)
    cur.execute("UPDATE saved_trends SET tag = " + PLACEHOLDER + " WHERE id = " + PLACEHOLDER,
                ((body.get("tag") or "")[:60], body.get("id")))
    conn.commit()
    cur.close()
    conn.close()
    return jsonify({"status": "ok"})

@app.route("/archive/delete", methods=["POST"])
def archive_delete():
    body = request.json or {}
    conn = get_db()
    cur = db_cursor(conn)
    cur.execute("DELETE FROM saved_trends WHERE id = " + PLACEHOLDER, (body.get("id"),))
    conn.commit()
    cur.close()
    conn.close()
    return jsonify({"status": "ok"})

@app.route("/archive/search", methods=["POST"])
def archive_search():
    """Semantic search across all saved trends using Claude."""
    body = request.json or {}
    query = body.get("query", "").strip()
    if not query:
        return jsonify({"results": []})

    # Load all saved trends from the database
    conn = get_db()
    cur = db_cursor(conn)
    cur.execute("SELECT * FROM saved_trends ORDER BY saved_at DESC")
    rows = cur.fetchall()
    cur.close()
    conn.close()

    if not rows:
        return jsonify({"results": [], "message": "No trends in archive yet."})

    all_trends = [dict(r) for r in rows]
    mk = str(body.get("market") or "").upper()
    if mk:
        all_trends = [t for t in all_trends if _market_of(t) == mk]
    all_trends = all_trends[:300]
    if not all_trends:
        return jsonify({"results": [], "message": "No trends for this market yet."})

    # Build trend list for Claude
    trend_list = "\n".join([
        "{}. [{}] {}: {}".format(
            i+1,
            t.get("saved_at", "")[:10],
            t.get("name", ""),
            t.get("desc", "")[:200]
        )
        for i, t in enumerate(all_trends)
    ])

    prompt = (
        "You are a TV format development assistant helping a TV production company search their multi-market trend archive.\n\n"
        "Search query: \"{}\"\n\n"
        "Saved trends archive:\n{}\n\n"
        "Find the trends most relevant to the search query. Think semantically — if someone searches "
        "'loneliness' also consider trends about isolation, disconnection, social anxiety, community loss etc. "
        "If someone searches a format concept like 'families under pressure', find trends about work-life balance, "
        "parenting stress, financial anxiety etc.\n\n"
        "Return ONLY a JSON object starting with {{ ending with }}:\n"
        "{{\"results\":[{{\"index\":1,\"relevance\":\"One sentence explaining why this trend is relevant to the query\"}}]}}\n\n"
        "Return the top 8 most relevant trends by their index number. If fewer than 8 are relevant, return only those. "
        "If nothing is relevant, return an empty results array."
    ).format(query, trend_list)

    try:
        message = client.messages.create(
            model=MODEL,
            max_tokens=900,
            messages=[{"role": "user", "content": prompt}]
        )
        text = message.content[0].text
        cleaned = text.replace("```json\n", "").replace("```\n", "").replace("```", "").strip()
        match = re.search(r'\{[\s\S]*\}', cleaned)
        if not match:
            return jsonify({"results": [], "message": "No results found."})
        result = json.loads(match.group(0))
        raw_results = result.get("results", [])

        # Enrich results with full trend data
        enriched = []
        for r in raw_results:
            idx = r.get("index", 0) - 1
            if 0 <= idx < len(all_trends):
                trend = dict(all_trends[idx])
                trend["relevance"] = r.get("relevance", "")
                trend["market"] = _market_of(trend)
                try:
                    trend["links"] = json.loads(trend.get("source_links") or "[]")
                except Exception:
                    trend["links"] = []
                enriched.append(trend)

        return jsonify({"results": enriched, "count": len(enriched)})
    except Exception as e:
        return jsonify({"error": str(e), "results": []})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
