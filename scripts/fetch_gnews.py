#!/usr/bin/env python3
"""国際ニュース版のデータ（site/news.json）を Google ニュース日本語版の RSS から作る。

- ジャンルごとの RSS（国際・ビジネス・科学・健康・エンタメ＋自然は検索）を読み、
  Google 側の並び順（重要度順・同じ話題はまとめ済み）のまま上位を使う。
- 地図の場所は見出しに出てくる国名・都市名から決める（日本語の略称「米」「露」なども見る）。
  場所が分からない見出しは一覧とティッカーだけに出す（地図には置かない）。
- 見出しは最初から日本語なので翻訳は不要。

データ出典: Google ニュース（各見出しの著作権は各報道機関に帰属。見出しと元記事へのリンクのみ表示）
"""
import argparse
import hashlib
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import fetch_trends as ft  # noqa: E402

HL = {"hl": "ja", "gl": "JP", "ceid": "JP:ja"}
TOPIC = "https://news.google.com/rss/headlines/section/topic/{t}?"
SEARCH = "https://news.google.com/rss/search?"
TOP = "https://news.google.com/rss?"

# ジャンル → 取得元（複数あれば順に足す）
FEEDS = {
    "all": [("top", None)],
    # 国際：WORLD の一覧に、地域ごとの検索を足して世界中に散らばるように（日本の報道は欧米・東アジアに偏りがち）
    "politics": [("topic", "WORLD", 24), ("search", "欧州 when:1d", 5), ("search", "中東 when:1d", 5), ("search", "アフリカ when:1d", 5),
                 ("search", "中南米 OR ブラジル OR メキシコ OR アルゼンチン when:1d", 5), ("search", "東南アジア when:1d", 5),
                 ("search", "インド OR パキスタン OR バングラデシュ when:1d", 4), ("search", "オーストラリア OR ニュージーランド OR 太平洋 when:1d", 4),
                 ("search", "ロシア OR 中央アジア OR コーカサス when:1d", 4), ("search", "カナダ OR 北欧 when:1d", 3)],
    "finance": [("topic", "BUSINESS")],
    "science": [("topic", "SCIENCE"), ("topic", "TECHNOLOGY")],
    "health": [("topic", "HEALTH")],
    "ent": [("topic", "ENTERTAINMENT")],
    "nature": [("search", "(地震 OR 津波 OR 台風 OR 豪雨 OR 洪水 OR 噴火 OR 山火事 OR 大雪 OR 竜巻 OR 干ばつ OR 猛暑 OR 寒波 OR 気候変動 OR サイクロン OR ハリケーン) when:2d")],
}
CAT = {"all": "other", "politics": "politics", "finance": "economy", "science": "science", "health": "health", "ent": "culture", "nature": "disaster"}
PER_GENRE = 30          # 1ジャンルで保存する件数（国際は地域の検索を足すので多め）
PER_GENRE_MAX = {"politics": 60}
TOP_EXTRA = 5           # 「主要」タブに各ジャンルの上位から足す件数（地図が寂しくならないように）
MAX_AGE_H = 36

