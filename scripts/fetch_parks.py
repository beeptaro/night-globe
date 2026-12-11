#!/usr/bin/env python3
"""大手テーマパーク（ディズニー・ユニバーサル）の開園状況とニュースを集めて site/parks.json を書き出す。

- 開園状況: Queue-Times.com の Real Time API（Powered by Queue-Times.com）
- ニュース:  Google ニュースのRSS検索（日本語版を優先、足りなければ英語版）。1回あたり数リゾートずつ順番に更新
- パーク説明: Wikipedia（初回のみ）

使い方:
  python scripts/fetch_parks.py --out site/parks.json [--previous prev_parks.json]
"""
import argparse
import json
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_trends as ft  # noqa: E402

QT_URL = "https://queue-times.com/parks/{id}/queue_times.json"
QT_PAGE = "https://queue-times.com/parks/{id}"
GN_URL = "https://news.google.com/rss/search?"
RESORTS_PER_RUN = 4
NEWS_PER_RESORT = 6
OPEN_MIN_RIDES = 3

# id: Queue-Times のパークID
RESORTS = [
    # code, 日本語名, 日本語検索, 英語検索, 見出しに必ず含む語（どれか1つ）
    ("WDW", "ウォルト・ディズニー・ワールド", '"ウォルト・ディズニー・ワールド" OR "マジック・キングダム" OR "エプコット"', '"Walt Disney World" OR "Magic Kingdom" OR EPCOT OR "Hollywood Studios" OR "Animal Kingdom"', ("ディズニー・ワールド", "ディズニーワールド", "エプコット", "マジック・キングダム", "walt disney world", "magic kingdom", "epcot", "hollywood studios", "animal kingdom")),
    ("DLR", "ディズニーランド・リゾート", '"カリフォルニア・ディズニーランド" OR "アナハイム ディズニー"', '"Disneyland Resort" OR "Disney California Adventure" OR "Disneyland Anaheim"', ("ディズニーランド", "disneyland", "california adventure")),
    ("DLP", "ディズニーランド・パリ", '"ディズニーランド・パリ" OR "パリ ディズニー"', '"Disneyland Paris" OR "Disney Adventure World"', ("パリ", "disneyland paris", "adventure world")),
    ("TDR", "東京ディズニーリゾート", '東京ディズニーランド OR 東京ディズニーシー OR オリエンタルランド', '"Tokyo Disney" OR "Tokyo DisneySea" OR "Oriental Land"', ("ディズニー", "オリエンタルランド", "tokyo disney", "oriental land")),
    ("HKDL", "香港ディズニーランド・リゾート", '"香港ディズニー"', '"Hong Kong Disneyland"', ("香港ディズニー", "hong kong disney")),
    ("SHDR", "上海ディズニーリゾート", '"上海ディズニー"', '"Shanghai Disney"', ("上海ディズニー", "shanghai disney")),
    ("UOR", "ユニバーサル・オーランド・リゾート", '"ユニバーサル・オーランド" OR "エピック・ユニバース"', '"Universal Orlando" OR "Epic Universe" OR "Islands of Adventure" OR "Volcano Bay"', ("オーランド", "エピック・ユニバース", "universal orlando", "epic universe", "islands of adventure", "volcano bay")),
    ("USH", "ユニバーサル・スタジオ・ハリウッド", '"ユニバーサル・スタジオ・ハリウッド"', '"Universal Studios Hollywood"', ("ハリウッド", "universal studios hollywood")),
    ("USJ", "ユニバーサル・スタジオ・ジャパン", 'USJ OR "ユニバーサル・スタジオ・ジャパン" OR ユニバ', '"Universal Studios Japan"', ("usj", "ユニバーサル", "ユニバ", "universal studios japan")),
    ("UBR", "ユニバーサル北京リゾート", '"ユニバーサル北京" OR "ユニバーサル・スタジオ北京"', '"Universal Beijing" OR "Universal Studios Beijing"', ("北京", "universal beijing", "universal studios beijing")),
]
RESORT_EN = {"WDW": "Walt Disney World Resort", "DLR": "Disneyland Resort", "DLP": "Disneyland Paris", "TDR": "Tokyo Disney Resort",
             "HKDL": "Hong Kong Disneyland Resort", "SHDR": "Shanghai Disney Resort", "UOR": "Universal Orlando Resort",
             "USH": "Universal Studios Hollywood", "USJ": "Universal Studios Japan", "UBR": "Universal Beijing Resort"}
