#!/usr/bin/env python3
"""都市・パーク・ニュース地点の「イメージ写真」を Wikipedia の代表画像から集めて placeimg.json にする。

- 画像は Wikipedia 記事の代表画像（PageImages, 自由ライセンスのみ）。旗・地図・紋章・ロゴは除外。
- 表示に必要な出典（作者・ライセンス・ファイルページ）も一緒に保存する。
- 一度調べた結果は前回の placeimg.json から引き継ぐ（見つからなかったものは7日後に再挑戦）。

キー:
  "g:<地名>"      … index.html の GAZ（検索ワード版の代表地点）。日本語版の記事名として引く
  "w:<lang>:<記事名>" … ニュース版・テーマパーク版のプロフィール記事
"""
import argparse
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

WHY = []
UA = "night-globe/1.0 (https://github.com/beeptaro/night-globe; trending-search screensaver)"
BUDGET = 90
DEADLINE = 90
RETRY_MISS = 7 * 86400
BAD = re.compile(r"(flag|coat[_ ]of[_ ]arms|wappen|blason|escudo|stemma|emblem|seal[_ .]|logo|locator|location|map[_ .]|karte|carte|mapa|orthographic|\.svg$|portrait|signature|旗|紋章|地図|位置)", re.I)


def http_json(url):
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except Exception:  # noqa: BLE001
            if i == 2:
                raise
            time.sleep(1.5 * (i + 1))


def strip(h, n=80):
    t = re.sub(r"<[^>]+>", "", html.unescape(h or ""))
    t = re.sub(r"\s+", " ", t).strip()
    return t[:n]


def dist_km(a, b):
    import math
    (lo1, la1), (lo2, la2) = a, b
    x = math.radians(lo2 - lo1) * math.cos(math.radians((la1 + la2) / 2))
    y = math.radians(la2 - la1)
    return 6371 * math.hypot(x, y)


def page_image(lang, title, near=None):
    q = urllib.parse.urlencode({
        "action": "query", "format": "json", "formatversion": "2", "titles": title, "redirects": "1",
        "prop": "pageimages|langlinks|coordinates|pageprops", "ppprop": "disambiguation", "piprop": "thumbnail|name", "pithumbsize": "960",
        "pilicense": "free", "lllang": "en",
    })
    d = http_json(f"https://{lang}.wikipedia.org/w/api.php?{q}")
    pages = (d.get("query") or {}).get("pages") or []
    if not pages or pages[0].get("missing"):
        WHY.append(f"{lang}:{title} 記事なし")
        return None, None
    p = pages[0]
    en = ((p.get("langlinks") or [{}])[0]).get("title")
    if "disambiguation" in (p.get("pageprops") or {}):
        WHY.append(f"{lang}:{title} 曖昧さ回避")
        return None, en
    if near:
        co = (p.get("coordinates") or [None])[0]
        if (co or lang == "en") and (not co or dist_km(near, (co["lon"], co["lat"])) > 60):
            WHY.append(f"{lang}:{title} 座標不一致 {co and (co['lon'], co['lat'])}")
            return None, en
    name, th = p.get("pageimage"), p.get("thumbnail")
    if not name or not th or BAD.search(name):
        WHY.append(f"{lang}:{title} 画像={name} th={bool(th)}")
        return None, en
    return (name, th), en


def file_info(lang, name):
    q = urllib.parse.urlencode({
        "action": "query", "format": "json", "formatversion": "2", "titles": "File:" + name,
        "prop": "imageinfo", "iiprop": "extmetadata|url",
    })
    d = http_json(f"https://{lang}.wikipedia.org/w/api.php?{q}")
    pages = (d.get("query") or {}).get("pages") or []
    ii = (pages[0].get("imageinfo") or [{}])[0] if pages else {}
    md = ii.get("extmetadata") or {}
    g = lambda k: (md.get(k) or {}).get("value", "")  # noqa: E731
    lic = strip(g("LicenseShortName"), 40)
    if not lic or re.search(r"fair use|non-free", lic, re.I):
        WHY.append(f"{name} ライセンス={lic!r} keys={list(md)[:6]}")
        return None
    return {"a": strip(g("Artist"), 60) or "Unknown", "l": lic, "f": ii.get("descriptionurl", "")}


