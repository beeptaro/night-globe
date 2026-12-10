#!/usr/bin/env python3
"""GDELT（GKG 2.1）の最新15分ぶんの記事を取り込み、場所ごとにまとめて site/news.json を書き出す。

使い方:
  python scripts/fetch_news.py --out site/news.json [--previous prev_news.json] [--gkg local.gkg.csv]

前回分（--previous）と合わせて、話題を数時間かけて減衰させながら持ち越す。
データ出典: The GDELT Project (https://www.gdeltproject.org/)
"""
import argparse
import csv
import html
import io
import json
import math
import re
import sys
import time
import urllib.request
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_trends as ft  # Wikipedia照会とNGワード読み込みを使い回す  # noqa: E402

LASTUPDATE = "http://data.gdeltproject.org/gdeltv2/lastupdate.txt"
MAX_STORIES = 48          # 表示する話題の最大数
PER_COUNTRY = 4           # 1か国あたりの最大数（アメリカの地方ニュースだらけになるのを防ぐ）
MIN_DOMAINS = 3           # 新しい話題として採用する最低の媒体数
DECAY = 0.94              # 1回（約10分）ごとの減衰。半減まで約2時間
DROP_BELOW = 1.2
KEEP_HOURS = 18
WIKI_BUDGET = 40

csv.field_size_limit(10_000_000)

# GDELTの国コード(FIPS 10-4) → ISO 3166-1 alpha-2。同じものは省略
FIPS2ISO = {
    "JA": "JP", "CH": "CN", "UP": "UA", "IS": "IL", "GM": "DE", "UK": "GB", "RS": "RU", "KS": "KR", "KN": "KP",
    "SP": "ES", "SW": "SE", "SZ": "CH", "AU": "AT", "AS": "AU", "PO": "PT", "EI": "IE", "EZ": "CZ", "LO": "SK",
    "BU": "BG", "TU": "TR", "LE": "LB", "IZ": "IQ", "MU": "OM", "YM": "YE", "KU": "KW", "BA": "BH", "TS": "TN",
    "AG": "DZ", "MO": "MA", "SU": "SD", "OD": "SS", "CG": "CD", "CF": "CG", "NI": "NG", "IV": "CI", "SG": "SN",
    "NG": "NE", "UV": "BF", "CD": "TD", "SF": "ZA", "ZI": "ZW", "ZA": "ZM", "WA": "NA", "BC": "BW", "MA": "MG",
    "BG": "BD", "CE": "LK", "BM": "MM", "VM": "VN", "CB": "KH", "SN": "SG", "RP": "PH", "MG": "MN", "TX": "TM",
    "TI": "TJ", "AJ": "AZ", "GG": "GE", "BO": "BY", "LH": "LT", "LG": "LV", "EN": "EE", "DA": "DK", "IC": "IS",
    "MJ": "ME", "RI": "RS", "BK": "BA", "KV": "XK", "CI": "CL", "BL": "BO", "PA": "PY", "CS": "CR", "PM": "PA",
    "NU": "NI", "HO": "HN", "ES": "SV", "HA": "HT", "DR": "DO", "BF": "BS", "TD": "TT", "PP": "PG", "WE": "PS",
    "GZ": "PS", "RM": "MH", "NS": "SR", "GV": "GN", "PU": "GW", "EK": "GQ", "TO": "TG", "BN": "BJ", "LI": "LR",
    "BY": "BI", "CN": "KM", "MP": "MU", "SE": "SC", "DJ": "DJ", "ER": "ER", "LT": "LS", "WZ": "SZ", "AC": "AG",
    "AA": "AW", "BH": "BZ", "BD": "BM", "CJ": "KY", "GJ": "GD", "SC": "KN", "ST": "LC", "VC": "VC", "VI": "VG",
    "NH": "VU", "BP": "SB", "TN": "TO", "KR": "KI", "TV": "TV", "WS": "WS", "MV": "MV", "BX": "BN", "TT": "TL",
    "RQ": "PR", "GQ": "GU", "CQ": "MP", "AQ": "AS", "UC": "CW", "NT": "SX", "VT": "VA", "MN": "MC", "LS": "LI",
    "AN": "AD", "SM": "SM", "KZ": "KZ", "KG": "KG", "UZ": "UZ", "AF": "AF", "PK": "PK", "IN": "IN", "NP": "NP",
    "BT": "BT", "IR": "IR", "SY": "SY", "JO": "JO", "SA": "SA", "AE": "AE", "QA": "QA", "EG": "EG", "LY": "LY",
}

