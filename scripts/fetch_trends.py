#!/usr/bin/env python3
"""Google トレンドの急上昇ワード（RSS）を国ごとに取得して trends.json を書き出す。

使い方:
  python scripts/fetch_trends.py --out site/trends.json [--previous prev.json]

--previous を渡すと、取得に失敗した国は前回のデータを引き継ぐ。
"""
import argparse
import json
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
]
FEED = "https://trends.google.com/trending/rss?geo={geo}"
HT = "{https://trends.google.com/trending/rss}"
UA = "Mozilla/5.0 (night-globe; +https://github.com)"
PER_COUNTRY = 12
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
        first = item.find(HT + "news_item")
        if first is not None:
            nt = (first.findtext(HT + "news_item_title") or "").strip()
            nu = (first.findtext(HT + "news_item_url") or "").strip()
            ns = (first.findtext(HT + "news_item_source") or "").strip()
            if nt and nu.startswith(("https://", "http://")):
                entry["n"] = {"t": nt, "u": nu, "src": ns}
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--previous")
    ap.add_argument("--from-dir", help="テスト用: <dir>/<GEO>.xml を読む")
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

    data = {"updated": now, "countries": countries}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"ok: 取得 {len(fresh)}か国 / 前回分を引き継ぎ {len(kept)}か国 → {a.out}")


if __name__ == "__main__":
    main()
