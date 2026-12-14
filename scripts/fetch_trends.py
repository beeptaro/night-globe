#!/usr/bin/env python3
"""Google トレンドの急上昇ワード（RSS）を国ごとに取得して trends.json を書き出す。

使い方:
  python scripts/fetch_trends.py --out site/trends.json [--previous prev.json]

--previous を渡すと、取得に失敗した国は前回のデータを引き継ぐ。
"""
import argparse
import html
import json
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

COUNTRIES = [
    "JP", "US", "GB", "DE", "FR", "IT", "ES", "NL", "SE", "PL", "TR",
    "BR", "AR", "MX", "CO", "CL", "CA",
    "IN", "KR", "TW", "TH", "VN", "PH", "ID", "AU",
    "ZA", "NG", "KE", "EG", "SA",
    # 2026-12 追加（60か国）
    "AT", "BE", "CH", "CZ", "DK", "FI", "GR", "HU", "IE", "IL", "NO", "PT",
    "RO", "UA", "SK", "BG", "HR", "RS", "LT", "LV", "EE", "SI", "AE", "QA",
    "KW", "BH", "OM", "JO", "SG", "MY", "HK", "PK", "BD", "LK", "NP", "KZ",
    "NZ", "GH", "DZ", "MA", "TN", "ET", "TZ", "UG", "SN", "ZW", "CM", "PE",
    "VE", "EC", "UY", "PY", "BO", "CR", "PA", "GT", "DO", "PR", "HN", "SV",
]
FEED = "https://trends.google.com/trending/rss?geo={geo}"
HT = "{https://trends.google.com/trending/rss}"
UA = "night-globe/1.0 (https://github.com/beeptaro/night-globe; trending-search screensaver)"
PER_COUNTRY = 12
NEWS_PER_WORD = 3
WIKI_BUDGET = 180        # 1回の実行で新しく調べるWikipedia件数の上限（残りは次回以降）
WIKI_DEADLINE = 170      # Wikipedia照会にかける最大秒数
# 国ごとに最初に引くWikipediaの言語版
WIKI_LANG = {
    "JP": "ja", "KR": "ko", "TW": "zh", "TH": "th", "VN": "vi", "ID": "id",
    "EG": "ar", "SA": "ar", "TR": "tr", "BR": "pt", "AR": "es", "MX": "es",
    "CO": "es", "CL": "es", "ES": "es", "FR": "fr", "DE": "de", "IT": "it",
    "NL": "nl", "SE": "sv", "PL": "pl",
    "AT": "de", "BE": "fr", "CH": "de", "CZ": "cs", "DK": "da", "FI": "fi", "GR": "el", "HU": "hu", "IL": "he", "NO": "no", "PT": "pt", "RO": "ro", "UA": "uk", "SK": "sk", "BG": "bg", "HR": "hr", "RS": "sr", "LT": "lt", "LV": "lv", "EE": "et", "SI": "sl", "AE": "ar", "QA": "ar", "KW": "ar", "BH": "ar", "OM": "ar", "JO": "ar", "MY": "ms", "HK": "zh", "BD": "bn", "KZ": "ru", "DZ": "ar", "MA": "fr", "TN": "ar", "SN": "fr", "CM": "fr", "PE": "es", "VE": "es", "EC": "es", "UY": "es", "PY": "es", "BO": "es", "CR": "es", "PA": "es", "GT": "es", "DO": "es", "PR": "es", "HN": "es", "SV": "es",
}
HERE = Path(__file__).resolve().parent


def load_ng():
    """NGワードを正規表現1本にまとめる。ラテン文字の語は単語単位（deadline を dead で弾かない）、
    それ以外（日本語・中国語など）は部分一致。"""
    path = HERE / "ng_words.txt"
    parts = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            w = line.strip().lower()
            if not w or w.startswith("#"):
                continue
            if re.fullmatch(r"[a-zà-ÿ' ]+", w):
                parts.append(r"(?<![\wà-ÿ])" + re.escape(w) + r"(?![\wà-ÿ])")
            else:
                parts.append(re.escape(w))
    return re.compile("|".join(parts)) if parts else None


