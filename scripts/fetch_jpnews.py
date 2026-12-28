#!/usr/bin/env python3
"""国内ニュース版の見出し（site/japan/jpnews.json）を Google ニュース日本語版の RSS から作る。

都市ごとに「地域ニュース」の欄を読み、少なければ「都市名 when:1d」の検索で補う。
都市の一覧は site/japan/cities.json。見出しと元記事へのリンクだけを載せる（著作権は各報道機関）。
"""
import argparse, json, re, sys, time, urllib.parse
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import fetch_gnews as gn, fetch_trends as ft  # noqa: E401,E402

GEO = "https://news.google.com/rss/headlines/section/geo/{q}?"
KEEP = 6


def read(url, now):
    """fetch_gnews.read_feed を、地域欄のURLにも使えるようにする"""
    old, gn.feed_url = gn.feed_url, lambda kind, arg: url
    try:
        return gn.read_feed("geo", "", now)
    finally:
        gn.feed_url = old


def key(t):
    return re.sub(r"\W+", "", t)[:40]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cities", required=True); ap.add_argument("--out", required=True); ap.add_argument("--previous")
    a = ap.parse_args()
    now = datetime.now(timezone.utc); ng = ft.load_ng(); prev = {}
    if a.previous and Path(a.previous).exists():
        try:
            p = json.loads(Path(a.previous).read_text(encoding="utf-8")); prev = {} if p.get("sample") else p.get("cities", {})
        except ValueError:
            pass
    out, used = {}, set()
    for c in json.loads(Path(a.cities).read_text(encoding="utf-8"))["cities"]:
        got = []
        hl = urllib.parse.urlencode(gn.HL)
        for url in (GEO.format(q=urllib.parse.quote(c["ja"] + ("都" if c["id"] == "tokyo" else "市"))) + hl,
                    gn.SEARCH + urllib.parse.urlencode({"q": f"{c['q']} when:1d", **gn.HL})):
            if len(got) >= KEEP:
                break
            try:
                items = read(url, now)
            except Exception as e:  # noqa: BLE001
                print(f"[warn] {c['ja']}: {e}", file=sys.stderr); continue
            for x in items:
                k = key(x["t"])
                if k in used or len(got) >= KEEP or (ng and ng.search(x["t"].lower())):
                    continue        # 全国ニュースが複数の都市に出たら、先の都市だけに載せる。事件・訃報は載せない
                used.add(k)
                got.append({"t": x["t"], "u": x["u"], "src": x["src"], "first": x["pub"].strftime("%Y-%m-%dT%H:%M:%SZ") if x["pub"] else None})
            time.sleep(.5)
        out[c["id"]] = got or prev.get(c["id"], [])
        print(f"jpnews: {c['ja']} {len(got)}件")
    if not any(out.values()):
        sys.exit("見出しを1件も取れませんでした（前回の公開データを残すため書き出しません）")
    Path(a.out).write_text(json.dumps({"updated": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "source": "Google ニュース", "cities": out}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
