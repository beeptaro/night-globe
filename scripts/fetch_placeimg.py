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
VER = 11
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


# ---- 2枚目の写真：記事内の画像から、風景・建築らしい横長の写真を1枚選ぶ ----
EXTRA_BUDGET = 110
JUNK = re.compile(r"(icon|symbol|commons-logo|wiki|disambig|edit-clear|question|ambox|crystal|nuvola|pictogram|diagram|chart|graph|population|climate|seal|banner|poster|cover|stamp|coin|banknote|ticket|mascot|statue_of_[A-Z]|bust|_\d{4}_\d{2}_\d{2}_\d+\.jpe?g$)", re.I)
PEOPLE = re.compile(r"(people|portrait|politician|mayor|governor|president|minister|footballer|player|singer|actor|actress|births|deaths|men of|women of|persons|human|crowd|protest|festival participants)", re.I)
XV = 2
MEH = re.compile(r"(airport|aeroport|flughafen|stadium|stadion|arena|university|universit|school|college|campus|hospital|factory|plant|headquarters|hq|logo|map)", re.I)
GOOD = re.compile(r"(skyline|panorama|view|vista|aerial|night|street|avenue|square|plaza|platz|piazza|cathedral|church|temple|shrine|mosque|castle|palace|tower|bridge|harbo|port|river|beach|old[_ ]town|market|station|downtown|centre|center|district|park|gate|fort)", re.I)


def query_all(lang, **params):
    """continue をたどってページ単位にまとめる。(pages, normalized)"""
    merged, norm, cont = {}, {}, {}
    for _ in range(10):
        d = api(lang, **params, **cont)
        q = d.get("query") or {}
        for k in ("normalized", "redirects"):
            for r in q.get(k) or []:
                norm[r["from"]] = r["to"]
        for p in q.get("pages") or []:
            m = merged.setdefault(p.get("title"), {})
            for kk, vv in p.items():
                if isinstance(vv, list) and isinstance(m.get(kk), list):
                    m[kk] = m[kk] + vv
                elif vv not in (None, [], {}) or kk not in m:
                    m[kk] = vv
        if "continue" not in d:
            break
        cont = d["continue"]
    return list(merged.values()), norm


def add_extras(out):
    todo = [k for k, v in out.items() if v.get("u") and v.get("s") and v.get("xv") != XV][:EXTRA_BUDGET]
    cand = {}  # key -> (lang, [file names])
    for k in todo:
        lang, title = out[k]["s"]
        try:
            d = api(lang, action="parse", page=title, redirects="1", prop="images")   # 記事に出てくる順
        except Exception as e:  # noqa: BLE001
            print(f"[img] extra {k}: {e}", file=sys.stderr)
            continue
        names = []
        for n in (d.get("parse") or {}).get("images") or []:
            n = str(n).replace(" ", "_")
            if re.search(r"\.jpe?g$", n, re.I) and n != out[k].get("n") and not BAD.search(n) and not JUNK.search(n):
                names.append(n)
        names = names[:14]
        names.sort(key=lambda n: 1 if MEH.search(n) else 0)          # 空港・競技場・大学などは後回し（順番は保つ）
        cand[k] = (lang, names)
    # まとめて画像情報（ライセンス・サイズ・カテゴリ・960px版URL）
    for lang in {c[0] for c in cand.values()}:
        files = list(dict.fromkeys(n for c in cand.values() if c[0] == lang for n in c[1]))
        info = {}
        for i in range(0, len(files), 50):
            chunk = files[i:i + 50]
            try:
                pages, norm = query_all(lang, action="query", titles="|".join("File:" + n for n in chunk),
                                        prop="imageinfo", iiprop="extmetadata|url|size", iiurlwidth="960",
                                        iiextmetadatafilter="LicenseShortName|Artist|Categories|NonFree")
            except Exception as e:  # noqa: BLE001
                print(f"[img] extra info: {e}", file=sys.stderr)
                continue
            back = {v: kk for kk, v in norm.items()}
            for p in pages:
                ii = (p.get("imageinfo") or [{}])[0]
                md = ii.get("extmetadata") or {}
                g = lambda x: (md.get(x) or {}).get("value", "")  # noqa: E731
                t = back.get(p.get("title"), p.get("title", ""))
                info[t.split(":", 1)[-1].replace(" ", "_")] = (ii, g)
        for k, (lg, names) in cand.items():
            if lg != lang:
                continue
            pickx = None
            for n in names:
                ii, g = info.get(n, ({}, lambda x: ""))
                lic = strip(g("LicenseShortName"), 40)
                w, h = ii.get("width") or 0, ii.get("height") or 1
                tu = ii.get("thumburl", "")
                if (not lic or g("NonFree") or re.search(r"fair use|non-free", lic, re.I) or PEOPLE.search(g("Categories"))
                        or w < 1000 or not 1.15 <= w / h <= 2.4
                        or not re.match(r"https://(upload|thumb)\.wikimedia\.org/", tu)):
                    continue
                pickx = {"u": tu, "a": strip(g("Artist"), 60) or "Unknown", "l": lic, "f": ii.get("descriptionurl", "")}
                break
            out[k]["x"] = [pickx] if pickx else []
            out[k]["xv"] = XV
    for k in todo[:12]:
        x = out[k].get("x") or []
        print("   2枚目", k, x[0]["u"].rsplit("/", 1)[-1][:70] if x else "-")
    print(f"2枚目: 今回 {len(todo)}件照会 / 2枚目あり {sum(1 for v in out.values() if v.get('x'))}件")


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
            im = x.get("img") if isinstance(x, dict) else None
            if isinstance(im, str) and ":" in im and len(im) < 80:     # ニュースの地名（"ja:キーウ"）
                l, t = im.split(":", 1)
                want[f"w:{l}:{t}"] = ([(l, t)], None)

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
                    chosen[k] = (lang, hit[0], hit[1], t)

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
                chosen[k] = ("en", hit[0], hit[1], t)

    metas = {}
    for lang in {c[0] for c in chosen.values()}:
        metas[lang] = file_meta(lang, [c[1] for c in chosen.values() if c[0] == lang])
    for k in todo:
        c = chosen.get(k)
        m = c and metas.get(c[0], {}).get(c[1].replace(" ", "_"))
        if c and m:
            out[k] = {"u": c[2]["source"], "w": c[2].get("width"), "h": c[2].get("height"), **m, "v": VER, "s": [c[0], c[3]], "n": c[1]}
        else:
            out[k] = {"_t": int(now), "v": VER}

    add_extras(out)
    got = sum(1 for v in out.values() if v.get("u"))
    Path(a.out).write_text(json.dumps({"img": out}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"placeimg: 対象 {len(want)} / 画像あり {got} / 今回照会 {len(todo)}（採用 {len(chosen)}）")
    misses = [k for k in todo if not out[k].get("u")]
    print("  画像なし:", " ".join(misses[:80]))
    for k in [k for k in todo if out[k].get("u")][:10]:
        print("  ", k, out[k]["u"].rsplit("/", 1)[-1][:60], out[k]["l"])


if __name__ == "__main__":
    main()
