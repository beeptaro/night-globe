#!/usr/bin/env python3
"""「今日のトリビア」（site/trivia.json）を作る。

日本語版ウィキペディアの日付の記事（例：「12月17日」）から
  - できごと（その日に起きた歴史上の出来事）
  - 記念日・年中行事
  - 誕生日（その日に生まれた有名人）
を拾って、ランダムに選んだものを並べる。日付は日本時間で決める。
site/trivia_custom.json（自分で書いたトリビア）があれば、それも混ぜる。

出典: ウィキペディア日本語版（CC BY-SA 4.0）
"""
import argparse
import json
import random
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import fetch_trends as ft  # noqa: E402

API = "https://ja.wikipedia.org/w/api.php?"
JST = timezone(timedelta(hours=9))


def wikitext(title):
    q = {"action": "parse", "page": title, "prop": "wikitext", "format": "json", "formatversion": "2", "redirects": "1"}
    req = urllib.request.Request(API + urllib.parse.urlencode(q), headers={"User-Agent": ft.UA})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode("utf-8"))["parse"]["wikitext"]


def plain(t):
    """ウィキの記法を素の文字に"""
    t = re.sub(r"<ref[^>]*/>", "", t)
    t = re.sub(r"<ref[^>]*>.*?</ref>", "", t, flags=re.S)
    t = re.sub(r"<!--.*?-->", "", t, flags=re.S)
    for _ in range(3):
        t = re.sub(r"\{\{(?:[^{}]|\{[^{]|\}[^}])*\}\}", lambda m: _tmpl(m.group(0)), t)
    t = re.sub(r"\[\[(?:ファイル|File|画像|Image):[^\]]*\]\]", "", t)
    t = re.sub(r"\[\[[^\]|]*\|([^\]]*)\]\]", r"\1", t)
    t = re.sub(r"\[\[([^\]]*)\]\]", r"\1", t)
    t = re.sub(r"\[https?://\S+ ([^\]]*)\]", r"\1", t)
    t = re.sub(r"'{2,}", "", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"[（(]\s*[）)]", "", t)
    return re.sub(r"\s+", " ", t).strip(" 、。")


def _tmpl(s):
    """よく使われるテンプレートだけ中身を残す（{{仮リンク|名前|en|...}} など）、ほかは消す"""
    inner = s[2:-2]
    parts = inner.split("|")
    name = parts[0].strip()
    if name in ("仮リンク", "illm", "ill2") and len(parts) > 1:
        return parts[1]
    if name in ("lang", "Lang") and len(parts) > 2:
        return parts[2]
    if name in ("要出典", "要出典範囲", "Citation needed", "Sfn", "efn", "R", "refnest"):
        return ""
    return ""


def sections(wt):
    """見出し（== 〜 ==）ごとに箇条書きの行をまとめる。小見出しは親の見出しにまとめる"""
    out, top = {}, None
    for line in wt.splitlines():
        m = re.match(r"^(=+)\s*(.+?)\s*\1\s*$", line)
        if m:
            if len(m.group(1)) <= 2 or top is None:
                top = m.group(2)
            out.setdefault(top, [])
            continue
        if top and line.startswith("*"):
            out[top].append(line)
    return out


# 流し見のトリビアには重すぎる話題（事故・災害の死者、事件など）は入れない
HEAVY = re.compile(r"死|殺|事故|テロ|爆発|墜落|火を放|自害|処刑|暗殺|負傷|犠牲|虐殺|遭難|沈没|銃撃|拉致|空爆|戦死|震災|地震|津波|噴火|豪雨|台風|洪水|飢饉|疫病|逮捕|裁判|判決|自決|紛争|戦闘|攻撃|爆撃|空襲|クーデター")


def parse_items(lines, kind):
    items = []
    for ln in lines:
        if ln.startswith(("*:", "**")):  # 前の項目の説明（記念日の由来など）
            if items and kind == "day" and "note" not in items[-1]:
                note = plain(ln.lstrip("*: "))
                if 6 <= len(note) <= 120:
                    items[-1]["note"] = note
            continue
        raw = ln.lstrip("* ").strip()
        m = re.match(r"^\[\[(\d{1,4})年\]\](?:（[^）]*）)?\s*[-‐–—－]\s*(.+)$", raw) or \
            re.match(r"^(\d{1,4})年(?:（[^）]*）)?\s*[-‐–—－]\s*(.+)$", raw)
        if kind in ("event", "birth"):
            if not m:
                continue
            year, text = m.group(1), plain(m.group(2))
            if kind == "birth":
                text = re.sub(r"\s*（\s*\+?\s*\d{4}年[^）]*）\s*$", "", text)   # 末尾の没年（+ 2001年）を落とす
            if 8 <= len(text) <= 140 and (kind == "birth" or not HEAVY.search(text)):
                items.append({"kind": kind, "year": int(year), "text": text})
        else:
            text = plain(raw)
            if 3 <= len(text) <= 120:
                items.append({"kind": "day", "text": text})
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--custom", default="site/trivia_custom.json")
    a = ap.parse_args()
    now = datetime.now(JST)
    title = f"{now.month}月{now.day}日"
    items = []
    try:
        secs = sections(wikitext(title))
        def pick(name_part):
            return [l for k, v in secs.items() if name_part in k for l in v]
        ev = parse_items(pick("できごと"), "event")
        dy = parse_items(pick("記念日"), "day")
        bi = parse_items(pick("誕生日"), "birth")
        rnd = random.Random(now.strftime("%Y%m%d"))   # 同じ日は同じ並び（10分ごとに入れ替わらないように）
        rnd.shuffle(ev)
        rnd.shuffle(bi)
        items = dy[:8] + ev[:16] + bi[:6]
        rnd.shuffle(items)
        print(f"trivia: {title} できごと{len(ev)} 記念日{len(dy)} 誕生日{len(bi)} → {len(items)}件")
    except Exception as e:  # noqa: BLE001
        print(f"[warn] trivia: {e}", file=sys.stderr)
    cp = Path(a.custom)
    if cp.exists():
        try:
            mine = [x for x in json.loads(cp.read_text(encoding="utf-8")).get("items", []) if isinstance(x, dict) and x.get("text")]
            mine = [{"kind": "mine", "text": str(x["text"])[:200]} for x in mine]
            random.Random(now.strftime("%Y%m%d")).shuffle(mine)
            items = mine[:6] + items
            print(f"trivia: 自作トリビア {len(mine)}件から{min(6, len(mine))}件")
        except (ValueError, OSError) as e:
            print(f"[warn] trivia_custom.json: {e}", file=sys.stderr)
    data = {"date": now.strftime("%Y-%m-%d"), "title": title, "source": f"ウィキペディア日本語版「{title}」",
            "url": "https://ja.wikipedia.org/wiki/" + urllib.parse.quote(title), "items": items}
    Path(a.out).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
