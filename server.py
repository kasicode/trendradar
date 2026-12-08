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
    "dHJhbnNmb3JtOiByb3RhdGUoMzYwZGVnKTsgfSB9Cjwvc3R5bGU+CjwvaGVhZD4KPGJvZHk+Cgo8"
    "ZGl2IGNsYXNzPSJzaWRlYmFyIj4KICA8ZGl2IGNsYXNzPSJzaWRlYmFyLWxvZ28iPgogICAgPGRp"
    "diBjbGFzcz0ibmFtZSI+VHJlbnRyYWRhcjwvZGl2PgogICAgPGRpdiBjbGFzcz0idGFnbGluZSI+"
    "Q3VsdHVyYWwgc2lnbmFsIGludGVsbGlnZW5jZTwvZGl2PgogIDwvZGl2PgogIDxkaXYgY2xhc3M9"
    "InNpZGViYXItc2VjdGlvbiI+CiAgICA8ZGl2IGNsYXNzPSJzaWRlYmFyLXNlY3Rpb24tbGFiZWwi"
    "PlZpZXdzPC9kaXY+CiAgICA8ZGl2IGNsYXNzPSJuYXYtaXRlbSBhY3RpdmUiIGlkPSJuYXYtZCIg"
    "b25jbGljaz0ic3dpdGNoVmlldygnZGFzaGJvYXJkJykiPgogICAgICA8c3BhbiBjbGFzcz0ibmF2"
    "LWRvdCI+PC9zcGFuPiBEYXNoYm9hcmQKICAgIDwvZGl2PgogICAgPGRpdiBjbGFzcz0ibmF2LWl0"
    "ZW0iIGlkPSJuYXYtYSIgb25jbGljaz0ic3dpdGNoVmlldygnYXJjaGl2ZScpIj4KICAgICAgPHNw"
    "YW4gY2xhc3M9Im5hdi1kb3QiPjwvc3Bhbj4gQXJjaGl2ZQogICAgPC9kaXY+CiAgPC9kaXY+CiAg"
    "PGRpdiBjbGFzcz0ic2lkZWJhci1zb3VyY2VzIj4KICAgIDxkaXYgY2xhc3M9InNpZGViYXItc291"
    "cmNlcy1sYWJlbCI+QWN0aXZlIHNvdXJjZXM8L2Rpdj4KICAgIDxkaXYgaWQ9InNyYy1waWxscyI+"
    "PC9kaXY+CiAgPC9kaXY+CjwvZGl2PgoKPGRpdiBjbGFzcz0ibWFpbiI+CiAgPGRpdiBjbGFzcz0i"
    "dG9wYmFyIj4KICAgIDxkaXYgY2xhc3M9InRvcGJhci10aXRsZSIgaWQ9InBhZ2UtdGl0bGUiPkRh"
    "c2hib2FyZDwvZGl2PgogICAgPGRpdiBjbGFzcz0idG9wYmFyLXJpZ2h0IiBpZD0ic2Nhbi1jb250"
    "cm9scyI+CiAgICAgIDxzZWxlY3QgY2xhc3M9InNlbCIgaWQ9InJlZ2lvbi1zZWwiIG9uY2hhbmdl"
    "PSJvbk1hcmtldENoYW5nZSgpIj48L3NlbGVjdD4KICAgICAgPHNlbGVjdCBjbGFzcz0ic2VsIiBp"
    "ZD0ibGFuZy1zZWwiIHRpdGxlPSJPdXRwdXQgbGFuZ3VhZ2UiPgogICAgICAgIDxvcHRpb24gdmFs"
    "dWU9ImVuIj5PdXRwdXQ6IEVuZ2xpc2g8L29wdGlvbj4KICAgICAgICA8b3B0aW9uIHZhbHVlPSJs"
    "b2NhbCI+T3V0cHV0OiBsb2NhbCBsYW5ndWFnZTwvb3B0aW9uPgogICAgICA8L3NlbGVjdD4KICAg"
    "ICAgPHNlbGVjdCBjbGFzcz0ic2VsIiBpZD0iaG9yaXpvbi1zZWwiPgogICAgICAgIDxvcHRpb24g"
    "dmFsdWU9ImVtZXJnaW5nIj5FbWVyZ2luZzwvb3B0aW9uPgogICAgICAgIDxvcHRpb24gdmFsdWU9"
    "InJpc2luZyI+UmlzaW5nPC9vcHRpb24+CiAgICAgICAgPG9wdGlvbiB2YWx1ZT0iYWxsIj5BbGwg"
    "c2lnbmFsczwvb3B0aW9uPgogICAgICA8L3NlbGVjdD4KICAgICAgPGJ1dHRvbiBjbGFzcz0ic2Nh"
    "bi1idG4iIGlkPSJnZW4tdG9wIiBvbmNsaWNrPSJnZW5lcmF0ZUZvcm1hdHMoKSIgZGlzYWJsZWQg"
    "c3R5bGU9ImJhY2tncm91bmQ6cmdiYSgxNiwxODUsMTI5LDAuMTUpO2NvbG9yOnZhcigtLWdyZWVu"
    "KTtib3JkZXI6MXB4IHNvbGlkIHJnYmEoMTYsMTg1LDEyOSwwLjQpO29wYWNpdHk6LjUiPkdlbmVy"
    "YXRlIGZvcm1hdCBpZGVhcyAoMCk8L2J1dHRvbj4KICAgICAgPGJ1dHRvbiBjbGFzcz0ic2Nhbi1i"
    "dG4iIGlkPSJzY2FuLWJ0biIgb25jbGljaz0icnVuU2NhbigpIj5TY2FuIG5vdzwvYnV0dG9uPgog"
    "ICAgPC9kaXY+CiAgPC9kaXY+CgogIDxkaXYgY2xhc3M9ImNvbnRlbnQiPgogICAgPGRpdiBpZD0i"
    "dmlldy1kYXNoYm9hcmQiPgogICAgICA8ZGl2IGNsYXNzPSJzdGF0dXMtYmFyIj4KICAgICAgICA8"
    "ZGl2IGNsYXNzPSJzdGF0dXMtZG90IiBpZD0ic3RhdHVzLWRvdCI+PC9kaXY+CiAgICAgICAgPHNw"
    "YW4gaWQ9InN0YXR1cy10ZXh0Ij5SZWFkeSB0byBzY2FuPC9zcGFuPgogICAgICAgIDxzcGFuIGlk"
    "PSJoZWFkbGluZS1jb3VudCIgc3R5bGU9ImNvbG9yOnJnYmEoMjU1LDI1NSwyNTUsMC4yKSI+PC9z"
    "cGFuPgogICAgICA8L2Rpdj4KICAgICAgPGRpdiBjbGFzcz0icHJvZ3Jlc3MtYmFyIj48ZGl2IGNs"
    "YXNzPSJwcm9ncmVzcy1maWxsIiBpZD0icHJvZ3Jlc3MtZmlsbCI+PC9kaXY+PC9kaXY+CiAgICAg"
    "IDxkaXYgaWQ9ImVyci1ib3giPjwvZGl2PgoKICAgICAgPGRpdiBjbGFzcz0iZ3JpZC0zIj4KICAg"
    "ICAgICA8ZGl2PgogICAgICAgICAgPGRpdiBjbGFzcz0iY2FyZCI+CiAgICAgICAgICAgIDxkaXYg"
    "Y2xhc3M9ImNhcmQtaGVhZGVyIiBzdHlsZT0icGFkZGluZy1ib3R0b206MCI+CiAgICAgICAgICAg"
    "ICAgPGRpdiBjbGFzcz0idGFicyI+CiAgICAgICAgICAgICAgICA8YnV0dG9uIGNsYXNzPSJ0YWIt"
    "YnRuIGFjdGl2ZSIgaWQ9InRhYi10IiBvbmNsaWNrPSJzd2l0Y2hUYWIoJ3RyZW5kcycpIj5DdWx0"
    "dXJhbCB0cmVuZHM8L2J1dHRvbj4KICAgICAgICAgICAgICAgIDxidXR0b24gY2xhc3M9InRhYi1i"
    "dG4iIGlkPSJ0YWItZiIgb25jbGljaz0ic3dpdGNoVGFiKCdmb3JtYXRzJykiPkZvcm1hdCBpZGVh"
    "czwvYnV0dG9uPgogICAgICAgICAgICAgIDwvZGl2PgogICAgICAgICAgICA8L2Rpdj4KICAgICAg"
    "ICAgICAgPGRpdiBjbGFzcz0iY2FyZC1ib2R5Ij4KICAgICAgICAgICAgICA8ZGl2IGlkPSJwYW5l"
    "LXRyZW5kcyI+PGRpdiBpZD0idHJlbmRzLWxpc3QiPjxkaXYgY2xhc3M9ImVtcHR5Ij5QcmVzcyAi"
    "U2NhbiBub3ciIHRvIGRldGVjdCB0cmVuZHMuPC9kaXY+PC9kaXY+PC9kaXY+CiAgICAgICAgICAg"
    "ICAgPGRpdiBpZD0icGFuZS1mb3JtYXRzIiBzdHlsZT0iZGlzcGxheTpub25lIj4KICAgICAgICAg"
    "ICAgICAgIDxkaXYgaWQ9ImZvcm1hdHMtbGlzdCI+PGRpdiBjbGFzcz0iZW1wdHkiPlNhdmUgdHJl"
    "bmRzLCB0aGVuIGdlbmVyYXRlIGZvcm1hdCBpZGVhcy48L2Rpdj48L2Rpdj4KICAgICAgICAgICAg"
    "ICA8L2Rpdj4KICAgICAgICAgICAgPC9kaXY+CiAgICAgICAgICA8L2Rpdj4KICAgICAgICA8L2Rp"
    "dj4KCiAgICAgICAgPGRpdj4KICAgICAgICAgIDxkaXYgY2xhc3M9ImNhcmQiPgogICAgICAgICAg"
    "ICA8ZGl2IGNsYXNzPSJjYXJkLWhlYWRlciI+PGRpdiBjbGFzcz0iY2FyZC10aXRsZSIgaWQ9InJh"
    "ZGFyLXRpdGxlIj5SZXNlYXJjaCByYWRhciAmbWRhc2g7IG5ldyBzdHVkaWVzPC9kaXY+PGJ1dHRv"
    "biBjbGFzcz0ic2Nhbi1idG4iIHN0eWxlPSJwYWRkaW5nOjRweCAxMHB4O2ZvbnQtc2l6ZToxMXB4"
    "IiBvbmNsaWNrPSJsb2FkUmFkYXIodHJ1ZSkiPlNjYW4gc3R1ZGllczwvYnV0dG9uPjwvZGl2Pgog"
    "ICAgICAgICAgICA8ZGl2IGNsYXNzPSJjYXJkLWJvZHkiPjxkaXYgaWQ9InJlc2VhcmNoLWZlZWQi"
    "PjxkaXYgY2xhc3M9ImVtcHR5Ij5SZXNlYXJjaCBsb2FkcyB3aGVuIHlvdSBzY2FuLjwvZGl2Pjwv"
    "ZGl2PjwvZGl2PgogICAgICAgICAgPC9kaXY+CiAgICAgICAgPC9kaXY+CgogICAgICAgIDxkaXY+"
    "CiAgICAgICAgICA8ZGl2IGNsYXNzPSJjYXJkIiBzdHlsZT0ibWFyZ2luLWJvdHRvbToxNnB4Ij4K"
    "ICAgICAgICAgICAgPGRpdiBjbGFzcz0iY2FyZC1oZWFkZXIiPjxkaXYgY2xhc3M9ImNhcmQtdGl0"
    "bGUiPlNhdmVkIHRyZW5kczwvZGl2PjwvZGl2PgogICAgICAgICAgICA8ZGl2IGNsYXNzPSJjYXJk"
    "LWJvZHkiPgogICAgICAgICAgICAgIDxkaXYgaWQ9InNhdmVkLWxpc3QiIHN0eWxlPSJtYXgtaGVp"
    "Z2h0OjM0dmg7b3ZlcmZsb3cteTphdXRvIj48ZGl2IGNsYXNzPSJlbXB0eSI+Tm8gc2F2ZWQgdHJl"
    "bmRzIHlldC48L2Rpdj48L2Rpdj4KICAgICAgICAgICAgICA8ZGl2IGlkPSJnZW4tcm93IiBzdHls"
    "ZT0iZGlzcGxheTpub25lIj48YnV0dG9uIGNsYXNzPSJnZW4tYnRuIiBvbmNsaWNrPSJnZW5lcmF0"
    "ZUZvcm1hdHMoKSI+R2VuZXJhdGUgZm9ybWF0IGlkZWFzICZyYXJyOzwvYnV0dG9uPjwvZGl2Pgog"
    "ICAgICAgICAgICA8L2Rpdj4KICAgICAgICAgIDwvZGl2PgogICAgICAgICAgPGRpdiBjbGFzcz0i"
    "Y2FyZCI+CiAgICAgICAgICAgIDxkaXYgY2xhc3M9ImNhcmQtaGVhZGVyIj48ZGl2IGNsYXNzPSJj"
    "YXJkLXRpdGxlIj5MaXZlIGhlYWRsaW5lczwvZGl2PjwvZGl2PgogICAgICAgICAgICA8ZGl2IGNs"
    "YXNzPSJjYXJkLWJvZHkiPjxkaXYgaWQ9InNpZ25hbC1mZWVkIj48ZGl2IGNsYXNzPSJlbXB0eSI+"
    "SGVhZGxpbmVzIGFwcGVhciBhZnRlciBzY2FubmluZy48L2Rpdj48L2Rpdj48L2Rpdj4KICAgICAg"
    "ICAgIDwvZGl2PgogICAgICAgIDwvZGl2PgogICAgICA8L2Rpdj4KCiAgICA8L2Rpdj4KCiAgICA8"
    "ZGl2IGlkPSJ2aWV3LWFyY2hpdmUiIHN0eWxlPSJkaXNwbGF5Om5vbmUiPgogICAgICA8ZGl2IGlk"
    "PSJhcmNoaXZlLWVyciI+PC9kaXY+CiAgICAgIDxkaXYgY2xhc3M9ImNhcmQiIHN0eWxlPSJtYXJn"
    "aW4tYm90dG9tOjE2cHgiPgogICAgICAgIDxkaXYgY2xhc3M9ImNhcmQtaGVhZGVyIj48ZGl2IGNs"
    "YXNzPSJjYXJkLXRpdGxlIj5UcmVuZCBhcmNoaXZlPC9kaXY+PGRpdiBpZD0iYXJjaC10b3RhbCIg"
    "c3R5bGU9ImZvbnQtc2l6ZToxMXB4O2NvbG9yOnZhcigtLW11dGVkKSI+PC9kaXY+PC9kaXY+CiAg"
    "ICAgICAgPGRpdiBjbGFzcz0iY2FyZC1ib2R5IiBzdHlsZT0icGFkZGluZzoxNHB4IDE2cHgiPgog"
    "ICAgICAgICAgPGRpdiBzdHlsZT0iZGlzcGxheTpmbGV4O2dhcDoxMHB4O2FsaWduLWl0ZW1zOmNl"
    "bnRlcjtmbGV4LXdyYXA6d3JhcCI+CiAgICAgICAgICAgIDxpbnB1dCBpZD0iYXJjaC1xIiB0eXBl"
    "PSJ0ZXh0IiBwbGFjZWhvbGRlcj0iU2VhcmNoIHdvcmRzLCBvciBkZXNjcmliZSBhIGNvbmNlcHQg"
    "Zm9yIHNtYXJ0IHNlYXJjaC4uLiIKICAgICAgICAgICAgICBzdHlsZT0iZmxleDoxO21pbi13aWR0"
    "aDoyMjBweDtmb250LXNpemU6MTNweDtwYWRkaW5nOjlweCAxNHB4O2JvcmRlci1yYWRpdXM6OHB4"
    "O2JvcmRlcjoxcHggc29saWQgdmFyKC0tYm9yZGVyMik7YmFja2dyb3VuZDpyZ2JhKDI1NSwyNTUs"
    "MjU1LDAuMDQpO2NvbG9yOnZhcigtLXRleHQpO291dGxpbmU6bm9uZSIKICAgICAgICAgICAgICBv"
    "bmlucHV0PSJhcmNoRGVib3VuY2UoKSIgb25rZXlkb3duPSJpZihldmVudC5rZXk9PT0nRW50ZXIn"
    "KWFyY2hTbWFydCgpIiAvPgogICAgICAgICAgICA8YnV0dG9uIGNsYXNzPSJzY2FuLWJ0biIgb25j"
    "bGljaz0iYXJjaFNtYXJ0KCkiPlNtYXJ0IHNlYXJjaDwvYnV0dG9uPgogICAgICAgICAgICA8YnV0"
    "dG9uIGNsYXNzPSJzY2FuLWJ0biIgc3R5bGU9ImJhY2tncm91bmQ6cmdiYSgyNTUsMjU1LDI1NSww"
    "LjA4KSIgb25jbGljaz0iYXJjaEluc3BpcmUoKSI+SW5zcGlyZSBtZTwvYnV0dG9uPgogICAgICAg"
    "ICAgPC9kaXY+CiAgICAgICAgICA8ZGl2IHN0eWxlPSJkaXNwbGF5OmZsZXg7Z2FwOjhweDtmbGV4"
    "LXdyYXA6d3JhcDttYXJnaW4tdG9wOjEycHgiPgogICAgICAgICAgICA8c2VsZWN0IGNsYXNzPSJz"
    "ZWwiIGlkPSJhcmNoLW1hcmtldCIgb25jaGFuZ2U9ImFyY2hMb2FkKHRydWUpIj48L3NlbGVjdD4K"
    "ICAgICAgICAgICAgPHNlbGVjdCBjbGFzcz0ic2VsIiBpZD0iYXJjaC1tb21lbnR1bSIgb25jaGFu"
    "Z2U9ImFyY2hMb2FkKHRydWUpIj4KICAgICAgICAgICAgICA8b3B0aW9uIHZhbHVlPSIiPkFsbCBt"
    "b21lbnR1bTwvb3B0aW9uPjxvcHRpb24gdmFsdWU9ImVtZXJnaW5nIj5FbWVyZ2luZzwvb3B0aW9u"
    "PjxvcHRpb24gdmFsdWU9InJpc2luZyI+UmlzaW5nPC9vcHRpb24+PG9wdGlvbiB2YWx1ZT0iZXN0"
    "YWJsaXNoZWQiPkVzdGFibGlzaGVkPC9vcHRpb24+PG9wdGlvbiB2YWx1ZT0ic2hpZnRpbmciPlNo"
    "aWZ0aW5nPC9vcHRpb24+CiAgICAgICAgICAgIDwvc2VsZWN0PgogICAgICAgICAgICA8c2VsZWN0"
    "IGNsYXNzPSJzZWwiIGlkPSJhcmNoLXRhZyIgb25jaGFuZ2U9ImFyY2hMb2FkKHRydWUpIj48b3B0"
    "aW9uIHZhbHVlPSIiPkFsbCB0YWdzPC9vcHRpb24+PC9zZWxlY3Q+CiAgICAgICAgICAgIDxzZWxl"
    "Y3QgY2xhc3M9InNlbCIgaWQ9ImFyY2gtc29ydCIgb25jaGFuZ2U9ImFyY2hMb2FkKHRydWUpIj48"
    "b3B0aW9uIHZhbHVlPSJuZXciPk5ld2VzdCBmaXJzdDwvb3B0aW9uPjxvcHRpb24gdmFsdWU9Im9s"
    "ZCI+T2xkZXN0IGZpcnN0PC9vcHRpb24+PG9wdGlvbiB2YWx1ZT0icmFuZG9tIj5TaHVmZmxlPC9v"
    "cHRpb24+PC9zZWxlY3Q+CiAgICAgICAgICA8L2Rpdj4KICAgICAgICA8L2Rpdj4KICAgICAgPC9k"
    "aXY+CiAgICAgIDxkaXYgaWQ9ImFyY2gtbGlzdCI+PGRpdiBjbGFzcz0iZW1wdHkiPkxvYWRpbmcu"
    "Li48L2Rpdj48L2Rpdj4KICAgICAgPGRpdiBpZD0iYXJjaC1tb3JlIiBzdHlsZT0idGV4dC1hbGln"
    "bjpjZW50ZXI7bWFyZ2luOjE0cHggMCI+PC9kaXY+CiAgICA8L2Rpdj4KICA8L2Rpdj4KPC9kaXY+"
    "Cgo8c2NyaXB0Pgp2YXIgc2F2ZWQgPSBbXTsKdmFyIHRyZW5kcyA9IFtdOwoKZnVuY3Rpb24gc3dp"
    "dGNoVmlldyh2KSB7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3ZpZXctZGFzaGJvYXJkJyku"
    "c3R5bGUuZGlzcGxheSA9IHYgPT09ICdkYXNoYm9hcmQnID8gJycgOiAnbm9uZSc7CiAgZG9jdW1l"
    "bnQuZ2V0RWxlbWVudEJ5SWQoJ3ZpZXctYXJjaGl2ZScpLnN0eWxlLmRpc3BsYXkgPSB2ID09PSAn"
    "YXJjaGl2ZScgPyAnJyA6ICdub25lJzsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnc2Nhbi1j"
    "b250cm9scycpLnN0eWxlLmRpc3BsYXkgPSB2ID09PSAnZGFzaGJvYXJkJyA/ICcnIDogJ25vbmUn"
    "OwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCduYXYtZCcpLmNsYXNzTmFtZSA9ICduYXYtaXRl"
    "bScgKyAodiA9PT0gJ2Rhc2hib2FyZCcgPyAnIGFjdGl2ZScgOiAnJyk7CiAgZG9jdW1lbnQuZ2V0"
    "RWxlbWVudEJ5SWQoJ25hdi1hJykuY2xhc3NOYW1lID0gJ25hdi1pdGVtJyArICh2ID09PSAnYXJj"
    "aGl2ZScgPyAnIGFjdGl2ZScgOiAnJyk7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3BhZ2Ut"
    "dGl0bGUnKS50ZXh0Q29udGVudCA9IHYgPT09ICdkYXNoYm9hcmQnID8gJ0Rhc2hib2FyZCcgOiAn"
    "QXJjaGl2ZSc7CiAgaWYgKHYgPT09ICdhcmNoaXZlJykgbG9hZEFyY2hpdmUoKTsKfQoKZnVuY3Rp"
    "b24gc3dpdGNoVGFiKHQpIHsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgncGFuZS10cmVuZHMn"
    "KS5zdHlsZS5kaXNwbGF5ID0gdCA9PT0gJ3RyZW5kcycgPyAnJyA6ICdub25lJzsKICBkb2N1bWVu"
    "dC5nZXRFbGVtZW50QnlJZCgncGFuZS1mb3JtYXRzJykuc3R5bGUuZGlzcGxheSA9IHQgPT09ICdm"
    "b3JtYXRzJyA/ICcnIDogJ25vbmUnOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCd0YWItdCcp"
    "LmNsYXNzTmFtZSA9ICd0YWItYnRuJyArICh0ID09PSAndHJlbmRzJyA/ICcgYWN0aXZlJyA6ICcn"
    "KTsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgndGFiLWYnKS5jbGFzc05hbWUgPSAndGFiLWJ0"
    "bicgKyAodCA9PT0gJ2Zvcm1hdHMnID8gJyBhY3RpdmUnIDogJycpOwp9CgpmdW5jdGlvbiBzaG93"
    "RXJyKG1zZykgeyBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnZXJyLWJveCcpLmlubmVySFRNTCA9"
    "ICc8ZGl2IGNsYXNzPSJlcnJib3giPjxzdHJvbmc+RXJyb3I6PC9zdHJvbmc+ICcgKyBtc2cgKyAn"
    "PC9kaXY+JzsgfQpmdW5jdGlvbiBjbGVhckVycigpIHsgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQo"
    "J2Vyci1ib3gnKS5pbm5lckhUTUwgPSAnJzsgfQpmdW5jdGlvbiBzZXRQcm9ncmVzcyhwKSB7IGRv"
    "Y3VtZW50LmdldEVsZW1lbnRCeUlkKCdwcm9ncmVzcy1maWxsJykuc3R5bGUud2lkdGggPSBwICsg"
    "JyUnOyB9CmZ1bmN0aW9uIHNldFNjYW5uaW5nKG9uKSB7IGRvY3VtZW50LmdldEVsZW1lbnRCeUlk"
    "KCdzdGF0dXMtZG90JykuY2xhc3NOYW1lID0gJ3N0YXR1cy1kb3QnICsgKG9uID8gJyBzY2Fubmlu"
    "ZycgOiAnJyk7IH0KCmZ1bmN0aW9uIHJ1blNjYW4oKSB7CiAgY2xlYXJFcnIoKTsKICB2YXIgYnRu"
    "ID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3NjYW4tYnRuJyk7CiAgYnRuLmRpc2FibGVkID0g"
    "dHJ1ZTsgYnRuLnRleHRDb250ZW50ID0gJ1NjYW5uaW5nLi4uJzsKICBzZXRQcm9ncmVzcygxMCk7"
    "IHNldFNjYW5uaW5nKHRydWUpOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdzdGF0dXMtdGV4"
    "dCcpLmlubmVySFRNTCA9ICc8c3BhbiBjbGFzcz0ibG9hZGVyIj48L3NwYW4+RmV0Y2hpbmcgbGl2"
    "ZSBoZWFkbGluZXMuLi4nOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdoZWFkbGluZS1jb3Vu"
    "dCcpLnRleHRDb250ZW50ID0gJyc7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3RyZW5kcy1s"
    "aXN0JykuaW5uZXJIVE1MID0gJzxkaXYgY2xhc3M9ImVtcHR5Ij48c3BhbiBjbGFzcz0ibG9hZGVy"
    "Ij48L3NwYW4+RmV0Y2hpbmcgaGVhZGxpbmVzLi4uPC9kaXY+JzsKICBkb2N1bWVudC5nZXRFbGVt"
    "ZW50QnlJZCgnc2lnbmFsLWZlZWQnKS5pbm5lckhUTUwgPSAnPGRpdiBjbGFzcz0iZW1wdHkiPjxz"
    "cGFuIGNsYXNzPSJsb2FkZXIiPjwvc3Bhbj5Mb2FkaW5nLi4uPC9kaXY+JzsKICBkb2N1bWVudC5n"
    "ZXRFbGVtZW50QnlJZCgncmVzZWFyY2gtZmVlZCcpLmlubmVySFRNTCA9ICc8ZGl2IGNsYXNzPSJl"
    "bXB0eSI+PHNwYW4gY2xhc3M9ImxvYWRlciI+PC9zcGFuPkxvYWRpbmcgcmVzZWFyY2guLi48L2Rp"
    "dj4nOwoKICB2YXIgcmVnaW9uID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3JlZ2lvbi1zZWwn"
    "KS52YWx1ZTsKICB2YXIgaG9yaXpvbiA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdob3Jpem9u"
    "LXNlbCcpLnZhbHVlOwoKICBmZXRjaCgnL3NjcmFwZScsIHsgbWV0aG9kOiAnUE9TVCcsIGhlYWRl"
    "cnM6IHsgJ0NvbnRlbnQtVHlwZSc6ICdhcHBsaWNhdGlvbi9qc29uJyB9LCBib2R5OiBKU09OLnN0"
    "cmluZ2lmeSh7IG1hcmtldDogcmVnaW9uIH0pIH0pCiAgLnRoZW4oZnVuY3Rpb24ocikgeyByZXR1"
    "cm4gci5qc29uKCk7IH0pCiAgLnRoZW4oZnVuY3Rpb24oZCkgewogICAgdmFyIGhlYWRsaW5lcyA9"
    "IGQuaXRlbXMgfHwgW107CiAgICBpZiAoZC5zb3VyY2VzKSB7IHZhciBkZWFkID0gT2JqZWN0Lmtl"
    "eXMoZC5zb3VyY2VzKS5maWx0ZXIoZnVuY3Rpb24oaykgeyByZXR1cm4gZC5zb3VyY2VzW2tdID09"
    "PSAwIHx8IHR5cGVvZiBkLnNvdXJjZXNba10gPT09ICdzdHJpbmcnOyB9KTsgaWYgKGRlYWQubGVu"
    "Z3RoKSBjb25zb2xlLndhcm4oJ1NvdXJjZXMgd2l0aCBubyBpdGVtczonLCBkZWFkLmpvaW4oJywg"
    "JykpOyB9CiAgICBzZXRQcm9ncmVzcyg0MCk7CiAgICBpZiAoZC5lcnJvcikgewogICAgICBzaG93"
    "SW5mbygnU2NyYXBlciBub3RlOiAnICsgZC5lcnJvciArICcg4oCUIHN5bnRoZXNpemluZyB0cmVu"
    "ZHMgZnJvbSBBSSBrbm93bGVkZ2UgaW5zdGVhZC4nKTsKICAgIH0KICAgIGRvY3VtZW50LmdldEVs"
    "ZW1lbnRCeUlkKCdoZWFkbGluZS1jb3VudCcpLnRleHRDb250ZW50ID0gaGVhZGxpbmVzLmxlbmd0"
    "aCArICcgaGVhZGxpbmVzJzsKICAgIHJlbmRlckhlYWRsaW5lcyhoZWFkbGluZXMpOwogICAgbG9h"
    "ZFJlc2VhcmNoKCk7CiAgICByZXR1cm4gc3ludGhlc2l6ZVRyZW5kcyhoZWFkbGluZXMsIHJlZ2lv"
    "biwgaG9yaXpvbik7CiAgfSkKICAudGhlbihmdW5jdGlvbigpIHsgYnRuLmRpc2FibGVkID0gZmFs"
    "c2U7IGJ0bi50ZXh0Q29udGVudCA9ICdTY2FuIG5vdyc7IHNldFNjYW5uaW5nKGZhbHNlKTsgfSkK"
    "ICAuY2F0Y2goZnVuY3Rpb24oZSkgewogICAgc2hvd0VycignU2NhbiBmYWlsZWQ6ICcgKyBlLm1l"
    "c3NhZ2UpOwogICAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3N0YXR1cy10ZXh0JykudGV4dENv"
    "bnRlbnQgPSAnU2NhbiBmYWlsZWQuJzsKICAgIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCd0cmVu"
    "ZHMtbGlzdCcpLmlubmVySFRNTCA9ICc8ZGl2IGNsYXNzPSJlbXB0eSI+U2VlIGVycm9yIGFib3Zl"
    "LjwvZGl2Pic7CiAgICBzZXRQcm9ncmVzcygwKTsgc2V0U2Nhbm5pbmcoZmFsc2UpOwogICAgYnRu"
    "LmRpc2FibGVkID0gZmFsc2U7IGJ0bi50ZXh0Q29udGVudCA9ICdTY2FuIG5vdyc7CiAgfSk7Cn0K"
    "CnZhciBNQVJLRVRTID0gewogIE5MOiB7IG5hbWU6ICdOZXRoZXJsYW5kcycsIGxhbmc6ICdEdXRj"
    "aCcsIGFkajogJ0R1dGNoJywgbG9jYWxlOiAnbmwtTkwnLCBjaGFubmVsczogJ05QTzEsIFJUTDQs"
    "IFNCUzYsIFZpZGVvbGFuZCwgTmV0ZmxpeCBOTCcsIHNvdXJjZXM6IFsnTlUubmwnLCdBRC5ubCcs"
    "J1ZvbGtza3JhbnQnLCdQYXJvb2wnLCdUcm91dycsJ0xpYmVsbGUnLCdMaW5kYS5ubCcsJ1JUTCcs"
    "J05PUycsJ0dvb2dsZSBOZXdzIE5MJywnR29vZ2xlIFRyZW5kcyBOTCddIH0sCiAgTk86IHsgbmFt"
    "ZTogJ05vcndheScsIGxhbmc6ICdOb3J3ZWdpYW4nLCBhZGo6ICdOb3J3ZWdpYW4nLCBsb2NhbGU6"
    "ICduYi1OTycsIGNoYW5uZWxzOiAnTlJLMSwgVFYgMiwgVFZOb3JnZSwgRGlzY292ZXJ5KyBOb3J3"
    "YXksIE5ldGZsaXggTk8nLCBzb3VyY2VzOiBbJ05SSycsJ1ZHJywnRGFnYmxhZGV0JywnR29vZ2xl"
    "IE5ld3MgTk8nLCdHb29nbGUgVHJlbmRzIE5PJ10gfSwKICBTRTogeyBuYW1lOiAnU3dlZGVuJywg"
    "bGFuZzogJ1N3ZWRpc2gnLCBhZGo6ICdTd2VkaXNoJywgbG9jYWxlOiAnc3YtU0UnLCBjaGFubmVs"
    "czogJ1NWVDEsIFRWNCwgS2FuYWwgNSwgVmlhcGxheSwgTmV0ZmxpeCBTRScsIHNvdXJjZXM6IFsn"
    "U1ZUIE55aGV0ZXInLCdBZnRvbmJsYWRldCcsJ0V4cHJlc3NlbicsJ0ROJywnR29vZ2xlIE5ld3Mg"
    "U0UnLCdHb29nbGUgVHJlbmRzIFNFJ10gfSwKICBESzogeyBuYW1lOiAnRGVubWFyaycsIGxhbmc6"
    "ICdEYW5pc2gnLCBhZGo6ICdEYW5pc2gnLCBsb2NhbGU6ICdkYS1ESycsIGNoYW5uZWxzOiAnRFIx"
    "LCBUViAyLCBLYW5hbCA1LCBEaXNjb3ZlcnkrIERlbm1hcmssIE5ldGZsaXggREsnLCBzb3VyY2Vz"
    "OiBbJ0RSIE55aGVkZXInLCdQb2xpdGlrZW4nLCdCVCcsJ0dvb2dsZSBOZXdzIERLJywnR29vZ2xl"
    "IFRyZW5kcyBESyddIH0sCiAgRkk6IHsgbmFtZTogJ0ZpbmxhbmQnLCBsYW5nOiAnRmlubmlzaCcs"
    "IGFkajogJ0Zpbm5pc2gnLCBsb2NhbGU6ICdmaS1GSScsIGNoYW5uZWxzOiAnWWxlIFRWMSwgTVRW"
    "MywgTmVsb25lbiwgUnV1dHUsIE5ldGZsaXggRkknLCBzb3VyY2VzOiBbJ1lsZSBVdXRpc2V0Jywn"
    "SGVsc2luZ2luIFNhbm9tYXQnLCdJbHRhLVNhbm9tYXQnLCdJbHRhbGVodGknLCdHb29nbGUgTmV3"
    "cyBGSScsJ0dvb2dsZSBUcmVuZHMgRkknXSB9LAogIFBMOiB7IG5hbWU6ICdQb2xhbmQnLCBsYW5n"
    "OiAnUG9saXNoJywgYWRqOiAnUG9saXNoJywgbG9jYWxlOiAncGwtUEwnLCBjaGFubmVsczogJ1RW"
    "TiwgUG9sc2F0LCBUVlAxLCBQbGF5ZXIsIE5ldGZsaXggUEwnLCBzb3VyY2VzOiBbJ09uZXQnLCdX"
    "UCcsJ0ludGVyaWEnLCdUVk4yNCcsJ0dvb2dsZSBOZXdzIFBMJywnR29vZ2xlIFRyZW5kcyBQTCdd"
    "IH0sCiAgQkU6IHsgbmFtZTogJ0JlbGdpdW0nLCBsYW5nOiAnRHV0Y2ggYW5kIEZyZW5jaCcsIGFk"
    "ajogJ0JlbGdpYW4gKEZsZW1pc2ggYW5kIFdhbGxvb24pJywgbG9jYWxlOiAnbmwtQkUnLCBjaGFu"
    "bmVsczogJ1ZSVCwgVlRNLCBQbGF5NCwgUlRCRiwgUlRMLVRWSSwgU3RyZWFteiwgTmV0ZmxpeCBC"
    "RScsIHNvdXJjZXM6IFsnVlJUIE5XUycsJ0hMTicsJ1JUQkYnLCdMZSBTb2lyJywnR29vZ2xlIE5l"
    "d3MgTkwtQkUnLCdHb29nbGUgTmV3cyBGUi1CRScsJ0dvb2dsZSBUcmVuZHMgQkUnXSB9Cn07CnZh"
    "ciBjdXJyZW50TWFya2V0ID0gJ05MJzsKZnVuY3Rpb24gaW5pdE1hcmtldHMoKSB7CiAgdmFyIHNl"
    "bCA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdyZWdpb24tc2VsJyk7IHZhciBodG1sID0gJyc7"
    "CiAgT2JqZWN0LmtleXMoTUFSS0VUUykuZm9yRWFjaChmdW5jdGlvbihrKSB7IGh0bWwgKz0gJzxv"
    "cHRpb24gdmFsdWU9IicgKyBrICsgJyI+JyArIE1BUktFVFNba10ubmFtZSArICc8L29wdGlvbj4n"
    "OyB9KTsKICBzZWwuaW5uZXJIVE1MID0gaHRtbDsKICB0cnkgeyB2YXIgbSA9IGxvY2FsU3RvcmFn"
    "ZS5nZXRJdGVtKCd0cmVudHJhZGFyLW1hcmtldCcpOyBpZiAobSAmJiBNQVJLRVRTW21dKSBzZWwu"
    "dmFsdWUgPSBtOyB9IGNhdGNoIChlKSB7fQogIG9uTWFya2V0Q2hhbmdlKCk7Cn0KZnVuY3Rpb24g"
    "b25NYXJrZXRDaGFuZ2UoKSB7CiAgY3VycmVudE1hcmtldCA9IGRvY3VtZW50LmdldEVsZW1lbnRC"
    "eUlkKCdyZWdpb24tc2VsJykudmFsdWU7CiAgdHJ5IHsgbG9jYWxTdG9yYWdlLnNldEl0ZW0oJ3Ry"
    "ZW50cmFkYXItbWFya2V0JywgY3VycmVudE1hcmtldCk7IH0gY2F0Y2ggKGUpIHt9CiAgdmFyIGh0"
    "bWwgPSAnJzsKICBNQVJLRVRTW2N1cnJlbnRNYXJrZXRdLnNvdXJjZXMuZm9yRWFjaChmdW5jdGlv"
    "bihzKSB7IGh0bWwgKz0gJzxzcGFuIGNsYXNzPSJzcmMtcGlsbCBvbiI+JyArIHMgKyAnPC9zcGFu"
    "Pic7IH0pOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdzcmMtcGlsbHMnKS5pbm5lckhUTUwg"
    "PSBodG1sOwogIGlmICh3aW5kb3cucmFkYXJSZWFkeSkgbG9hZFJhZGFyKGZhbHNlKTsKfQpmdW5j"
    "dGlvbiBvdXRMYW5nKCkgewogIHZhciBtID0gTUFSS0VUU1tjdXJyZW50TWFya2V0XTsKICByZXR1"
    "cm4gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2xhbmctc2VsJykudmFsdWUgPT09ICdsb2NhbCcg"
    "PyBtLmxhbmcgOiAnRW5nbGlzaCc7Cn0KCmZ1bmN0aW9uIHN5bnRoZXNpemVUcmVuZHMoaGVhZGxp"
    "bmVzLCByZWdpb24sIGhvcml6b24pIHsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnc3RhdHVz"
    "LXRleHQnKS5pbm5lckhUTUwgPSAnPHNwYW4gY2xhc3M9ImxvYWRlciI+PC9zcGFuPlN5bnRoZXNp"
    "emluZyB0cmVuZHMuLi4nOwogIHNldFByb2dyZXNzKDY1KTsKICB2YXIgaGVhZGxpbmVUZXh0ID0g"
    "aGVhZGxpbmVzLmxlbmd0aAogICAgPyBoZWFkbGluZXMubWFwKGZ1bmN0aW9uKGgpIHsgcmV0dXJu"
    "ICctIFsnICsgaC5zb3VyY2UgKyAnXSAnICsgaC50aXRsZSArICcgKCcgKyBoLnVybCArICcpJzsg"
    "fSkuam9pbignXG4nKQogICAgOiAnKE5vIGxpdmUgaGVhZGxpbmVzIC0gdXNlIHRyYWluaW5nIGtu"
    "b3dsZWRnZSBmb3IgJyArIE1BUktFVFNbcmVnaW9uXS5hZGogKyAnIGN1bHR1cmFsIHRyZW5kcykn"
    "OwogIHZhciBob3Jpem9uTWFwID0geyBlbWVyZ2luZzogJ2VtZXJnaW5nICh3ZWFrIHNpZ25hbHMp"
    "JywgcmlzaW5nOiAncmlzaW5nIChncm93aW5nIG1vbWVudHVtKScsIGFsbDogJ2FsbCBtb21lbnR1"
    "bSBzdGFnZXMnIH07CiAgdmFyIE0gPSBNQVJLRVRTW3JlZ2lvbl07CiAgdmFyIHByb21wdCA9IFsK"
    "ICAgICdZb3UgYXJlIGEgY3VsdHVyYWwgdHJlbmQgYW5hbHlzdCBmb3IgYW4gdW5zY3JpcHRlZCBU"
    "ViBmb3JtYXQgZGV2ZWxvcG1lbnQgdGVhbSB0aGF0IGRldmVsb3BzIHJlYWxpdHkgYW5kIGVudGVy"
    "dGFpbm1lbnQgZm9ybWF0cywgY3VycmVudGx5IGZvY3VzZWQgb24gdGhlICcgKyBNLmFkaiArICcg"
    "bWFya2V0ICgnICsgTS5uYW1lICsgJykuJywKICAgICcnLCAnUmVhbCBoZWFkbGluZXMgZmV0Y2hl"
    "ZCBOT1cgZnJvbSAnICsgTS5uYW1lICsgJyBuZXdzIHNpdGVzIGFuZCBHb29nbGUgVHJlbmRzICho"
    "ZWFkbGluZXMgYXJlIGluICcgKyBNLmxhbmcgKyAnKTonLCAnJywKICAgIGhlYWRsaW5lVGV4dCwg"
    "JycsCiAgICAnSWRlbnRpZnkgJyArIChob3Jpem9uTWFwW2hvcml6b25dIHx8ICdlbWVyZ2luZycp"
    "ICsgJyBodW1hbiBhbmQgY3VsdHVyYWwgdHJlbmRzIGZvciAnICsgTS5hZGogKyAnIGNvbnRleHQu"
    "JywKICAgICdXcml0ZSBBTEwgb3V0cHV0IHRleHQgKG5hbWUsIGRlc2MsIHNpZ25hbHMsIGZvcm1h"
    "dEhpbnQpIGluICcgKyBvdXRMYW5nKCkgKyAnLiBLZWVwIHNvdXJjZUxpbmtzIHRpdGxlcyBleGFj"
    "dGx5IGFzIGluIHRoZSBoZWFkbGluZSBsaXN0IChvcmlnaW5hbCBsYW5ndWFnZSkuJywKICAgICcn"
    "LAogICAgJ0lNUE9SVEFOVCDigJQgRm9jdXMgYXJlYXMgKHVzZSB0aGVzZSBhcyB0cmVuZCBldmlk"
    "ZW5jZSk6JywKICAgICdIdW1hbiBjb25uZWN0aW9uLCBpZGVudGl0eSwgYmVsb25naW5nLCBsb25l"
    "bGluZXNzLCByZWxhdGlvbnNoaXBzLCBsaWZlc3R5bGUsIHdvcmsgY3VsdHVyZSwgYWdpbmcsIHlv"
    "dXRoLCBmYW1pbHkgZHluYW1pY3MsIHRlY2hub2xvZ3lcJ3MgZW1vdGlvbmFsIGltcGFjdCwgbW9u"
    "ZXkgYW5kIGNsYXNzLCBoZWFsdGggYW5kIGJvZHksIGRhdGluZyBhbmQgbG92ZSwgZnJpZW5kc2hp"
    "cCwgaG91c2luZywgbGVpc3VyZSwgY3JlYXRpdml0eSwgc3Bpcml0dWFsaXR5LCBmb29kIGFuZCBj"
    "b25zdW1wdGlvbiBoYWJpdHMuJywKICAgICcnLAogICAgJ0lNUE9SVEFOVCDigJQgU3RyaWN0IGV4"
    "Y2x1c2lvbnMgKG5ldmVyIHVzZSB0aGVzZSBhcyB0cmVuZCBldmlkZW5jZSwgc2tpcCB0aGVzZSBo"
    "ZWFkbGluZXMgZW50aXJlbHkpOicsCiAgICAnSGFyZCBwb2xpdGljYWwgbmV3cywgZWxlY3Rpb24g"
    "cmVzdWx0cywgZ292ZXJubWVudCBwb2xpY3kgZGViYXRlcywgd2FyLCBhcm1lZCBjb25mbGljdCwg"
    "dGVycm9yaXNtLCBhdHRhY2tzLCBib21iaW5ncywgc2hvb3RpbmdzLCBtdXJkZXJzLCBjcmltZSwg"
    "ZGlzYXN0ZXJzLCBhY2NpZGVudHMsIGZsb29kcywgZWFydGhxdWFrZXMsIGRlYXRoIHRvbGxzLCBh"
    "YnVzZSwgc2V4dWFsIHZpb2xlbmNlLCBleHRyZW1lIHZpb2xlbmNlLCBjb3VydCBjYXNlcywgbGVn"
    "YWwgcHJvY2VlZGluZ3MsIHNhbmN0aW9ucywgZGlwbG9tYXRpYyBkaXNwdXRlcy4nLAogICAgJycs"
    "CiAgICAnSWYgYSBoZWFkbGluZSBpcyBhYm91dCBhbiBleGNsdWRlZCB0b3BpYywgaWdub3JlIGl0"
    "IGNvbXBsZXRlbHkg4oCUIGRvIG5vdCB1c2UgaXQgYXMgZXZpZGVuY2UgZXZlbiBpbmRpcmVjdGx5"
    "LicsCiAgICAnSWYgYSBodW1hbiB0cmVuZCAoZS5nLiBhbnhpZXR5LCBzb2xpZGFyaXR5LCBkaXN0"
    "cnVzdCkgaXMgdmlzaWJsZSBCRUhJTkQgYSBwb2xpdGljYWwgb3IgY3JpbWUgaGVhZGxpbmUsIHlv"
    "dSBtYXkgcmVmZXJlbmNlIHRoZSB1bmRlcmx5aW5nIGh1bWFuIHBhdHRlcm4g4oCUIGJ1dCBuZXZl"
    "ciB0aGUgZXZlbnQgaXRzZWxmLicsCiAgICAnSWYgdGhlcmUgYXJlIG5vdCBlbm91Z2ggbm9uLWV4"
    "Y2x1ZGVkIGhlYWRsaW5lcyB0byBzdXBwb3J0IDUgdHJlbmRzLCBnZW5lcmF0ZSBmZXdlciB0cmVu"
    "ZHMgcmF0aGVyIHRoYW4gdXNpbmcgZXhjbHVkZWQgdG9waWNzLicsCiAgICAnJywKICAgICdSZWZl"
    "cmVuY2UgYWN0dWFsIG5vbi1leGNsdWRlZCBoZWFkbGluZXMgZnJvbSB0aGUgbGlzdCBhcyBldmlk"
    "ZW5jZS4gVXNlIGFjdHVhbCBVUkxzIHByb3ZpZGVkLicsICcnLAogICAgJ1JldHVybiBPTkxZIGEg"
    "SlNPTiBvYmplY3QsIHN0YXJ0aW5nIHdpdGggeyBhbmQgZW5kaW5nIHdpdGggfTonLAogICAgJ3si"
    "dHJlbmRzIjpbeyJuYW1lIjoiVHJlbmQgbmFtZSAzLTUgd29yZHMiLCJtb21lbnR1bSI6InJpc2lu"
    "Z3xlbWVyZ2luZ3xlc3RhYmxpc2hlZHxzaGlmdGluZyIsImRlc2MiOiJUd28gc2VudGVuY2VzIGZv"
    "ciBhIFRWIGZvcm1hdCBkZXZlbG9wZXIuIiwic2lnbmFscyI6IlR3byBzcGVjaWZpYyBvYnNlcnZh"
    "dGlvbnMgZnJvbSB0aGUgaGVhZGxpbmVzLiIsInNvdXJjZUxhYmVscyI6WyJOVS5ubCIsIlJlZGRp"
    "dCJdLCJzb3VyY2VMaW5rcyI6W3sidGl0bGUiOiJFeGFjdCBoZWFkbGluZSB0aXRsZSIsInVybCI6"
    "Imh0dHBzOi8vZXhhY3QtdXJsLWZyb20tbGlzdCIsInNvdXJjZSI6Ik5VLm5sIiwidHlwZSI6Im5l"
    "d3MifV0sImZvcm1hdEhpbnQiOiJPbmUtbGluZSB1bnNjcmlwdGVkIFRWIGZvcm1hdCBhbmdsZS4i"
    "fV19JywKICAgICcnLCAnR2VuZXJhdGUgdXAgdG8gNSB0cmVuZHMuIE9ubHkgdXNlIFVSTHMgZnJv"
    "bSBub24tZXhjbHVkZWQgaGVhZGxpbmVzIGFib3ZlLicKICBdLmpvaW4oJ1xuJyk7CiAgcmV0dXJu"
    "IGZldGNoKCcvY2hhdCcsIHsgbWV0aG9kOiAnUE9TVCcsIGhlYWRlcnM6IHsgJ0NvbnRlbnQtVHlw"
    "ZSc6ICdhcHBsaWNhdGlvbi9qc29uJyB9LCBib2R5OiBKU09OLnN0cmluZ2lmeSh7IG1heF90b2tl"
    "bnM6IDQwMDAsIG1lc3NhZ2VzOiBbeyByb2xlOiAndXNlcicsIGNvbnRlbnQ6IHByb21wdCB9XSB9"
    "KSB9KQogIC50aGVuKGZ1bmN0aW9uKHIpIHsKICAgIGlmICghci5vaykgdGhyb3cgbmV3IEVycm9y"
    "KCdTZXJ2ZXIgZXJyb3IgJyArIHIuc3RhdHVzICsgJyBvbiAvY2hhdCDigJQgY2hlY2sgUmFpbHdh"
    "eSBsb2dzJyk7CiAgICB2YXIgY3QgPSByLmhlYWRlcnMuZ2V0KCdjb250ZW50LXR5cGUnKSB8fCAn"
    "JzsKICAgIGlmIChjdC5pbmRleE9mKCdqc29uJykgPT09IC0xKSB0aHJvdyBuZXcgRXJyb3IoJ05v"
    "bi1KU09OIHJlc3BvbnNlIGZyb20gL2NoYXQgKHN0YXR1cyAnICsgci5zdGF0dXMgKyAnKScpOwog"
    "ICAgcmV0dXJuIHIuanNvbigpOwogIH0pCiAgLnRoZW4oZnVuY3Rpb24oY2QpIHsKICAgIGlmIChj"
    "ZC5lcnJvcikgdGhyb3cgbmV3IEVycm9yKCdDbGF1ZGUgQVBJIGVycm9yOiAnICsgY2QuZXJyb3Ip"
    "OwogICAgdmFyIGJsb2NrcyA9IGNkLmNvbnRlbnQgfHwgW107IHZhciB0ZXh0ID0gJyc7CiAgICBm"
    "b3IgKHZhciBpID0gMDsgaSA8IGJsb2Nrcy5sZW5ndGg7IGkrKykgeyBpZiAoYmxvY2tzW2ldLnR5"
    "cGUgPT09ICd0ZXh0JykgdGV4dCArPSBibG9ja3NbaV0udGV4dDsgfQogICAgdmFyIGNsZWFuZWQg"
    "PSB0ZXh0LnJlcGxhY2UoL2BgYGpzb25cbj8vZywgJycpLnJlcGxhY2UoL2BgYFxuPy9nLCAnJyku"
    "dHJpbSgpOwogICAgdmFyIG1hdGNoID0gY2xlYW5lZC5tYXRjaCgvXHtbXHNcU10qXH0vKTsKICAg"
    "IGlmICghbWF0Y2gpIHRocm93IG5ldyBFcnJvcignTm8gSlNPTiBpbiByZXNwb25zZScpOwogICAg"
    "dmFyIHJlc3VsdCA9IEpTT04ucGFyc2UobWF0Y2hbMF0pOwogICAgaWYgKCFyZXN1bHQudHJlbmRz"
    "IHx8ICFyZXN1bHQudHJlbmRzLmxlbmd0aCkgdGhyb3cgbmV3IEVycm9yKCdObyB0cmVuZHMgaW4g"
    "cmVzcG9uc2UnKTsKICAgIHRyZW5kcyA9IHJlc3VsdC50cmVuZHM7IHNldFByb2dyZXNzKDEwMCk7"
    "IHJlbmRlclRyZW5kcyhyZWdpb24pOwogICAgdmFyIG5vdyA9IG5ldyBEYXRlKCkudG9Mb2NhbGVU"
    "aW1lU3RyaW5nKE1BUktFVFNbcmVnaW9uXS5sb2NhbGUsIHsgaG91cjogJzItZGlnaXQnLCBtaW51"
    "dGU6ICcyLWRpZ2l0JyB9KTsKICAgIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdzdGF0dXMtdGV4"
    "dCcpLnRleHRDb250ZW50ID0gJ0xhc3Qgc2NhbjogJyArIG5vdyArICcgXHUyMDE0ICcgKyBoZWFk"
    "bGluZXMubGVuZ3RoICsgJyBoZWFkbGluZXMnOwogIH0pOwp9CgpmdW5jdGlvbiBzcmNDb2xvcihz"
    "cmMpIHsKICBzcmMgPSAoc3JjIHx8ICcnKS50b0xvd2VyQ2FzZSgpOwogIGlmIChzcmMuaW5kZXhP"
    "ZigncmVkZGl0JykgPiAtMSkgcmV0dXJuICcjRTI0QjRBJzsKICBpZiAoc3JjLmluZGV4T2YoJ2dv"
    "b2dsZScpID4gLTEpIHJldHVybiAnIzEwYjk4MSc7CiAgaWYgKHNyYyA9PT0gJ2xpYmVsbGUnIHx8"
    "IHNyYyA9PT0gJ2xpbmRhLm5sJykgcmV0dXJuICcjZjU5ZTBiJzsKICByZXR1cm4gJyMzYjgyZjYn"
    "Owp9CgpmdW5jdGlvbiByZW5kZXJIZWFkbGluZXMoaGVhZGxpbmVzKSB7CiAgdmFyIGVsID0gZG9j"
    "dW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3NpZ25hbC1mZWVkJyk7CiAgaWYgKCFoZWFkbGluZXMubGVu"
    "Z3RoKSB7IGVsLmlubmVySFRNTCA9ICc8ZGl2IGNsYXNzPSJlbXB0eSI+Tm8gaGVhZGxpbmVzIGZl"
    "dGNoZWQuPC9kaXY+JzsgcmV0dXJuOyB9CiAgdmFyIGJ5U291cmNlID0ge307IHZhciBzb3VyY2VP"
    "cmRlciA9IFtdOwogIGZvciAodmFyIGkgPSAwOyBpIDwgaGVhZGxpbmVzLmxlbmd0aDsgaSsrKSB7"
    "CiAgICB2YXIgc3JjID0gaGVhZGxpbmVzW2ldLnNvdXJjZTsKICAgIGlmICghYnlTb3VyY2Vbc3Jj"
    "XSkgeyBieVNvdXJjZVtzcmNdID0gW107IHNvdXJjZU9yZGVyLnB1c2goc3JjKTsgfQogICAgYnlT"
    "b3VyY2Vbc3JjXS5wdXNoKGhlYWRsaW5lc1tpXSk7CiAgfQogIHZhciBodG1sID0gJyc7CiAgZm9y"
    "ICh2YXIgcyA9IDA7IHMgPCBzb3VyY2VPcmRlci5sZW5ndGg7IHMrKykgewogICAgdmFyIHNyYyA9"
    "IHNvdXJjZU9yZGVyW3NdOwogICAgaHRtbCArPSAnPGRpdiBjbGFzcz0ic3JjLWdyb3VwIj4nICsg"
    "c3JjICsgJzwvZGl2Pic7CiAgICB2YXIgaXRlbXMgPSBieVNvdXJjZVtzcmNdLnNsaWNlKDAsIDMp"
    "OwogICAgZm9yICh2YXIgaiA9IDA7IGogPCBpdGVtcy5sZW5ndGg7IGorKykgewogICAgICB2YXIg"
    "aCA9IGl0ZW1zW2pdOwogICAgICBodG1sICs9ICc8ZGl2IGNsYXNzPSJoZWFkbGluZS1pdGVtIj48"
    "ZGl2IGNsYXNzPSJoLWRvdCIgc3R5bGU9ImJhY2tncm91bmQ6JyArIHNyY0NvbG9yKHNyYykgKyAn"
    "Ij48L2Rpdj48ZGl2PjxkaXYgY2xhc3M9ImgtdGl0bGUiPicgKyBoLnRpdGxlICsgJzwvZGl2Pic7"
    "CiAgICAgIGlmIChoLnVybCkgaHRtbCArPSAnPGEgY2xhc3M9ImgtbGluayIgaHJlZj0iJyArIGgu"
    "dXJsICsgJyIgdGFyZ2V0PSJfYmxhbmsiPmxlZXMgbWVlcjwvYT4nOwogICAgICBodG1sICs9ICc8"
    "L2Rpdj48L2Rpdj4nOwogICAgfQogIH0KICBlbC5pbm5lckhUTUwgPSBodG1sOwp9CgpmdW5jdGlv"
    "biByZW5kZXJUcmVuZHMocmVnaW9uKSB7CiAgdmFyIGVsID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5"
    "SWQoJ3RyZW5kcy1saXN0Jyk7CiAgaWYgKCF0cmVuZHMubGVuZ3RoKSB7IGVsLmlubmVySFRNTCA9"
    "ICc8ZGl2IGNsYXNzPSJlbXB0eSI+Tm8gdHJlbmRzIGRldGVjdGVkLjwvZGl2Pic7IHJldHVybjsg"
    "fQogIHZhciBodG1sID0gJyc7CiAgZm9yICh2YXIgaSA9IDA7IGkgPCB0cmVuZHMubGVuZ3RoOyBp"
    "KyspIHsKICAgIHZhciB0ID0gdHJlbmRzW2ldOyB2YXIgaXNTYXZlZCA9IGZhbHNlOwogICAgZm9y"
    "ICh2YXIgcyA9IDA7IHMgPCBzYXZlZC5sZW5ndGg7IHMrKykgeyBpZiAoc2F2ZWRbc10ubmFtZSA9"
    "PT0gdC5uYW1lKSB7IGlzU2F2ZWQgPSB0cnVlOyBicmVhazsgfSB9CiAgICB2YXIgbWNNYXAgPSB7"
    "IHJpc2luZzogJ2ItcmlzaW5nJywgZW1lcmdpbmc6ICdiLWVtZXJnaW5nJywgZXN0YWJsaXNoZWQ6"
    "ICdiLWVzdGFibGlzaGVkJywgc2hpZnRpbmc6ICdiLXNoaWZ0aW5nJyB9OwogICAgdmFyIG1jID0g"
    "bWNNYXBbdC5tb21lbnR1bV0gfHwgJ2ItZW1lcmdpbmcnOwogICAgdmFyIGxpbmtzID0gdC5zb3Vy"
    "Y2VMaW5rcyB8fCBbXTsgdmFyIGxpbmtzSHRtbCA9ICcnOwogICAgZm9yICh2YXIgbCA9IDA7IGwg"
    "PCBsaW5rcy5sZW5ndGg7IGwrKykgewogICAgICB2YXIgbGsgPSBsaW5rc1tsXTsKICAgICAgdmFy"
    "IGNsc01hcCA9IHsgcmVkZGl0OiAnc2wtcmVkZGl0JywgbmV3czogJ3NsLW5ld3MnLCB0cmVuZHM6"
    "ICdzbC10cmVuZHMnLCBsaWZlc3R5bGU6ICdzbC1saWZlc3R5bGUnIH07CiAgICAgIHZhciBsYmxN"
    "YXAgPSB7IHJlZGRpdDogJ1InLCBuZXdzOiAnTicsIHRyZW5kczogJ0cnLCBsaWZlc3R5bGU6ICdM"
    "JyB9OwogICAgICBsaW5rc0h0bWwgKz0gJzxhIGNsYXNzPSJzb3VyY2UtbGluayIgaHJlZj0iJyAr"
    "IGxrLnVybCArICciIHRhcmdldD0iX2JsYW5rIj48c3BhbiBjbGFzcz0ic2wtaWNvbiAnICsgKGNs"
    "c01hcFtsay50eXBlXSB8fCAnc2wtbmV3cycpICsgJyI+JyArIChsYmxNYXBbbGsudHlwZV0gfHwg"
    "J04nKSArICc8L3NwYW4+PGRpdj48ZGl2IGNsYXNzPSJzbC10aXRsZSI+JyArIGxrLnRpdGxlICsg"
    "JzwvZGl2PjxkaXYgY2xhc3M9InNsLXNvdXJjZSI+JyArIGxrLnNvdXJjZSArICc8L2Rpdj48L2Rp"
    "dj48L2E+JzsKICAgIH0KICAgIHZhciBjaGlwcyA9ICcnOyB2YXIgc2wgPSB0LnNvdXJjZUxhYmVs"
    "cyB8fCBbXTsKICAgIGZvciAodmFyIGMgPSAwOyBjIDwgc2wubGVuZ3RoOyBjKyspIGNoaXBzICs9"
    "ICc8c3BhbiBjbGFzcz0iY2hpcCI+JyArIHNsW2NdICsgJzwvc3Bhbj4nOwogICAgaHRtbCArPSAn"
    "PGRpdiBjbGFzcz0idHJlbmQtaXRlbSIgaWQ9InRjLScgKyBpICsgJyI+JzsKICAgIGh0bWwgKz0g"
    "JzxkaXYgY2xhc3M9InRyZW5kLXJvdzEiPjxkaXYgY2xhc3M9InRyZW5kLW5hbWUiPicgKyB0Lm5h"
    "bWUgKyAnPC9kaXY+PHNwYW4gY2xhc3M9ImJhZGdlICcgKyBtYyArICciPicgKyB0Lm1vbWVudHVt"
    "ICsgJzwvc3Bhbj48L2Rpdj4nOwogICAgaHRtbCArPSAnPGRpdiBjbGFzcz0idHJlbmQtZGVzYyI+"
    "JyArIHQuZGVzYyArICc8L2Rpdj4nOwogICAgaHRtbCArPSAnPGRpdiBjbGFzcz0idHJlbmQtc2ln"
    "bmFscyI+JyArIHQuc2lnbmFscyArICc8L2Rpdj4nOwogICAgaHRtbCArPSAnPGRpdiBjbGFzcz0i"
    "dHJlbmQtYWN0aW9ucyI+PGRpdiBjbGFzcz0iY2hpcHMiPicgKyBjaGlwcyArICc8L2Rpdj48ZGl2"
    "IHN0eWxlPSJkaXNwbGF5OmZsZXg7Z2FwOjVweCI+JzsKICAgIGlmIChsaW5rcy5sZW5ndGgpIGh0"
    "bWwgKz0gJzxidXR0b24gY2xhc3M9ImFjdC1idG4iIG9uY2xpY2s9InRvZ2dsZUJveChcJ3NyYy0n"
    "ICsgaSArICdcJykiPnNvdXJjZXM8L2J1dHRvbj4nOwogICAgaWYgKHQuZm9ybWF0SGludCkgaHRt"
    "bCArPSAnPGJ1dHRvbiBjbGFzcz0iYWN0LWJ0biIgb25jbGljaz0idG9nZ2xlQm94KFwnaGludC0n"
    "ICsgaSArICdcJykiPmZvcm1hdDwvYnV0dG9uPic7CiAgICBodG1sICs9ICc8YnV0dG9uIGNsYXNz"
    "PSJhY3QtYnRuJyArIChpc1NhdmVkID8gJyBzYXZlZCcgOiAnJykgKyAnIiBpZD0ic2ItJyArIGkg"
    "KyAnIiBvbmNsaWNrPSJkb1NhdmUoJyArIGkgKyAnLFwnJyArIHJlZ2lvbiArICdcJykiPicgKyAo"
    "aXNTYXZlZCA/ICdzYXZlZCcgOiAnc2F2ZScpICsgJzwvYnV0dG9uPic7CiAgICBodG1sICs9ICc8"
    "L2Rpdj48L2Rpdj4nOwogICAgaHRtbCArPSAnPGRpdiBjbGFzcz0iZXhwYW5kLWJveCIgaWQ9InNy"
    "Yy0nICsgaSArICciPicgKyAobGlua3NIdG1sIHx8ICc8ZGl2IHN0eWxlPSJmb250LXNpemU6MTFw"
    "eDtjb2xvcjp2YXIoLS1tdXRlZCkiPk5vIHNvdXJjZSBsaW5rcy48L2Rpdj4nKSArICc8L2Rpdj4n"
    "OwogICAgaHRtbCArPSAnPGRpdiBjbGFzcz0iaGludC1ib3giIGlkPSJoaW50LScgKyBpICsgJyI+"
    "JyArICh0LmZvcm1hdEhpbnQgfHwgJycpICsgJzwvZGl2Pic7CiAgICBodG1sICs9ICc8L2Rpdj4n"
    "OwogIH0KICBlbC5pbm5lckhUTUwgPSBodG1sOwp9CgpmdW5jdGlvbiB0b2dnbGVCb3goaWQpIHsK"
    "ICB2YXIgZWwgPSBkb2N1bWVudC5nZXRFbGVtZW50QnlJZChpZCk7CiAgaWYgKGVsKSBlbC5zdHls"
    "ZS5kaXNwbGF5ID0gZWwuc3R5bGUuZGlzcGxheSA9PT0gJ2Jsb2NrJyA/ICdub25lJyA6ICdibG9j"
    "ayc7Cn0KCmZ1bmN0aW9uIGRvU2F2ZShpLCByZWdpb24pIHsKICB2YXIgdCA9IHRyZW5kc1tpXTsK"
    "ICBmb3IgKHZhciBzID0gMDsgcyA8IHNhdmVkLmxlbmd0aDsgcysrKSB7IGlmIChzYXZlZFtzXS5u"
    "YW1lID09PSB0Lm5hbWUpIHJldHVybjsgfQogIHNhdmVkLnB1c2goeyBuYW1lOiB0Lm5hbWUsIGRl"
    "c2M6IHQuZGVzYywgdGFnOiAnJyB9KTsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnc2ItJyAr"
    "IGkpLnRleHRDb250ZW50ID0gJ3NhdmVkJzsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnc2It"
    "JyArIGkpLmNsYXNzTGlzdC5hZGQoJ3NhdmVkJyk7CiAgcmVuZGVyU2F2ZWQoKTsKICBmZXRjaCgn"
    "L2FyY2hpdmUvc2F2ZScsIHsgbWV0aG9kOiAnUE9TVCcsIGhlYWRlcnM6IHsgJ0NvbnRlbnQtVHlw"
    "ZSc6ICdhcHBsaWNhdGlvbi9qc29uJyB9LCBib2R5OiBKU09OLnN0cmluZ2lmeSh7IG5hbWU6IHQu"
    "bmFtZSwgZGVzYzogdC5kZXNjLCBtb21lbnR1bTogdC5tb21lbnR1bSwgc2lnbmFsczogdC5zaWdu"
    "YWxzLCBzb3VyY2VfbGFiZWxzOiB0LnNvdXJjZUxhYmVscyB8fCBbXSwgc291cmNlX2xpbmtzOiB0"
    "LnNvdXJjZUxpbmtzIHx8IFtdLCBmb3JtYXRfaGludDogdC5mb3JtYXRIaW50LCB0YWc6ICcnLCBy"
    "ZWdpb246IHJlZ2lvbiB8fCAnTkwnIH0pIH0pCiAgLmNhdGNoKGZ1bmN0aW9uKGUpIHsgY29uc29s"
    "ZS5lcnJvcignYXJjaGl2ZSBzYXZlIGZhaWxlZCcsIGUpOyB9KTsKfQoKZnVuY3Rpb24gcmVuZGVy"
    "U2F2ZWQoKSB7CiAgdmFyIGVsID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3NhdmVkLWxpc3Qn"
    "KTsKICBkb2N1bWVudC5nZXRFbGVtZW50QnlJZCgnZ2VuLXJvdycpLnN0eWxlLmRpc3BsYXkgPSBz"
    "YXZlZC5sZW5ndGggPyAnJyA6ICdub25lJzsKICB2YXIgZ3QgPSBkb2N1bWVudC5nZXRFbGVtZW50"
    "QnlJZCgnZ2VuLXRvcCcpOyBndC50ZXh0Q29udGVudCA9ICdHZW5lcmF0ZSBmb3JtYXQgaWRlYXMg"
    "KCcgKyBzYXZlZC5sZW5ndGggKyAnKSc7IGd0LmRpc2FibGVkID0gIXNhdmVkLmxlbmd0aDsgZ3Qu"
    "c3R5bGUub3BhY2l0eSA9IHNhdmVkLmxlbmd0aCA/IDEgOiAuNTsKICBpZiAoIXNhdmVkLmxlbmd0"
    "aCkgeyBlbC5pbm5lckhUTUwgPSAnPGRpdiBjbGFzcz0iZW1wdHkiPk5vIHNhdmVkIHRyZW5kcyB5"
    "ZXQuPC9kaXY+JzsgcmV0dXJuOyB9CiAgdmFyIGh0bWwgPSAnJzsKICBmb3IgKHZhciBpID0gMDsg"
    "aSA8IHNhdmVkLmxlbmd0aDsgaSsrKSB7CiAgICB2YXIgdCA9IHNhdmVkW2ldOwogICAgaHRtbCAr"
    "PSAnPGRpdiBjbGFzcz0ic2F2ZWQtaXRlbSI+PGRpdiBjbGFzcz0ic2F2ZWQtbmFtZSI+JyArIHQu"
    "bmFtZSArICc8L2Rpdj4nOwogICAgaHRtbCArPSAnPGRpdiBzdHlsZT0iZGlzcGxheTpmbGV4O2dh"
    "cDo2cHg7YWxpZ24taXRlbXM6Y2VudGVyIj48aW5wdXQgY2xhc3M9InRhZy1pbnB1dCIgcGxhY2Vo"
    "b2xkZXI9InRhZy4uLiIgdmFsdWU9IicgKyB0LnRhZyArICciIG9uaW5wdXQ9InNhdmVkWycgKyBp"
    "ICsgJ10udGFnPXRoaXMudmFsdWUiLz4nOwogICAgaHRtbCArPSAnPHNwYW4gc3R5bGU9ImN1cnNv"
    "cjpwb2ludGVyO2ZvbnQtc2l6ZToxMXB4O2NvbG9yOnZhcigtLW11dGVkKSIgb25jbGljaz0ic2F2"
    "ZWQuc3BsaWNlKCcgKyBpICsgJywxKTtyZW5kZXJTYXZlZCgpIj4mI3gyNzE1Ozwvc3Bhbj48L2Rp"
    "dj48L2Rpdj4nOwogIH0KICBlbC5pbm5lckhUTUwgPSBodG1sOwp9Cgp2YXIgZ2VuZXJhdGVkRm9y"
    "bWF0cyA9IFtdOwoKZnVuY3Rpb24gZ2VuZXJhdGVGb3JtYXRzKCkgewogIGlmICghc2F2ZWQubGVu"
    "Z3RoKSByZXR1cm47CiAgc3dpdGNoVGFiKCdmb3JtYXRzJyk7IHdpbmRvdy5zY3JvbGxUbyh7IHRv"
    "cDogMCwgYmVoYXZpb3I6ICdzbW9vdGgnIH0pOwogIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdm"
    "b3JtYXRzLWxpc3QnKS5pbm5lckhUTUwgPSAnPGRpdiBjbGFzcz0iZW1wdHkiPjxzcGFuIGNsYXNz"
    "PSJsb2FkZXIiPjwvc3Bhbj5SZWFkaW5nIHlvdXIgY2F0YWxvZ3VlICZhbXA7IGdlbmVyYXRpbmcg"
    "aWRlYXMuLi48L2Rpdj4nOwogIGZldGNoKCcvZ2VuZXJhdGUtZm9ybWF0cycsIHsKICAgIG1ldGhv"
    "ZDogJ1BPU1QnLAogICAgaGVhZGVyczogeyAnQ29udGVudC1UeXBlJzogJ2FwcGxpY2F0aW9uL2pz"
    "b24nIH0sCiAgICBib2R5OiBKU09OLnN0cmluZ2lmeSh7IHRyZW5kczogc2F2ZWQsIG1hcmtldDog"
    "Y3VycmVudE1hcmtldCwgbGFuZ3VhZ2U6IG91dExhbmcoKSB9KQogIH0pCiAgLnRoZW4oZnVuY3Rp"
    "b24ocikgeyByZXR1cm4gci5qc29uKCk7IH0pCiAgLnRoZW4oZnVuY3Rpb24ocmVzdWx0KSB7CiAg"
    "ICBpZiAocmVzdWx0LmVycm9yKSB0aHJvdyBuZXcgRXJyb3IocmVzdWx0LmVycm9yKTsKICAgIHZh"
    "ciBmb3JtYXRzID0gcmVzdWx0LmZvcm1hdHMgfHwgW107CiAgICBpZiAoIWZvcm1hdHMubGVuZ3Ro"
    "KSB0aHJvdyBuZXcgRXJyb3IoJ05vIGZvcm1hdHMgcmV0dXJuZWQnKTsKICAgIGdlbmVyYXRlZEZv"
    "cm1hdHMgPSBmb3JtYXRzOwogICAgdmFyIGh0bWwgPSAnJzsKICAgIGZvciAodmFyIGkgPSAwOyBp"
    "IDwgZm9ybWF0cy5sZW5ndGg7IGkrKykgewogICAgICB2YXIgZiA9IGZvcm1hdHNbaV07CiAgICAg"
    "IGh0bWwgKz0gJzxkaXYgY2xhc3M9ImZvcm1hdC1pdGVtIj4nOwogICAgICBodG1sICs9ICc8ZGl2"
    "IGNsYXNzPSJmb3JtYXQtdGl0bGUiPicgKyBmLnRpdGxlICsgJzwvZGl2Pic7CiAgICAgIGh0bWwg"
    "Kz0gJzxkaXYgY2xhc3M9ImZvcm1hdC1sb2dsaW5lIj4nICsgZi5sb2dsaW5lICsgJzwvZGl2Pic7"
    "CiAgICAgIGh0bWwgKz0gJzxkaXYgc3R5bGU9ImRpc3BsYXk6ZmxleDtnYXA6NnB4O2ZsZXgtd3Jh"
    "cDp3cmFwO21hcmdpbi10b3A6NXB4Ij4nOwogICAgICBodG1sICs9ICc8c3BhbiBjbGFzcz0iY2hp"
    "cCI+JyArIGYuY2hhbm5lbCArICc8L3NwYW4+JzsKICAgICAgaHRtbCArPSAnPHNwYW4gY2xhc3M9"
    "ImNoaXAiPicgKyBmLnRyZW5kQmFzaXMgKyAnPC9zcGFuPic7CiAgICAgIGh0bWwgKz0gJzwvZGl2"
    "Pic7CiAgICAgIGlmIChmLmhvb2spIGh0bWwgKz0gJzxkaXYgY2xhc3M9ImZvcm1hdC1ob29rIj4i"
    "JyArIGYuaG9vayArICciPC9kaXY+JzsKICAgICAgaWYgKGYud2h5TmV3KSBodG1sICs9ICc8ZGl2"
    "IHN0eWxlPSJmb250LXNpemU6MTFweDtjb2xvcjp2YXIoLS1ncmVlbik7bWFyZ2luLXRvcDo1cHg7"
    "Zm9udC1zdHlsZTppdGFsaWMiPicgKyBmLndoeU5ldyArICc8L2Rpdj4nOwogICAgICBodG1sICs9"
    "ICc8L2Rpdj4nOwogICAgfQogICAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2Zvcm1hdHMtbGlz"
    "dCcpLmlubmVySFRNTCA9IGh0bWw7CiAgfSkKICAuY2F0Y2goZnVuY3Rpb24oZSkgewogICAgc2hv"
    "d0VycignRm9ybWF0IGdlbmVyYXRpb24gZmFpbGVkOiAnICsgZS5tZXNzYWdlKTsKICAgIGRvY3Vt"
    "ZW50LmdldEVsZW1lbnRCeUlkKCdmb3JtYXRzLWxpc3QnKS5pbm5lckhUTUwgPSAnPGRpdiBjbGFz"
    "cz0iZW1wdHkiPkZhaWxlZC48L2Rpdj4nOwogIH0pOwp9CgpmdW5jdGlvbiBsb2FkUmVzZWFyY2go"
    "KSB7IGxvYWRSYWRhcihmYWxzZSk7IH0KdmFyIHJhZGFyU2VxID0gMDsKZnVuY3Rpb24gbG9hZFJh"
    "ZGFyKGZvcmNlKSB7CiAgdmFyIHNlcSA9ICsrcmFkYXJTZXEsIG0gPSBNQVJLRVRTW2N1cnJlbnRN"
    "YXJrZXRdLCBlbCA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdyZXNlYXJjaC1mZWVkJyk7CiAg"
    "ZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3JhZGFyLXRpdGxlJykudGV4dENvbnRlbnQgPSAnUmVz"
    "ZWFyY2ggcmFkYXIgXHUyMDE0ICcgKyBtLm5hbWU7CiAgZWwuaW5uZXJIVE1MID0gJzxkaXYgY2xh"
    "c3M9ImVtcHR5Ij48c3BhbiBjbGFzcz0ibG9hZGVyIj48L3NwYW4+U2VhcmNoaW5nIGZvciBuZXcg"
    "c3R1ZGllcyBpbiAnICsgbS5uYW1lICsgJy4uLjwvZGl2Pic7CiAgZmV0Y2goJy9yZXNlYXJjaC1y"
    "YWRhcicsIHsgbWV0aG9kOiAnUE9TVCcsIGhlYWRlcnM6IHsgJ0NvbnRlbnQtVHlwZSc6ICdhcHBs"
    "aWNhdGlvbi9qc29uJyB9LCBib2R5OiBKU09OLnN0cmluZ2lmeSh7IG1hcmtldDogY3VycmVudE1h"
    "cmtldCwgbGFuZ3VhZ2U6IG91dExhbmcoKSwgZm9yY2U6ICEhZm9yY2UgfSkgfSkKICAudGhlbihm"
    "dW5jdGlvbihyKSB7IHJldHVybiByLmpzb24oKTsgfSkKICAudGhlbihmdW5jdGlvbihkKSB7IGlm"
    "IChzZXEgPT09IHJhZGFyU2VxKSByZW5kZXJSZXNlYXJjaChkLml0ZW1zIHx8IFtdLCBkLmVycm9y"
    "KTsgfSkKICAuY2F0Y2goZnVuY3Rpb24oKSB7IGlmIChzZXEgPT09IHJhZGFyU2VxKSBlbC5pbm5l"
    "ckhUTUwgPSAnPGRpdiBjbGFzcz0iZW1wdHkiPkNvdWxkIG5vdCBsb2FkIHJlc2VhcmNoLjwvZGl2"
    "Pic7IH0pOwp9CgpmdW5jdGlvbiByZW5kZXJSZXNlYXJjaChpdGVtcywgZXJyKSB7CiAgdmFyIGVs"
    "ID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ3Jlc2VhcmNoLWZlZWQnKTsKICBpZiAoIWl0ZW1z"
    "Lmxlbmd0aCkgeyBlbC5pbm5lckhUTUwgPSAnPGRpdiBjbGFzcz0iZW1wdHkiPicgKyAoZXJyID8g"
    "J1Jlc2VhcmNoIHNjYW4gZmFpbGVkOiAnICsgZXNjKGVycikgOiAnTm8gbmV3IHN0dWRpZXMgZm91"
    "bmQuIFRyeSAiU2NhbiBzdHVkaWVzIi4nKSArICc8L2Rpdj4nOyByZXR1cm47IH0KICB2YXIgaHRt"
    "bCA9ICcnOwogIGZvciAodmFyIGkgPSAwOyBpIDwgaXRlbXMubGVuZ3RoOyBpKyspIHsKICAgIHZh"
    "ciBpdCA9IGl0ZW1zW2ldOwogICAgaHRtbCArPSAnPGRpdiBjbGFzcz0icmVzZWFyY2gtaXRlbSI+"
    "PGRpdiBjbGFzcz0icmVzZWFyY2gtdGl0bGUiPjxhIGhyZWY9IicgKyBlc2MoaXQudXJsKSArICci"
    "IHRhcmdldD0iX2JsYW5rIiByZWw9Im5vb3BlbmVyIj4nICsgZXNjKGl0LnRpdGxlKSArICc8L2E+"
    "PC9kaXY+JzsKICAgIGlmIChpdC5maW5kaW5nKSBodG1sICs9ICc8ZGl2IGNsYXNzPSJyZXNlYXJj"
    "aC1kZXNjIj4nICsgZXNjKGl0LmZpbmRpbmcpICsgJzwvZGl2Pic7CiAgICBodG1sICs9ICc8ZGl2"
    "IGNsYXNzPSJyZXNlYXJjaC1tZXRhIj48c3BhbiBjbGFzcz0ici1zcmMiPicgKyBlc2MoaXQuc291"
    "cmNlKSArICc8L3NwYW4+PHNwYW4gY2xhc3M9InItdHlwZSI+JyArIGVzYyhpdC5kYXRlKSArICc8"
    "L3NwYW4+PC9kaXY+PC9kaXY+JzsKICB9CiAgZWwuaW5uZXJIVE1MID0gaHRtbDsKfQoKdmFyIGFy"
    "Y2hPZmZzZXQgPSAwLCBhcmNoVGltZXIgPSBudWxsLCBhcmNoTW9kZSA9ICdsaXN0JzsKZnVuY3Rp"
    "b24gZXNjKHgpIHsgcmV0dXJuIFN0cmluZyh4ID09IG51bGwgPyAnJyA6IHgpLnJlcGxhY2UoLyYv"
    "ZywnJmFtcDsnKS5yZXBsYWNlKC88L2csJyZsdDsnKS5yZXBsYWNlKC8+L2csJyZndDsnKS5yZXBs"
    "YWNlKC8iL2csJyZxdW90OycpOyB9CmZ1bmN0aW9uIGFyY2hEZWJvdW5jZSgpIHsgY2xlYXJUaW1l"
    "b3V0KGFyY2hUaW1lcik7IGFyY2hUaW1lciA9IHNldFRpbWVvdXQoZnVuY3Rpb24oKSB7IGFyY2hM"
    "b2FkKHRydWUpOyB9LCAzNTApOyB9CmZ1bmN0aW9uIGFyY2hDYXJkKHQpIHsKICB2YXIgbWNNYXAg"
    "PSB7IHJpc2luZzogJ2ItcmlzaW5nJywgZW1lcmdpbmc6ICdiLWVtZXJnaW5nJywgZXN0YWJsaXNo"
    "ZWQ6ICdiLWVzdGFibGlzaGVkJywgc2hpZnRpbmc6ICdiLXNoaWZ0aW5nJyB9OwogIHZhciBodG1s"
    "ID0gJzxkaXYgY2xhc3M9ImFyY2gtaXRlbSIgaWQ9ImFjLScgKyB0LmlkICsgJyI+JzsKICBodG1s"
    "ICs9ICc8ZGl2IHN0eWxlPSJkaXNwbGF5OmZsZXg7YWxpZ24taXRlbXM6Y2VudGVyO2dhcDo4cHg7"
    "bWFyZ2luLWJvdHRvbTozcHg7ZmxleC13cmFwOndyYXAiPjxkaXYgY2xhc3M9ImFyY2gtbmFtZSI+"
    "JyArIGVzYyh0Lm5hbWUpICsgJzwvZGl2Pic7CiAgaHRtbCArPSAnPHNwYW4gY2xhc3M9ImJhZGdl"
    "ICcgKyAobWNNYXBbdC5tb21lbnR1bV0gfHwgJ2ItZW1lcmdpbmcnKSArICciPicgKyBlc2ModC5t"
    "b21lbnR1bSB8fCAnJykgKyAnPC9zcGFuPic7CiAgaHRtbCArPSAnPHNwYW4gY2xhc3M9ImNoaXAi"
    "PicgKyBlc2MoKE1BUktFVFNbdC5tYXJrZXRdIHx8IHt9KS5uYW1lIHx8IHQubWFya2V0KSArICc8"
    "L3NwYW4+PC9kaXY+JzsKICBodG1sICs9ICc8ZGl2IGNsYXNzPSJhcmNoLW1ldGEiPicgKyBlc2Mo"
    "KHQuc2F2ZWRfYXQgfHwgJycpLnNsaWNlKDAsIDEwKSkgKyAnPC9kaXY+JzsKICBodG1sICs9ICc8"
    "ZGl2IGNsYXNzPSJhcmNoLWRlc2MiPicgKyBlc2ModC5kZXNjKSArICc8L2Rpdj4nOwogIGlmICh0"
    "LnJlbGV2YW5jZSkgaHRtbCArPSAnPGRpdiBzdHlsZT0iZm9udC1zaXplOjExcHg7Y29sb3I6dmFy"
    "KC0tYWNjZW50Mik7Zm9udC1zdHlsZTppdGFsaWM7bWFyZ2luLXRvcDo0cHgiPicgKyBlc2ModC5y"
    "ZWxldmFuY2UpICsgJzwvZGl2Pic7CiAgaWYgKHQuc2lnbmFscykgaHRtbCArPSAnPGRpdiBzdHls"
    "ZT0iZm9udC1zaXplOjExcHg7Y29sb3I6dmFyKC0tbXV0ZWQpO21hcmdpbi10b3A6NnB4Ij48c3Ry"
    "b25nPlNpZ25hbHM6PC9zdHJvbmc+ICcgKyBlc2ModC5zaWduYWxzKSArICc8L2Rpdj4nOwogIGlm"
    "ICh0LmZvcm1hdF9oaW50KSBodG1sICs9ICc8ZGl2IHN0eWxlPSJmb250LXNpemU6MTFweDtjb2xv"
    "cjp2YXIoLS1ncmVlbik7bWFyZ2luLXRvcDo2cHg7Zm9udC1zdHlsZTppdGFsaWMiPkZvcm1hdCBh"
    "bmdsZTogJyArIGVzYyh0LmZvcm1hdF9oaW50KSArICc8L2Rpdj4nOwogIHZhciBsaW5rcyA9IHQu"
    "bGlua3MgfHwgW107CiAgZm9yICh2YXIgbCA9IDA7IGwgPCBsaW5rcy5sZW5ndGggJiYgbCA8IDQ7"
    "IGwrKykgeyBodG1sICs9ICc8YSBjbGFzcz0iYXJjaC1saW5rIiBocmVmPSInICsgZXNjKGxpbmtz"
    "W2xdLnVybCkgKyAnIiB0YXJnZXQ9Il9ibGFuayIgcmVsPSJub29wZW5lciI+JyArIGVzYyhsaW5r"
    "c1tsXS50aXRsZSkgKyAnPC9hPic7IH0KICBodG1sICs9ICc8ZGl2IHN0eWxlPSJkaXNwbGF5OmZs"
    "ZXg7Z2FwOjhweDthbGlnbi1pdGVtczpjZW50ZXI7bWFyZ2luLXRvcDo4cHgiPjxpbnB1dCBjbGFz"
    "cz0idGFnLWlucHV0IiBwbGFjZWhvbGRlcj0iYWRkIHRhZy4uLiIgdmFsdWU9IicgKyBlc2ModC50"
    "YWcpICsgJyIgb25jaGFuZ2U9ImFyY2hTZXRUYWcoJyArIHQuaWQgKyAnLHRoaXMudmFsdWUpIi8+"
    "JzsKICBodG1sICs9ICc8c3BhbiBzdHlsZT0iY3Vyc29yOnBvaW50ZXI7Zm9udC1zaXplOjExcHg7"
    "Y29sb3I6dmFyKC0tbXV0ZWQpIiBvbmNsaWNrPSJhcmNoRGVsZXRlKCcgKyB0LmlkICsgJykiPmRl"
    "bGV0ZTwvc3Bhbj48L2Rpdj48L2Rpdj4nOwogIHJldHVybiBodG1sOwp9CmZ1bmN0aW9uIGFyY2hQ"
    "YXJhbXMoKSB7CiAgdmFyIHAgPSBbXTsKICB2YXIgcSA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlk"
    "KCdhcmNoLXEnKS52YWx1ZS50cmltKCk7CiAgaWYgKHEpIHAucHVzaCgncT0nICsgZW5jb2RlVVJJ"
    "Q29tcG9uZW50KHEpKTsKICBbJ21hcmtldCcsJ21vbWVudHVtJywndGFnJywnc29ydCddLmZvckVh"
    "Y2goZnVuY3Rpb24oaykgeyB2YXIgdiA9IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdhcmNoLScg"
    "KyBrKS52YWx1ZTsgaWYgKHYpIHAucHVzaChrICsgJz0nICsgZW5jb2RlVVJJQ29tcG9uZW50KHYp"
    "KTsgfSk7CiAgcmV0dXJuIHA7Cn0KZnVuY3Rpb24gYXJjaExvYWQocmVzZXQpIHsKICBhcmNoTW9k"
    "ZSA9ICdsaXN0JzsKICBpZiAocmVzZXQpIGFyY2hPZmZzZXQgPSAwOwogIHZhciBlbCA9IGRvY3Vt"
    "ZW50LmdldEVsZW1lbnRCeUlkKCdhcmNoLWxpc3QnKTsKICBpZiAocmVzZXQpIGVsLmlubmVySFRN"
    "TCA9ICc8ZGl2IGNsYXNzPSJlbXB0eSI+PHNwYW4gY2xhc3M9ImxvYWRlciI+PC9zcGFuPjwvZGl2"
    "Pic7CiAgZmV0Y2goJy9hcmNoaXZlL2xpc3Q/JyArIGFyY2hQYXJhbXMoKS5jb25jYXQoWydsaW1p"
    "dD0zMCcsICdvZmZzZXQ9JyArIGFyY2hPZmZzZXRdKS5qb2luKCcmJykpCiAgLnRoZW4oZnVuY3Rp"
    "b24ocikgeyByZXR1cm4gci5qc29uKCk7IH0pCiAgLnRoZW4oZnVuY3Rpb24oZCkgewogICAgYXJj"
    "aEZhY2V0cyhkLmZhY2V0cyB8fCB7fSk7CiAgICB2YXIgdHMgPSBkLnRyZW5kcyB8fCBbXTsKICAg"
    "IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdhcmNoLXRvdGFsJykudGV4dENvbnRlbnQgPSBkLnRv"
    "dGFsICsgJyB0cmVuZHMnOwogICAgdmFyIGh0bWwgPSAnJzsKICAgIGZvciAodmFyIGkgPSAwOyBp"
    "IDwgdHMubGVuZ3RoOyBpKyspIGh0bWwgKz0gYXJjaENhcmQodHNbaV0pOwogICAgaWYgKHJlc2V0"
    "KSBlbC5pbm5lckhUTUwgPSBodG1sIHx8ICc8ZGl2IGNsYXNzPSJlbXB0eSI+Tm8gdHJlbmRzIG1h"
    "dGNoLiBTYXZlIHRyZW5kcyBmcm9tIHRoZSBkYXNoYm9hcmQgdG8gYnVpbGQgdGhlIGFyY2hpdmUu"
    "PC9kaXY+JzsKICAgIGVsc2UgZWwuaW5zZXJ0QWRqYWNlbnRIVE1MKCdiZWZvcmVlbmQnLCBodG1s"
    "KTsKICAgIGFyY2hPZmZzZXQgKz0gdHMubGVuZ3RoOwogICAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5"
    "SWQoJ2FyY2gtbW9yZScpLmlubmVySFRNTCA9IGFyY2hPZmZzZXQgPCBkLnRvdGFsID8gJzxidXR0"
    "b24gY2xhc3M9InNjYW4tYnRuIiBvbmNsaWNrPSJhcmNoTG9hZChmYWxzZSkiPkxvYWQgbW9yZTwv"
    "YnV0dG9uPicgOiAnJzsKICB9KQogIC5jYXRjaChmdW5jdGlvbihlKSB7IGRvY3VtZW50LmdldEVs"
    "ZW1lbnRCeUlkKCdhcmNoaXZlLWVycicpLmlubmVySFRNTCA9ICc8ZGl2IGNsYXNzPSJlcnJib3gi"
    "PkNvdWxkIG5vdCBsb2FkIGFyY2hpdmU6ICcgKyBlLm1lc3NhZ2UgKyAnPC9kaXY+JzsgfSk7Cn0K"
    "ZnVuY3Rpb24gYXJjaEZhY2V0cyhmKSB7CiAgdmFyIG1zID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5"
    "SWQoJ2FyY2gtbWFya2V0JyksIHRnID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2FyY2gtdGFn"
    "Jyk7CiAgdmFyIG12ID0gbXMudmFsdWUsIHR2ID0gdGcudmFsdWU7CiAgdmFyIG1oID0gJzxvcHRp"
    "b24gdmFsdWU9IiI+QWxsIG1hcmtldHM8L29wdGlvbj4nOwogIE9iamVjdC5rZXlzKE1BUktFVFMp"
    "LmZvckVhY2goZnVuY3Rpb24oaykgeyBtaCArPSAnPG9wdGlvbiB2YWx1ZT0iJyArIGsgKyAnIj4n"
    "ICsgTUFSS0VUU1trXS5uYW1lICsgJyAoJyArICgoZi5tYXJrZXRzIHx8IHt9KVtrXSB8fCAwKSAr"
    "ICcpPC9vcHRpb24+JzsgfSk7CiAgbXMuaW5uZXJIVE1MID0gbWg7IG1zLnZhbHVlID0gbXY7CiAg"
    "dmFyIHRoID0gJzxvcHRpb24gdmFsdWU9IiI+QWxsIHRhZ3M8L29wdGlvbj4nOwogIE9iamVjdC5r"
    "ZXlzKGYudGFncyB8fCB7fSkuc29ydCgpLmZvckVhY2goZnVuY3Rpb24oaykgeyB0aCArPSAnPG9w"
    "dGlvbiB2YWx1ZT0iJyArIGVzYyhrKSArICciPicgKyBlc2MoaykgKyAnICgnICsgZi50YWdzW2td"
    "ICsgJyk8L29wdGlvbj4nOyB9KTsKICB0Zy5pbm5lckhUTUwgPSB0aDsgdGcudmFsdWUgPSB0djsK"
    "fQpmdW5jdGlvbiBhcmNoU21hcnQoKSB7CiAgdmFyIHEgPSBkb2N1bWVudC5nZXRFbGVtZW50QnlJ"
    "ZCgnYXJjaC1xJykudmFsdWUudHJpbSgpOwogIGlmICghcSkgcmV0dXJuIGFyY2hMb2FkKHRydWUp"
    "OwogIGFyY2hNb2RlID0gJ3NtYXJ0JzsKICB2YXIgZWwgPSBkb2N1bWVudC5nZXRFbGVtZW50QnlJ"
    "ZCgnYXJjaC1saXN0Jyk7CiAgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2FyY2gtbW9yZScpLmlu"
    "bmVySFRNTCA9ICcnOwogIGVsLmlubmVySFRNTCA9ICc8ZGl2IGNsYXNzPSJlbXB0eSI+PHNwYW4g"
    "Y2xhc3M9ImxvYWRlciI+PC9zcGFuPlNtYXJ0IHNlYXJjaC4uLjwvZGl2Pic7CiAgZmV0Y2goJy9h"
    "cmNoaXZlL3NlYXJjaCcsIHsgbWV0aG9kOiAnUE9TVCcsIGhlYWRlcnM6IHsgJ0NvbnRlbnQtVHlw"
    "ZSc6ICdhcHBsaWNhdGlvbi9qc29uJyB9LCBib2R5OiBKU09OLnN0cmluZ2lmeSh7IHF1ZXJ5OiBx"
    "LCBtYXJrZXQ6IGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdhcmNoLW1hcmtldCcpLnZhbHVlIH0p"
    "IH0pCiAgLnRoZW4oZnVuY3Rpb24ocikgeyByZXR1cm4gci5qc29uKCk7IH0pCiAgLnRoZW4oZnVu"
    "Y3Rpb24oZCkgewogICAgaWYgKGQuZXJyb3IpIHRocm93IG5ldyBFcnJvcihkLmVycm9yKTsKICAg"
    "IHZhciBycyA9IGQucmVzdWx0cyB8fCBbXTsKICAgIGRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdh"
    "cmNoLXRvdGFsJykudGV4dENvbnRlbnQgPSBycy5sZW5ndGggKyAnIHNtYXJ0IG1hdGNoZXMnOwog"
    "ICAgdmFyIGh0bWwgPSAnJzsKICAgIGZvciAodmFyIGkgPSAwOyBpIDwgcnMubGVuZ3RoOyBpKysp"
    "IGh0bWwgKz0gYXJjaENhcmQocnNbaV0pOwogICAgZWwuaW5uZXJIVE1MID0gaHRtbCB8fCAnPGRp"
    "diBjbGFzcz0iZW1wdHkiPk5vdGhpbmcgcmVsZXZhbnQgZm91bmQgZm9yICInICsgZXNjKHEpICsg"
    "JyIuPC9kaXY+JzsKICB9KQogIC5jYXRjaChmdW5jdGlvbihlKSB7IGVsLmlubmVySFRNTCA9ICc8"
    "ZGl2IGNsYXNzPSJlbXB0eSI+U2VhcmNoIGZhaWxlZDogJyArIGVzYyhlLm1lc3NhZ2UpICsgJzwv"
    "ZGl2Pic7IH0pOwp9CmZ1bmN0aW9uIGFyY2hJbnNwaXJlKCkgeyBkb2N1bWVudC5nZXRFbGVtZW50"
    "QnlJZCgnYXJjaC1zb3J0JykudmFsdWUgPSAncmFuZG9tJzsgZG9jdW1lbnQuZ2V0RWxlbWVudEJ5"
    "SWQoJ2FyY2gtcScpLnZhbHVlID0gJyc7IGFyY2hMb2FkKHRydWUpOyB9CmZ1bmN0aW9uIGFyY2hT"
    "ZXRUYWcoaWQsIHRhZykgewogIGZldGNoKCcvYXJjaGl2ZS90YWcnLCB7IG1ldGhvZDogJ1BPU1Qn"
    "LCBoZWFkZXJzOiB7ICdDb250ZW50LVR5cGUnOiAnYXBwbGljYXRpb24vanNvbicgfSwgYm9keTog"
    "SlNPTi5zdHJpbmdpZnkoeyBpZDogaWQsIHRhZzogdGFnIH0pIH0pLmNhdGNoKGZ1bmN0aW9uKCkg"
    "e30pOwp9CmZ1bmN0aW9uIGFyY2hEZWxldGUoaWQpIHsKICBpZiAoIWNvbmZpcm0oJ0RlbGV0ZSB0"
    "aGlzIHRyZW5kIGZyb20gdGhlIGFyY2hpdmU/JykpIHJldHVybjsKICBmZXRjaCgnL2FyY2hpdmUv"
    "ZGVsZXRlJywgeyBtZXRob2Q6ICdQT1NUJywgaGVhZGVyczogeyAnQ29udGVudC1UeXBlJzogJ2Fw"
    "cGxpY2F0aW9uL2pzb24nIH0sIGJvZHk6IEpTT04uc3RyaW5naWZ5KHsgaWQ6IGlkIH0pIH0pCiAg"
    "LnRoZW4oZnVuY3Rpb24oKSB7IHZhciBlID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoJ2FjLScg"
    "KyBpZCk7IGlmIChlKSBlLnJlbW92ZSgpOyB9KTsKfQpmdW5jdGlvbiBsb2FkQXJjaGl2ZSgpIHsg"
    "YXJjaExvYWQodHJ1ZSk7IH0KaW5pdE1hcmtldHMoKTsKd2luZG93LnJhZGFyUmVhZHkgPSB0cnVl"
    "Owo8L3NjcmlwdD4KPC9ib2R5Pgo8L2h0bWw+Cg=="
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
    ).format(catalogue_context, trend_list, market=market_name, channels=market_channels, language=out_language)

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