# ---------------- 地名辞書 ----------------
C = json.loads((Path(__file__).parent / "ja_countries.json").read_text(encoding="utf-8"))
# 代表地点を首都に寄せる（zone.tab の最初の都市が首都でない国）
CAPITAL = {
    "US": (38.9, -77.04), "RU": (55.75, 37.62), "CN": (39.9, 116.4), "AU": (-35.28, 149.13), "CA": (45.42, -75.7),
    "BR": (-15.79, -47.88), "IN": (28.61, 77.21), "KZ": (51.17, 71.43), "TR": (39.93, 32.86), "IL": (31.78, 35.22),
    "UA": (50.45, 30.52), "DE": (52.52, 13.4), "ES": (40.42, -3.7), "PT": (38.72, -9.14), "NZ": (-41.29, 174.78),
    "AR": (-34.6, -58.38), "CL": (-33.45, -70.67), "EC": (-0.18, -78.47), "ID": (-6.2, 106.85), "MY": (3.14, 101.69),
    "MX": (19.43, -99.13), "CD": (-4.32, 15.31), "MN": (47.92, 106.92), "UZ": (41.3, 69.24), "PG": (-9.44, 147.18),
    "FM": (6.92, 158.16), "KI": (1.33, 172.98), "MH": (7.09, 171.38), "PF": (-17.53, -149.57), "GL": (64.18, -51.72),
    "DK": (55.68, 12.57), "NO": (59.91, 10.75), "FR": (48.86, 2.35), "NL": (52.37, 4.9), "GB": (51.51, -0.13),
    "PS": (31.5, 34.47), "VN": (21.03, 105.85), "CY": (35.17, 33.36), "MD": (47.01, 28.86), "YE": (15.37, 44.19),
}
ALIASES = {  # 国名の別の言い方・略称（見出しでよく使うもの）
    "US": ["米国", "アメリカ", "米大統領", "米政府", "米政権", "米軍", "米議会", "米国務", "米財務", "米中", "米ロ", "米露", "米韓", "米朝", "米欧", "米英", "米株", "米経済", "米雇用", "米関税", "米FRB", "米連邦", "米司法", "米紙", "米メディア", "日米", "対米", "トランプ大統領", "ホワイトハウス", "米下院", "米上院", "米最高裁", "米企業", "米IT", "米テック"],
    "CN": ["中国", "中ロ", "中露", "日中", "中台", "中印", "習近平", "中国軍", "対中"],
    "RU": ["ロシア", "露軍", "ロ軍", "露大統領", "プーチン", "クレムリン", "日ロ", "ロ朝"],
    "KR": ["韓国", "日韓", "韓国軍", "尹", "李在明"],
    "KP": ["北朝鮮", "金正恩", "朝鮮中央"],
    "GB": ["英国", "イギリス", "英首相", "英政府", "英紙", "日英", "英議会", "英BBC"],
    "FR": ["フランス", "仏大統領", "仏政府", "日仏", "マクロン"],
    "DE": ["ドイツ", "独首相", "独政府", "日独"],
    "IT": ["イタリア", "伊首相"],
    "AU": ["オーストラリア", "豪州", "豪首相", "豪政府"],
    "IN": ["インド", "印首相", "モディ"],
    "TW": ["台湾", "頼清徳", "台湾海峡"],
    "UA": ["ウクライナ", "ゼレンスキー"],
    "PS": ["ガザ", "パレスチナ", "ハマス", "ヨルダン川西岸"],
    "IL": ["イスラエル", "ネタニヤフ"],
    "IR": ["イラン"], "SY": ["シリア"], "LB": ["レバノン", "ヒズボラ"], "YE": ["イエメン", "フーシ"],
    "VA": ["バチカン", "ローマ教皇", "ローマ法王"],
    "BE": ["ベルギー", "EU", "欧州連合", "欧州委員会", "NATO", "北大西洋条約機構"],
    "CH": ["スイス", "ダボス", "WHO", "世界保健機関"],
    "NL": ["オランダ", "国際刑事裁判所", "ICC"],
    "AE": ["アラブ首長国連邦", "UAE", "ドバイ", "アブダビ"],
    "SA": ["サウジアラビア", "サウジ"],
    "VE": ["ベネズエラ"], "MM": ["ミャンマー"], "AF": ["アフガニスタン", "タリバン"],
    "PH": ["フィリピン"], "VN": ["ベトナム"], "TH": ["タイ王国", "タイ政府", "タイ首相", "バンコク"],
    "NZ": ["ニュージーランド"], "ZA": ["南アフリカ", "南ア"], "CD": ["コンゴ民主共和国", "コンゴ"],
    "SS": ["南スーダン"], "SD": ["スーダン"], "HK": ["香港"], "MO": ["マカオ"],
}
# 主な都市（地図上の点を国の代表地点より細かくするため）。日本国内は「国内ニュース」用
CITIES = [
    ("US", "ワシントン", 38.9, -77.04), ("US", "ニューヨーク", 40.71, -74.0), ("US", "ロサンゼルス", 34.05, -118.24),
    ("US", "シリコンバレー", 37.39, -122.08), ("US", "サンフランシスコ", 37.77, -122.42), ("US", "シカゴ", 41.88, -87.63),
    ("US", "ラスベガス", 36.17, -115.14), ("US", "ハワイ", 21.31, -157.86), ("US", "カリフォルニア", 36.78, -119.42),
    ("US", "テキサス", 31.0, -99.9), ("US", "フロリダ", 27.99, -81.76), ("US", "ハリウッド", 34.09, -118.33),
    ("GB", "ロンドン", 51.51, -0.13), ("FR", "パリ", 48.86, 2.35), ("DE", "ベルリン", 52.52, 13.4),
    ("RU", "モスクワ", 55.75, 37.62), ("CN", "北京", 39.9, 116.4), ("CN", "上海", 31.23, 121.47),
    ("TW", "台北", 25.03, 121.57), ("KR", "ソウル", 37.57, 126.98), ("KR", "釜山", 35.18, 129.08), ("KP", "平壌", 39.02, 125.75),
    ("UA", "キーウ", 50.45, 30.52), ("UA", "キエフ", 50.45, 30.52), ("UA", "ハルキウ", 49.99, 36.23), ("UA", "オデーサ", 46.48, 30.72),
    ("IL", "エルサレム", 31.78, 35.22), ("PS", "ガザ", 31.5, 34.47), ("PS", "ヨルダン川西岸", 31.95, 35.2), ("IL", "テルアビブ", 32.09, 34.78), ("IR", "テヘラン", 35.69, 51.39),
    ("TH", "バンコク", 13.76, 100.5), ("SG", "シンガポール", 1.29, 103.85), ("ID", "ジャカルタ", -6.2, 106.85),
    ("ID", "バリ", -8.4, 115.19), ("PH", "マニラ", 14.6, 120.98), ("VN", "ハノイ", 21.03, 105.85),
    ("IN", "ニューデリー", 28.61, 77.21), ("IN", "ムンバイ", 19.08, 72.88), ("AU", "シドニー", -33.87, 151.21),
    ("BE", "ブリュッセル", 50.85, 4.35), ("CH", "ジュネーブ", 46.2, 6.14), ("IT", "ローマ", 41.9, 12.5),
    ("IT", "ミラノ", 45.46, 9.19), ("ES", "マドリード", 40.42, -3.7), ("ES", "バルセロナ", 41.39, 2.17),
    ("EG", "カイロ", 30.04, 31.24), ("TR", "イスタンブール", 41.01, 28.98), ("BR", "リオデジャネイロ", -22.91, -43.17),
    ("BR", "サンパウロ", -23.55, -46.63), ("MX", "メキシコ市", 19.43, -99.13), ("CA", "トロント", 43.65, -79.38),
    ("CA", "バンクーバー", 49.28, -123.12), ("QA", "ドーハ", 25.29, 51.53), ("KE", "ナイロビ", -1.29, 36.82),
    ("JP", "東京", 35.68, 139.76), ("JP", "大阪", 34.69, 135.5), ("JP", "名古屋", 35.18, 136.91), ("JP", "札幌", 43.06, 141.35),
    ("JP", "北海道", 43.06, 141.35), ("JP", "福岡", 33.59, 130.4), ("JP", "京都", 35.01, 135.77), ("JP", "神戸", 34.69, 135.2),
    ("JP", "横浜", 35.44, 139.64), ("JP", "沖縄", 26.21, 127.68), ("JP", "那覇", 26.21, 127.68), ("JP", "広島", 34.39, 132.46),
    ("JP", "仙台", 38.27, 140.87), ("JP", "宮城", 38.27, 140.87), ("JP", "能登", 37.3, 136.9), ("JP", "石川", 36.59, 136.63),
    ("JP", "新潟", 37.9, 139.02), ("JP", "長野", 36.65, 138.18), ("JP", "静岡", 34.98, 138.38), ("JP", "千葉", 35.6, 140.12),
    ("JP", "埼玉", 35.86, 139.65), ("JP", "神奈川", 35.44, 139.64), ("JP", "鹿児島", 31.6, 130.56), ("JP", "熊本", 32.8, 130.71),
    ("JP", "青森", 40.82, 140.74), ("JP", "岩手", 39.7, 141.15), ("JP", "福島", 37.75, 140.47), ("JP", "長崎", 32.75, 129.88),
    ("JP", "奈良", 34.69, 135.8), ("JP", "愛知", 35.18, 136.91), ("JP", "兵庫", 34.69, 135.2), ("JP", "釧路", 42.98, 144.38),
    ("SE", "ストックホルム", 59.33, 18.07), ("NO", "オスロ", 59.91, 10.75), ("FI", "ヘルシンキ", 60.17, 24.94),
    ("AT", "ウィーン", 48.21, 16.37), ("PL", "ワルシャワ", 52.23, 21.01), ("GR", "アテネ", 37.98, 23.73),
    ("HU", "ブダペスト", 47.5, 19.04), ("CZ", "プラハ", 50.08, 14.44), ("NL", "ハーグ", 52.08, 4.3),
    ("NL", "アムステルダム", 52.37, 4.9), ("DK", "コペンハーゲン", 55.68, 12.57), ("IE", "ダブリン", 53.35, -6.26),
    ("LB", "ベイルート", 33.89, 35.5), ("SY", "ダマスカス", 33.51, 36.29), ("IQ", "バグダッド", 33.31, 44.36),
    ("SA", "リヤド", 24.71, 46.68), ("PK", "イスラマバード", 33.68, 73.05), ("BD", "ダッカ", 23.81, 90.41),
    ("MM", "ヤンゴン", 16.87, 96.2), ("KH", "プノンペン", 11.56, 104.92), ("MY", "クアラルンプール", 3.14, 101.69),
    ("AR", "ブエノスアイレス", -34.6, -58.38), ("PE", "リマ", -12.05, -77.04), ("CO", "ボゴタ", 4.71, -74.07),
    ("CU", "ハバナ", 23.11, -82.37), ("VE", "カラカス", 10.48, -66.9), ("ZA", "ヨハネスブルク", -26.2, 28.05),
    ("NG", "ラゴス", 6.52, 3.38), ("ET", "アディスアベバ", 9.03, 38.74),
    # 機関・建物などの言い方 → 表示する都市名
    ("US", "ホワイトハウス", 38.9, -77.04, "ワシントン"), ("US", "国連", 40.75, -73.97, "ニューヨーク"),
    ("US", "ウォール街", 40.71, -74.01, "ニューヨーク"), ("US", "FRB", 38.89, -77.05, "ワシントン"),
    ("RU", "クレムリン", 55.75, 37.62, "モスクワ"), ("BE", "EU", 50.85, 4.35, "ブリュッセル"),
    ("BE", "欧州連合", 50.85, 4.35, "ブリュッセル"), ("BE", "欧州委員会", 50.85, 4.35, "ブリュッセル"),
    ("BE", "NATO", 50.88, 4.42, "ブリュッセル"), ("BE", "北大西洋条約機構", 50.88, 4.42, "ブリュッセル"),
    ("CH", "WHO", 46.23, 6.13, "ジュネーブ"), ("CH", "世界保健機関", 46.23, 6.13, "ジュネーブ"), ("CH", "ダボス", 46.8, 9.84, "ダボス"),
    ("NL", "国際刑事裁判所", 52.08, 4.3, "ハーグ"), ("VA", "バチカン", 41.9, 12.45, "バチカン"),
    ("VA", "ローマ教皇", 41.9, 12.45, "バチカン"), ("VA", "ローマ法王", 41.9, 12.45, "バチカン"),
    ("JP", "首相官邸", 35.67, 139.74, "東京"), ("JP", "国会", 35.68, 139.74, "東京"), ("JP", "日銀", 35.69, 139.77, "東京"),
    ("JP", "東証", 35.68, 139.78, "東京"), ("JP", "日経平均", 35.68, 139.78, "東京"),
]
SHORT = {"US": "アメリカ", "GB": "イギリス", "PS": "パレスチナ", "KR": "韓国", "KP": "北朝鮮", "AE": "UAE", "CD": "コンゴ", "CF": "中央アフリカ",
         "BA": "ボスニア", "DO": "ドミニカ共和国", "VA": "バチカン", "HK": "香港", "MO": "マカオ", "TW": "台湾"}