def traffic(text):
    """'1000+' / '10,000+' / '2K+' → 整数"""
    if not text:
        return 100
    t = text.strip().upper().replace(",", "").replace("+", "")
    m = re.match(r"([\d.]+)\s*([KM]?)", t)
    if not m:
        return 100
    n = float(m.group(1))
    n *= {"K": 1_000, "M": 1_000_000}.get(m.group(2), 1)
    return max(1, int(n))


def clean(text):
    """HTMLタグと実体参照を取り除いて1行にする"""
    if not text:
        return ""
    t = re.sub(r"<[^>]+>", " ", html.unescape(text))
    return re.sub(r"\s+", " ", t).strip()


def parse(xml_bytes, ng):
    root = ET.fromstring(xml_bytes)
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        low = title.lower()
        news = [
            (n.findtext(HT + "news_item_title") or "").strip()
            for n in item.findall(HT + "news_item")
        ]
        blob = " ".join([low] + [x.lower() for x in news])
        if ng is not None and ng.search(blob):
            continue
        entry = {"t": title, "v": traffic(item.findtext(HT + "approx_traffic"))}
        pub = item.findtext("pubDate")
        if pub:
            try:
                entry["s"] = parsedate_to_datetime(pub).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            except (TypeError, ValueError):
                pass
        items = []
        for n in item.findall(HT + "news_item"):
            nt = clean(n.findtext(HT + "news_item_title"))
            nu = (n.findtext(HT + "news_item_url") or "").strip()
            if not nt or not nu.startswith(("https://", "http://")):
                continue
            items.append({
                "t": nt[:160],
                "u": nu,
                "src": clean(n.findtext(HT + "news_item_source"))[:40],
                "sn": clean(n.findtext(HT + "news_item_snippet"))[:200],
            })
            if len(items) >= NEWS_PER_WORD:
                break
        if items:
            entry["n"] = items
        out.append(entry)
    out.sort(key=lambda e: -e["v"])
    return out[:PER_COUNTRY]


