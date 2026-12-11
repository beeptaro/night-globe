#!/usr/bin/env python3
"""ブリーフィング地点の現在の天気（Open-Meteo）を weather.json にまとめる。

- 対象：検索ワード版の代表地点（GAZ）・テーマパーク・ニュース地点
- Open-Meteo の無料枠に収まるよう、前回から55分たっていなければ前回の値をそのまま使う
  （地点の追加分だけは取りにいく）
- キーは「緯度,経度」を小数2桁に丸めた文字列（画面側も同じ丸めで引く）
"""
import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from fetch_placeimg import gaz_names  # noqa: E402

UA = "night-globe/1.0 (https://github.com/beeptaro/night-globe; trending-search screensaver)"
MIN_AGE = 85 * 60  # 地点が増えたので Open-Meteo の無料枠（1日1万回）に収まるよう間隔を空ける
CHUNK = 90


def key(lat, lon):
    return f"{float(lat):.2f},{float(lon):.2f}"


def fetch(points):
    q = urllib.parse.urlencode({
        "latitude": ",".join(f"{la:.3f}" for la, _ in points),
        "longitude": ",".join(f"{lo:.3f}" for _, lo in points),
        "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m,is_day",
        "wind_speed_unit": "ms", "timezone": "GMT",
    })
    req = urllib.request.Request("https://api.open-meteo.com/v1/forecast?" + q, headers={"User-Agent": UA})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                d = json.load(r)
            return d if isinstance(d, list) else [d]
        except Exception as e:  # noqa: BLE001
            if i == 2:
                raise
            print(f"[wx] retry: {e}", file=sys.stderr)
            time.sleep(4 * (i + 1))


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
            prev = json.loads(Path(a.previous).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            prev = {}
    old = prev.get("wx") or {}

    pts = {}
    for _, (lon, lat), _ in gaz_names(a.index):
        pts[key(lat, lon)] = (lat, lon)
    for path, k in ((a.parks, "parks"), (a.news, "stories")):
        try:
            d = json.loads(Path(path).read_text(encoding="utf-8"))
            for x in d.get(k, []):
                if isinstance(x.get("lat"), (int, float)) and isinstance(x.get("lon"), (int, float)):
                    pts[key(x["lat"], x["lon"])] = (float(x["lat"]), float(x["lon"]))
        except Exception:  # noqa: BLE001
            pass

    now = int(time.time())
    fresh = now - int(prev.get("at") or 0) >= MIN_AGE
    todo = [k for k in pts if fresh or k not in old]
    out = {k: old[k] for k in pts if k in old}
    got = 0
    for i in range(0, len(todo), CHUNK):
        chunk = todo[i:i + CHUNK]
        try:
            res = fetch([pts[k] for k in chunk])
        except Exception as e:  # noqa: BLE001
            print(f"[wx] {e}", file=sys.stderr)
            continue
        for k, r in zip(chunk, res):
            c = (r or {}).get("current") or {}
            if c.get("temperature_2m") is None:
                continue
            out[k] = {"t": round(c["temperature_2m"], 1), "h": c.get("relative_humidity_2m"), "c": c.get("weather_code"),
                      "w": c.get("wind_speed_10m"), "d": c.get("is_day"), "at": c.get("time")}
            got += 1
        time.sleep(1)
    res = {"at": now if (fresh and got) else int(prev.get("at") or now), "src": "Open-Meteo.com", "wx": out}
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"weather: 地点 {len(pts)} / 今回取得 {got} / 保持 {len(out)}")


if __name__ == "__main__":
    main()