PARKS = [
    # id, resort, 日本語名, Wikipedia英語版の記事名, 国コード, lat, lon, timezone
    (6, "WDW", "マジック・キングダム", "Magic Kingdom", "US", 28.417663, -81.581212, "America/New_York"),
    (5, "WDW", "エプコット", "Epcot", "US", 28.374694, -81.549404, "America/New_York"),
    (7, "WDW", "ディズニー・ハリウッド・スタジオ", "Disney's Hollywood Studios", "US", 28.3575294, -81.5582714, "America/New_York"),
    (8, "WDW", "ディズニー・アニマルキングダム", "Disney's Animal Kingdom", "US", 28.3530666, -81.5911943, "America/New_York"),
    (16, "DLR", "ディズニーランド（アナハイム）", "Disneyland", "US", 33.8104856, -117.9190001, "America/Los_Angeles"),
    (17, "DLR", "ディズニー・カリフォルニア・アドベンチャー", "Disney California Adventure", "US", 33.8058755, -117.9194899, "America/Los_Angeles"),
    (4, "DLP", "ディズニーランド・パーク（パリ）", "Disneyland Park (Paris)", "FR", 48.8722344, 2.7758079, "Europe/Paris"),
    (28, "DLP", "ディズニー・アドベンチャー・ワールド", "Disney Adventure World", "FR", 48.8673, 2.779008, "Europe/Paris"),
    (274, "TDR", "東京ディズニーランド", "Tokyo Disneyland", "JP", 35.634848, 139.879295, "Asia/Tokyo"),
    (275, "TDR", "東京ディズニーシー", "Tokyo DisneySea", "JP", 35.627055, 139.889097, "Asia/Tokyo"),
    (31, "HKDL", "香港ディズニーランド", "Hong Kong Disneyland", "HK", 22.3133, 114.0433, "Asia/Hong_Kong"),
    (30, "SHDR", "上海ディズニーランド", "Shanghai Disneyland", "CN", 31.144, 121.657, "Asia/Shanghai"),
    (65, "UOR", "ユニバーサル・スタジオ・フロリダ", "Universal Studios Florida", "US", 28.4749822, -81.466497, "America/New_York"),
    (64, "UOR", "アイランズ・オブ・アドベンチャー", "Universal Islands of Adventure", "US", 28.472243, -81.4678556, "America/New_York"),
    (67, "UOR", "ボルケーノ・ベイ", "Universal Volcano Bay", "US", 28.4623, -81.4707, "America/New_York"),
    (334, "UOR", "エピック・ユニバース", "Universal Epic Universe", "US", 28.44144545, -81.44867409, "America/New_York"),
    (66, "USH", "ユニバーサル・スタジオ・ハリウッド", "Universal Studios Hollywood", "US", 34.137261, -118.355516, "America/Los_Angeles"),
    (284, "USJ", "ユニバーサル・スタジオ・ジャパン", "Universal Studios Japan", "JP", 34.665482, 135.43232, "Asia/Tokyo"),
    (328, "UBR", "ユニバーサル・スタジオ北京", "Universal Studios Beijing", "CN", 39.853159, 116.673946, "Asia/Shanghai"),
]


def get_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": ft.UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode("utf-8", "replace")
    return json.loads(body)


def local_hour(tz):
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(tz)).hour
    except Exception:  # noqa: BLE001
        return 12


def park_status(pid, tz):
    """稼働中アトラクション数と待ち時間の要約（待ち時間は今は画面に出さず、保存だけしておく）"""
    d = get_json(QT_URL.format(id=pid))
    rides = list(d.get("rides") or [])
    for land in d.get("lands") or []:
        rides += land.get("rides") or []
    open_rides = [r for r in rides if r.get("is_open")]
    top = sorted(open_rides, key=lambda r: -(r.get("wait_time") or 0))[:5]
    waits_now = [int(r.get("wait_time") or 0) for r in open_rides if (r.get("wait_time") or 0) > 0]
    last = max((r.get("last_updated") or "" for r in rides), default="")
    fresh = False
    try:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(last.replace("Z", "+00:00"))
        fresh = age.total_seconds() < 3 * 3600
    except ValueError:
        pass
    h = local_hour(tz)
    # 夜中に一部のアトラクションだけ「稼働」と残っていることがあるので、割合・時刻・鮮度で判定する
    is_open = (len(open_rides) >= max(OPEN_MIN_RIDES, 0.3 * len(rides))
               and 7 <= h <= 23 and fresh)
    return {
        "open": is_open,
        "rides_open": len(open_rides), "rides_total": len(rides),
        "avg_wait": round(sum(waits_now) / len(waits_now)) if waits_now else 0,
        "waits": [{"name": str(r.get("name", ""))[:60], "min": int(r.get("wait_time") or 0)} for r in top],
        "qt_updated": last,
    }


