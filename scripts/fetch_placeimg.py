#!/usr/bin/env python3
"""都市・パーク・ニュース地点の「イメージ写真」を Wikipedia の代表画像から集めて placeimg.json にする。

- 画像は Wikipedia 記事の代表画像（PageImages, 自由ライセンスのみ）。旗・地図・紋章・ロゴは除外。
- 表示に必要な出典（作者・ライセンス・ファイルページ）も一緒に保存する。
- API は50件ずつまとめて引く（1回の実行で十数リクエスト程度）。
- 一度調べた結果は前回の placeimg.json から引き継ぐ（見つからなかったものは7日後に再挑戦）。

キー:
  "g:<地名>"          … index.html の GAZ（検索ワード版の代表地点）
  "w:<lang>:<記事名>" … ニュース版・テーマパーク版のプロフィール記事
"""
import argparse
import html
import json
import math
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

UA = "night-globe/1.0 (https://github.com/beeptaro/night-globe; trending-search screensaver)"
RETRY_MISS = 7 * 86400
VER = 10
BAD = re.compile(r"(flag|coat[_ ]of[_ ]arms|wappen|blason|escudo|stemma|emblem|seal[_ .]|logo|locator|location|map[_ .]|karte|carte|mapa|orthographic|\.svg$|portrait|signature|旗|紋章|地図|位置)", re.I)


def http_json(url):
    for i in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            if i == 3:
                raise
            time.sleep(3 * (i + 1) if "429" in str(e) else 1.5)