# テーマ（GKG V1THEMES の接頭辞）→ 分類。sens=True は静かな表示にする
CATS = [
    ("conflict", "紛争・安全保障", True, ("ARMEDCONFLICT", "MILITARY", "KILL", "TERROR", "WB_2433", "WB_2432", "SEIGE", "BLOCKADE", "REBELS", "INSURGENCY", "CEASEFIRE", "PEACEKEEPING", "WMD", "SUICIDE_ATTACK")),
    ("disaster", "災害", True, ("NATURAL_DISASTER", "DISASTER", "MANMADE_DISASTER", "EVACUATION", "ENV_CLIMATECHANGE")),
    ("crime", "事件・司法", True, ("CRIME", "ARREST", "KIDNAP", "TRIAL", "POLICE", "SEXUAL_ASSAULT", "ASSASSINATION", "SHOOTING")),
    ("politics", "政治・外交", False, ("ELECTION", "LEADER", "LEGISLATION", "GOV_", "DEMOCRACY", "DIPLOMACY", "SANCTIONS", "NEGOTIATIONS", "PROTEST", "TAX_POLITICAL_PARTY")),
    ("economy", "経済", False, ("ECON_", "WB_1104", "TAX_ECON", "EPU_", "TRADE", "INFLATION", "UNEMPLOYMENT")),
    ("health", "保健・医療", False, ("HEALTH", "MEDICAL", "TAX_DISEASE", "WB_1406", "MEDICINE")),
    ("science", "科学・技術", False, ("SCIENCE", "TECH", "SOC_INNOVATION", "CYBER", "SPACE", "WB_133_INFORMATION")),
    ("culture", "文化・社会", False, ("TAX_ETHNICITY", "EDUCATION", "RELIGION", "SPORT", "MEDIA_", "ARTS")),
]

STOP = set("the a an of to in on for and or at by with from as is are was be after over amid new says say said will its it his her their this that".split())


