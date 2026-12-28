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
# 事件・事故・災害・訃報の見出し。国内版では外さずに載せるが、印(inc)を付けて、
# 画面で無関係なビルを光らせない（現場だと誤解されないようにする）
INC = re.compile("逮捕|容疑|起訴|送検|被告|判決|懲役|詐欺|窃盗|強盗|盗撮|盗難|わいせつ|暴行|傷害|殺(?!風景)|刺され|刺す|襲|虐待|薬物|大麻|覚醒剤|横領|不正|摘発|書類送検|"
                 "ハラスメント|パワハラ|セクハラ|"
                 "事故|衝突|追突|転落|墜落|脱線|ひき逃げ|はねられ|けが|怪我|重傷|軽傷|重体|負傷|火災|火事|全焼|半焼|爆発|"
                 "死亡|死去|遺体|訃報|亡くな|水死|行方不明|不明者|遭難|救助|搬送|食中毒|地震|津波|土砂|浸水|氾濫|避難")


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
                if k in used or len(got) >= KEEP:
                    continue        # 全国ニュースが複数の都市に出たら、先の都市だけに載せる
                used.add(k)
                got.append({"t": x["t"], "u": x["u"], "src": x["src"], "first": x["pub"].strftime("%Y-%m-%dT%H:%M:%SZ") if x["pub"] else None,
                            **({"inc": True} if INC.search(x["t"]) or (ng and ng.search(x["t"].lower())) else {})})
            time.sleep(.5)
        out[c["id"]] = got or prev.get(c["id"], [])
        print(f"jpnews: {c['ja']} {len(got)}件")
    if not any(out.values()):
        sys.exit("見出しを1件も取れませんでした（前回の公開データを残すため書き出しません）")
    Path(a.out).write_text(json.dumps({"updated": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "source": "Google ニュース", "cities": out}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