def fetch(geo, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(FEED.format(geo=geo), headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001 — 一時的な失敗はリトライ
            last = e
            time.sleep(2 * (i + 1))
    raise last


# ---------------- Wikipedia ----------------

def http_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=12) as r:
        return json.loads(r.read().decode("utf-8"))


def norm(s):
    s = unicodedata.normalize("NFKC", s).casefold()
    s = re.sub(r"\s*\([^)]*\)\s*", " ", s)          # 「Il Volo (band)」→「il volo」
    return re.sub(r"[\W_]+", "", s)


def title_ok(title, term):
    a, b = norm(title), norm(term)
    if not a or not b:
        return False
    if a == b:
        return True
    return len(min(a, b, key=len)) >= 4 and (a in b or b in a) and len(a) <= len(b) * 1.6


def trim(text, limit):
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    m = max(cut.rfind(p) for p in ("。", ". ", "．", "! ", "? "))
    return (cut[: m + 1] if m > limit * 0.4 else cut.rstrip() + "…").strip()


def wiki_search(lang, term):
    q = urllib.parse.urlencode({
        "action": "query", "format": "json", "formatversion": "2",
        "generator": "search", "gsrsearch": term, "gsrlimit": "3", "gsrnamespace": "0",
        "prop": "extracts|langlinks|pageprops|info", "inprop": "url",
        "exintro": "1", "explaintext": "1", "exsentences": "2", "exlimit": "3",
        "lllang": "ja", "lllimit": "max", "ppprop": "disambiguation", "redirects": "1",
    })
    data = http_json(f"https://{lang}.wikipedia.org/w/api.php?{q}")
    pages = sorted((data.get("query") or {}).get("pages") or [], key=lambda p: p.get("index", 99))
    for p in pages:
        if "disambiguation" in (p.get("pageprops") or {}):
            continue
        if not p.get("extract") or not title_ok(p.get("title", ""), term):
            continue
        ja = next((l.get("title") for l in p.get("langlinks") or [] if l.get("lang") == "ja"), None)
        return p, ja
    return None, None


def wiki_page(lang, title):
    q = urllib.parse.urlencode({
        "action": "query", "format": "json", "formatversion": "2", "titles": title,
        "prop": "extracts|info", "inprop": "url", "exintro": "1", "explaintext": "1",
        "exsentences": "2", "redirects": "1",
    })
    data = http_json(f"https://{lang}.wikipedia.org/w/api.php?{q}")
    pages = (data.get("query") or {}).get("pages") or []
    return pages[0] if pages and pages[0].get("extract") else None


def langs_for(geo, term):
    if geo == "IN":
        if re.search(r"[\u0900-\u097F]", term):
            first = "hi"
        elif re.search(r"[\u0B80-\u0BFF]", term):
            first = "ta"
        else:
            first = "en"
    else:
        first = WIKI_LANG.get(geo, "en")
    out = [first]
    if first != "en" and re.fullmatch(r"[\x00-\x7F\u00C0-\u024F]+", term):
        out.append("en")                       # ラテン文字のワードは英語版も試す
    return out


def wiki_lookup(geo, term):
    """{'t','x','u','l'} か、見つからなければ False"""
    for lang in langs_for(geo, term):
        page, ja_title = wiki_search(lang, term)
        if not page:
            continue
        if lang != "ja" and ja_title:
            try:
                jp = wiki_page("ja", ja_title)
            except Exception:  # noqa: BLE001
                jp = None
            if jp:
                return {"t": jp["title"], "x": trim(jp["extract"], 170), "u": jp.get("fullurl", ""), "l": "ja"}
        limit = 170 if lang in ("ja", "zh", "ko") else 260
        return {"t": page["title"], "x": trim(page["extract"], limit), "u": page.get("fullurl", ""), "l": lang}
    return False


def add_profiles(countries, prev):
    cache = {}
    for geo, e in (prev or {}).items():
        for w in e.get("w", []):
            if "p" in w:
                cache[(geo, w.get("t"))] = w["p"]
    todo = []
    for geo, e in countries.items():
        for w in e["w"]:
            key = (geo, w["t"])
            if key in cache:
                w["p"] = cache[key]
            else:
                todo.append((geo, w))
    todo = todo[:WIKI_BUDGET]
    start = time.time()

    limited = []

    def job(item):
        geo, w = item
        if time.time() - start > WIKI_DEADLINE or limited:
            return
        try:
            w["p"] = wiki_lookup(geo, w["t"])
        except Exception as e:  # noqa: BLE001 — 次回また試す
            if "429" in str(e):
                if not limited:
                    print("[wiki] 照会が多すぎると言われたので、残りは次の回に回します", file=sys.stderr)
                limited.append(1)
                return
            print(f"[wiki] {geo} {w['t']}: {e}", file=sys.stderr)

    with ThreadPoolExecutor(max_workers=3) as ex:
        list(ex.map(job, todo))
    found = sum(1 for _, w in todo if w.get("p"))
    print(f"wiki: キャッシュ {len(cache)}件 / 新規照会 {len(todo)}件（うち該当あり {found}件）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--previous")
    ap.add_argument("--from-dir", help="テスト用: <dir>/<GEO>.xml を読む")
    ap.add_argument("--no-wiki", action="store_true", help="Wikipedia照会をしない")
    a = ap.parse_args()

    prev = {}
    if a.previous and Path(a.previous).exists():
        try:
            prev = json.loads(Path(a.previous).read_text(encoding="utf-8")).get("countries", {})
        except (ValueError, OSError):
            prev = {}

    ng = load_ng()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    countries, fresh, kept = {}, [], []
    for geo in COUNTRIES:
        try:
            if a.from_dir:
                p = Path(a.from_dir) / f"{geo}.xml"
                if not p.exists():
                    raise FileNotFoundError(p)
                raw = p.read_bytes()
            else:
                raw = fetch(geo)
                time.sleep(0.3)  # 国が多いので間隔を空ける
            words = parse(raw, ng)
            if not words:
                raise ValueError("empty feed")
            countries[geo] = {"w": words, "at": now}
            fresh.append(geo)
        except Exception as e:  # noqa: BLE001
            if geo in prev:
                countries[geo] = prev[geo]
                kept.append(geo)
            print(f"[warn] {geo}: {e}", file=sys.stderr)

    if not countries:
        print("[error] どの国も取得できませんでした", file=sys.stderr)
        sys.exit(1)

    if not a.no_wiki:
        add_profiles(countries, prev)
    data = {"updated": now, "countries": countries}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"ok: 取得 {len(fresh)}か国 / 前回分を引き継ぎ {len(kept)}か国 → {a.out}")


if __name__ == "__main__":
    main()