_JC = json.loads((Path(__file__).parent / "ja_cities.json").read_text(encoding="utf-8"))
CAPNAME = dict(_JC["capital"])
CAPNAME.update({"CN": "北京", "KP": "平壌", "IR": "テヘラン", "SY": "ダマスカス", "UA": "キーウ", "PS": "ガザ", "VA": "バチカン", "CU": "ハバナ",
                "VE": "カラカス", "MM": "ネピドー", "AF": "カブール", "IQ": "バグダッド", "LB": "ベイルート", "YE": "サヌア", "SD": "ハルツーム",
                "ET": "アディスアベバ", "RU": "モスクワ", "KR": "ソウル", "TW": "台北", "HK": "香港", "GB": "ロンドン", "FR": "パリ",
                "IT": "ローマ", "ES": "マドリード", "BE": "ブリュッセル", "NL": "アムステルダム", "QA": "ドーハ", "AE": "アブダビ", "SS": "ジュバ",
                "LY": "トリポリ", "TN": "チュニス", "DZ": "アルジェ", "SN": "ダカール", "GH": "アクラ", "CD": "キンシャサ", "SO": "モガディシュ",
                "HT": "ポルトープランス", "BY": "ミンスク", "GE": "トビリシ", "AM": "エレバン", "AZ": "バクー", "KZ": "アスタナ", "MN": "ウランバートル",
                "NP": "カトマンズ", "LK": "コロンボ", "KH": "プノンペン", "LA": "ビエンチャン", "BD": "ダッカ", "NZ": "ウェリントン"})
