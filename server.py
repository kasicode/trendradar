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
    "NCk7IGNvbG9yOnZhcigtLXRleHQpOyBvdXRsaW5lOm5vbmU7IG1pbi13aWR0aDoxNjBweDsgfQou"
    "aWRlYS1zZXQgeyBtYXJnaW4tYm90dG9tOiAyMnB4OyB9Ci5pZGVhLXNldC1oZWFkIHsgcGFkZGlu"
    "ZzogMTBweCAxMnB4OyBib3JkZXItcmFkaXVzOiAxMHB4OyBiYWNrZ3JvdW5kOiByZ2JhKDEyNCw1"
    "OCwyMzcsMC4xMCk7IGJvcmRlcjogMXB4IHNvbGlkIHJnYmEoMTI0LDU4LDIzNywwLjMwKTsgbWFy"
    "Z2luLWJvdHRvbTogMTBweDsgfQouaWRlYS1zZXQtbGFiZWwgeyBmb250LXNpemU6IDlweDsgZm9u"
    "dC13ZWlnaHQ6IDYwMDsgdGV4dC10cmFuc2Zvcm06IHVwcGVyY2FzZTsgbGV0dGVyLXNwYWNpbmc6"
    "IC44cHg7IGNvbG9yOiB2YXIoLS1tdXRlZCk7IH0KLmlkZWEtc2V0LW5hbWUgeyBmb250LXNpemU6"
    "IDE0cHg7IGZvbnQtd2VpZ2h0OiA2MDA7IGNvbG9yOiAjZmZmOyBtYXJnaW4tdG9wOiAycHg7IH0K"
    "LmlkZWEtc2V0LWRlc2MgeyBmb250LXNpemU6IDExcHg7IGNvbG9yOiB2YXIoLS1tdXRlZCk7IG1h"
    "cmdpbi10b3A6IDRweDsgbGluZS1oZWlnaHQ6IDEuNTsgfQo8L3N0eWxlPgo8L2hlYWQ+Cjxib2R5"
    "PgoKPGRpdiBjbGFzcz0ic2lkZWJhciI+CiAgPGRpdiBjbGFzcz0ic2lkZWJhci1sb2dvIj4KICAg"
    "IDxkaXYgY2xhc3M9Im5hbWUiPlRyZW50cmFkYXI8L2Rpdj4KICAgIDxkaXYgY2xhc3M9InRhZ2xp"
    "bmUiPkN1bHR1cmFsIHNpZ25hbCBpbnRlbGxpZ2VuY2U8L2Rpdj4KICA8L2Rpdj4KICA8ZGl2IGNs"
    "YXNzPSJzaWRlYmFyLXNlY3Rpb24iPgogICAgPGRpdiBjbGFzcz0ic2lkZWJhci1zZWN0aW9uLWxh"
    "YmVsIj5WaWV3czwvZGl2PgogICAgPGRpdiBjbGFzcz0ibmF2LWl0ZW0gYWN0aXZlIiBpZD0ibmF2"
    "LWQiIG9uY2xpY2s9InN3aXRjaFZpZXcoJ2Rhc2hib2FyZCcpIj4KICAgICAgPHNwYW4gY2xhc3M9"
    "Im5hdi1kb3QiPjwvc3Bhbj4gRGFzaGJvYXJkCiAgICA8L2Rpdj4KICAgIDxkaXYgY2xhc3M9Im5h"
    "di1pdGVtIiBpZD0ibmF2LWEiIG9uY2xpY2s9InN3aXRjaFZpZXcoJ2FyY2hpdmUnKSI+CiAgICAg"
    "IDxzcGFuIGNsYXNzPSJuYXYtZG90Ij48L3NwYW4+IEFyY2hpdmUKICAgIDwvZGl2PgogIDwvZGl2"
    "PgogIDxkaXYgY2xhc3M9InNpZGViYXItc291cmNlcyI+CiAgICA8ZGl2IGNsYXNzPSJzaWRlYmFy"
    "LXNvdXJjZXMtbGFiZWwiPkFjdGl2ZSBzb3VyY2VzPC9kaXY+CiAgICA8ZGl2IGlkPSJzcmMtcGls"
    "bHMiPjwvZGl2PgogIDwvZGl2Pgo8L2Rpdj4KCjxkaXYgY2xhc3M9Im1haW4iPgogIDxkaXYgY2xh"
    "c3M9InRvcGJhciI+CiAgICA8ZGl2IGNsYXNzPSJ0b3BiYXItdGl0bGUiIGlkPSJwYWdlLXRpdGxl"
    "Ij5EYXNoYm9hcmQ8L2Rpdj4KICAgIDxkaXYgY2xhc3M9InRvcGJhci1yaWdodCIgaWQ9InNjYW4t"
    "Y29udHJvbHMiPgogICAgICA8c2VsZWN0IGNsYXNzPSJzZWwiIGlkPSJyZWdpb24tc2VsIiBvbmNo"
    "YW5nZT0ib25NYXJrZXRDaGFuZ2UoKSI+PC9zZWxlY3Q+CiAgICAgIDxzZWxlY3QgY2xhc3M9InNl"
    "bCIgaWQ9Imxhbmctc2VsIiB0aXRsZT0iT3V0cHV0IGxhbmd1YWdlIj4KICAgICAgICA8b3B0aW9u"
    "IHZhbHVlPSJlbiI+T3V0cHV0OiBFbmdsaXNoPC9vcHRpb24+CiAgICAgICAgPG9wdGlvbiB2YWx1"
    "ZT0ibG9jYWwiPk91dHB1dDogbG9jYWwgbGFuZ3VhZ2U8L29wdGlvbj4KICAgICAgPC9zZWxlY3Q+"
    "CiAgICAgIDxzZWxlY3QgY2xhc3M9InNlbCIgaWQ9Imhvcml6b24tc2VsIj4KICAgICAgICA8b3B0"
    "aW9uIHZhbHVlPSJlbWVyZ2luZyI+RW1lcmdpbmc8L29wdGlvbj4KICAgICAgICA8b3B0aW9uIHZh"
    "bHVlPSJyaXNpbmciPlJpc2luZzwvb3B0aW9uPgogICAgICAgIDxvcHRpb24gdmFsdWU9ImFsbCI+"
    "QWxsIHNpZ25hbHM8L29wdGlvbj4KICAgICAgPC9zZWxlY3Q+CiAgICAgIDxidXR0b24gY2xhc3M9"
    "InNjYW4tYnRuIiBpZD0ic2Nhbi1idG4iIG9uY2xpY2s9InJ1blNjYW4oKSI+U2NhbiBub3c8L2J1"
    "dHRvbj4KICAgIDwvZGl2PgogIDwvZGl2PgoKICA8ZGl2IGNsYXNzPSJjb250ZW50Ij4KICAgIDxk"
    "aXYgaWQ9InZpZXctZGFzaGJvYXJkIj4KICAgICAgPGRpdiBjbGFzcz0ic3RhdHVzLWJhciI+CiAg"
    "ICAgICAgPGRpdiBjbGFzcz0ic3RhdHVzLWRvdCIgaWQ9InN0YXR1cy1kb3QiPjwvZGl2PgogICAg"
    "ICAgIDxzcGFuIGlkPSJzdGF0dXMtdGV4dCI+UmVhZHkgdG8gc2Nhbjwvc3Bhbj4KICAgICAgICA8"
    "c3BhbiBpZD0iaGVhZGxpbmUtY291bnQiIHN0eWxlPSJjb2xvcjpyZ2JhKDI1NSwyNTUsMjU1LDAu"
    "MikiPjwvc3Bhbj4KICAgICAgPC9kaXY+CiAgICAgIDxkaXYgY2xhc3M9InByb2dyZXNzLWJhciI+"
    "PGRpdiBjbGFzcz0icHJvZ3Jlc3MtZmlsbCIgaWQ9InByb2dyZXNzLWZpbGwiPjwvZGl2PjwvZGl2"
    "PgogICAgICA8ZGl2IGlkPSJlcnItYm94Ij48L2Rpdj4KCiAgICAgIDxkaXYgY2xhc3M9ImdyaWQt"
    "MyI+CiAgICAgICAgPGRpdj4KICAgICAgICAgIDxkaXYgY2xhc3M9ImNhcmQiPgogICAgICAgICAg"
    "ICA8ZGl2IGNsYXNzPSJjYXJkLWhlYWRlciIgc3R5bGU9InBhZGRpbmctYm90dG9tOjAiPgogICAg"
    "ICAgICAgICAgIDxkaXYgY2xhc3M9InRhYnMiPgogICAgICAgICAgICAgICAgPGJ1dHRvbiBjbGFz"
    "cz0idGFiLWJ0biBhY3RpdmUiIGlkPSJ0YWItdCIgb25jbGljaz0ic3dpdGNoVGFiKCd0cmVuZHMn"
    "KSI+Q3VsdHVyYWwgdHJlbmRzPC9idXR0b24+CiAgICAgICAgICAgICAgICA8YnV0dG9uIGNsYXNz"
    "PSJ0YWItYnRuIiBpZD0idGFiLWYiIG9uY2xpY2s9InN3aXRjaFRhYignZm9ybWF0cycpIj5Gb3Jt"
    "YXQgaWRlYXM8L2J1dHRvbj4KICAgICAgICAgICAgICA8L2Rpdj4KICAgICAgICAgICAgPC9kaXY+"
    "CiAgICAgICAgICAgIDxkaXYgY2xhc3M9ImNhcmQtYm9keSI+CiAgICAgICAgICAgICAgPGRpdiBp"
    "ZD0icGFuZS10cmVuZHMiPjxkaXYgaWQ9InRyZW5kcy1saXN0Ij48ZGl2IGNsYXNzPSJlbXB0eSI+"
    "UHJlc3MgIlNjYW4gbm93IiB0byBkZXRlY3QgdHJlbmRzLjwvZGl2PjwvZGl2PjwvZGl2PgogICAg"
    "ICAgICAgICAgIDxkaXYgaWQ9InBhbmUtZm9ybWF0cyIgc3R5bGU9ImRpc3BsYXk6bm9uZSI+CiAg"
    "ICAgICAgICAgICAgICA8ZGl2IGlkPSJmb3JtYXRzLWxpc3QiPjxkaXYgY2xhc3M9ImVtcHR5Ij5T"
    "YXZlIGEgdHJlbmQsIHRoZW4gcHJlc3MgIkdlbmVyYXRlIGlkZWFzIiBuZXh0IHRvIGl0LjwvZGl2"
    "PjwvZGl2PgogICAgICAgICAgICAgIDwvZGl2PgogICAgICAgICAgICA8L2Rpdj4KICAgICAgICAg"
    "IDwvZGl2PgogICAgICAgIDwvZGl2PgoKICAgICAgICA8ZGl2PgogICAgICAgICAgPGRpdiBjbGFz"
    "cz0iY2FyZCI+CiAgICAgICAgICAgIDxkaXYgY2xhc3M9ImNhcmQtaGVhZGVyIj48ZGl2IGNsYXNz"
    "PSJjYXJkLXRpdGxlIiBpZD0icmFkYXItdGl0bGUiPlJlc2VhcmNoIHJhZGFyICZtZGFzaDsgbmV3"
    "IHN0dWRpZXM8L2Rpdj48YnV0dG9uIGNsYXNzPSJzY2FuLWJ0biIgc3R5bGU9InBhZGRpbmc6NHB4"
    "IDEwcHg7Zm9udC1zaXplOjExcHgiIG9uY2xpY2s9ImxvYWRSYWRhcih0cnVlKSI+U2NhbiBzdHVk"
    "aWVzPC9idXR0b24+PC9kaXY+CiAgICAgICAgICAgIDxkaXYgY2xhc3M9ImNhcmQtYm9keSI+PGRp"
    "diBpZD0icmVzZWFyY2gtZmVlZCI+PGRpdiBjbGFzcz0iZW1wdHkiPlJlc2VhcmNoIGxvYWRzIHdo"
    "ZW4geW91IHNjYW4uPC9kaXY+PC9kaXY+PC9kaXY+CiAgICAgICAgICA8L2Rpdj4KICAgICAgICA8"
    "L2Rpdj4KCiAgICAgICAgPGRpdj4KICAgICAgICAgIDxkaXYgY2xhc3M9ImNhcmQiIHN0eWxlPSJt"
    "YXJnaW4tYm90dG9tOjE2cHgiPgogICAgICAgICAgICA8ZGl2IGNsYXNzPSJjYXJkLWhlYWRlciI+"
    "PGRpdiBjbGFzcz0iY2FyZC10aXRsZSI+U2F2ZWQgdHJlbmRzPC9kaXY+PC9kaXY+CiAgICAgICAg"
    "ICAgIDxkaXYgY2xhc3M9ImNhcmQtYm9keSI+CiAgICAgICAgICAgICAgPGRpdiBpZD0ic2F2ZWQt"
    "bGlzdCIgc3R5bGU9Im1heC1oZWlnaHQ6MzR2aDtvdmVyZmxvdy15OmF1dG8iPjxkaXYgY2xhc3M9"
    "ImVtcHR5Ij5ObyBzYXZlZCB0cmVuZHMgeWV0LjwvZGl2PjwvZGl2PgogICAgICAgICAgICA8L2Rp"
    "dj4KICAgICAgICAgIDwvZGl2PgogICAgICAgICAgPGRpdiBjbGFzcz0iY2FyZCI+CiAgICAgICAg"
    "ICAgIDxkaXYgY2xhc3M9ImNhcmQtaGVhZGVyIj48ZGl2IGNsYXNzPSJjYXJkLXRpdGxlIj5MaXZl"
    "IGhlYWRsaW5lczwvZGl2PjwvZGl2PgogICAgICAgICAgICA8ZGl2IGNsYXNzPSJjYXJkLWJvZHki"
    "PjxkaXYgaWQ9InNpZ25hbC1mZWVkIj48ZGl2IGNsYXNzPSJlbXB0eSI+SGVhZGxpbmVzIGFwcGVh"
    "ciBhZnRlciBzY2FubmluZy48L2Rpdj48L2Rpdj48L2Rpdj4KICAgICAgICAgIDwvZGl2PgogICAg"
    "ICAgIDwvZGl2PgogICAgICA8L2Rpdj4KCiAgICA8L2Rpdj4KCiAgICA8ZGl2IGlkPSJ2aWV3LWFy"
    "Y2hpdmUiIHN0eWxlPSJkaXNwbGF5Om5vbmUiPgogICAgICA8ZGl2IGlkPSJhcmNoaXZlLWVyciI+"
    "PC9kaXY+CiAgICAgIDxkaXYgY2xhc3M9ImNhcmQiIHN0eWxlPSJtYXJnaW4tYm90dG9tOjE2cHgi"
    "PgogICAgICAgIDxkaXYgY2xhc3M9ImNhcmQtaGVhZGVyIj48ZGl2IGNsYXNzPSJjYXJkLXRpdGxl"
    "Ij5UcmVuZCBhcmNoaXZlPC9kaXY+PGRpdiBpZD0iYXJjaC10b3RhbCIgc3R5bGU9ImZvbnQtc2l6"
    "ZToxMXB4O2NvbG9yOnZhcigtLW11dGVkKSI+PC9kaXY+PC9kaXY+CiAgICAgICAgPGRpdiBjbGFz"
    "cz0iY2FyZC1ib2R5IiBzdHlsZT0icGFkZGluZzoxNHB4IDE2cHgiPgogICAgICAgICAgPGRpdiBz"
    "dHlsZT0iZGlzcGxheTpmbGV4O2dhcDoxMHB4O2FsaWduLWl0ZW1zOmNlbnRlcjtmbGV4LXdyYXA6"
    "d3JhcCI+CiAgICAgICAgICAgIDxpbnB1dCBpZD0iYXJjaC1xIiB0eXBlPSJ0ZXh0IiBwbGFjZWhv"
    "bGRlcj0iU2VhcmNoIHdvcmRzLCBvciBkZXNjcmliZSBhIGNvbmNlcHQgZm9yIHNtYXJ0IHNlYXJj"
    "aC4uLiIKICAgICAgICAgICAgICBzdHlsZT0iZmxleDoxO21pbi13aWR0aDoyMjBweDtmb250LXNp"
    "emU6MTNweDtwYWRkaW5nOjlweCAxNHB4O2JvcmRlci1yYWRpdXM6OHB4O2JvcmRlcjoxcHggc29s"
    "aWQgdmFyKC0tYm9yZGVyMik7YmFja2dyb3VuZDpyZ2JhKDI1NSwyNTUsMjU1LDAuMDQpO2NvbG9y"
    "OnZhcigtLXRleHQpO291dGxpbmU6bm9uZSIKICAgICAgICAgICAgICBvbmlucHV0PSJhcmNoRGVi"
    "b3VuY2UoKSIgb25rZXlkb3duPSJpZihldmVudC5rZXk9PT0nRW50ZXInKWFyY2hTbWFydCgpIiAv"
    "PgogICAgICAgICAgICA8YnV0dG9uIGNsYXNzPSJzY2FuLWJ0biIgb25jbGljaz0iYXJjaFNtYXJ0"
    "KCkiPlNtYXJ0IHNlYXJjaDwvYnV0dG9uPgogICAgICAgICAgICA8YnV0dG9uIGNsYXNzPSJzY2Fu"
    "LWJ0biIgc3R5bGU9ImJhY2tncm91bmQ6cmdiYSgyNTUsMjU1LDI1NSwwLjA4KSIgb25jbGljaz0i"
    "YXJjaEluc3BpcmUoKSI+SW5zcGlyZSBtZTwvYnV0dG9uPgogICAgICAgICAgPC9kaXY+CiAgICAg"
    "ICAgICA8ZGl2IHN0eWxlPSJkaXNwbGF5OmZsZXg7Z2FwOjhweDtmbGV4LXdyYXA6d3JhcDttYXJn"
    "aW4tdG9wOjEycHgiPgogICAgICAgICAgICA8c2VsZWN0IGNsYXNzPSJzZWwiIGlkPSJhcmNoLW1h"
    "cmtldCIgb25jaGFuZ2U9ImFyY2hMb2FkKHRydWUpIj48L3NlbGVjdD4KICAgICAgICAgICAgPHNl"
    "bGVjdCBjbGFzcz0ic2VsIiBpZD0iYXJjaC1tb21lbnR1bSIgb25jaGFuZ2U9ImFyY2hMb2FkKHRy"
    "dWUpIj4KICAgICAgICAgICAgICA8b3B0aW9uIHZhbHVlPSIiPkFsbCBtb21lbnR1bTwvb3B0aW9u"
    "PjxvcHRpb24gdmFsdWU9ImVtZXJnaW5nIj5FbWVyZ2luZzwvb3B0aW9uPjxvcHRpb24gdmFsdWU9"
    "InJpc2luZyI+UmlzaW5nPC9vcHRpb24+PG9wdGlvbiB2YWx1ZT0iZXN0YWJsaXNoZWQiPkVzdGFi"
    "bGlzaGVkPC9vcHRpb24+PG9wdGlvbiB2YWx1ZT0ic2hpZnRpbmciPlNoaWZ0aW5nPC9vcHRpb24+"
    "CiAgICAgICAgICAgIDwvc2VsZWN0PgogICAgICAgICAgICA8c2VsZWN0IGNsYXNzPSJzZWwiIGlk"
    "PSJhcmNoLXRhZyIgb25jaGFuZ2U9ImFyY2hMb2FkKHRydWUpIj48b3B0aW9uIHZhbHVlPSIiPkFs"
    "bCB0YWdzPC9vcHRpb24+PC9zZWxlY3Q+CiAgICAgICAgICAgIDxzZWxlY3QgY2xhc3M9InNlbCIg"
    "aWQ9ImFyY2gtc29ydCIgb25jaGFuZ2U9ImFyY2hMb2FkKHRydWUpIj48b3B0aW9uIHZhbHVlPSJu"
    "ZXciPk5ld2VzdCBmaXJzdDwvb3B0aW9uPjxvcHRpb24gdmFsdWU9Im9sZCI+T2xkZXN0IGZpcnN0"
    "PC9vcHRpb24+PG9wdGlvbiB2YWx1ZT0icmFuZG9tIj5TaHVmZmxlPC9vcHRpb24+PC9zZWxlY3Q+"
    "CiAgICAgICAgICA8L2Rpdj4KICAgICAgICA8L2Rpdj4KICAgICAgPC9kaXY+CiAgICAgIDxkaXYg"
    "aWQ9ImFyY2gtbGlzdCI+PGRpdiBjbGFzcz0iZW1wdHkiPkxvYWRpbmcuLi48L2Rpdj48L2Rpdj4K"
    "ICAgICAgPGRpdiBpZD0iYXJjaC1tb3JlIiBzdHlsZT0idGV4dC1hbGlnbjpjZW50ZXI7bWFyZ2lu"
    "OjE0cHggMCI+PC9kaXY+CiAgICA8L2Rpdj4KICA8L2Rpdj4KPC9kaXY+Cgo8c2NyaXB0Pgp2YXIg"
    "c2F2ZWQgPSBbXTsKdmFyIHRyZW5kcyA9IFtdOwoKZnVuY3Rpb24gc3dpdGNoVmlldyh2KSB7CiAg"
    "ZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3ZpZXctZGFzaGJvYXJkJykuc3R5bGUuZGlzcGxheSA9"
    "IHYgPT09ICdkYXNoYm9hcmQnID8gJycgOiAnbm9uZSc7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5"
    "SWQoJ3ZpZXctYXJjaGl2ZScpLnN0eWxlLmRpc3BsYXkgPSB2ID09PSAnYXJjaGl2ZScgPyAnJyA6"
    "ICdub25lJzsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnc2Nhbi1jb250cm9scycpLnN0eWxl"
    "LmRpc3BsYXkgPSB2ID09PSAnZGFzaGJvYXJkJyA/ICcnIDogJ25vbmUnOwogIGRvY3VtZW50Lmdl"
    "dEVsZW1lbnRCeUlkKCduYXYtZCcpLmNsYXNzTmFtZSA9ICduYXYtaXRlbScgKyAodiA9PT0gJ2Rh"
    "c2hib2FyZCcgPyAnIGFjdGl2ZScgOiAnJyk7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ25h"
    "di1hJykuY2xhc3NOYW1lID0gJ25hdi1pdGVtJyArICh2ID09PSAnYXJjaGl2ZScgPyAnIGFjdGl2"
    "ZScgOiAnJyk7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3BhZ2UtdGl0bGUnKS50ZXh0Q29u"
    "dGVudCA9IHYgPT09ICdkYXNoYm9hcmQnID8gJ0Rhc2hib2FyZCcgOiAnQXJjaGl2ZSc7CiAgaWYg"
    "KHYgPT09ICdhcmNoaXZlJykgbG9hZEFyY2hpdmUoKTsKfQoKZnVuY3Rpb24gc3dpdGNoVGFiKHQp"
    "IHsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgncGFuZS10cmVuZHMnKS5zdHlsZS5kaXNwbGF5"
    "ID0gdCA9PT0gJ3RyZW5kcycgPyAnJyA6ICdub25lJzsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJ"
    "ZCgncGFuZS1mb3JtYXRzJykuc3R5bGUuZGlzcGxheSA9IHQgPT09ICdmb3JtYXRzJyA/ICcnIDog"
    "J25vbmUnOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCd0YWItdCcpLmNsYXNzTmFtZSA9ICd0"
    "YWItYnRuJyArICh0ID09PSAndHJlbmRzJyA/ICcgYWN0aXZlJyA6ICcnKTsKICBkb2N1bWVudC5n"
    "ZXRFbGVtZW50QnlJZCgndGFiLWYnKS5jbGFzc05hbWUgPSAndGFiLWJ0bicgKyAodCA9PT0gJ2Zv"
    "cm1hdHMnID8gJyBhY3RpdmUnIDogJycpOwp9CgpmdW5jdGlvbiBzaG93RXJyKG1zZykgeyBkb2N1"
    "bWVudC5nZXRFbGVtZW50QnlJZCgnZXJyLWJveCcpLmlubmVySFRNTCA9ICc8ZGl2IGNsYXNzPSJl"
    "cnJib3giPjxzdHJvbmc+RXJyb3I6PC9zdHJvbmc+ICcgKyBtc2cgKyAnPC9kaXY+JzsgfQpmdW5j"
    "dGlvbiBjbGVhckVycigpIHsgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2Vyci1ib3gnKS5pbm5l"
    "ckhUTUwgPSAnJzsgfQpmdW5jdGlvbiBzZXRQcm9ncmVzcyhwKSB7IGRvY3VtZW50LmdldEVsZW1l"
    "bnRCeUlkKCdwcm9ncmVzcy1maWxsJykuc3R5bGUud2lkdGggPSBwICsgJyUnOyB9CmZ1bmN0aW9u"
    "IHNldFNjYW5uaW5nKG9uKSB7IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdzdGF0dXMtZG90Jyku"
    "Y2xhc3NOYW1lID0gJ3N0YXR1cy1kb3QnICsgKG9uID8gJyBzY2FubmluZycgOiAnJyk7IH0KCmZ1"
    "bmN0aW9uIHJ1blNjYW4oKSB7CiAgY2xlYXJFcnIoKTsKICB2YXIgYnRuID0gZG9jdW1lbnQuZ2V0"
    "RWxlbWVudEJ5SWQoJ3NjYW4tYnRuJyk7CiAgYnRuLmRpc2FibGVkID0gdHJ1ZTsgYnRuLnRleHRD"
    "b250ZW50ID0gJ1NjYW5uaW5nLi4uJzsKICBzZXRQcm9ncmVzcygxMCk7IHNldFNjYW5uaW5nKHRy"
    "dWUpOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdzdGF0dXMtdGV4dCcpLmlubmVySFRNTCA9"
    "ICc8c3BhbiBjbGFzcz0ibG9hZGVyIj48L3NwYW4+RmV0Y2hpbmcgbGl2ZSBoZWFkbGluZXMuLi4n"
    "OwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdoZWFkbGluZS1jb3VudCcpLnRleHRDb250ZW50"
    "ID0gJyc7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3RyZW5kcy1saXN0JykuaW5uZXJIVE1M"
    "ID0gJzxkaXYgY2xhc3M9ImVtcHR5Ij48c3BhbiBjbGFzcz0ibG9hZGVyIj48L3NwYW4+RmV0Y2hp"
    "bmcgaGVhZGxpbmVzLi4uPC9kaXY+JzsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnc2lnbmFs"
    "LWZlZWQnKS5pbm5lckhUTUwgPSAnPGRpdiBjbGFzcz0iZW1wdHkiPjxzcGFuIGNsYXNzPSJsb2Fk"
    "ZXIiPjwvc3Bhbj5Mb2FkaW5nLi4uPC9kaXY+JzsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgn"
    "cmVzZWFyY2gtZmVlZCcpLmlubmVySFRNTCA9ICc8ZGl2IGNsYXNzPSJlbXB0eSI+PHNwYW4gY2xh"
    "c3M9ImxvYWRlciI+PC9zcGFuPkxvYWRpbmcgcmVzZWFyY2guLi48L2Rpdj4nOwoKICB2YXIgcmVn"
    "aW9uID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3JlZ2lvbi1zZWwnKS52YWx1ZTsKICB2YXIg"
    "aG9yaXpvbiA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdob3Jpem9uLXNlbCcpLnZhbHVlOwoK"
    "ICBmZXRjaCgnL3NjcmFwZScsIHsgbWV0aG9kOiAnUE9TVCcsIGhlYWRlcnM6IHsgJ0NvbnRlbnQt"
    "VHlwZSc6ICdhcHBsaWNhdGlvbi9qc29uJyB9LCBib2R5OiBKU09OLnN0cmluZ2lmeSh7IG1hcmtl"
    "dDogcmVnaW9uIH0pIH0pCiAgLnRoZW4oZnVuY3Rpb24ocikgeyByZXR1cm4gci5qc29uKCk7IH0p"
    "CiAgLnRoZW4oZnVuY3Rpb24oZCkgewogICAgdmFyIGhlYWRsaW5lcyA9IGQuaXRlbXMgfHwgW107"
    "CiAgICBpZiAoZC5zb3VyY2VzKSB7IHZhciBkZWFkID0gT2JqZWN0LmtleXMoZC5zb3VyY2VzKS5m"
    "aWx0ZXIoZnVuY3Rpb24oaykgeyByZXR1cm4gZC5zb3VyY2VzW2tdID09PSAwIHx8IHR5cGVvZiBk"
    "LnNvdXJjZXNba10gPT09ICdzdHJpbmcnOyB9KTsgaWYgKGRlYWQubGVuZ3RoKSBjb25zb2xlLndh"
    "cm4oJ1NvdXJjZXMgd2l0aCBubyBpdGVtczonLCBkZWFkLmpvaW4oJywgJykpOyB9CiAgICBzZXRQ"
    "cm9ncmVzcyg0MCk7CiAgICBpZiAoZC5lcnJvcikgewogICAgICBzaG93SW5mbygnU2NyYXBlciBu"
    "b3RlOiAnICsgZC5lcnJvciArICcg4oCUIHN5bnRoZXNpemluZyB0cmVuZHMgZnJvbSBBSSBrbm93"
    "bGVkZ2UgaW5zdGVhZC4nKTsKICAgIH0KICAgIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdoZWFk"
    "bGluZS1jb3VudCcpLnRleHRDb250ZW50ID0gaGVhZGxpbmVzLmxlbmd0aCArICcgaGVhZGxpbmVz"
    "JzsKICAgIHJlbmRlckhlYWRsaW5lcyhoZWFkbGluZXMpOwogICAgbG9hZFJlc2VhcmNoKCk7CiAg"
    "ICByZXR1cm4gc3ludGhlc2l6ZVRyZW5kcyhoZWFkbGluZXMsIHJlZ2lvbiwgaG9yaXpvbik7CiAg"
    "fSkKICAudGhlbihmdW5jdGlvbigpIHsgYnRuLmRpc2FibGVkID0gZmFsc2U7IGJ0bi50ZXh0Q29u"
    "dGVudCA9ICdTY2FuIG5vdyc7IHNldFNjYW5uaW5nKGZhbHNlKTsgfSkKICAuY2F0Y2goZnVuY3Rp"
    "b24oZSkgewogICAgc2hvd0VycignU2NhbiBmYWlsZWQ6ICcgKyBlLm1lc3NhZ2UpOwogICAgZG9j"
    "dW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3N0YXR1cy10ZXh0JykudGV4dENvbnRlbnQgPSAnU2NhbiBm"
    "YWlsZWQuJzsKICAgIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCd0cmVuZHMtbGlzdCcpLmlubmVy"
    "SFRNTCA9ICc8ZGl2IGNsYXNzPSJlbXB0eSI+U2VlIGVycm9yIGFib3ZlLjwvZGl2Pic7CiAgICBz"
    "ZXRQcm9ncmVzcygwKTsgc2V0U2Nhbm5pbmcoZmFsc2UpOwogICAgYnRuLmRpc2FibGVkID0gZmFs"
    "c2U7IGJ0bi50ZXh0Q29udGVudCA9ICdTY2FuIG5vdyc7CiAgfSk7Cn0KCnZhciBNQVJLRVRTID0g"
    "ewogIE5MOiB7IG5hbWU6ICdOZXRoZXJsYW5kcycsIGxhbmc6ICdEdXRjaCcsIGFkajogJ0R1dGNo"
    "JywgbG9jYWxlOiAnbmwtTkwnLCBjaGFubmVsczogJ05QTzEsIFJUTDQsIFNCUzYsIFZpZGVvbGFu"
    "ZCwgTmV0ZmxpeCBOTCcsIHNvdXJjZXM6IFsnTlUubmwnLCdBRC5ubCcsJ1ZvbGtza3JhbnQnLCdQ"
    "YXJvb2wnLCdUcm91dycsJ0xpYmVsbGUnLCdMaW5kYS5ubCcsJ1JUTCcsJ05PUycsJ0dvb2dsZSBO"
    "ZXdzIE5MJywnR29vZ2xlIFRyZW5kcyBOTCddIH0sCiAgTk86IHsgbmFtZTogJ05vcndheScsIGxh"
    "bmc6ICdOb3J3ZWdpYW4nLCBhZGo6ICdOb3J3ZWdpYW4nLCBsb2NhbGU6ICduYi1OTycsIGNoYW5u"
    "ZWxzOiAnTlJLMSwgVFYgMiwgVFZOb3JnZSwgRGlzY292ZXJ5KyBOb3J3YXksIE5ldGZsaXggTk8n"
    "LCBzb3VyY2VzOiBbJ05SSycsJ1ZHJywnRGFnYmxhZGV0JywnR29vZ2xlIE5ld3MgTk8nLCdHb29n"
    "bGUgVHJlbmRzIE5PJ10gfSwKICBTRTogeyBuYW1lOiAnU3dlZGVuJywgbGFuZzogJ1N3ZWRpc2gn"
    "LCBhZGo6ICdTd2VkaXNoJywgbG9jYWxlOiAnc3YtU0UnLCBjaGFubmVsczogJ1NWVDEsIFRWNCwg"
    "S2FuYWwgNSwgVmlhcGxheSwgTmV0ZmxpeCBTRScsIHNvdXJjZXM6IFsnU1ZUIE55aGV0ZXInLCdB"
    "ZnRvbmJsYWRldCcsJ0V4cHJlc3NlbicsJ0ROJywnR29vZ2xlIE5ld3MgU0UnLCdHb29nbGUgVHJl"
    "bmRzIFNFJ10gfSwKICBESzogeyBuYW1lOiAnRGVubWFyaycsIGxhbmc6ICdEYW5pc2gnLCBhZGo6"
    "ICdEYW5pc2gnLCBsb2NhbGU6ICdkYS1ESycsIGNoYW5uZWxzOiAnRFIxLCBUViAyLCBLYW5hbCA1"
    "LCBEaXNjb3ZlcnkrIERlbm1hcmssIE5ldGZsaXggREsnLCBzb3VyY2VzOiBbJ0RSIE55aGVkZXIn"
    "LCdQb2xpdGlrZW4nLCdCVCcsJ0dvb2dsZSBOZXdzIERLJywnR29vZ2xlIFRyZW5kcyBESyddIH0s"
    "CiAgRkk6IHsgbmFtZTogJ0ZpbmxhbmQnLCBsYW5nOiAnRmlubmlzaCcsIGFkajogJ0Zpbm5pc2gn"
    "LCBsb2NhbGU6ICdmaS1GSScsIGNoYW5uZWxzOiAnWWxlIFRWMSwgTVRWMywgTmVsb25lbiwgUnV1"
    "dHUsIE5ldGZsaXggRkknLCBzb3VyY2VzOiBbJ1lsZSBVdXRpc2V0JywnSGVsc2luZ2luIFNhbm9t"
    "YXQnLCdJbHRhLVNhbm9tYXQnLCdJbHRhbGVodGknLCdHb29nbGUgTmV3cyBGSScsJ0dvb2dsZSBU"
    "cmVuZHMgRkknXSB9LAogIFBMOiB7IG5hbWU6ICdQb2xhbmQnLCBsYW5nOiAnUG9saXNoJywgYWRq"
    "OiAnUG9saXNoJywgbG9jYWxlOiAncGwtUEwnLCBjaGFubmVsczogJ1RWTiwgUG9sc2F0LCBUVlAx"
    "LCBQbGF5ZXIsIE5ldGZsaXggUEwnLCBzb3VyY2VzOiBbJ09uZXQnLCdXUCcsJ0ludGVyaWEnLCdU"
    "Vk4yNCcsJ0dvb2dsZSBOZXdzIFBMJywnR29vZ2xlIFRyZW5kcyBQTCddIH0sCiAgQkU6IHsgbmFt"
    "ZTogJ0JlbGdpdW0nLCBsYW5nOiAnRHV0Y2ggYW5kIEZyZW5jaCcsIGFkajogJ0JlbGdpYW4gKEZs"
    "ZW1pc2ggYW5kIFdhbGxvb24pJywgbG9jYWxlOiAnbmwtQkUnLCBjaGFubmVsczogJ1ZSVCwgVlRN"
    "LCBQbGF5NCwgUlRCRiwgUlRMLVRWSSwgU3RyZWFteiwgTmV0ZmxpeCBCRScsIHNvdXJjZXM6IFsn"
    "VlJUIE5XUycsJ0hMTicsJ1JUQkYnLCdMZSBTb2lyJywnR29vZ2xlIE5ld3MgTkwtQkUnLCdHb29n"
    "bGUgTmV3cyBGUi1CRScsJ0dvb2dsZSBUcmVuZHMgQkUnXSB9Cn07CnZhciBjdXJyZW50TWFya2V0"
    "ID0gJ05MJzsKZnVuY3Rpb24gaW5pdE1hcmtldHMoKSB7CiAgdmFyIHNlbCA9IGRvY3VtZW50Lmdl"
    "dEVsZW1lbnRCeUlkKCdyZWdpb24tc2VsJyk7IHZhciBodG1sID0gJyc7CiAgT2JqZWN0LmtleXMo"
    "TUFSS0VUUykuZm9yRWFjaChmdW5jdGlvbihrKSB7IGh0bWwgKz0gJzxvcHRpb24gdmFsdWU9Iicg"
    "KyBrICsgJyI+JyArIE1BUktFVFNba10ubmFtZSArICc8L29wdGlvbj4nOyB9KTsKICBzZWwuaW5u"
    "ZXJIVE1MID0gaHRtbDsKICB0cnkgeyB2YXIgbSA9IGxvY2FsU3RvcmFnZS5nZXRJdGVtKCd0cmVu"
    "dHJhZGFyLW1hcmtldCcpOyBpZiAobSAmJiBNQVJLRVRTW21dKSBzZWwudmFsdWUgPSBtOyB9IGNh"
    "dGNoIChlKSB7fQogIG9uTWFya2V0Q2hhbmdlKCk7Cn0KZnVuY3Rpb24gb25NYXJrZXRDaGFuZ2Uo"
    "KSB7CiAgY3VycmVudE1hcmtldCA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdyZWdpb24tc2Vs"
    "JykudmFsdWU7CiAgdHJ5IHsgbG9jYWxTdG9yYWdlLnNldEl0ZW0oJ3RyZW50cmFkYXItbWFya2V0"
    "JywgY3VycmVudE1hcmtldCk7IH0gY2F0Y2ggKGUpIHt9CiAgdmFyIGh0bWwgPSAnJzsKICBNQVJL"
    "RVRTW2N1cnJlbnRNYXJrZXRdLnNvdXJjZXMuZm9yRWFjaChmdW5jdGlvbihzKSB7IGh0bWwgKz0g"
    "JzxzcGFuIGNsYXNzPSJzcmMtcGlsbCBvbiI+JyArIHMgKyAnPC9zcGFuPic7IH0pOwogIGRvY3Vt"
    "ZW50LmdldEVsZW1lbnRCeUlkKCdzcmMtcGlsbHMnKS5pbm5lckhUTUwgPSBodG1sOwogIGlmICh3"
    "aW5kb3cucmFkYXJSZWFkeSkgbG9hZFJhZGFyKGZhbHNlKTsKfQpmdW5jdGlvbiBvdXRMYW5nKCkg"
    "ewogIHZhciBtID0gTUFSS0VUU1tjdXJyZW50TWFya2V0XTsKICByZXR1cm4gZG9jdW1lbnQuZ2V0"
    "RWxlbWVudEJ5SWQoJ2xhbmctc2VsJykudmFsdWUgPT09ICdsb2NhbCcgPyBtLmxhbmcgOiAnRW5n"
    "bGlzaCc7Cn0KCmZ1bmN0aW9uIHN5bnRoZXNpemVUcmVuZHMoaGVhZGxpbmVzLCByZWdpb24sIGhv"
    "cml6b24pIHsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnc3RhdHVzLXRleHQnKS5pbm5lckhU"
    "TUwgPSAnPHNwYW4gY2xhc3M9ImxvYWRlciI+PC9zcGFuPlN5bnRoZXNpemluZyB0cmVuZHMuLi4n"
    "OwogIHNldFByb2dyZXNzKDY1KTsKICB2YXIgaGVhZGxpbmVUZXh0ID0gaGVhZGxpbmVzLmxlbmd0"
    "aAogICAgPyBoZWFkbGluZXMubWFwKGZ1bmN0aW9uKGgpIHsgcmV0dXJuICctIFsnICsgaC5zb3Vy"
    "Y2UgKyAnXSAnICsgaC50aXRsZSArICcgKCcgKyBoLnVybCArICcpJzsgfSkuam9pbignXG4nKQog"
    "ICAgOiAnKE5vIGxpdmUgaGVhZGxpbmVzIC0gdXNlIHRyYWluaW5nIGtub3dsZWRnZSBmb3IgJyAr"
    "IE1BUktFVFNbcmVnaW9uXS5hZGogKyAnIGN1bHR1cmFsIHRyZW5kcyknOwogIHZhciBob3Jpem9u"
    "TWFwID0geyBlbWVyZ2luZzogJ2VtZXJnaW5nICh3ZWFrIHNpZ25hbHMpJywgcmlzaW5nOiAncmlz"
    "aW5nIChncm93aW5nIG1vbWVudHVtKScsIGFsbDogJ2FsbCBtb21lbnR1bSBzdGFnZXMnIH07CiAg"
    "dmFyIE0gPSBNQVJLRVRTW3JlZ2lvbl07CiAgdmFyIHByb21wdCA9IFsKICAgICdZb3UgYXJlIGEg"
    "Y3VsdHVyYWwgdHJlbmQgYW5hbHlzdCBmb3IgYW4gdW5zY3JpcHRlZCBUViBmb3JtYXQgZGV2ZWxv"
    "cG1lbnQgdGVhbSB0aGF0IGRldmVsb3BzIHJlYWxpdHkgYW5kIGVudGVydGFpbm1lbnQgZm9ybWF0"
    "cywgY3VycmVudGx5IGZvY3VzZWQgb24gdGhlICcgKyBNLmFkaiArICcgbWFya2V0ICgnICsgTS5u"
    "YW1lICsgJykuJywKICAgICcnLCAnUmVhbCBoZWFkbGluZXMgZmV0Y2hlZCBOT1cgZnJvbSAnICsg"
    "TS5uYW1lICsgJyBuZXdzIHNpdGVzIGFuZCBHb29nbGUgVHJlbmRzIChoZWFkbGluZXMgYXJlIGlu"
    "ICcgKyBNLmxhbmcgKyAnKTonLCAnJywKICAgIGhlYWRsaW5lVGV4dCwgJycsCiAgICAnSWRlbnRp"
    "ZnkgJyArIChob3Jpem9uTWFwW2hvcml6b25dIHx8ICdlbWVyZ2luZycpICsgJyBodW1hbiBhbmQg"
    "Y3VsdHVyYWwgdHJlbmRzIGZvciAnICsgTS5hZGogKyAnIGNvbnRleHQuJywKICAgICdXcml0ZSBB"
    "TEwgb3V0cHV0IHRleHQgKG5hbWUsIGRlc2MsIHNpZ25hbHMsIGZvcm1hdEhpbnQpIGluICcgKyBv"
    "dXRMYW5nKCkgKyAnLiBLZWVwIHNvdXJjZUxpbmtzIHRpdGxlcyBleGFjdGx5IGFzIGluIHRoZSBo"
    "ZWFkbGluZSBsaXN0IChvcmlnaW5hbCBsYW5ndWFnZSkuJywKICAgICcnLAogICAgJ0lNUE9SVEFO"
    "VCDigJQgRm9jdXMgYXJlYXMgKHVzZSB0aGVzZSBhcyB0cmVuZCBldmlkZW5jZSk6JywKICAgICdI"
    "dW1hbiBjb25uZWN0aW9uLCBpZGVudGl0eSwgYmVsb25naW5nLCBsb25lbGluZXNzLCByZWxhdGlv"
    "bnNoaXBzLCBsaWZlc3R5bGUsIHdvcmsgY3VsdHVyZSwgYWdpbmcsIHlvdXRoLCBmYW1pbHkgZHlu"
    "YW1pY3MsIHRlY2hub2xvZ3lcJ3MgZW1vdGlvbmFsIGltcGFjdCwgbW9uZXkgYW5kIGNsYXNzLCBo"
    "ZWFsdGggYW5kIGJvZHksIGRhdGluZyBhbmQgbG92ZSwgZnJpZW5kc2hpcCwgaG91c2luZywgbGVp"
    "c3VyZSwgY3JlYXRpdml0eSwgc3Bpcml0dWFsaXR5LCBmb29kIGFuZCBjb25zdW1wdGlvbiBoYWJp"
    "dHMuJywKICAgICcnLAogICAgJ0lNUE9SVEFOVCDigJQgU3RyaWN0IGV4Y2x1c2lvbnMgKG5ldmVy"
    "IHVzZSB0aGVzZSBhcyB0cmVuZCBldmlkZW5jZSwgc2tpcCB0aGVzZSBoZWFkbGluZXMgZW50aXJl"
    "bHkpOicsCiAgICAnSGFyZCBwb2xpdGljYWwgbmV3cywgZWxlY3Rpb24gcmVzdWx0cywgZ292ZXJu"
    "bWVudCBwb2xpY3kgZGViYXRlcywgd2FyLCBhcm1lZCBjb25mbGljdCwgdGVycm9yaXNtLCBhdHRh"
    "Y2tzLCBib21iaW5ncywgc2hvb3RpbmdzLCBtdXJkZXJzLCBjcmltZSwgZGlzYXN0ZXJzLCBhY2Np"
    "ZGVudHMsIGZsb29kcywgZWFydGhxdWFrZXMsIGRlYXRoIHRvbGxzLCBhYnVzZSwgc2V4dWFsIHZp"
    "b2xlbmNlLCBleHRyZW1lIHZpb2xlbmNlLCBjb3VydCBjYXNlcywgbGVnYWwgcHJvY2VlZGluZ3Ms"
    "IHNhbmN0aW9ucywgZGlwbG9tYXRpYyBkaXNwdXRlcy4nLAogICAgJycsCiAgICAnSWYgYSBoZWFk"
    "bGluZSBpcyBhYm91dCBhbiBleGNsdWRlZCB0b3BpYywgaWdub3JlIGl0IGNvbXBsZXRlbHkg4oCU"
    "IGRvIG5vdCB1c2UgaXQgYXMgZXZpZGVuY2UgZXZlbiBpbmRpcmVjdGx5LicsCiAgICAnSWYgYSBo"
    "dW1hbiB0cmVuZCAoZS5nLiBhbnhpZXR5LCBzb2xpZGFyaXR5LCBkaXN0cnVzdCkgaXMgdmlzaWJs"
    "ZSBCRUhJTkQgYSBwb2xpdGljYWwgb3IgY3JpbWUgaGVhZGxpbmUsIHlvdSBtYXkgcmVmZXJlbmNl"
    "IHRoZSB1bmRlcmx5aW5nIGh1bWFuIHBhdHRlcm4g4oCUIGJ1dCBuZXZlciB0aGUgZXZlbnQgaXRz"
    "ZWxmLicsCiAgICAnSWYgdGhlcmUgYXJlIG5vdCBlbm91Z2ggbm9uLWV4Y2x1ZGVkIGhlYWRsaW5l"
    "cyB0byBzdXBwb3J0IDUgdHJlbmRzLCBnZW5lcmF0ZSBmZXdlciB0cmVuZHMgcmF0aGVyIHRoYW4g"
    "dXNpbmcgZXhjbHVkZWQgdG9waWNzLicsCiAgICAnJywKICAgICdSZWZlcmVuY2UgYWN0dWFsIG5v"
    "bi1leGNsdWRlZCBoZWFkbGluZXMgZnJvbSB0aGUgbGlzdCBhcyBldmlkZW5jZS4gVXNlIGFjdHVh"
    "bCBVUkxzIHByb3ZpZGVkLicsICcnLAogICAgJ1JldHVybiBPTkxZIGEgSlNPTiBvYmplY3QsIHN0"
    "YXJ0aW5nIHdpdGggeyBhbmQgZW5kaW5nIHdpdGggfTonLAogICAgJ3sidHJlbmRzIjpbeyJuYW1l"
    "IjoiVHJlbmQgbmFtZSAzLTUgd29yZHMiLCJtb21lbnR1bSI6InJpc2luZ3xlbWVyZ2luZ3xlc3Rh"
    "Ymxpc2hlZHxzaGlmdGluZyIsImRlc2MiOiJUd28gc2VudGVuY2VzIGZvciBhIFRWIGZvcm1hdCBk"
    "ZXZlbG9wZXIuIiwic2lnbmFscyI6IlR3byBzcGVjaWZpYyBvYnNlcnZhdGlvbnMgZnJvbSB0aGUg"
    "aGVhZGxpbmVzLiIsInNvdXJjZUxhYmVscyI6WyJOVS5ubCIsIlJlZGRpdCJdLCJzb3VyY2VMaW5r"
    "cyI6W3sidGl0bGUiOiJFeGFjdCBoZWFkbGluZSB0aXRsZSIsInVybCI6Imh0dHBzOi8vZXhhY3Qt"
    "dXJsLWZyb20tbGlzdCIsInNvdXJjZSI6Ik5VLm5sIiwidHlwZSI6Im5ld3MifV0sImZvcm1hdEhp"
    "bnQiOiJPbmUtbGluZSB1bnNjcmlwdGVkIFRWIGZvcm1hdCBhbmdsZS4ifV19JywKICAgICcnLCAn"
    "R2VuZXJhdGUgdXAgdG8gNSB0cmVuZHMuIE9ubHkgdXNlIFVSTHMgZnJvbSBub24tZXhjbHVkZWQg"
    "aGVhZGxpbmVzIGFib3ZlLicKICBdLmpvaW4oJ1xuJyk7CiAgcmV0dXJuIGZldGNoKCcvY2hhdCcs"
    "IHsgbWV0aG9kOiAnUE9TVCcsIGhlYWRlcnM6IHsgJ0NvbnRlbnQtVHlwZSc6ICdhcHBsaWNhdGlv"
    "bi9qc29uJyB9LCBib2R5OiBKU09OLnN0cmluZ2lmeSh7IG1heF90b2tlbnM6IDQwMDAsIG1lc3Nh"
    "Z2VzOiBbeyByb2xlOiAndXNlcicsIGNvbnRlbnQ6IHByb21wdCB9XSB9KSB9KQogIC50aGVuKGZ1"
    "bmN0aW9uKHIpIHsKICAgIGlmICghci5vaykgdGhyb3cgbmV3IEVycm9yKCdTZXJ2ZXIgZXJyb3Ig"
    "JyArIHIuc3RhdHVzICsgJyBvbiAvY2hhdCDigJQgY2hlY2sgUmFpbHdheSBsb2dzJyk7CiAgICB2"
    "YXIgY3QgPSByLmhlYWRlcnMuZ2V0KCdjb250ZW50LXR5cGUnKSB8fCAnJzsKICAgIGlmIChjdC5p"
    "bmRleE9mKCdqc29uJykgPT09IC0xKSB0aHJvdyBuZXcgRXJyb3IoJ05vbi1KU09OIHJlc3BvbnNl"
    "IGZyb20gL2NoYXQgKHN0YXR1cyAnICsgci5zdGF0dXMgKyAnKScpOwogICAgcmV0dXJuIHIuanNv"
    "bigpOwogIH0pCiAgLnRoZW4oZnVuY3Rpb24oY2QpIHsKICAgIGlmIChjZC5lcnJvcikgdGhyb3cg"
    "bmV3IEVycm9yKCdDbGF1ZGUgQVBJIGVycm9yOiAnICsgY2QuZXJyb3IpOwogICAgdmFyIGJsb2Nr"
    "cyA9IGNkLmNvbnRlbnQgfHwgW107IHZhciB0ZXh0ID0gJyc7CiAgICBmb3IgKHZhciBpID0gMDsg"
    "aSA8IGJsb2Nrcy5sZW5ndGg7IGkrKykgeyBpZiAoYmxvY2tzW2ldLnR5cGUgPT09ICd0ZXh0Jykg"
    "dGV4dCArPSBibG9ja3NbaV0udGV4dDsgfQogICAgdmFyIGNsZWFuZWQgPSB0ZXh0LnJlcGxhY2Uo"
    "L2BgYGpzb25cbj8vZywgJycpLnJlcGxhY2UoL2BgYFxuPy9nLCAnJykudHJpbSgpOwogICAgdmFy"
    "IG1hdGNoID0gY2xlYW5lZC5tYXRjaCgvXHtbXHNcU10qXH0vKTsKICAgIGlmICghbWF0Y2gpIHRo"
    "cm93IG5ldyBFcnJvcignTm8gSlNPTiBpbiByZXNwb25zZScpOwogICAgdmFyIHJlc3VsdCA9IEpT"
    "T04ucGFyc2UobWF0Y2hbMF0pOwogICAgaWYgKCFyZXN1bHQudHJlbmRzIHx8ICFyZXN1bHQudHJl"
    "bmRzLmxlbmd0aCkgdGhyb3cgbmV3IEVycm9yKCdObyB0cmVuZHMgaW4gcmVzcG9uc2UnKTsKICAg"
    "IHRyZW5kcyA9IHJlc3VsdC50cmVuZHM7IHNldFByb2dyZXNzKDEwMCk7IHJlbmRlclRyZW5kcyhy"
    "ZWdpb24pOwogICAgdmFyIG5vdyA9IG5ldyBEYXRlKCkudG9Mb2NhbGVUaW1lU3RyaW5nKE1BUktF"
    "VFNbcmVnaW9uXS5sb2NhbGUsIHsgaG91cjogJzItZGlnaXQnLCBtaW51dGU6ICcyLWRpZ2l0JyB9"
    "KTsKICAgIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdzdGF0dXMtdGV4dCcpLnRleHRDb250ZW50"
    "ID0gJ0xhc3Qgc2NhbjogJyArIG5vdyArICcgXHUyMDE0ICcgKyBoZWFkbGluZXMubGVuZ3RoICsg"
    "JyBoZWFkbGluZXMnOwogIH0pOwp9CgpmdW5jdGlvbiBzcmNDb2xvcihzcmMpIHsKICBzcmMgPSAo"
    "c3JjIHx8ICcnKS50b0xvd2VyQ2FzZSgpOwogIGlmIChzcmMuaW5kZXhPZigncmVkZGl0JykgPiAt"
    "MSkgcmV0dXJuICcjRTI0QjRBJzsKICBpZiAoc3JjLmluZGV4T2YoJ2dvb2dsZScpID4gLTEpIHJl"
    "dHVybiAnIzEwYjk4MSc7CiAgaWYgKHNyYyA9PT0gJ2xpYmVsbGUnIHx8IHNyYyA9PT0gJ2xpbmRh"
    "Lm5sJykgcmV0dXJuICcjZjU5ZTBiJzsKICByZXR1cm4gJyMzYjgyZjYnOwp9CgpmdW5jdGlvbiBy"
    "ZW5kZXJIZWFkbGluZXMoaGVhZGxpbmVzKSB7CiAgdmFyIGVsID0gZG9jdW1lbnQuZ2V0RWxlbWVu"
    "dEJ5SWQoJ3NpZ25hbC1mZWVkJyk7CiAgaWYgKCFoZWFkbGluZXMubGVuZ3RoKSB7IGVsLmlubmVy"
    "SFRNTCA9ICc8ZGl2IGNsYXNzPSJlbXB0eSI+Tm8gaGVhZGxpbmVzIGZldGNoZWQuPC9kaXY+Jzsg"
    "cmV0dXJuOyB9CiAgdmFyIGJ5U291cmNlID0ge307IHZhciBzb3VyY2VPcmRlciA9IFtdOwogIGZv"
    "ciAodmFyIGkgPSAwOyBpIDwgaGVhZGxpbmVzLmxlbmd0aDsgaSsrKSB7CiAgICB2YXIgc3JjID0g"
    "aGVhZGxpbmVzW2ldLnNvdXJjZTsKICAgIGlmICghYnlTb3VyY2Vbc3JjXSkgeyBieVNvdXJjZVtz"
    "cmNdID0gW107IHNvdXJjZU9yZGVyLnB1c2goc3JjKTsgfQogICAgYnlTb3VyY2Vbc3JjXS5wdXNo"
    "KGhlYWRsaW5lc1tpXSk7CiAgfQogIHZhciBodG1sID0gJyc7CiAgZm9yICh2YXIgcyA9IDA7IHMg"
    "PCBzb3VyY2VPcmRlci5sZW5ndGg7IHMrKykgewogICAgdmFyIHNyYyA9IHNvdXJjZU9yZGVyW3Nd"
    "OwogICAgaHRtbCArPSAnPGRpdiBjbGFzcz0ic3JjLWdyb3VwIj4nICsgc3JjICsgJzwvZGl2Pic7"
    "CiAgICB2YXIgaXRlbXMgPSBieVNvdXJjZVtzcmNdLnNsaWNlKDAsIDMpOwogICAgZm9yICh2YXIg"
    "aiA9IDA7IGogPCBpdGVtcy5sZW5ndGg7IGorKykgewogICAgICB2YXIgaCA9IGl0ZW1zW2pdOwog"
    "ICAgICBodG1sICs9ICc8ZGl2IGNsYXNzPSJoZWFkbGluZS1pdGVtIj48ZGl2IGNsYXNzPSJoLWRv"
    "dCIgc3R5bGU9ImJhY2tncm91bmQ6JyArIHNyY0NvbG9yKHNyYykgKyAnIj48L2Rpdj48ZGl2Pjxk"
    "aXYgY2xhc3M9ImgtdGl0bGUiPicgKyBoLnRpdGxlICsgJzwvZGl2Pic7CiAgICAgIGlmIChoLnVy"
    "bCkgaHRtbCArPSAnPGEgY2xhc3M9ImgtbGluayIgaHJlZj0iJyArIGgudXJsICsgJyIgdGFyZ2V0"
    "PSJfYmxhbmsiPmxlZXMgbWVlcjwvYT4nOwogICAgICBodG1sICs9ICc8L2Rpdj48L2Rpdj4nOwog"
    "ICAgfQogIH0KICBlbC5pbm5lckhUTUwgPSBodG1sOwp9CgpmdW5jdGlvbiByZW5kZXJUcmVuZHMo"
    "cmVnaW9uKSB7CiAgdmFyIGVsID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3RyZW5kcy1saXN0"
    "Jyk7CiAgaWYgKCF0cmVuZHMubGVuZ3RoKSB7IGVsLmlubmVySFRNTCA9ICc8ZGl2IGNsYXNzPSJl"
    "bXB0eSI+Tm8gdHJlbmRzIGRldGVjdGVkLjwvZGl2Pic7IHJldHVybjsgfQogIHZhciBodG1sID0g"
    "Jyc7CiAgZm9yICh2YXIgaSA9IDA7IGkgPCB0cmVuZHMubGVuZ3RoOyBpKyspIHsKICAgIHZhciB0"
    "ID0gdHJlbmRzW2ldOyB2YXIgaXNTYXZlZCA9IGZhbHNlOwogICAgZm9yICh2YXIgcyA9IDA7IHMg"
    "PCBzYXZlZC5sZW5ndGg7IHMrKykgeyBpZiAoc2F2ZWRbc10ubmFtZSA9PT0gdC5uYW1lKSB7IGlz"
    "U2F2ZWQgPSB0cnVlOyBicmVhazsgfSB9CiAgICB2YXIgbWNNYXAgPSB7IHJpc2luZzogJ2Itcmlz"
    "aW5nJywgZW1lcmdpbmc6ICdiLWVtZXJnaW5nJywgZXN0YWJsaXNoZWQ6ICdiLWVzdGFibGlzaGVk"
    "Jywgc2hpZnRpbmc6ICdiLXNoaWZ0aW5nJyB9OwogICAgdmFyIG1jID0gbWNNYXBbdC5tb21lbnR1"
    "bV0gfHwgJ2ItZW1lcmdpbmcnOwogICAgdmFyIGxpbmtzID0gdC5zb3VyY2VMaW5rcyB8fCBbXTsg"
    "dmFyIGxpbmtzSHRtbCA9ICcnOwogICAgZm9yICh2YXIgbCA9IDA7IGwgPCBsaW5rcy5sZW5ndGg7"
    "IGwrKykgewogICAgICB2YXIgbGsgPSBsaW5rc1tsXTsKICAgICAgdmFyIGNsc01hcCA9IHsgcmVk"
    "ZGl0OiAnc2wtcmVkZGl0JywgbmV3czogJ3NsLW5ld3MnLCB0cmVuZHM6ICdzbC10cmVuZHMnLCBs"
    "aWZlc3R5bGU6ICdzbC1saWZlc3R5bGUnIH07CiAgICAgIHZhciBsYmxNYXAgPSB7IHJlZGRpdDog"
    "J1InLCBuZXdzOiAnTicsIHRyZW5kczogJ0cnLCBsaWZlc3R5bGU6ICdMJyB9OwogICAgICBsaW5r"
    "c0h0bWwgKz0gJzxhIGNsYXNzPSJzb3VyY2UtbGluayIgaHJlZj0iJyArIGxrLnVybCArICciIHRh"
    "cmdldD0iX2JsYW5rIj48c3BhbiBjbGFzcz0ic2wtaWNvbiAnICsgKGNsc01hcFtsay50eXBlXSB8"
    "fCAnc2wtbmV3cycpICsgJyI+JyArIChsYmxNYXBbbGsudHlwZV0gfHwgJ04nKSArICc8L3NwYW4+"
    "PGRpdj48ZGl2IGNsYXNzPSJzbC10aXRsZSI+JyArIGxrLnRpdGxlICsgJzwvZGl2PjxkaXYgY2xh"
    "c3M9InNsLXNvdXJjZSI+JyArIGxrLnNvdXJjZSArICc8L2Rpdj48L2Rpdj48L2E+JzsKICAgIH0K"
    "ICAgIHZhciBjaGlwcyA9ICcnOyB2YXIgc2wgPSB0LnNvdXJjZUxhYmVscyB8fCBbXTsKICAgIGZv"
    "ciAodmFyIGMgPSAwOyBjIDwgc2wubGVuZ3RoOyBjKyspIGNoaXBzICs9ICc8c3BhbiBjbGFzcz0i"
    "Y2hpcCI+JyArIHNsW2NdICsgJzwvc3Bhbj4nOwogICAgaHRtbCArPSAnPGRpdiBjbGFzcz0idHJl"
    "bmQtaXRlbSIgaWQ9InRjLScgKyBpICsgJyI+JzsKICAgIGh0bWwgKz0gJzxkaXYgY2xhc3M9InRy"
    "ZW5kLXJvdzEiPjxkaXYgY2xhc3M9InRyZW5kLW5hbWUiPicgKyB0Lm5hbWUgKyAnPC9kaXY+PHNw"
    "YW4gY2xhc3M9ImJhZGdlICcgKyBtYyArICciPicgKyB0Lm1vbWVudHVtICsgJzwvc3Bhbj48L2Rp"
    "dj4nOwogICAgaHRtbCArPSAnPGRpdiBjbGFzcz0idHJlbmQtZGVzYyI+JyArIHQuZGVzYyArICc8"
    "L2Rpdj4nOwogICAgaHRtbCArPSAnPGRpdiBjbGFzcz0idHJlbmQtc2lnbmFscyI+JyArIHQuc2ln"
    "bmFscyArICc8L2Rpdj4nOwogICAgaHRtbCArPSAnPGRpdiBjbGFzcz0idHJlbmQtYWN0aW9ucyI+"
    "PGRpdiBjbGFzcz0iY2hpcHMiPicgKyBjaGlwcyArICc8L2Rpdj48ZGl2IHN0eWxlPSJkaXNwbGF5"
    "OmZsZXg7Z2FwOjVweCI+JzsKICAgIGlmIChsaW5rcy5sZW5ndGgpIGh0bWwgKz0gJzxidXR0b24g"
    "Y2xhc3M9ImFjdC1idG4iIG9uY2xpY2s9InRvZ2dsZUJveChcJ3NyYy0nICsgaSArICdcJykiPnNv"
    "dXJjZXM8L2J1dHRvbj4nOwogICAgaWYgKHQuZm9ybWF0SGludCkgaHRtbCArPSAnPGJ1dHRvbiBj"
    "bGFzcz0iYWN0LWJ0biIgb25jbGljaz0idG9nZ2xlQm94KFwnaGludC0nICsgaSArICdcJykiPmZv"
    "cm1hdDwvYnV0dG9uPic7CiAgICBodG1sICs9ICc8YnV0dG9uIGNsYXNzPSJhY3QtYnRuJyArIChp"
    "c1NhdmVkID8gJyBzYXZlZCcgOiAnJykgKyAnIiBpZD0ic2ItJyArIGkgKyAnIiBvbmNsaWNrPSJk"
    "b1NhdmUoJyArIGkgKyAnLFwnJyArIHJlZ2lvbiArICdcJykiPicgKyAoaXNTYXZlZCA/ICdzYXZl"
    "ZCcgOiAnc2F2ZScpICsgJzwvYnV0dG9uPic7CiAgICBodG1sICs9ICc8L2Rpdj48L2Rpdj4nOwog"
    "ICAgaHRtbCArPSAnPGRpdiBjbGFzcz0iZXhwYW5kLWJveCIgaWQ9InNyYy0nICsgaSArICciPicg"
    "KyAobGlua3NIdG1sIHx8ICc8ZGl2IHN0eWxlPSJmb250LXNpemU6MTFweDtjb2xvcjp2YXIoLS1t"
    "dXRlZCkiPk5vIHNvdXJjZSBsaW5rcy48L2Rpdj4nKSArICc8L2Rpdj4nOwogICAgaHRtbCArPSAn"
    "PGRpdiBjbGFzcz0iaGludC1ib3giIGlkPSJoaW50LScgKyBpICsgJyI+JyArICh0LmZvcm1hdEhp"
    "bnQgfHwgJycpICsgJzwvZGl2Pic7CiAgICBodG1sICs9ICc8L2Rpdj4nOwogIH0KICBlbC5pbm5l"
    "ckhUTUwgPSBodG1sOwp9CgpmdW5jdGlvbiB0b2dnbGVCb3goaWQpIHsKICB2YXIgZWwgPSBkb2N1"
    "bWVudC5nZXRFbGVtZW50QnlJZChpZCk7CiAgaWYgKGVsKSBlbC5zdHlsZS5kaXNwbGF5ID0gZWwu"
    "c3R5bGUuZGlzcGxheSA9PT0gJ2Jsb2NrJyA/ICdub25lJyA6ICdibG9jayc7Cn0KCmZ1bmN0aW9u"
    "IGRvU2F2ZShpLCByZWdpb24pIHsKICB2YXIgdCA9IHRyZW5kc1tpXTsKICBmb3IgKHZhciBzID0g"
    "MDsgcyA8IHNhdmVkLmxlbmd0aDsgcysrKSB7IGlmIChzYXZlZFtzXS5uYW1lID09PSB0Lm5hbWUp"
    "IHJldHVybjsgfQogIHNhdmVkLnB1c2goeyBuYW1lOiB0Lm5hbWUsIGRlc2M6IHQuZGVzYywgdGFn"
    "OiAnJyB9KTsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnc2ItJyArIGkpLnRleHRDb250ZW50"
    "ID0gJ3NhdmVkJzsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnc2ItJyArIGkpLmNsYXNzTGlz"
    "dC5hZGQoJ3NhdmVkJyk7CiAgcmVuZGVyU2F2ZWQoKTsKICBmZXRjaCgnL2FyY2hpdmUvc2F2ZScs"
    "IHsgbWV0aG9kOiAnUE9TVCcsIGhlYWRlcnM6IHsgJ0NvbnRlbnQtVHlwZSc6ICdhcHBsaWNhdGlv"
    "bi9qc29uJyB9LCBib2R5OiBKU09OLnN0cmluZ2lmeSh7IG5hbWU6IHQubmFtZSwgZGVzYzogdC5k"
    "ZXNjLCBtb21lbnR1bTogdC5tb21lbnR1bSwgc2lnbmFsczogdC5zaWduYWxzLCBzb3VyY2VfbGFi"
    "ZWxzOiB0LnNvdXJjZUxhYmVscyB8fCBbXSwgc291cmNlX2xpbmtzOiB0LnNvdXJjZUxpbmtzIHx8"
    "IFtdLCBmb3JtYXRfaGludDogdC5mb3JtYXRIaW50LCB0YWc6ICcnLCByZWdpb246IHJlZ2lvbiB8"
    "fCAnTkwnIH0pIH0pCiAgLmNhdGNoKGZ1bmN0aW9uKGUpIHsgY29uc29sZS5lcnJvcignYXJjaGl2"
    "ZSBzYXZlIGZhaWxlZCcsIGUpOyB9KTsKfQoKZnVuY3Rpb24gcmVuZGVyU2F2ZWQoKSB7CiAgdmFy"
    "IGVsID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3NhdmVkLWxpc3QnKTsKICBpZiAoIXNhdmVk"
    "Lmxlbmd0aCkgeyBlbC5pbm5lckhUTUwgPSAnPGRpdiBjbGFzcz0iZW1wdHkiPk5vIHNhdmVkIHRy"
    "ZW5kcyB5ZXQuPC9kaXY+JzsgcmV0dXJuOyB9CiAgdmFyIGh0bWwgPSAnJzsKICBmb3IgKHZhciBp"
    "ID0gMDsgaSA8IHNhdmVkLmxlbmd0aDsgaSsrKSB7CiAgICB2YXIgdCA9IHNhdmVkW2ldOwogICAg"
    "aHRtbCArPSAnPGRpdiBjbGFzcz0ic2F2ZWQtaXRlbSIgc3R5bGU9ImZsZXgtZGlyZWN0aW9uOmNv"
    "bHVtbjthbGlnbi1pdGVtczpzdHJldGNoO2dhcDo2cHgiPjxkaXYgY2xhc3M9InNhdmVkLW5hbWUi"
    "PicgKyBlc2ModC5uYW1lKSArICc8L2Rpdj4nOwogICAgaHRtbCArPSAnPGRpdiBzdHlsZT0iZGlz"
    "cGxheTpmbGV4O2dhcDo2cHg7YWxpZ24taXRlbXM6Y2VudGVyIj48aW5wdXQgY2xhc3M9InRhZy1p"
    "bnB1dCIgcGxhY2Vob2xkZXI9InRhZy4uLiIgdmFsdWU9IicgKyBlc2ModC50YWcpICsgJyIgb25p"
    "bnB1dD0ic2F2ZWRbJyArIGkgKyAnXS50YWc9dGhpcy52YWx1ZSIvPic7CiAgICBodG1sICs9ICc8"
    "YnV0dG9uIGNsYXNzPSJnZW4tYnRuIiBzdHlsZT0ibWFyZ2luOjA7cGFkZGluZzo1cHggMTBweDtm"
    "b250LXNpemU6MTFweDt3aGl0ZS1zcGFjZTpub3dyYXAiIG9uY2xpY2s9ImdlbmVyYXRlRm9ybWF0"
    "cygnICsgaSArICcpIj5HZW5lcmF0ZSBpZGVhcyAmcmFycjs8L2J1dHRvbj4nOwogICAgaHRtbCAr"
    "PSAnPHNwYW4gc3R5bGU9ImN1cnNvcjpwb2ludGVyO2ZvbnQtc2l6ZToxMXB4O2NvbG9yOnZhcigt"
    "LW11dGVkKSIgdGl0bGU9IlJlbW92ZSIgb25jbGljaz0ic2F2ZWQuc3BsaWNlKCcgKyBpICsgJywx"
    "KTtyZW5kZXJTYXZlZCgpIj4mI3gyNzE1Ozwvc3Bhbj48L2Rpdj48L2Rpdj4nOwogIH0KICBlbC5p"
    "bm5lckhUTUwgPSBodG1sOwp9CgoKdmFyIGZiU3RhdGUgPSB7fTsKdmFyIGlkZWFTZXRzID0gW107"
    "ICAgICAgLy8gW3tpZCwgdHJlbmQ6e25hbWUsZGVzY30sIGZvcm1hdHM6Wy4uLl0sIGxvYWRpbmcs"
    "IGVycm9yfV0gbmV3ZXN0IGZpcnN0CnZhciBmbXRCeUlkID0ge307CnZhciBmbXRDb3VudGVyID0g"
    "MCwgc2V0Q291bnRlciA9IDA7CgpmdW5jdGlvbiBmYlNlbmQoaWQsIHZvdGUsIHJlYXNvbikgewog"
    "IHZhciBmID0gZm10QnlJZFtpZF07IGlmICghZikgcmV0dXJuOwogIGZiU3RhdGVbaWRdID0geyB2"
    "b3RlOiB2b3RlLCByZWFzb246IHJlYXNvbiB8fCAnJyB9OwogIGZldGNoKCcvZmVlZGJhY2svZm9y"
    "bWF0JywgeyBtZXRob2Q6ICdQT1NUJywgaGVhZGVyczogeyAnQ29udGVudC1UeXBlJzogJ2FwcGxp"
    "Y2F0aW9uL2pzb24nIH0sIGJvZHk6IEpTT04uc3RyaW5naWZ5KHsgbWFya2V0OiBjdXJyZW50TWFy"
    "a2V0LCB0aXRsZTogZi50aXRsZSwgbG9nbGluZTogZi5sb2dsaW5lLCBob29rOiBmLmhvb2ssIGNo"
    "YW5uZWw6IGYuY2hhbm5lbCwgdHJlbmRCYXNpczogZi5fdHJlbmQsIHZvdGU6IHZvdGUsIHJlYXNv"
    "bjogcmVhc29uIHx8ICcnIH0pIH0pLmNhdGNoKGZ1bmN0aW9uKCkge30pOwp9CmZ1bmN0aW9uIGZi"
    "Vm90ZShpZCwgdm90ZSkgewogIHZhciByb3cgPSBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnZmIt"
    "JyArIGlkKTsgaWYgKCFyb3cpIHJldHVybjsKICB2YXIgY3VyID0gZmJTdGF0ZVtpZF0gJiYgZmJT"
    "dGF0ZVtpZF0udm90ZTsKICB2YXIgYnRucyA9IHJvdy5xdWVyeVNlbGVjdG9yQWxsKCcuZmItYnRu"
    "Jyk7CiAgdmFyIG9sZCA9IHJvdy5xdWVyeVNlbGVjdG9yKCcuZmItcmVhc29ucycpOyBpZiAob2xk"
    "KSBvbGQucmVtb3ZlKCk7CiAgaWYgKGN1ciA9PT0gdm90ZSkgeyBmYlNlbmQoaWQsIDApOyBkZWxl"
    "dGUgZmJTdGF0ZVtpZF07IGJ0bnNbMF0uY2xhc3NMaXN0LnJlbW92ZSgnb24nKTsgYnRuc1sxXS5j"
    "bGFzc0xpc3QucmVtb3ZlKCdvbicpOyBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnZmJuLScgKyBp"
    "ZCkudGV4dENvbnRlbnQgPSAnJzsgcmV0dXJuOyB9CiAgYnRuc1swXS5jbGFzc0xpc3QudG9nZ2xl"
    "KCdvbicsIHZvdGUgPT09IDEpOyBidG5zWzFdLmNsYXNzTGlzdC50b2dnbGUoJ29uJywgdm90ZSA9"
    "PT0gLTEpOwogIGZiU2VuZChpZCwgdm90ZSk7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2Zi"
    "bi0nICsgaWQpLnRleHRDb250ZW50ID0gdm90ZSA9PT0gMSA/ICdUaGFua3MsIG5vdGVkLiBDbGlj"
    "ayBhZ2FpbiB0byB1bmRvLicgOiAnTm90ZWQuIFdoeSBub3Q/IChvcHRpb25hbCknOwogIGlmICh2"
    "b3RlID09PSAtMSkgewogICAgdmFyIHJlYXNvbnMgPSBbJ1RvbyBnZW5lcmljJywgJ05vdCBmb3Ig"
    "dGhpcyBtYXJrZXQnLCAnVG9vIGNvbXBsZXggb3IgZXhwZW5zaXZlJywgJ0FscmVhZHkgZXhpc3Rz"
    "JywgJ05vdCB1bnNjcmlwdGVkIGVub3VnaCddOwogICAgdmFyIGh0bWwgPSAnPGRpdiBjbGFzcz0i"
    "ZmItcmVhc29ucyI+JzsKICAgIHJlYXNvbnMuZm9yRWFjaChmdW5jdGlvbihyKSB7IGh0bWwgKz0g"
    "JzxzcGFuIGNsYXNzPSJmYi1jaGlwIiBvbmNsaWNrPSJmYlJlYXNvbignICsgaWQgKyAnLHRoaXMu"
    "dGV4dENvbnRlbnQpIj4nICsgciArICc8L3NwYW4+JzsgfSk7CiAgICBodG1sICs9ICc8aW5wdXQg"
    "Y2xhc3M9ImZiLW90aGVyIiBwbGFjZWhvbGRlcj0iT3RoZXIgcmVhc29uLCBwcmVzcyBFbnRlciIg"
    "b25rZXlkb3duPSJpZihldmVudC5rZXk9PT1cJ0VudGVyXCcpZmJSZWFzb24oJyArIGlkICsgJyx0"
    "aGlzLnZhbHVlKSIvPjwvZGl2Pic7CiAgICByb3cuaW5zZXJ0QWRqYWNlbnRIVE1MKCdiZWZvcmVl"
    "bmQnLCBodG1sKTsKICB9Cn0KZnVuY3Rpb24gZmJSZWFzb24oaWQsIHJlYXNvbikgewogIHJlYXNv"
    "biA9IChyZWFzb24gfHwgJycpLnRyaW0oKTsgaWYgKCFyZWFzb24pIHJldHVybjsKICBmYlNlbmQo"
    "aWQsIC0xLCByZWFzb24pOwogIHZhciByb3cgPSBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnZmIt"
    "JyArIGlkKTsgdmFyIHIgPSByb3cucXVlcnlTZWxlY3RvcignLmZiLXJlYXNvbnMnKTsgaWYgKHIp"
    "IHIucmVtb3ZlKCk7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2Zibi0nICsgaWQpLnRleHRD"
    "b250ZW50ID0gJ05vdGVkOiAnICsgcmVhc29uOwp9CgovLyBPbmUgdHJlbmQgaW4sIGlkZWFzIGZv"
    "ciB0aGF0IHRyZW5kIG9ubHkuIEVhY2ggcnVuIGJlY29tZXMgaXRzIG93biBsYWJlbGxlZCBibG9j"
    "ay4KZnVuY3Rpb24gZ2VuZXJhdGVGb3JtYXRzKGkpIHsKICB2YXIgdCA9IHNhdmVkW2ldOyBpZiAo"
    "IXQpIHJldHVybjsKICB2YXIgc2V0ID0geyBpZDogKytzZXRDb3VudGVyLCB0cmVuZDogeyBuYW1l"
    "OiB0Lm5hbWUsIGRlc2M6IHQuZGVzYyB9LCBmb3JtYXRzOiBbXSwgbG9hZGluZzogdHJ1ZSwgZXJy"
    "b3I6ICcnIH07CiAgaWRlYVNldHMudW5zaGlmdChzZXQpOwogIHN3aXRjaFRhYignZm9ybWF0cycp"
    "OyB3aW5kb3cuc2Nyb2xsVG8oeyB0b3A6IDAsIGJlaGF2aW9yOiAnc21vb3RoJyB9KTsKICByZW5k"
    "ZXJJZGVhU2V0cygpOwogIGZldGNoKCcvZ2VuZXJhdGUtZm9ybWF0cycsIHsKICAgIG1ldGhvZDog"
    "J1BPU1QnLAogICAgaGVhZGVyczogeyAnQ29udGVudC1UeXBlJzogJ2FwcGxpY2F0aW9uL2pzb24n"
    "IH0sCiAgICBib2R5OiBKU09OLnN0cmluZ2lmeSh7IHRyZW5kczogW3sgbmFtZTogdC5uYW1lLCBk"
    "ZXNjOiB0LmRlc2MsIHRhZzogdC50YWcgfV0sIG1hcmtldDogY3VycmVudE1hcmtldCwgbGFuZ3Vh"
    "Z2U6IG91dExhbmcoKSB9KQogIH0pCiAgLnRoZW4oZnVuY3Rpb24ocikgeyByZXR1cm4gci5qc29u"
    "KCk7IH0pCiAgLnRoZW4oZnVuY3Rpb24ocmVzdWx0KSB7CiAgICBpZiAocmVzdWx0LmVycm9yKSB0"
    "aHJvdyBuZXcgRXJyb3IocmVzdWx0LmVycm9yKTsKICAgIHZhciBmb3JtYXRzID0gcmVzdWx0LmZv"
    "cm1hdHMgfHwgW107CiAgICBpZiAoIWZvcm1hdHMubGVuZ3RoKSB0aHJvdyBuZXcgRXJyb3IoJ05v"
    "IGZvcm1hdHMgcmV0dXJuZWQnKTsKICAgIGZvcm1hdHMuZm9yRWFjaChmdW5jdGlvbihmKSB7IGYu"
    "X2lkID0gKytmbXRDb3VudGVyOyBmLl90cmVuZCA9IHQubmFtZTsgZm10QnlJZFtmLl9pZF0gPSBm"
    "OyB9KTsKICAgIHNldC5mb3JtYXRzID0gZm9ybWF0czsKICB9KQogIC5jYXRjaChmdW5jdGlvbihl"
    "KSB7IHNldC5lcnJvciA9IGUubWVzc2FnZTsgfSkKICAudGhlbihmdW5jdGlvbigpIHsgc2V0Lmxv"
    "YWRpbmcgPSBmYWxzZTsgcmVuZGVySWRlYVNldHMoKTsgfSk7Cn0KCmZ1bmN0aW9uIHJlbmRlcklk"
    "ZWFTZXRzKCkgewogIHZhciBlbCA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdmb3JtYXRzLWxp"
    "c3QnKTsKICBpZiAoIWlkZWFTZXRzLmxlbmd0aCkgeyBlbC5pbm5lckhUTUwgPSAnPGRpdiBjbGFz"
    "cz0iZW1wdHkiPlNhdmUgYSB0cmVuZCwgdGhlbiBwcmVzcyAiR2VuZXJhdGUgaWRlYXMiIG5leHQg"
    "dG8gaXQuPC9kaXY+JzsgcmV0dXJuOyB9CiAgdmFyIGh0bWwgPSAnJzsKICBpZGVhU2V0cy5mb3JF"
    "YWNoKGZ1bmN0aW9uKHNldCkgewogICAgaHRtbCArPSAnPGRpdiBjbGFzcz0iaWRlYS1zZXQiPjxk"
    "aXYgY2xhc3M9ImlkZWEtc2V0LWhlYWQiPjxkaXYgY2xhc3M9ImlkZWEtc2V0LWxhYmVsIj5JZGVh"
    "cyBmb3IgdHJlbmQ8L2Rpdj48ZGl2IGNsYXNzPSJpZGVhLXNldC1uYW1lIj4nICsgZXNjKHNldC50"
    "cmVuZC5uYW1lKSArICc8L2Rpdj4nOwogICAgaWYgKHNldC50cmVuZC5kZXNjKSBodG1sICs9ICc8"
    "ZGl2IGNsYXNzPSJpZGVhLXNldC1kZXNjIj4nICsgZXNjKHNldC50cmVuZC5kZXNjKSArICc8L2Rp"
    "dj4nOwogICAgaHRtbCArPSAnPC9kaXY+JzsKICAgIGlmIChzZXQubG9hZGluZykgaHRtbCArPSAn"
    "PGRpdiBjbGFzcz0iZW1wdHkiPjxzcGFuIGNsYXNzPSJsb2FkZXIiPjwvc3Bhbj5SZWFkaW5nIHlv"
    "dXIgY2F0YWxvZ3VlICZhbXA7IGdlbmVyYXRpbmcgaWRlYXMuLi48L2Rpdj4nOwogICAgZWxzZSBp"
    "ZiAoc2V0LmVycm9yKSBodG1sICs9ICc8ZGl2IGNsYXNzPSJlbXB0eSI+RmFpbGVkOiAnICsgZXNj"
    "KHNldC5lcnJvcikgKyAnPC9kaXY+JzsKICAgIHNldC5mb3JtYXRzLmZvckVhY2goZnVuY3Rpb24o"
    "ZikgewogICAgICB2YXIgaWQgPSBmLl9pZCwgc3QgPSBmYlN0YXRlW2lkXSB8fCB7fTsKICAgICAg"
    "aHRtbCArPSAnPGRpdiBjbGFzcz0iZm9ybWF0LWl0ZW0iPic7CiAgICAgIGh0bWwgKz0gJzxkaXYg"
    "Y2xhc3M9ImZvcm1hdC10aXRsZSI+JyArIGVzYyhmLnRpdGxlKSArICc8L2Rpdj4nOwogICAgICBo"
    "dG1sICs9ICc8ZGl2IGNsYXNzPSJmb3JtYXQtbG9nbGluZSI+JyArIGVzYyhmLmxvZ2xpbmUpICsg"
    "JzwvZGl2Pic7CiAgICAgIGh0bWwgKz0gJzxkaXYgc3R5bGU9ImRpc3BsYXk6ZmxleDtnYXA6NnB4"
    "O2ZsZXgtd3JhcDp3cmFwO21hcmdpbi10b3A6NXB4Ij48c3BhbiBjbGFzcz0iY2hpcCI+JyArIGVz"
    "YyhmLmNoYW5uZWwpICsgJzwvc3Bhbj48L2Rpdj4nOwogICAgICBpZiAoZi5ob29rKSBodG1sICs9"
    "ICc8ZGl2IGNsYXNzPSJmb3JtYXQtaG9vayI+IicgKyBlc2MoZi5ob29rKSArICciPC9kaXY+JzsK"
    "ICAgICAgaWYgKGYud2h5TmV3KSBodG1sICs9ICc8ZGl2IHN0eWxlPSJmb250LXNpemU6MTFweDtj"
    "b2xvcjp2YXIoLS1ncmVlbik7bWFyZ2luLXRvcDo1cHg7Zm9udC1zdHlsZTppdGFsaWMiPicgKyBl"
    "c2MoZi53aHlOZXcpICsgJzwvZGl2Pic7CiAgICAgIGh0bWwgKz0gJzxkaXYgY2xhc3M9ImZiLXJv"
    "dyIgaWQ9ImZiLScgKyBpZCArICciPjxidXR0b24gY2xhc3M9ImZiLWJ0bicgKyAoc3Qudm90ZSA9"
    "PT0gMSA/ICcgb24nIDogJycpICsgJyIgb25jbGljaz0iZmJWb3RlKCcgKyBpZCArICcsMSkiIHRp"
    "dGxlPSJHb29kIGlkZWEiPiYjMTI4MDc3OzwvYnV0dG9uPjxidXR0b24gY2xhc3M9ImZiLWJ0bicg"
    "KyAoc3Qudm90ZSA9PT0gLTEgPyAnIG9uJyA6ICcnKSArICciIG9uY2xpY2s9ImZiVm90ZSgnICsg"
    "aWQgKyAnLC0xKSIgdGl0bGU9Ik5vdCBmb3IgdXMiPiYjMTI4MDc4OzwvYnV0dG9uPjxzcGFuIGNs"
    "YXNzPSJmYi1ub3RlIiBpZD0iZmJuLScgKyBpZCArICciPicgKyAoc3Qudm90ZSA9PT0gLTEgJiYg"
    "c3QucmVhc29uID8gJ05vdGVkOiAnICsgZXNjKHN0LnJlYXNvbikgOiAnJykgKyAnPC9zcGFuPjwv"
    "ZGl2Pic7CiAgICAgIGh0bWwgKz0gJzwvZGl2Pic7CiAgICB9KTsKICAgIGh0bWwgKz0gJzwvZGl2"
    "Pic7CiAgfSk7CiAgZWwuaW5uZXJIVE1MID0gaHRtbDsKfQoKZnVuY3Rpb24gbG9hZFJlc2VhcmNo"
    "KCkgeyBsb2FkUmFkYXIoZmFsc2UpOyB9CnZhciByYWRhclNlcSA9IDA7CmZ1bmN0aW9uIGxvYWRS"
    "YWRhcihmb3JjZSkgewogIHZhciBzZXEgPSArK3JhZGFyU2VxLCBtID0gTUFSS0VUU1tjdXJyZW50"
    "TWFya2V0XSwgZWwgPSBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgncmVzZWFyY2gtZmVlZCcpOwog"
    "IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdyYWRhci10aXRsZScpLnRleHRDb250ZW50ID0gJ1Jl"
    "c2VhcmNoIHJhZGFyIFx1MjAxNCAnICsgbS5uYW1lOwogIGVsLmlubmVySFRNTCA9ICc8ZGl2IGNs"
    "YXNzPSJlbXB0eSI+PHNwYW4gY2xhc3M9ImxvYWRlciI+PC9zcGFuPlNlYXJjaGluZyBmb3IgbmV3"
    "IHN0dWRpZXMgaW4gJyArIG0ubmFtZSArICcuLi48L2Rpdj4nOwogIGZldGNoKCcvcmVzZWFyY2gt"
    "cmFkYXInLCB7IG1ldGhvZDogJ1BPU1QnLCBoZWFkZXJzOiB7ICdDb250ZW50LVR5cGUnOiAnYXBw"
    "bGljYXRpb24vanNvbicgfSwgYm9keTogSlNPTi5zdHJpbmdpZnkoeyBtYXJrZXQ6IGN1cnJlbnRN"
    "YXJrZXQsIGxhbmd1YWdlOiBvdXRMYW5nKCksIGZvcmNlOiAhIWZvcmNlIH0pIH0pCiAgLnRoZW4o"
    "ZnVuY3Rpb24ocikgeyByZXR1cm4gci5qc29uKCk7IH0pCiAgLnRoZW4oZnVuY3Rpb24oZCkgeyBp"
    "ZiAoc2VxID09PSByYWRhclNlcSkgcmVuZGVyUmVzZWFyY2goZC5pdGVtcyB8fCBbXSwgZC5lcnJv"
    "cik7IH0pCiAgLmNhdGNoKGZ1bmN0aW9uKCkgeyBpZiAoc2VxID09PSByYWRhclNlcSkgZWwuaW5u"
    "ZXJIVE1MID0gJzxkaXYgY2xhc3M9ImVtcHR5Ij5Db3VsZCBub3QgbG9hZCByZXNlYXJjaC48L2Rp"
    "dj4nOyB9KTsKfQoKZnVuY3Rpb24gcmVuZGVyUmVzZWFyY2goaXRlbXMsIGVycikgewogIHZhciBl"
    "bCA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdyZXNlYXJjaC1mZWVkJyk7CiAgaWYgKCFpdGVt"
    "cy5sZW5ndGgpIHsgZWwuaW5uZXJIVE1MID0gJzxkaXYgY2xhc3M9ImVtcHR5Ij4nICsgKGVyciA/"
    "ICdSZXNlYXJjaCBzY2FuIGZhaWxlZDogJyArIGVzYyhlcnIpIDogJ05vIG5ldyBzdHVkaWVzIGZv"
    "dW5kLiBUcnkgIlNjYW4gc3R1ZGllcyIuJykgKyAnPC9kaXY+JzsgcmV0dXJuOyB9CiAgdmFyIGh0"
    "bWwgPSAnJzsKICBmb3IgKHZhciBpID0gMDsgaSA8IGl0ZW1zLmxlbmd0aDsgaSsrKSB7CiAgICB2"
    "YXIgaXQgPSBpdGVtc1tpXTsKICAgIGh0bWwgKz0gJzxkaXYgY2xhc3M9InJlc2VhcmNoLWl0ZW0i"
    "PjxkaXYgY2xhc3M9InJlc2VhcmNoLXRpdGxlIj48YSBocmVmPSInICsgZXNjKGl0LnVybCkgKyAn"
    "IiB0YXJnZXQ9Il9ibGFuayIgcmVsPSJub29wZW5lciI+JyArIGVzYyhpdC50aXRsZSkgKyAnPC9h"
    "PjwvZGl2Pic7CiAgICBpZiAoaXQuZmluZGluZykgaHRtbCArPSAnPGRpdiBjbGFzcz0icmVzZWFy"
    "Y2gtZGVzYyI+JyArIGVzYyhpdC5maW5kaW5nKSArICc8L2Rpdj4nOwogICAgaHRtbCArPSAnPGRp"
    "diBjbGFzcz0icmVzZWFyY2gtbWV0YSI+PHNwYW4gY2xhc3M9InItc3JjIj4nICsgZXNjKGl0LnNv"
    "dXJjZSkgKyAnPC9zcGFuPjxzcGFuIGNsYXNzPSJyLXR5cGUiPicgKyBlc2MoaXQuZGF0ZSkgKyAn"
    "PC9zcGFuPjwvZGl2PjwvZGl2Pic7CiAgfQogIGVsLmlubmVySFRNTCA9IGh0bWw7Cn0KCnZhciBh"
    "cmNoT2Zmc2V0ID0gMCwgYXJjaFRpbWVyID0gbnVsbCwgYXJjaE1vZGUgPSAnbGlzdCc7CmZ1bmN0"
    "aW9uIGVzYyh4KSB7IHJldHVybiBTdHJpbmcoeCA9PSBudWxsID8gJycgOiB4KS5yZXBsYWNlKC8m"
    "L2csJyZhbXA7JykucmVwbGFjZSgvPC9nLCcmbHQ7JykucmVwbGFjZSgvPi9nLCcmZ3Q7JykucmVw"
    "bGFjZSgvIi9nLCcmcXVvdDsnKTsgfQpmdW5jdGlvbiBhcmNoRGVib3VuY2UoKSB7IGNsZWFyVGlt"
    "ZW91dChhcmNoVGltZXIpOyBhcmNoVGltZXIgPSBzZXRUaW1lb3V0KGZ1bmN0aW9uKCkgeyBhcmNo"
    "TG9hZCh0cnVlKTsgfSwgMzUwKTsgfQpmdW5jdGlvbiBhcmNoQ2FyZCh0KSB7CiAgdmFyIG1jTWFw"
    "ID0geyByaXNpbmc6ICdiLXJpc2luZycsIGVtZXJnaW5nOiAnYi1lbWVyZ2luZycsIGVzdGFibGlz"
    "aGVkOiAnYi1lc3RhYmxpc2hlZCcsIHNoaWZ0aW5nOiAnYi1zaGlmdGluZycgfTsKICB2YXIgaHRt"
    "bCA9ICc8ZGl2IGNsYXNzPSJhcmNoLWl0ZW0iIGlkPSJhYy0nICsgdC5pZCArICciPic7CiAgaHRt"
    "bCArPSAnPGRpdiBzdHlsZT0iZGlzcGxheTpmbGV4O2FsaWduLWl0ZW1zOmNlbnRlcjtnYXA6OHB4"
    "O21hcmdpbi1ib3R0b206M3B4O2ZsZXgtd3JhcDp3cmFwIj48ZGl2IGNsYXNzPSJhcmNoLW5hbWUi"
    "PicgKyBlc2ModC5uYW1lKSArICc8L2Rpdj4nOwogIGh0bWwgKz0gJzxzcGFuIGNsYXNzPSJiYWRn"
    "ZSAnICsgKG1jTWFwW3QubW9tZW50dW1dIHx8ICdiLWVtZXJnaW5nJykgKyAnIj4nICsgZXNjKHQu"
    "bW9tZW50dW0gfHwgJycpICsgJzwvc3Bhbj4nOwogIGh0bWwgKz0gJzxzcGFuIGNsYXNzPSJjaGlw"
    "Ij4nICsgZXNjKChNQVJLRVRTW3QubWFya2V0XSB8fCB7fSkubmFtZSB8fCB0Lm1hcmtldCkgKyAn"
    "PC9zcGFuPjwvZGl2Pic7CiAgaHRtbCArPSAnPGRpdiBjbGFzcz0iYXJjaC1tZXRhIj4nICsgZXNj"
    "KCh0LnNhdmVkX2F0IHx8ICcnKS5zbGljZSgwLCAxMCkpICsgJzwvZGl2Pic7CiAgaHRtbCArPSAn"
    "PGRpdiBjbGFzcz0iYXJjaC1kZXNjIj4nICsgZXNjKHQuZGVzYykgKyAnPC9kaXY+JzsKICBpZiAo"
    "dC5yZWxldmFuY2UpIGh0bWwgKz0gJzxkaXYgc3R5bGU9ImZvbnQtc2l6ZToxMXB4O2NvbG9yOnZh"
    "cigtLWFjY2VudDIpO2ZvbnQtc3R5bGU6aXRhbGljO21hcmdpbi10b3A6NHB4Ij4nICsgZXNjKHQu"
    "cmVsZXZhbmNlKSArICc8L2Rpdj4nOwogIGlmICh0LnNpZ25hbHMpIGh0bWwgKz0gJzxkaXYgc3R5"
    "bGU9ImZvbnQtc2l6ZToxMXB4O2NvbG9yOnZhcigtLW11dGVkKTttYXJnaW4tdG9wOjZweCI+PHN0"
    "cm9uZz5TaWduYWxzOjwvc3Ryb25nPiAnICsgZXNjKHQuc2lnbmFscykgKyAnPC9kaXY+JzsKICBp"
    "ZiAodC5mb3JtYXRfaGludCkgaHRtbCArPSAnPGRpdiBzdHlsZT0iZm9udC1zaXplOjExcHg7Y29s"
    "b3I6dmFyKC0tZ3JlZW4pO21hcmdpbi10b3A6NnB4O2ZvbnQtc3R5bGU6aXRhbGljIj5Gb3JtYXQg"
    "YW5nbGU6ICcgKyBlc2ModC5mb3JtYXRfaGludCkgKyAnPC9kaXY+JzsKICB2YXIgbGlua3MgPSB0"
    "LmxpbmtzIHx8IFtdOwogIGZvciAodmFyIGwgPSAwOyBsIDwgbGlua3MubGVuZ3RoICYmIGwgPCA0"
    "OyBsKyspIHsgaHRtbCArPSAnPGEgY2xhc3M9ImFyY2gtbGluayIgaHJlZj0iJyArIGVzYyhsaW5r"
    "c1tsXS51cmwpICsgJyIgdGFyZ2V0PSJfYmxhbmsiIHJlbD0ibm9vcGVuZXIiPicgKyBlc2MobGlu"
    "a3NbbF0udGl0bGUpICsgJzwvYT4nOyB9CiAgaHRtbCArPSAnPGRpdiBzdHlsZT0iZGlzcGxheTpm"
    "bGV4O2dhcDo4cHg7YWxpZ24taXRlbXM6Y2VudGVyO21hcmdpbi10b3A6OHB4Ij48aW5wdXQgY2xh"
    "c3M9InRhZy1pbnB1dCIgcGxhY2Vob2xkZXI9ImFkZCB0YWcuLi4iIHZhbHVlPSInICsgZXNjKHQu"
    "dGFnKSArICciIG9uY2hhbmdlPSJhcmNoU2V0VGFnKCcgKyB0LmlkICsgJyx0aGlzLnZhbHVlKSIv"
    "Pic7CiAgaHRtbCArPSAnPHNwYW4gc3R5bGU9ImN1cnNvcjpwb2ludGVyO2ZvbnQtc2l6ZToxMXB4"
    "O2NvbG9yOnZhcigtLW11dGVkKSIgb25jbGljaz0iYXJjaERlbGV0ZSgnICsgdC5pZCArICcpIj5k"
    "ZWxldGU8L3NwYW4+PC9kaXY+PC9kaXY+JzsKICByZXR1cm4gaHRtbDsKfQpmdW5jdGlvbiBhcmNo"
    "UGFyYW1zKCkgewogIHZhciBwID0gW107CiAgdmFyIHEgPSBkb2N1bWVudC5nZXRFbGVtZW50QnlJ"
    "ZCgnYXJjaC1xJykudmFsdWUudHJpbSgpOwogIGlmIChxKSBwLnB1c2goJ3E9JyArIGVuY29kZVVS"
    "SUNvbXBvbmVudChxKSk7CiAgWydtYXJrZXQnLCdtb21lbnR1bScsJ3RhZycsJ3NvcnQnXS5mb3JF"
    "YWNoKGZ1bmN0aW9uKGspIHsgdmFyIHYgPSBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnYXJjaC0n"
    "ICsgaykudmFsdWU7IGlmICh2KSBwLnB1c2goayArICc9JyArIGVuY29kZVVSSUNvbXBvbmVudCh2"
    "KSk7IH0pOwogIHJldHVybiBwOwp9CmZ1bmN0aW9uIGFyY2hMb2FkKHJlc2V0KSB7CiAgYXJjaE1v"
    "ZGUgPSAnbGlzdCc7CiAgaWYgKHJlc2V0KSBhcmNoT2Zmc2V0ID0gMDsKICB2YXIgZWwgPSBkb2N1"
    "bWVudC5nZXRFbGVtZW50QnlJZCgnYXJjaC1saXN0Jyk7CiAgaWYgKHJlc2V0KSBlbC5pbm5lckhU"
    "TUwgPSAnPGRpdiBjbGFzcz0iZW1wdHkiPjxzcGFuIGNsYXNzPSJsb2FkZXIiPjwvc3Bhbj48L2Rp"
    "dj4nOwogIGZldGNoKCcvYXJjaGl2ZS9saXN0PycgKyBhcmNoUGFyYW1zKCkuY29uY2F0KFsnbGlt"
    "aXQ9MzAnLCAnb2Zmc2V0PScgKyBhcmNoT2Zmc2V0XSkuam9pbignJicpKQogIC50aGVuKGZ1bmN0"
    "aW9uKHIpIHsgcmV0dXJuIHIuanNvbigpOyB9KQogIC50aGVuKGZ1bmN0aW9uKGQpIHsKICAgIGFy"
    "Y2hGYWNldHMoZC5mYWNldHMgfHwge30pOwogICAgdmFyIHRzID0gZC50cmVuZHMgfHwgW107CiAg"
    "ICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnYXJjaC10b3RhbCcpLnRleHRDb250ZW50ID0gZC50"
    "b3RhbCArICcgdHJlbmRzJzsKICAgIHZhciBodG1sID0gJyc7CiAgICBmb3IgKHZhciBpID0gMDsg"
    "aSA8IHRzLmxlbmd0aDsgaSsrKSBodG1sICs9IGFyY2hDYXJkKHRzW2ldKTsKICAgIGlmIChyZXNl"
    "dCkgZWwuaW5uZXJIVE1MID0gaHRtbCB8fCAnPGRpdiBjbGFzcz0iZW1wdHkiPk5vIHRyZW5kcyBt"
    "YXRjaC4gU2F2ZSB0cmVuZHMgZnJvbSB0aGUgZGFzaGJvYXJkIHRvIGJ1aWxkIHRoZSBhcmNoaXZl"
    "LjwvZGl2Pic7CiAgICBlbHNlIGVsLmluc2VydEFkamFjZW50SFRNTCgnYmVmb3JlZW5kJywgaHRt"
    "bCk7CiAgICBhcmNoT2Zmc2V0ICs9IHRzLmxlbmd0aDsKICAgIGRvY3VtZW50LmdldEVsZW1lbnRC"
    "eUlkKCdhcmNoLW1vcmUnKS5pbm5lckhUTUwgPSBhcmNoT2Zmc2V0IDwgZC50b3RhbCA/ICc8YnV0"
    "dG9uIGNsYXNzPSJzY2FuLWJ0biIgb25jbGljaz0iYXJjaExvYWQoZmFsc2UpIj5Mb2FkIG1vcmU8"
    "L2J1dHRvbj4nIDogJyc7CiAgfSkKICAuY2F0Y2goZnVuY3Rpb24oZSkgeyBkb2N1bWVudC5nZXRF"
    "bGVtZW50QnlJZCgnYXJjaGl2ZS1lcnInKS5pbm5lckhUTUwgPSAnPGRpdiBjbGFzcz0iZXJyYm94"
    "Ij5Db3VsZCBub3QgbG9hZCBhcmNoaXZlOiAnICsgZS5tZXNzYWdlICsgJzwvZGl2Pic7IH0pOwp9"
    "CmZ1bmN0aW9uIGFyY2hGYWNldHMoZikgewogIHZhciBtcyA9IGRvY3VtZW50LmdldEVsZW1lbnRC"
    "eUlkKCdhcmNoLW1hcmtldCcpLCB0ZyA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdhcmNoLXRh"
    "ZycpOwogIHZhciBtdiA9IG1zLnZhbHVlLCB0diA9IHRnLnZhbHVlOwogIHZhciBtaCA9ICc8b3B0"
    "aW9uIHZhbHVlPSIiPkFsbCBtYXJrZXRzPC9vcHRpb24+JzsKICBPYmplY3Qua2V5cyhNQVJLRVRT"
    "KS5mb3JFYWNoKGZ1bmN0aW9uKGspIHsgbWggKz0gJzxvcHRpb24gdmFsdWU9IicgKyBrICsgJyI+"
    "JyArIE1BUktFVFNba10ubmFtZSArICcgKCcgKyAoKGYubWFya2V0cyB8fCB7fSlba10gfHwgMCkg"
    "KyAnKTwvb3B0aW9uPic7IH0pOwogIG1zLmlubmVySFRNTCA9IG1oOyBtcy52YWx1ZSA9IG12Owog"
    "IHZhciB0aCA9ICc8b3B0aW9uIHZhbHVlPSIiPkFsbCB0YWdzPC9vcHRpb24+JzsKICBPYmplY3Qu"
    "a2V5cyhmLnRhZ3MgfHwge30pLnNvcnQoKS5mb3JFYWNoKGZ1bmN0aW9uKGspIHsgdGggKz0gJzxv"
    "cHRpb24gdmFsdWU9IicgKyBlc2MoaykgKyAnIj4nICsgZXNjKGspICsgJyAoJyArIGYudGFnc1tr"
    "XSArICcpPC9vcHRpb24+JzsgfSk7CiAgdGcuaW5uZXJIVE1MID0gdGg7IHRnLnZhbHVlID0gdHY7"
    "Cn0KZnVuY3Rpb24gYXJjaFNtYXJ0KCkgewogIHZhciBxID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5"
    "SWQoJ2FyY2gtcScpLnZhbHVlLnRyaW0oKTsKICBpZiAoIXEpIHJldHVybiBhcmNoTG9hZCh0cnVl"
    "KTsKICBhcmNoTW9kZSA9ICdzbWFydCc7CiAgdmFyIGVsID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5"
    "SWQoJ2FyY2gtbGlzdCcpOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdhcmNoLW1vcmUnKS5p"
    "bm5lckhUTUwgPSAnJzsKICBlbC5pbm5lckhUTUwgPSAnPGRpdiBjbGFzcz0iZW1wdHkiPjxzcGFu"
    "IGNsYXNzPSJsb2FkZXIiPjwvc3Bhbj5TbWFydCBzZWFyY2guLi48L2Rpdj4nOwogIGZldGNoKCcv"
    "YXJjaGl2ZS9zZWFyY2gnLCB7IG1ldGhvZDogJ1BPU1QnLCBoZWFkZXJzOiB7ICdDb250ZW50LVR5"
    "cGUnOiAnYXBwbGljYXRpb24vanNvbicgfSwgYm9keTogSlNPTi5zdHJpbmdpZnkoeyBxdWVyeTog"
    "cSwgbWFya2V0OiBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnYXJjaC1tYXJrZXQnKS52YWx1ZSB9"
    "KSB9KQogIC50aGVuKGZ1bmN0aW9uKHIpIHsgcmV0dXJuIHIuanNvbigpOyB9KQogIC50aGVuKGZ1"
    "bmN0aW9uKGQpIHsKICAgIGlmIChkLmVycm9yKSB0aHJvdyBuZXcgRXJyb3IoZC5lcnJvcik7CiAg"
    "ICB2YXIgcnMgPSBkLnJlc3VsdHMgfHwgW107CiAgICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgn"
    "YXJjaC10b3RhbCcpLnRleHRDb250ZW50ID0gcnMubGVuZ3RoICsgJyBzbWFydCBtYXRjaGVzJzsK"
    "ICAgIHZhciBodG1sID0gJyc7CiAgICBmb3IgKHZhciBpID0gMDsgaSA8IHJzLmxlbmd0aDsgaSsr"
    "KSBodG1sICs9IGFyY2hDYXJkKHJzW2ldKTsKICAgIGVsLmlubmVySFRNTCA9IGh0bWwgfHwgJzxk"
    "aXYgY2xhc3M9ImVtcHR5Ij5Ob3RoaW5nIHJlbGV2YW50IGZvdW5kIGZvciAiJyArIGVzYyhxKSAr"
    "ICciLjwvZGl2Pic7CiAgfSkKICAuY2F0Y2goZnVuY3Rpb24oZSkgeyBlbC5pbm5lckhUTUwgPSAn"
    "PGRpdiBjbGFzcz0iZW1wdHkiPlNlYXJjaCBmYWlsZWQ6ICcgKyBlc2MoZS5tZXNzYWdlKSArICc8"
    "L2Rpdj4nOyB9KTsKfQpmdW5jdGlvbiBhcmNoSW5zcGlyZSgpIHsgZG9jdW1lbnQuZ2V0RWxlbWVu"
    "dEJ5SWQoJ2FyY2gtc29ydCcpLnZhbHVlID0gJ3JhbmRvbSc7IGRvY3VtZW50LmdldEVsZW1lbnRC"
    "eUlkKCdhcmNoLXEnKS52YWx1ZSA9ICcnOyBhcmNoTG9hZCh0cnVlKTsgfQpmdW5jdGlvbiBhcmNo"
    "U2V0VGFnKGlkLCB0YWcpIHsKICBmZXRjaCgnL2FyY2hpdmUvdGFnJywgeyBtZXRob2Q6ICdQT1NU"
    "JywgaGVhZGVyczogeyAnQ29udGVudC1UeXBlJzogJ2FwcGxpY2F0aW9uL2pzb24nIH0sIGJvZHk6"
    "IEpTT04uc3RyaW5naWZ5KHsgaWQ6IGlkLCB0YWc6IHRhZyB9KSB9KS5jYXRjaChmdW5jdGlvbigp"
    "IHt9KTsKfQpmdW5jdGlvbiBhcmNoRGVsZXRlKGlkKSB7CiAgaWYgKCFjb25maXJtKCdEZWxldGUg"
    "dGhpcyB0cmVuZCBmcm9tIHRoZSBhcmNoaXZlPycpKSByZXR1cm47CiAgZmV0Y2goJy9hcmNoaXZl"
    "L2RlbGV0ZScsIHsgbWV0aG9kOiAnUE9TVCcsIGhlYWRlcnM6IHsgJ0NvbnRlbnQtVHlwZSc6ICdh"
    "cHBsaWNhdGlvbi9qc29uJyB9LCBib2R5OiBKU09OLnN0cmluZ2lmeSh7IGlkOiBpZCB9KSB9KQog"
    "IC50aGVuKGZ1bmN0aW9uKCkgeyB2YXIgZSA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdhYy0n"
    "ICsgaWQpOyBpZiAoZSkgZS5yZW1vdmUoKTsgfSk7Cn0KZnVuY3Rpb24gbG9hZEFyY2hpdmUoKSB7"
    "IGFyY2hMb2FkKHRydWUpOyB9CmluaXRNYXJrZXRzKCk7CndpbmRvdy5yYWRhclJlYWR5ID0gdHJ1"
    "ZTsKPC9zY3JpcHQ+CjwvYm9keT4KPC9odG1sPgo="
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
    saved_trends = (body.get("trends") or [])[:1]  # one trend per request, never combined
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
        "\n\nGenerate first format ideas based ONLY on this ONE cultural trend spotted in {market} media today. Do not combine it with any other trend or theme:\n\n{}\n\n"
        "Write all output text in {language}.\n\n"
        "Return ONLY a JSON object starting with {{ ending with }}:\n"
        "{{\"formats\":[{{\"title\":\"Format title\",\"logline\":\"One punchy sentence.\","
        "\"trendBasis\":\"The name of this trend\",\"hook\":\"What makes this emotionally compelling for the local audience?\","
        "\"channel\":\"a fitting local broadcaster or streamer\",\"whyNew\":\"One sentence on why this fills a gap in the catalogue\"}}]}}\n\n"
        "Generate exactly 3 specific, pitchable format concepts that all grow directly out of this one trend. Make them feel fresh and distinct from the existing catalogue."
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