def lookup(lang, title, near=None, alts=()):
    hit, en = page_image(lang, title, near)
    if not hit and lang != "en" and en:
        lang, title = "en", en
        hit, _ = page_image(lang, title, near)
    for alt in alts:                      # 地名の英語表記（Tokyo, Osaka …）で英語版を直接引く
        if hit:
            break
        lang, title = "en", alt
        hit, _ = page_image(lang, title, near)
    if not hit:
        return False
    name, th = hit
    meta = file_info(lang, name)
    if not meta:
        return False
    u = th.get("source", "")
    if not u.startswith("https://upload.wikimedia.org/"):
        return False
    return {"u": u, "w": th.get("width"), "h": th.get("height"), **meta}


def gaz_names(index_html):
    """[(地名, (lon, lat), [英語表記の候補])]"""
    src = Path(index_html).read_text(encoding="utf-8")
    m = re.search(r"const GAZ=\{(.*?)\n\};", src, re.S)
    if not m:
        return []
    out = []
    for lon, lat, name, al in re.findall(r"\[(-?[\d.]+),(-?[\d.]+),'([^']+)','([^']*)'\]", m.group(1)):
        alts = []
        for a in al.split("|")[:3]:
            if re.fullmatch(r"[a-z .'-]+", a) and len(a) > 2:
                alts.append(" ".join(w[:1].upper() + w[1:] for w in a.split(" ")))
        out.append((name, (float(lon), float(lat)), alts))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--previous")
    ap.add_argument("--index", default="site/index.html")
    ap.add_argument("--news", default="site/news.json")
    ap.add_argument("--parks", default="site/parks.json")
    a = ap.parse_args()

    prev = {}
    if a.previous and Path(a.previous).exists():
        try:
            prev = json.loads(Path(a.previous).read_text(encoding="utf-8")).get("img", {})
        except Exception:  # noqa: BLE001
            prev = {}

    want = {}  # key -> (lang, title)
    for n, ll, alts in gaz_names(a.index):
        want[f"g:{n}"] = ("ja", n, ll, alts)
    for path, key in ((a.news, "stories"), (a.parks, "parks")):
        try:
            d = json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for x in d.get(key, []) if isinstance(d, dict) else []:
            p = x.get("p") if isinstance(x, dict) else None
            if isinstance(p, dict) and p.get("t") and p.get("l"):
                want[f"w:{p['l']}:{p['t']}"] = (p["l"], p["t"], None, ())

    now = time.time()
    out, todo = {}, []
    for k, lt in want.items():
        v = prev.get(k)
        if isinstance(v, dict) and (v.get("u") or (v.get("v") == 4 and now - v.get("_t", 0) < RETRY_MISS)):
            out[k] = v
        else:
            todo.append((k, lt))
    todo = todo[:BUDGET]
    start = time.time()

    def job(item):
        k, (lang, title, near, alts) = item
        if time.time() - start > DEADLINE:
            return
        time.sleep(0.5)
        try:
            r = lookup(lang, title, near, alts)
            out[k] = r if r else {"_t": int(now), "v": 4}
        except Exception as e:  # noqa: BLE001
            print(f"[img] {k}: {e}", file=sys.stderr)

    with ThreadPoolExecutor(max_workers=1) as ex:
        list(ex.map(job, todo))

    got = sum(1 for v in out.values() if v.get("u"))
    Path(a.out).write_text(json.dumps({"img": out}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"placeimg: 対象 {len(want)} / 画像あり {got} / 今回照会 {len(todo)}")
    for w in WHY[:25]:
        print("  miss:", w)
    for k in list(out)[:6]:
        print("  ", k, (out[k].get("u") or "-")[-60:], out[k].get("l", ""))


if __name__ == "__main__":
    main()