def gnews(query, lang):
    params = {"q": query + " when:7d"}
    params.update({"hl": "ja", "gl": "JP", "ceid": "JP:ja"} if lang == "ja" else {"hl": "en-US", "gl": "US", "ceid": "US:en"})
    req = urllib.request.Request(GN_URL + urllib.parse.urlencode(params), headers={"User-Agent": ft.UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        root = ET.fromstring(r.read())
    out = []
    for item in root.iter("item"):
        title = ft.clean(item.findtext("title"))
        src = ft.clean(item.findtext("source"))
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3].strip()
        link = (item.findtext("link") or "").strip()
        s = None
        try:
            s = parsedate_to_datetime(item.findtext("pubDate") or "").astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except (TypeError, ValueError):
            pass
        out.append({"t": title[:180], "u": link, "src": src[:60], "s": s, "lang": lang})
    return out


def resort_news(ja_q, en_q, must, ng):
    items = []
    for q, lang in ((ja_q, "ja"), (en_q, "en")):
        try:
            items += gnews(q, lang)
        except Exception as e:  # noqa: BLE001
            print(f"[news] {lang} {q[:30]}: {e}", file=sys.stderr)
        if sum(1 for x in items if relevant(x["t"], must)) >= NEWS_PER_RESORT:
            break
        time.sleep(1.5)
    out, seen = [], set()
    for x in sorted(items, key=lambda x: x["s"] or "", reverse=True):
        if len(x["t"]) < 12 or not x["u"].startswith(("https://", "http://")) or not relevant(x["t"], must):
            continue
        key = ft.norm(x["t"])[:50]
        if key in seen or (ng is not None and ng.search(x["t"].lower())):
            continue
        seen.add(key)
        out.append(x)
        if len(out) >= NEWS_PER_RESORT:
            break
    return out


def relevant(title, must):
    t = title.lower()
    return any(m in t for m in must)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--previous")
    ap.add_argument("--offline", action="store_true", help="テスト用: 外部に問い合わせない")
    a = ap.parse_args()

    prev = {}
    if a.previous and Path(a.previous).exists():
        try:
            prev = json.loads(Path(a.previous).read_text(encoding="utf-8"))
        except (ValueError, OSError):
            prev = {}
    prev_parks = {p["id"]: p for p in prev.get("parks", []) if isinstance(p, dict) and "id" in p}
    prev_resorts = {r["code"]: r for r in prev.get("resorts", []) if isinstance(r, dict) and "code" in r}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ng = ft.load_ng()

    # ニュース：前回いちばん古かったリゾートから順に、数か所だけ更新
    order = sorted(RESORTS, key=lambda r: prev_resorts.get(r[0], {}).get("news_at", ""))
    resorts = []
    refreshed = 0
    for code, name, *_ in RESORTS:
        r = {"code": code, "name": name, "en": RESORT_EN.get(code, name), "news": prev_resorts.get(code, {}).get("news", []),
             "news_at": prev_resorts.get(code, {}).get("news_at", "")}
        resorts.append(r)
    by_code = {r["code"]: r for r in resorts}
    if not a.offline:
        for code, _, ja_q, en_q, must in order[:RESORTS_PER_RUN]:
            try:
                by_code[code]["news"] = resort_news(ja_q, en_q, must, ng)
                by_code[code].pop("err", None)
                by_code[code]["news_at"] = now
                refreshed += 1
            except Exception as e:  # noqa: BLE001 — 次の回にまた試す
                print(f"[news] {code}: {e}", file=sys.stderr)
                by_code[code]["err"] = f"{type(e).__name__}: {str(e)[:160]}"
            time.sleep(1.5)

    parks = []
    opened = 0
    for pid, resort, ja, wiki, cc, lat, lon, tz in PARKS:
        old = prev_parks.get(pid, {})
        p = {"id": pid, "resort": resort, "name": ja, "en": wiki, "cc": cc, "lat": lat, "lon": lon, "tz": tz,
             "qt": QT_PAGE.format(id=pid)}
        for k in ("open", "rides_open", "rides_total", "avg_wait", "waits", "qt_updated", "status_at", "p"):
            if k in old:
                p[k] = old[k]
        if not a.offline:
            try:
                p.update(park_status(pid, tz))
                p["status_at"] = now
            except Exception as e:  # noqa: BLE001
                print(f"[status] {pid}: {e}", file=sys.stderr)
            if "p" not in p:
                try:
                    p["p"] = ft.wiki_lookup("XX", wiki)
                except Exception as e:  # noqa: BLE001
                    print(f"[wiki] {wiki}: {e}", file=sys.stderr)
                time.sleep(.3)
        opened += 1 if p.get("open") else 0
        parks.append(p)

    data = {"updated": now, "sources": ["Queue-Times.com", "Google News", "Wikipedia"],
            "resorts": resorts, "parks": parks}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"ok: パーク {len(parks)}（開園中 {opened}）/ ニュース更新 {refreshed}リゾート → {a.out}")


if __name__ == "__main__":
    main()