def http_bytes(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": ft.UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def latest_gkg_url():
    text = http_bytes(LASTUPDATE, 20).decode("utf-8", "replace")
    for line in text.splitlines():
        parts = line.split()
        if parts and parts[-1].endswith(".gkg.csv.zip"):
            return parts[-1]
    raise RuntimeError("gkg url not found")


def read_rows(raw):
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            raw = z.read(z.namelist()[0])
    text = raw.decode("utf-8", "replace")
    for line in text.splitlines():
        cols = line.split("\t")
        if len(cols) >= 27:
            yield cols


def primary_location(enhanced):
    """V2ENHANCEDLOCATIONS から、記事の最初の方に出てくる一番具体的な地名を選ぶ"""
    best = None
    for block in enhanced.split(";"):
        f = block.split("#")
        if len(f) < 9:
            continue
        try:
            typ, lat, lon, off = int(f[0]), float(f[5]), float(f[6]), int(f[8] or 10**9)
        except ValueError:
            continue
        if lat == 0 and lon == 0:
            continue
        rank = {3: 0, 4: 0, 2: 1, 5: 1, 1: 2}.get(typ, 3)
        if off > 2500 and rank < 2:
            rank += 1          # 本文の後半にしか出ない都市は少し優先度を下げる
        key = (rank, off)
        if best is None or key < best[0]:
            name = f[1].split(",")[0].strip()
            country_name = f[1].split(",")[-1].strip()
            fid = f[7] or f"{round(lat, 1)},{round(lon, 1)}"
            best = (key, {"name": name, "full": f[1], "cname": country_name, "fips": f[2],
                          "lat": round(lat, 3), "lon": round(lon, 3), "fid": f"{typ}:{fid}", "typ": typ})
    return best[1] if best else None


def category(themes):
    hits = Counter()
    for th in themes.split(";"):
        for cid, _, _, prefixes in CATS:
            if th.startswith(prefixes):
                hits[cid] += 1
    if not hits:
        return "other"
    # 安全保障・災害は少しでも強く出ていれば優先
    for cid in ("conflict", "disaster"):
        if hits[cid] >= 2:
            return cid
    return hits.most_common(1)[0][0]


def page_title(extras):
    m = re.search(r"<PAGE_TITLE>(.*?)</PAGE_TITLE>", extras or "", re.S)
    if not m:
        return ""
    t = html.unescape(m.group(1)).strip()
    t = re.sub(r"\s+[|\-–—]\s+[^|\-–—]{2,40}$", "", t)   # 「 - BBC News」などの媒体名を削る
    return re.sub(r"\s+", " ", t)[:180]


def tokens(t):
    return {w for w in re.findall(r"[a-z0-9]+", t.lower()) if w not in STOP and len(w) > 2}


def build_clusters(rows, ng):
    groups = defaultdict(list)
    for c in rows:
        title = page_title(c[26])
        if len(title) < 25 or title.count(" ") < 4:
            continue
        url = c[4]
        if not url.startswith(("https://", "http://")):
            continue
        loc = primary_location(c[10])
        if not loc:
            continue
        groups[loc["fid"]].append({
            "title": title, "url": url, "dom": c[3][:60], "themes": c[7], "loc": loc,
            "tone": float((c[15].split(",") or ["0"])[0] or 0),
        })
    out = []
    for fid, arts in groups.items():
        doms = {a["dom"] for a in arts}
        if len(doms) < MIN_DOMAINS:
            continue
        # 代表見出し：ほかの見出しと単語が最も重なるもの
        toks = [tokens(a["title"]) for a in arts]
        allc = Counter(w for t in toks for w in t)
        best = max(range(len(arts)), key=lambda i: sum(allc[w] for w in toks[i]) / (len(toks[i]) ** .5 or 1))
        rep = arts[best]
        cats = Counter(category(a["themes"]) for a in arts)
        cat = cats.most_common(1)[0][0]
        if cats["conflict"] >= max(2, len(arts) * .25):
            cat = "conflict"
        others, seen = [], {rep["title"].lower()}
        for a in sorted(arts, key=lambda a: -len(tokens(a["title"]) & toks[best])):
            if a["title"].lower() in seen or a["dom"] == rep["dom"]:
                continue
            seen.add(a["title"].lower())
            others.append({"t": a["title"], "u": a["url"], "src": a["dom"]})
            if len(others) >= 3:
                break
        loc = rep["loc"]
        out.append({
            "k": fid, "t": rep["title"], "u": rep["url"], "src": rep["dom"],
            "cat": cat, "n": len(arts), "d": len(doms), "more": others,
            "place": loc["name"], "cname": loc["cname"], "iso": FIPS2ISO.get(loc["fips"], loc["fips"]),
            "lat": loc["lat"], "lon": loc["lon"], "typ": loc["typ"],
            "ng": bool(ng and ng.search(rep["title"].lower())),
        })
    return out


def merge(prev, fresh, now):
    stories = {}
    for s in prev:
        s = dict(s)
        s["score"] = s.get("score", 0) * DECAY
        stories[s["k"]] = s
    for f in fresh:
        old = stories.get(f["k"])
        if old:
            keep = {k: old[k] for k in ("first", "p") if k in old}
            sc = old["score"] + f["n"]
            f.update(keep)
            f["score"] = sc
            f["d"] = max(f["d"], old.get("d", 0))
        else:
            f["first"] = now
            f["score"] = float(f["n"])
        f["last"] = now
        stories[f["k"]] = f
    cutoff = time.time() - KEEP_HOURS * 3600
    alive = [s for s in stories.values()
             if s["score"] >= DROP_BELOW and datetime.fromisoformat(s["last"].replace("Z", "+00:00")).timestamp() > cutoff]
    alive.sort(key=lambda s: -s["score"])
    per, out = Counter(), []
    for s in alive:
        if per[s["iso"]] >= PER_COUNTRY:
            continue
        per[s["iso"]] += 1
        out.append(s)
        if len(out) >= MAX_STORIES:
            break
    for s in out:
        s["score"] = round(s["score"], 2)
    return out


def add_place_profiles(stories):
    todo = [s for s in stories if "p" not in s][:WIKI_BUDGET]
    for s in todo:
        try:
            s["p"] = ft.wiki_lookup("XX", s["place"])
        except Exception as e:  # noqa: BLE001
            print(f"[wiki] {s['place']}: {e}", file=sys.stderr)
    print(f"wiki: 新規照会 {len(todo)}件")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--previous")
    ap.add_argument("--gkg", help="テスト用: ローカルのGKGファイル（.csv か .zip）")
    ap.add_argument("--no-wiki", action="store_true")
    a = ap.parse_args()

    prev = []
    if a.previous and Path(a.previous).exists():
        try:
            prev = json.loads(Path(a.previous).read_text(encoding="utf-8")).get("stories", [])
        except (ValueError, OSError):
            prev = []

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    fresh = []
    try:
        raw = Path(a.gkg).read_bytes() if a.gkg else http_bytes(latest_gkg_url())
        fresh = build_clusters(read_rows(raw), ft.load_ng())
        print(f"gkg: 話題候補 {len(fresh)}件")
    except Exception as e:  # noqa: BLE001
        print(f"[warn] GDELTの取得に失敗: {e}（前回分だけで更新）", file=sys.stderr)

    stories = merge(prev, fresh, now)
    if not stories:
        print("[error] 話題がありません", file=sys.stderr)
        sys.exit(1)
    if not a.no_wiki:
        add_place_profiles(stories)
    data = {"updated": now, "source": "The GDELT Project", "stories": stories}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"ok: {len(stories)}件 → {a.out}")


if __name__ == "__main__":
    main()