CAPXY = {c[0]: (c[2], c[3]) for c in _JC["cities"] if CAPNAME.get(c[0]) == c[1]}
SKIP_NAMES = {"JP", "TH", "ML", "GE", "CG", "NE", "TD", "TG"}   # 「日本」「タイ」「マリ」「ジョージア」等は誤検出が多いので国名一致からは外し、別に扱う


KATA = re.compile(r"[ァ-ヺー]+")


def build_gazetteer():
    pats = []
    for cc, v in C.items():
        if cc in SKIP_NAMES:
            continue
        names = {v["ja"]}
        if len(v["ja"]) >= 2:
            pats.append((v["ja"], cc, None))
    moved = {c[1] for c in CITIES}
    for cc, al in ALIASES.items():
        for a in al:
            if a not in moved:
                pats.append((a, cc, None))
    have = set()
    for c in CITIES:
        cc, name, la, lo = c[:4]
        have.add(name)
        pats.append((name, cc, (c[4] if len(c) > 4 else name, la, lo)))
    for cc, name, la, lo, al in _JC["cities"]:      # 画面側の地名辞書（約470都市）
        for nm in [name] + al:
            if nm in have or len(nm) < 2:
                continue
            have.add(nm)
            pats.append((nm, cc, (name, la, lo)))
    pats.append(("日本", "JP", None))
    pats.append(("タイ", "TH", None))
    # 長い名前から先に照合（「南スーダン」を「スーダン」より先に）
    pats.sort(key=lambda p: -len(p[0]))
    return pats