def api(lang, **params):
    params.update(format="json", formatversion="2")
    time.sleep(0.3)
    return http_json(f"https://{lang}.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params))


def strip(h, n=80):
    t = re.sub(r"<[^>]+>", "", html.unescape(h or ""))
    return re.sub(r"\s+", " ", t).strip()[:n]


def dist_km(a, b):
    (lo1, la1), (lo2, la2) = a, b
    x = math.radians(lo2 - lo1) * math.cos(math.radians((la1 + la2) / 2))
    return 6371 * math.hypot(x, math.radians(la2 - la1))


def pages_for(lang, titles):
    """{元のタイトル: page}（リダイレクト・正規化をたどる）"""
    out = {}
    for i in range(0, len(titles), 50):
        chunk = titles[i:i + 50]
        base = dict(action="query", titles="|".join(chunk), redirects="1",
                    prop="pageimages|coordinates|pageprops", ppprop="disambiguation",
                    piprop="thumbnail|name", pithumbsize="960", pilicense="free", pilimit="50", colimit="max")
        q, merged, cont = {}, {}, {}
        try:
            for _ in range(8):                       # 続き（continue）があれば最後まで取ってまとめる
                d = api(lang, **base, **cont)
                qq = d.get("query") or {}
                for k in ("normalized", "redirects"):
                    q.setdefault(k, []).extend(qq.get(k) or [])
                for p in qq.get("pages") or []:
                    m = merged.setdefault(p.get("title"), {})
                    for kk, vv in p.items():
                        if vv not in (None, [], {}) or kk not in m:
                            m[kk] = vv
                if "continue" not in d:
                    break
                cont = d["continue"]
        except Exception as e:  # noqa: BLE001
            print(f"[img] {lang} query: {e}", file=sys.stderr)
            continue
        q["pages"] = list(merged.values())
        alias = {}
        for k in ("normalized", "redirects"):
            for r in q.get(k) or []:
                alias[r["from"]] = r["to"]
        bytitle = {p.get("title"): p for p in q.get("pages") or []}
        for t in chunk:
            x = t
            for _ in range(3):
                x = alias.get(x, x)
            if x in bytitle:
                out[t] = bytitle[x]
    return out


def langlinks_en(lang, titles):
    out = {}
    for i in range(0, len(titles), 50):
        chunk = titles[i:i + 50]
        try:
            d = api(lang, action="query", titles="|".join(chunk), redirects="1", prop="langlinks", lllang="en", lllimit="max")
        except Exception as e:  # noqa: BLE001
            print(f"[img] {lang} langlinks: {e}", file=sys.stderr)
            continue
        q = d.get("query") or {}
        alias = {r["from"]: r["to"] for k in ("normalized", "redirects") for r in q.get(k) or []}
        by = {p.get("title"): ((p.get("langlinks") or [{}])[0]).get("title") for p in q.get("pages") or []}
        for t in chunk:
            x = alias.get(alias.get(t, t), alias.get(t, t))
            if by.get(x):
                out[t] = by[x]
    return out


def pick(page, near, lang="ja"):
    """使える代表画像なら (ファイル名, thumbnail) を返す"""
    if not page or page.get("missing") or "disambiguation" in (page.get("pageprops") or {}):
        return None
    if near:
        co = (page.get("coordinates") or [None])[0]
        if co and dist_km(near, (co["lon"], co["lat"])) > 60:
            return None
        if not co and lang != "ja":           # 英語表記で引いた記事は座標で同じ街か確かめる
            return None
    name, th = page.get("pageimage"), page.get("thumbnail")
    if not name or not th or BAD.search(name) or not re.match(r"https://(upload|thumb)\.wikimedia\.org/", str(th.get("source", ""))):
        return None
    return name, th


def file_meta(lang, names):
    out = {}
    names = list(dict.fromkeys(names))
    for i in range(0, len(names), 50):
        chunk = names[i:i + 50]
        try:
            d = api(lang, action="query", titles="|".join("File:" + n for n in chunk), prop="imageinfo", iiprop="extmetadata|url")
        except Exception as e:  # noqa: BLE001
            print(f"[img] {lang} imageinfo: {e}", file=sys.stderr)
            continue
        q = d.get("query") or {}
        norm = {r["to"]: r["from"] for r in q.get("normalized") or []}
        for p in q.get("pages") or []:
            ii = (p.get("imageinfo") or [{}])[0]
            md = ii.get("extmetadata") or {}
            g = lambda k: (md.get(k) or {}).get("value", "")  # noqa: E731
            lic = strip(g("LicenseShortName"), 40)
            if not lic or re.search(r"fair use|non-free", lic, re.I):
                continue
            t = norm.get(p.get("title"), p.get("title", ""))
            out[t.split(":", 1)[-1].replace(" ", "_")] = {"a": strip(g("Artist"), 60) or "Unknown", "l": lic, "f": ii.get("descriptionurl", "")}
    return out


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

    want = {}  # key -> ([(lang, title)...], near)
    for n, ll, alts in gaz_names(a.index):
        want[f"g:{n}"] = ([("en", t) for t in alts] + [("ja", n)], ll)
    for path, key in ((a.news, "stories"), (a.parks, "parks")):
        try:
            d = json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for x in d.get(key, []) if isinstance(d, dict) else []:
            p = x.get("p") if isinstance(x, dict) else None
            if isinstance(p, dict) and p.get("t") and p.get("l"):
                want[f"w:{p['l']}:{p['t']}"] = ([(p["l"], p["t"])], None)

    now = time.time()
    out, todo = {}, {}
    for k, v in want.items():
        old = prev.get(k)
        if isinstance(old, dict) and old.get("v") == VER and (old.get("u") or now - old.get("_t", 0) < RETRY_MISS):
            out[k] = old
        else:
            todo[k] = v

    # 候補を順番に試す（各段で言語ごとに50件ずつまとめて照会）
    chosen = {}  # key -> (lang, name, thumb)
    depth = max((len(c) for c, _ in todo.values()), default=0)
    for step in range(depth):
        bylang = {}
        for k, (cands, _) in todo.items():
            if k not in chosen and step < len(cands):
                lang, t = cands[step]
                bylang.setdefault(lang, []).append((k, t))
        for lang, items in bylang.items():
            pages = pages_for(lang, list(dict.fromkeys(t for _, t in items)))
            for k, t in items:
                hit = pick(pages.get(t), todo[k][1], lang)
                if hit:
                    chosen[k] = (lang, hit[0], hit[1])

    # プロフィール記事（ニュース・パーク）で画像がないものは英語版の同じ記事も試す
    left = [(k, todo[k][0][0]) for k in todo if k.startswith("w:") and k not in chosen and todo[k][0][0][0] != "en"]
    bylang = {}
    for k, (lang, t) in left:
        bylang.setdefault(lang, []).append((k, t))
    for lang, items in bylang.items():
        en = langlinks_en(lang, list(dict.fromkeys(t for _, t in items)))
        pairs = [(k, en[t]) for k, t in items if en.get(t)]
        pages = pages_for("en", list(dict.fromkeys(t for _, t in pairs)))
        for k, t in pairs:
            hit = pick(pages.get(t), None, "en")
            if hit:
                chosen[k] = ("en", hit[0], hit[1])

    metas = {}
    for lang in {c[0] for c in chosen.values()}:
        metas[lang] = file_meta(lang, [c[1] for c in chosen.values() if c[0] == lang])
    for k in todo:
        c = chosen.get(k)
        m = c and metas.get(c[0], {}).get(c[1].replace(" ", "_"))
        if c and m:
            out[k] = {"u": c[2]["source"], "w": c[2].get("width"), "h": c[2].get("height"), **m, "v": VER}
        else:
            out[k] = {"_t": int(now), "v": VER}

    got = sum(1 for v in out.values() if v.get("u"))
    Path(a.out).write_text(json.dumps({"img": out}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"placeimg: 対象 {len(want)} / 画像あり {got} / 今回照会 {len(todo)}（採用 {len(chosen)}）")
    misses = [k for k in todo if not out[k].get("u")]
    print("  画像なし:", " ".join(misses[:80]))
    for k in [k for k in todo if out[k].get("u")][:10]:
        print("  ", k, out[k]["u"].rsplit("/", 1)[-1][:60], out[k]["l"])


if __name__ == "__main__":
    main()
