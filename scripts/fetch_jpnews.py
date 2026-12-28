#!/usr/bin/env python3
"""国内ニュース版の見出し（site/japan/jpnews.json）を Google ニュース日本語版の RSS から作る。

都市ごとに「地域ニュース」の欄と「都市名 when:1d」の検索を読み、報道機関の記事を優先して選ぶ。
宣伝（プレスリリース配信、セミナー案内、お店の紹介など）は後ろに回し、足りないときだけ使う。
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


# ---------------- 宣伝を減らし、報道を優先する ----------------
PRESS = re.compile("新聞|放送|テレビ|日報|新報|タイムス|タイムズ|毎日|朝日|読売|産経|日経|共同通信|時事|NHK|NNN|JNN|FNN|ANN|TBS|MBS|ABC|HBC|STV|UHB|HTB|TVh|"
                   "KHB|TBC|OX|ミヤテレ|CBC|メ[〜~ー]テレ|nagoyatv|中京|東海|カンテレ|KBS|サンテレビ|RCC|HOME広島|TSS|RKB|FBS|KBC|TNC|RBC|QAB|OTV|カナロコ|神奈川|弁護士ドットコム|ロイター|Bloomberg|nnn\\.co", re.I)
LOCAL_BIZ = re.compile("(?<!日本)経済新聞")          # みんなの経済新聞系：地域の話題と開店情報が半々なので加点しない
PR_SRC = re.compile("PR ?TIMES|アットプレス|@ ?Press|ValuePress|ドリームニュース|共同通信PR|プレスリリース|商工会議所|公明党|自民党|自由民主党|立憲|共産党|維新の会|"
                    "不動産|SUUMO|HOME'S|求人|Indeed|じゃらん|るるぶ|Walker|ウォーカー|女子旅|SASARU|domingo|食べログ|ホットペッパー|ぐるなび|ファッションプレス|アソビュー|イープラス|ぴあ|Peatix|note", re.I)
PR_WORD = re.compile("セミナー|ウェビナー|キャンペーン|プレゼント|クーポン|割引|セール|福袋|お得|おすすめ|オススメ|厳選|[0-9０-９]+選|ランキング|新発売|発売開始|販売開始|先行予約|予約受付|受付中|受付開始|申込|"
                     "参加者募集|出展|初出店|新店|ポップアップ|POP ?UP|コラボ|限定メニュー|食べ放題|スイーツ|グルメ|ギフト|手土産|ビュッフェ|アフタヌーンティー|求人|採用情報|資料請求|モニター|無料体験|お知らせ|のご案内|ごあいさつ|オープン|ランチ|カフェ|専門店|レジデンス|メニュー", re.I)
PR_HEAD = re.compile(r"^\W*(プレスリリース|PR|ＰＲ|広告|AD|提供)\W|PR TIMES|（PR）|\[PR\]", re.I)      # 新聞社のサイトに載る配信記事もこれで分かる
SHOWBIZ = re.compile("2ショット|２ショット|共演|アイドル|写真集|ドラマ|主演|女優|俳優|ファンミ|トリビュート|アルバム|推し|熱愛|インスタ")
PREF = {"sapporo": "北海道|石狩|道内", "sendai": "宮城", "tokyo": "都内|都知事|都議|23区|２３区", "yokohama": "神奈川|みなとみらい", "nagoya": "愛知", "kyoto": "府内|府知事|府警",
        "osaka": "府内|府知事|府警|梅田|難波|なんば|中之島", "kobe": "兵庫|三宮", "hiroshima": "県内|県警", "fukuoka": "博多|天神|県警", "naha": "沖縄|県内"}


def pr_level(x):
    """宣伝らしさ。0=なし 1=すこし 2以上=宣伝とみなす"""
    return 4 * bool(PR_HEAD.search(x["t"])) + 2 * bool(PR_SRC.search(x["src"])) + min(2, len(set(PR_WORD.findall(x["t"]))))


def score(x, i, now, near):
    press = bool(PRESS.search(x["src"])) and not LOCAL_BIZ.search(x["src"])
    s = -.35 * i + 3 * press - 2.5 * pr_level(x) + min(2, .7 * len(x["rel"]))
    if x["pub"]:
        s -= min(3, max(0, (now - x["pub"]).total_seconds() / 3600 - 12) / 8)      # 半日を過ぎたら少しずつ下げる
    s += 2 * bool(near.search(x["t"]))                       # その街の話かどうか
    s -= 1.8 * bool(SHOWBIZ.search(x["t"])) + 3 * (len(re.sub(r"\W+", "", x["t"])) < 13) + 1 * x["t"].startswith("【写真")   # 芸能・見出しになっていない題
    if INC.search(x["t"]):
        s += .5
    return s


def grams(t):
    t = re.sub(r"\W+", "", t); return {t[i:i + 2] for i in range(len(t) - 1)}


def similar(a, b, city):
    a, b = grams(a.replace(city, "")), grams(b.replace(city, ""))
    return len(a & b) / (min(len(a), len(b)) or 1) > .34


def select(items, used, city, now, pref=""):
    """点の高い順に、似た話題と同じ媒体への偏りを避けて選ぶ。宣伝は記事が3本に足りないときだけ使う"""
    pool, seen, near = [], set(), re.compile(city + ("|" + pref if pref else ""))
    for i, x in enumerate(items):
        k = key(x["t"])
        if k in used or k in seen or len(k) < 9:       # 「名古屋・西区」のような中身のない題は使わない
            continue
        seen.add(k); pool.append([score(x, i, now, near), x])
    got = []
    while pool and len(got) < KEEP:
        def adj(p):
            return p[0] - 1.5 * sum(g["src"] == p[1]["src"] for g in got)
        pool.sort(key=adj, reverse=True)
        x = pool.pop(0)[1]
        if any(similar(x["t"], g["t"], city) for g in got):
            continue
        if pr_level(x) >= 2 and (len(got) >= 3 or any(pr_level(p[1]) < 2 and not any(similar(p[1]["t"], g["t"], city) for g in got) for p in pool)):
            continue
        got.append(x)
    return got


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
        items = []
        hl = urllib.parse.urlencode(gn.HL)
        for url in (GEO.format(q=urllib.parse.quote(c["ja"] + ("都" if c["id"] == "tokyo" else "市"))) + hl,
                    gn.SEARCH + urllib.parse.urlencode({"q": f"{c['q']} when:1d", **gn.HL})):
            try:
                items += read(url, now)[:30]
            except Exception as e:  # noqa: BLE001
                print(f"[warn] {c['ja']}: {e}", file=sys.stderr)
            time.sleep(.5)
        got = []
        for x in select(items, used, c["ja"], now, PREF.get(c["id"], "")):
            used.add(key(x["t"]))       # 全国ニュースが複数の都市に出たら、先の都市だけに載せる
            got.append({"t": x["t"], "u": x["u"], "src": x["src"], "first": x["pub"].strftime("%Y-%m-%dT%H:%M:%SZ") if x["pub"] else None,
                        **({"inc": True} if INC.search(x["t"]) or (ng and ng.search(x["t"].lower())) else {})})
        out[c["id"]] = got or prev.get(c["id"], [])
        print(f"jpnews: {c['ja']} 候補{len(items)} → {len(got)}件（宣伝らしい候補 {sum(pr_level(x) >= 2 for x in items)}）")
        for g in out[c["id"]][:3]:
            print("   ", g["t"][:48], "/", g["src"])
    if not any(out.values()):
        sys.exit("見出しを1件も取れませんでした（前回の公開データを残すため書き出しません）")
    Path(a.out).write_text(json.dumps({"updated": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "source": "Google ニュース", "cities": out}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