GAZ = build_gazetteer()


def locate(title, genre):
    """見出しから場所を決める。外国が出てくれば最初の外国、なければ国内の都市、国内ニュースなら東京"""
    t = title
    hits = []
    taken = [False] * len(t)
    for name, cc, city in GAZ:
        start = 0
        while True:
            i = t.find(name, start)
            if i < 0:
                break
            start = i + 1
            if any(taken[i:i + len(name)]):
                continue
            if KATA.fullmatch(name) and (KATA.fullmatch(t[i + len(name):i + len(name) + 1] or "・") is not None or KATA.fullmatch(t[i - 1:i] if i else "・") is not None):
                continue   # カタカナの国名が別の単語の一部（「タイリクオオカミ」「スタイル」「インドア」）
            if name == "日本" and t[i + 2:i + 3] in ("酒", "語", "茶", "画", "代表", "一"):
                continue
            for k in range(i, i + len(name)):
                taken[k] = True
            hits.append((i, cc, city))
    hits.sort()
    foreign = [h for h in hits if h[1] != "JP"]
    fcity = [h for h in foreign if h[2]]
    # 外国の都市が出ていればそこ（「ロシア軍、キーウに攻撃」→キーウ）、なければ最初の外国、なければ国内
    pick = fcity[0] if fcity else foreign[0] if foreign else (hits[0] if hits else None)
    if pick:
        _, cc, city = pick
        # 同じ国の都市がほかに出ていればそちらを優先
        if not city:
            for _, cc2, city2 in hits:
                if cc2 == cc and city2:
                    city = city2
                    break
        v = dict(C.get(cc, {"ja": cc, "en": cc, "lat": 0, "lon": 0}))
        v["ja"] = SHORT.get(cc, re.sub(r"\s*[（(].*?[)）]", "", v["ja"]))
        if city:
            name, la, lo = city
            return {"place": name, "iso": cc, "cname": v["ja"], "lat": la, "lon": lo}
        # 国名だけのときは首都に置き、地名も首都名にする（「ドイツ」→ベルリン）
        cap = CAPNAME.get(cc)
        la, lo = CAPXY.get(cc) or CAPITAL.get(cc, (v["lat"], v["lon"]))
        if cap:
            return {"place": cap, "iso": cc, "cname": v["ja"], "lat": la, "lon": lo, "cap": True}
        return {"place": v["ja"], "iso": cc, "cname": v["ja"], "lat": la, "lon": lo}
    if genre in ("politics", "all"):
        return None             # 国際ニュースで場所が分からないものは地図に置かない
    # 国内向けのジャンル（ビジネス・科学・健康・エンタメ・自然）は地名がなければ国内（東京）とみなす
    return {"place": "日本", "iso": "JP", "cname": "日本", "lat": 35.68, "lon": 139.76, "est": True}


