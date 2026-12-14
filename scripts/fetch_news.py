#!/usr/bin/env python3
"""GDELTの最新15分ぶんの「出来事」データ（Events 2.0）を軸に、記事データ（GKG 2.1）から見出しを引いて
出来事の起きた場所ごとにまとめ、site/news.json を書き出す。

使い方:
  python scripts/fetch_news.py --out site/news.json [--previous prev_news.json] [--events ev.csv --gkg gkg.csv]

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
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_trends as ft  # Wikipedia照会とNGワード読み込みを使い回す  # noqa: E402

LASTUPDATE = "http://data.gdeltproject.org/gdeltv2/lastupdate.txt"
MAX_STORIES = 110         # 表示する話題の最大数（ジャンル枠＋全体）
GENRE_QUOTA = 14          # ジャンルごとに確保する件数
PER_COUNTRY = 6           # 1か国あたりの最大数（アメリカの地方ニュースだらけになるのを防ぐ）
MIN_DOMAINS = 2           # 新しい話題として採用する最低の媒体数
DECAY = 0.94              # 1回（約10分）ごとの減衰。半減まで約2時間
DROP_BELOW = 0.8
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

# CAMEOの出来事コード（上2桁）→ 分類
ROOT2CAT = {
    "01": "politics", "02": "politics", "03": "politics", "04": "politics", "05": "politics",
    "06": "politics", "07": "aid", "08": "politics", "09": "politics", "10": "politics",
    "11": "tension", "12": "tension", "13": "tension", "14": "protest", "15": "tension",
    "16": "tension", "17": "tension", "18": "conflict", "19": "conflict", "20": "conflict",
}

# ---------- ジャンル（画面左上のタブ） ----------
# finance 金融・経済 / health 医学・健康 / science 科学・技術 / politics 政治 / ent エンタメ / nature 自然
GENRES = ("finance", "health", "science", "politics", "ent", "nature")
CAT2GENRE = {"economy": "finance", "health": "health", "science": "science", "politics": "politics",
             "tension": "politics", "protest": "politics", "culture": "ent", "disaster": "nature"}
# 記事のテーマ（GKG V1THEMES の接頭辞）から直接ジャンルを拾う。出来事データには出にくい話題（医学・科学・エンタメ・自然）用
GENRE_THEMES = {
    "finance": ("ECON_", "EPU_ECONOMY", "EPU_POLICY_MONETARY", "WB_1104", "WB_318_FINANCIAL", "WB_1920_FINANCIAL", "TAX_FNCACT_INVESTOR", "TAX_FNCACT_BANKER", "TAX_FNCACT_ECONOMIST"),
    "health": ("HEALTH_", "MEDICAL", "TAX_DISEASE", "WB_1406", "WB_621_HEALTH", "MEDICINE", "VACCIN", "TAX_FNCACT_DOCTOR", "TAX_FNCACT_NURSE", "TAX_FNCACT_PATIENT"),
    "science": ("SCIENCE", "SOC_INNOVATION", "WB_133_INFORMATION", "WB_376_INNOVATION", "TECH_", "SPACE", "TAX_FNCACT_SCIENTIST", "TAX_FNCACT_RESEARCHER", "TAX_FNCACT_ASTRONAUT", "TAX_FNCACT_ENGINEER"),
    "ent": ("SPORT", "ARTS", "MEDIA_MSM", "ENTERTAINMENT", "MOVIE", "FILM", "MUSIC", "FESTIVAL", "CELEBRITY", "TOURISM", "TAX_FNCACT_ACTOR", "TAX_FNCACT_ACTRESS", "TAX_FNCACT_SINGER", "TAX_FNCACT_MUSICIAN", "TAX_FNCACT_ARTIST", "TAX_FNCACT_ATHLETE", "TAX_FNCACT_FOOTBALLER", "TAX_FNCACT_COACH"),
    "nature": ("NATURAL_DISASTER", "ENV_", "WB_567_CLIMATE", "WB_1786_ENVIRONMENT", "TAX_WORLDMAMMALS", "TAX_WORLDBIRDS", "TAX_WORLDREPTILES", "TAX_WORLDFISH", "WEATHER", "DROUGHT", "WILDLIFE", "FOREST", "EARTHQUAKE", "VOLCANO"),
}
HARD_THEMES = ("ARMEDCONFLICT", "MILITARY", "KILL", "TERROR", "CRIME", "ARREST", "SHOOTING", "WB_2433", "WB_2432", "INSURGENCY")


def article_genre(themes):
    """記事のテーマから一番強いジャンルを1つ（はっきりしなければ None）"""
    hits = Counter()
    hard = 0
    for th in themes.split(";"):
        if not th:
            continue
        if th.startswith(HARD_THEMES):
            hard += 1
        for g, pre in GENRE_THEMES.items():
            if th.startswith(pre):
                hits[g] += 1
    if not hits:
        return None
    (g, n), *rest = hits.most_common(2) + [(None, 0)]
    second = rest[0][1] if rest else 0
    if n < 2 or n < second * 1.5:
        return None
    if hard >= 3 and g != "nature":      # 事件・紛争が主題の記事はジャンル枠に入れない
        return None
    return g


STOP = set("the a an of to in on for and or at by with from as is are was be after over amid new says say said will its it his her their this that".split())


def http_bytes(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": ft.UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def latest_urls():
    text = http_bytes(LASTUPDATE, 20).decode("utf-8", "replace")
    urls = {}
    for line in text.splitlines():
        parts = line.split()
        if parts and parts[-1].endswith(".export.CSV.zip"):
            urls["events"] = parts[-1]
        elif parts and parts[-1].endswith(".gkg.csv.zip"):
            urls["gkg"] = parts[-1]
    if len(urls) < 2:
        raise RuntimeError("lastupdate.txt の形式が想定と違います")
    return urls


SLOT_URL = "http://data.gdeltproject.org/gdeltv2/{ts}.{kind}"
SLOTS_WANTED = 3          # 直近の15分ファイルを何本まとめて読むか（45分ぶん）


def fetch_recent(n=SLOTS_WANTED, tries=8):
    """直近の15分ごとのファイルを新しい順に読む。欠けている回（404）は飛ばして、その前の回を使う"""
    try:
        u = latest_urls()["events"]
        m = re.search(r"/(\d{14})\.export", u)
        t = datetime.strptime(m.group(1), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    except Exception as e:  # noqa: BLE001
        print(f"[warn] lastupdate.txt を読めないので時刻から推定: {e}", file=sys.stderr)
        t = datetime.now(timezone.utc) - timedelta(minutes=20)
        t = t.replace(minute=t.minute // 15 * 15, second=0, microsecond=0)
    ev, gk, got = [], [], 0
    for i in range(tries):
        if got >= n:
            break
        ts = (t - timedelta(minutes=15 * i)).strftime("%Y%m%d%H%M%S")
        try:
            e = http_bytes(SLOT_URL.format(ts=ts, kind="export.CSV.zip"))
            g = http_bytes(SLOT_URL.format(ts=ts, kind="gkg.csv.zip"))
        except Exception as ex:  # noqa: BLE001
            print(f"[warn] {ts} の回は読めませんでした: {ex}", file=sys.stderr)
            continue
        ev.append(e)
        gk.append(g)
        got += 1
    print(f"gdelt: {got}回分を読み込み（{t:%Y-%m-%d %H:%M}UTC から）")
    if not got:
        raise RuntimeError("GDELTのファイルを1つも読めませんでした")
    return ev, gk


def read_rows(raw, min_cols):
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            raw = z.read(z.namelist()[0])
    text = raw.decode("utf-8", "replace")
    for line in text.splitlines():
        cols = line.split("\t")
        if len(cols) >= min_cols:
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


HEAD_TAGS = re.compile(r"^(?:(?:breaking(?: news)?|update[d]?|watch|video|live(?: updates?)?|exclusive|opinion|analysis|explainer|editorial|photos?|listen|podcast|just in)\s*[:|\-–—]\s*)+", re.I)
TAIL_TAGS = re.compile(r"\s*[\(\[](?:video|photos?|watch|live|updated?|opinion|analysis)[\)\]]\s*$", re.I)


def clean_title(t):
    """見出しを読みやすく：媒体名・「BREAKING:」などの飾り・末尾の「…」を落とし、全部大文字なら普通の書き方に"""
    t = html.unescape(html.unescape(t or "")).replace("\u00a0", " ")
    t = re.sub(r"\s+", " ", t).strip()
    for _ in range(2):
        t = re.sub(r"\s+[|\-–—:]{1,2}\s+[^|\-–—:]{2,40}$", "", t)   # 末尾の「 - BBC News」「 | Reuters」
        t = re.sub(r"^[^|\-–—:]{2,30}\s+[|]\s+", "", t)               # 先頭の「Reuters | 」
    t = HEAD_TAGS.sub("", t)
    t = TAIL_TAGS.sub("", t)
    t = re.sub(r"\s*(?:\.\.\.|…)\s*$", "", t).strip(" -|–—:")
    letters = re.sub(r"[^A-Za-z]", "", t)
    if len(letters) > 12 and letters.upper() == letters:   # 全部大文字の見出し
        t = t.lower()
        t = t[:1].upper() + t[1:]
    return t[:180]


def page_title(extras):
    m = re.search(r"<PAGE_TITLE>(.*?)</PAGE_TITLE>", extras or "", re.S)
    if not m:
        return ""
    return clean_title(m.group(1))


def tokens(t):
    return {w for w in re.findall(r"[a-z0-9]+", t.lower()) if w not in STOP and len(w) > 2}


def build_clusters(event_rows, gkg_rows, ng):
    """出来事（都市レベルで場所が分かるもの）を場所ごとに束ね、記事データから見出しを付ける"""
    groups = defaultdict(list)
    for e in event_rows:
        try:
            if e[25] != "1":                     # IsRootEvent（記事の主題になっている出来事だけ）
                continue
            gtype = int(e[51] or 0)
            if gtype not in (3, 4):              # 都市レベルの場所だけ
                continue
            lat, lon = float(e[56]), float(e[57])
            arts = int(e[33] or 0)
        except (ValueError, IndexError):
            continue
        url = e[60].strip()
        if not url.startswith(("https://", "http://")):
            continue
        groups[e[58] or f"{round(lat, 1)},{round(lon, 1)}"].append({
            "url": url, "root": e[28][:2].zfill(2), "arts": arts, "srcs": int(e[32] or 0),
            "name": e[52].split(",")[0].strip(), "cname": e[52].split(",")[-1].strip(),
            "fips": e[53], "lat": round(lat, 3), "lon": round(lon, 3),
        })
    want = {ev["url"] for evs in groups.values() for ev in evs}
    info = {}
    for c in gkg_rows:
        if c[4] in want:
            t = page_title(c[26])
            if t:
                info[c[4]] = {"title": t, "dom": c[3][:60], "themes": c[7]}
    out = []
    for fid, evs in groups.items():
        titled = [dict(ev, **info[ev["url"]]) for ev in evs if ev["url"] in info]
        titled = [t for t in titled if len(t["title"]) >= 25 and t["title"].count(" ") >= 4]
        doms = {t["dom"] for t in titled}
        if len(doms) < MIN_DOMAINS:
            continue
        toks = [tokens(t["title"]) for t in titled]
        allc = Counter(w for tk in toks for w in tk)
        best = max(range(len(titled)), key=lambda i: sum(allc[w] for w in toks[i]) / (len(toks[i]) ** .5 or 1) + titled[i]["arts"] * .2)
        rep = titled[best]
        # 分類：出来事コードの多数決。災害・経済などは記事のテーマで上書き
        roots = Counter(ROOT2CAT.get(t["root"], "politics") for t in titled)
        cat = roots.most_common(1)[0][0]
        if roots["conflict"] >= max(2, len(titled) * .3):
            cat = "conflict"
        theme_cat = Counter(category(t["themes"]) for t in titled).most_common(1)[0][0]
        if theme_cat == "disaster" or (theme_cat in ("economy", "health", "science") and cat == "politics"):
            cat = theme_cat
        others, seen = [], {rep["title"].lower()}
        for i in sorted(range(len(titled)), key=lambda i: -len(toks[i] & toks[best])):
            t = titled[i]
            if t["title"].lower() in seen or t["dom"] == rep["dom"]:
                continue
            seen.add(t["title"].lower())
            others.append({"t": t["title"], "u": t["url"], "src": t["dom"]})
            if len(others) >= 3:
                break
        weight = len(doms) + sum(t["arts"] for t in titled) * .25
        out.append({
            "k": fid, "t": rep["title"], "u": rep["url"], "src": rep["dom"],
            "cat": cat, "n": round(weight, 1), "d": len(doms), "more": others,
            "place": rep["name"], "cname": rep["cname"], "iso": FIPS2ISO.get(rep["fips"], rep["fips"]),
            "lat": rep["lat"], "lon": rep["lon"], "g": CAT2GENRE.get(cat, ""),
            "ng": bool(ng and ng.search(rep["title"].lower())),
        })
    return out


GENRE2CAT = {"finance": "economy", "health": "health", "science": "science", "ent": "culture", "nature": "disaster", "politics": "politics"}


def build_genre_clusters(gkg_rows, ng):
    """記事データから、医学・科学・エンタメ・自然・金融の話題を直接集める（記事の主な地名ごとに束ねる）"""
    groups = defaultdict(list)
    for c in gkg_rows:
        g = article_genre(c[7])
        if not g:
            continue
        t = page_title(c[26])
        if len(t) < 25 or t.count(" ") < 4:
            continue
        loc = primary_location(c[10])
        if not loc or loc["typ"] not in (1, 2, 3, 4, 5):
            continue
        groups[(g, loc["fid"])].append({"title": t, "url": c[4].strip(), "dom": c[3][:60], "loc": loc})
    out, per_genre = [], Counter()
    cands = []
    for (g, fid), arts in groups.items():
        arts = [a for a in arts if a["url"].startswith(("https://", "http://"))]
        doms = {a["dom"] for a in arts}
        if not arts:
            continue
        cands.append((g, fid, arts, doms))
    # 媒体2つ以上を基本に、少ないジャンルだけ1媒体の話題も拾う
    big = Counter(g for g, _, _, d in cands if len(d) >= 2)
    for g, fid, arts, doms in cands:
        if len(doms) < 2 and big[g] >= 6:
            continue
        toks = [tokens(a["title"]) for a in arts]
        allc = Counter(w for tk in toks for w in tk)
        best = max(range(len(arts)), key=lambda i: sum(allc[w] for w in toks[i]) / (len(toks[i]) ** .5 or 1))
        rep = arts[best]
        loc = rep["loc"]
        others, seen = [], {rep["title"].lower()}
        for i in sorted(range(len(arts)), key=lambda i: -len(toks[i] & toks[best])):
            a = arts[i]
            if a["title"].lower() in seen or a["dom"] == rep["dom"]:
                continue
            seen.add(a["title"].lower())
            others.append({"t": a["title"], "u": a["url"], "src": a["dom"]})
            if len(others) >= 3:
                break
        out.append({
            "k": f"{g}|{fid.replace(':', '#')}", "t": rep["title"], "u": rep["url"], "src": rep["dom"],
            "cat": GENRE2CAT[g], "g": g, "n": round(len(doms) + len(arts) * .25, 1), "d": len(doms), "more": others,
            "place": loc["name"], "cname": loc["cname"], "iso": FIPS2ISO.get(loc["fips"], loc["fips"]),
            "lat": loc["lat"], "lon": loc["lon"],
            "ng": bool(ng and ng.search(rep["title"].lower())),
        })
        per_genre[g] += 1
    print("genre: " + " / ".join(f"{g} {per_genre[g]}" for g in GENRES))
    return out


def merge(prev, fresh, now):
    stories = {}
    for s in prev:
        if ":" in str(s.get("k", "")):
            continue                              # 旧方式（記事の地名で束ねた版）のデータは引き継がない
        s = dict(s)
        s["score"] = s.get("score", 0) * DECAY
        stories[s["k"]] = s
    for f in fresh:
        old = stories.get(f["k"])
        if old:
            keep = {k: old[k] for k in ("first", "p") if k in old}
            if old.get("ja") and old.get("t") == f["t"]:
                keep["ja"] = old["ja"]                     # 見出しが同じなら訳を使い回す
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
    per, out, chosen, by_g = Counter(), [], set(), Counter()
    # 1) ジャンルごとに枠を確保（タブを開いたときにスカスカにならないように）
    for s in alive:
        g = s.get("g") or CAT2GENRE.get(s.get("cat"), "")
        s["g"] = g
        if g in GENRES and by_g[g] < GENRE_QUOTA and per[(g, s["iso"])] < 3:
            by_g[g] += 1
            per[(g, s["iso"])] += 1
            chosen.add(s["k"])
            out.append(s)
    # 2) 残りを報道の多い順に（1か国あたりの上限つき）
    cnt = Counter(s["iso"] for s in out)
    for s in alive:
        if len(out) >= MAX_STORIES:
            break
        if s["k"] in chosen or cnt[s["iso"]] >= PER_COUNTRY:
            continue
        cnt[s["iso"]] += 1
        out.append(s)
    out.sort(key=lambda s: -s["score"])
    for s in out:
        s["score"] = round(s["score"], 2)
    return out


# ---------- 見出しの日本語訳（MyMemory 翻訳API・無料枠） ----------
# 匿名だと1日およそ5,000字、連絡先メール（環境変数 MYMEMORY_EMAIL）を付けると約50,000字まで。
# 1日の使用量を news.json に記録して、枠を越えないように新しい見出しから順に訳す。
MM_URL = "https://api.mymemory.translated.net/get"


def translate_heads(stories, usage, today):
    import os
    import urllib.parse
    email = os.environ.get("MYMEMORY_EMAIL", "").strip()
    budget = 45000 if email else 4500
    if usage.get("day") != today:
        usage.clear()
        usage.update({"day": today, "chars": 0})
    todo = [s for s in stories if not s.get("ja") and s.get("t")]
    todo.sort(key=lambda s: -s.get("score", 0))
    done = 0
    for s in todo:
        text = s["t"]
        if usage["chars"] + len(text) > budget:
            print(f"translate: 本日の上限に近いので残り{len(todo) - done}件は次の日に（{usage['chars']}字使用）")
            break
        q = {"q": text, "langpair": "en|ja"}
        if email:
            q["de"] = email
        try:
            raw = http_bytes(MM_URL + "?" + urllib.parse.urlencode(q), timeout=20)
            d = json.loads(raw.decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            print(f"[translate] {e}", file=sys.stderr)
            break
        usage["chars"] += len(text)
        if d.get("quotaFinished") or str(d.get("responseStatus")) not in ("200",):
            print(f"[translate] 停止: {d.get('responseDetails')}", file=sys.stderr)
            break
        ja = html.unescape(str((d.get("responseData") or {}).get("translatedText") or "")).strip()
        if ja and "MYMEMORY" not in ja.upper() and re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", ja):
            s["ja"] = ja[:200]
            done += 1
        time.sleep(.4)
    print(f"translate: 新規 {done}件（本日 {usage['chars']}字 / 上限 {budget}字）")


def add_place_profiles(stories):
    todo = [s for s in stories if "p" not in s][:WIKI_BUDGET]
    ok = fail = 0
    for s in todo:
        for attempt in range(3):
            try:
                s["p"] = ft.wiki_lookup("XX", s["place"])
                ok += 1
                break
            except Exception as e:  # noqa: BLE001 — 429などは少し待って再試行、だめなら次回
                if attempt == 2:
                    fail += 1
                    print(f"[wiki] {s['place']}: {e}", file=sys.stderr)
                time.sleep(2 * (attempt + 1))
        time.sleep(.3)
    print(f"wiki: 新規照会 {len(todo)}件（成功 {ok} / 失敗 {fail}）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--previous")
    ap.add_argument("--events", help="テスト用: ローカルのEventsファイル")
    ap.add_argument("--gkg", help="テスト用: ローカルのGKGファイル（.csv か .zip）")
    ap.add_argument("--no-wiki", action="store_true")
    ap.add_argument("--no-translate", action="store_true")
    a = ap.parse_args()

    prev, usage = [], {}
    if a.previous and Path(a.previous).exists():
        try:
            pj = json.loads(Path(a.previous).read_text(encoding="utf-8"))
            prev, usage = pj.get("stories", []), dict(pj.get("tr") or {})
        except (ValueError, OSError):
            prev = []
    for s in prev:                                      # 前回分の見出しも新しい整え方で
        if s.get("t"):
            ct = clean_title(s["t"])
            if ct != s["t"]:
                s["t"] = ct
                s.pop("ja", None)

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    fresh = []
    try:
        if a.events and a.gkg:
            evs, gks = [Path(a.events).read_bytes()], [Path(a.gkg).read_bytes()]
        else:
            evs, gks = fetch_recent()
        ng = ft.load_ng()
        gkg_rows = [r for raw in gks for r in read_rows(raw, 27)]
        ev_rows = [r for raw in evs for r in read_rows(raw, 61)]
        fresh = build_clusters(ev_rows, gkg_rows, ng)
        print(f"events: 話題候補 {len(fresh)}件")
        try:
            fresh += build_genre_clusters(gkg_rows, ng)
        except Exception as e:  # noqa: BLE001
            print(f"[warn] ジャンル別の収集に失敗: {e}", file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        print(f"[warn] GDELTの取得に失敗: {e}（前回分だけで更新）", file=sys.stderr)

    stories = merge(prev, fresh, now)
    if not stories:
        # 空でもファイルは出す（出さないと次の回が「前回分」を読めず、受信できない状態が続くため）
        print("[warn] 話題がありません（空のまま出力）", file=sys.stderr)
    if not a.no_wiki:
        add_place_profiles(stories)
    if not a.no_translate:
        try:
            translate_heads(stories, usage, now[:10])
        except Exception as e:  # noqa: BLE001
            print(f"[translate] {e}", file=sys.stderr)
    data = {"updated": now, "source": "The GDELT Project", "tr": usage, "stories": stories}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"ok: {len(stories)}件 → {a.out}")


if __name__ == "__main__":
    main()
