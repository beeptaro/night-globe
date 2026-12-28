# SIGNAL ROOM

世界の「いま」を受信して解析する、ブリーフィング端末風のWebページ（旧称：夜の検索地球儀／世界検索ブリーフィング）。
公開ページ：https://beeptaro.github.io/night-globe/ （`?feed=news` 国際ニュース版、`?feed=parks` テーマパーク版、`?saver` スクリーンセーバー表示）

世界30か国の Google トレンド急上昇ワードが、夜の地球に街明かりのように灯るWebページ。
昼夜の境目は実際の太陽の位置から計算しています。スクリーンセーバーとしても使えます。

## しくみ

- `scripts/fetch_trends.py` … 各国の急上昇ワード（Google トレンドの公開RSS）を取得して `site/trends.json` を作る
- `.github/workflows/update.yml` … GitHub Actions が10分ごとに上のスクリプトを実行し、`site/` を GitHub Pages に公開する
- `site/index.html` … 地球儀本体。`trends.json` を5分ごとに読み直す（取得できないときは内蔵のサンプルで表示）
- `scripts/ng_words.txt` … 事件・事故・訃報などを光らせないための除外語リスト。1行1語で追記できます

## 国内ニュース版（`/japan/`・制作中）

日本の主要都市へ順に降りて、都市ごとの見出しを出すページ。

- `site/japan/cities.json` … 都市の一覧（位置・目印の建物・地図の名札の位置）
- `site/japan/data/<都市>.json` … 箱だけの軽い建物データ。`data: true` の都市だけ街が立ち上がる
- `scripts/fetch_jpnews.py` … 都市ごとの見出し（Google ニュース）。`update.yml` から実行
- `scripts/build_box.py` … 建物データの変換。Actions の「都市の建物データを追加」から都市idを指定して実行できる
- 建物の出典：国土交通省 PLATEAU（CC BY 4.0）／地図：地球地図日本（国土地理院）

## 最初の一回だけやること

1. GitHub の **Settings → Pages → Build and deployment → Source** を **GitHub Actions** にする
2. **Actions** タブで「急上昇ワードを更新して公開」を開き、**Run workflow** を押す
3. 1〜2分後に `https://<ユーザー名>.github.io/<リポジトリ名>/` で見られます

## 使い方

- ドラッグで回転、ワードにカーソルで詳細、クリックで関連ニュースと検索リンク
- スペースキーで一時停止、Esc で閉じる
- **スクリーンセーバーモード**：URLの末尾に `?saver` を付けると、文字やボタンを一切出さない
  例：`https://<ユーザー名>.github.io/<リポジトリ名>/?saver`
  Mac では「WebViewScreenSaver」などのWebページをスクリーンセーバーにするアプリにこのURLを入れます

## 注意

- GitHub の定期実行は混雑時に数分〜十数分遅れることがあります
- リポジトリに60日間まったく更新がないと、GitHub が定期実行を自動で止めます。止まったら Actions タブから再開できます
- データ元のRSSは Google が公式APIとして保証しているものではないため、仕様が変わると取得できなくなる可能性があります（その場合も前回のデータで表示は続きます）

## ローカルで試す

```sh
python3 scripts/fetch_trends.py --out site/trends.json
cd site && python3 -m http.server 8000
# → http://localhost:8000
```