# ---------------- RSS ----------------
def http_xml(url):
    req = urllib.request.Request(url, headers={"User-Agent": ft.UA})
    last = None
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return ET.fromstring(r.read())
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (i + 1))
    raise last


def feed_url(kind, arg):
    if kind == "top":
        return TOP + urllib.parse.urlencode(HL)
    if kind == "topic":
        return TOPIC.format(t=arg) + urllib.parse.urlencode(HL)
    return SEARCH + urllib.parse.urlencode({"q": arg, **HL})


def related(desc):
    """description の HTML に入っている「同じ話題の他社の記事」を取り出す"""
    out = []
    for m in re.finditer(r'<a href="([^"]+)"[^>]*>(.*?)</a>(?:&nbsp;|\s)*<font[^>]*>(.*?)</font>', html.unescape(desc or ""), re.S):
        u, t, src = m.group(1), re.sub(r"<[^>]+>", "", m.group(2)).strip(), re.sub(r"<[^>]+>", "", m.group(3)).strip()
        if t and u.startswith("http"):
            out.append({"t": html.unescape(t)[:180], "u": u, "src": html.unescape(src)[:60]})
    return out


def read_feed(kind, arg, now):
    root = http_xml(feed_url(kind, arg))
    items = []
    for it in root.iter("item"):
        title = ft.clean(it.findtext("title"))
        src = ft.clean(it.findtext("source"))
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3].strip()
        link = (it.findtext("link") or "").strip()
        try:
            pub = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(timezone.utc)
        except (TypeError, ValueError):
            pub = None
        if pub and now - pub > timedelta(hours=MAX_AGE_H):
            continue
        rel = [r for r in related(it.findtext("description")) if r["t"] != title]
        items.append({"t": title[:180], "u": link, "src": src[:60], "pub": pub, "rel": rel})
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--previous")
    a = ap.parse_args()
    now = datetime.now(timezone.utc)
    nows = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    ng = ft.load_ng()
    prev = {}
    if a.previous and Path(a.previous).exists():
        try:
            for s in json.loads(Path(a.previous).read_text(encoding="utf-8")).get("stories", []):
                if s.get("u"):
                    prev[(s.get("g"), s["u"])] = s
        except (ValueError, OSError):
            pass

    stories, counts = [], {}
    for g, feeds in FEEDS.items():
        got, seen = [], set()
        for fd in feeds:
            kind, arg = fd[0], fd[1]
            cap = fd[2] if len(fd) > 2 else 999
            try:
                items = read_feed(kind, arg, now)
            except Exception as e:  # noqa: BLE001
                print(f"[warn] {g} {kind} {arg}: {e}", file=sys.stderr)
                continue
            n_add = 0
            for x in items:
                key = re.sub(r"\W+", "", x["t"])[:40]
                if key in seen:
                    continue
                if n_add >= cap:
                    break
                seen.add(key)
                got.append(x)
                n_add += 1
            time.sleep(.5)
        got = got[:PER_GENRE_MAX.get(g, PER_GENRE)]
        counts[g] = len(got)
        for rank, x in enumerate(got, 1):
            loc = locate(x["t"], g) or (locate(x["rel"][0]["t"], g) if x["rel"] else None)
            old = prev.get((g, x["u"]))
            first = (old or {}).get("first") or (x["pub"].strftime("%Y-%m-%dT%H:%M:%SZ") if x["pub"] else nows)
            s = {
                "k": f"{g}|" + hashlib.md5(x["u"].encode()).hexdigest()[:12],
                "g": g, "rank": rank, "cat": CAT[g],
                "t": x["t"], "ja": x["t"], "u": x["u"], "src": x["src"],
                "more": x["rel"][:3], "d": 1 + len(x["rel"]),
                "first": first, "score": round(PER_GENRE + 1 - rank, 1),
                "ng": bool(ng and ng.search(x["t"].lower())),
            }
            if loc:
                s.update(loc)
                if not loc.get("est") and not loc.get("cap") and loc["place"] not in ("日本",):
                    s["img"] = "ja:" + loc["place"]      # 写真（placeimg.py が Wikipedia から探す）
            stories.append(s)
    # 「主要」タブ：主要ニュースに、各ジャンルの上位を足す（同じ見出しは除く）
    have = {re.sub(r"\W+", "", s["t"])[:40] for s in stories if s["g"] == "all"}
    rank = max([s["rank"] for s in stories if s["g"] == "all"] or [0])
    extra = []
    for g in FEEDS:
        if g == "all":
            continue
        for s in [x for x in stories if x["g"] == g][:TOP_EXTRA]:
            key = re.sub(r"\W+", "", s["t"])[:40]
            if key in have:
                continue
            have.add(key)
            rank += 1
            e = dict(s, g="all", rank=rank, k="all|" + s["k"].split("|", 1)[1])
            extra.append(e)
    stories += extra
    counts["all"] += len(extra)
    print("gnews: " + " / ".join(f"{g} {n}" for g, n in counts.items()))
    placed = sum(1 for s in stories if "lat" in s)
    print(f"gnews: 地図に置けた {placed}/{len(stories)}件")
    data = {"updated": nows, "source": "Google ニュース", "stories": stories}
    Path(a.out).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
