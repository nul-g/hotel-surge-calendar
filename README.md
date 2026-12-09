# 日本全国 ホテル高騰予測カレンダー（GitHub Actions + GitHub Pages 配布キット）

このキット一式をそのまま GitHub リポジトリへアップロードし、GitHub Pages（`docs/` フォルダ）を有効にするだけで、1日4回自動更新される全国ホテル高騰予測アプリを公開できます。

## 含まれるファイル
- `docs/index.html` : メインWebアプリ（国土地理院地図・2ヶ月カレンダー・長押しスライド連日指定・大学受験／要人警備イベント対応）
- `docs/events.json` / `docs/api/*.json` : 自動生成される全国／地方別イベントJSON
- `data/annual_master.json` : 全国マスターイベントデータ（大学入試・要人警備・音楽・スポーツ・社寺・祭り等）
- `scripts/collect_events.py` : 無料公開API（東京都オープンデータAPI・川崎市イベントAPI・connpass API v2等）＋マスター統合スクリプト
- `.github/workflows/update_events.yml` : **1日4回（JST 05:00 / 11:00 / 17:00 / 23:00）** 自動実行ワークフロー

## GitHub へのアップロード手順
1. GitHub で新しいリポジトリを作成し、このZIPの中身をすべてアップロード（または `git push`）します。
2. リポジトリの **Settings → Pages** を開き、Source を `Deploy from a branch`、Branch を `main`、Folder を `/docs` に設定して保存します。
3. **Settings → Actions → General** で「Workflow permissions」を `Read and write permissions` に設定します。
4. （任意）connpass API v2 のイベントも自動取得したい場合は、**Settings → Secrets and variables → Actions** に `CONNPASS_API_KEY` を登録します（東京都・川崎市のオープンデータAPIはキー不要でそのまま動作します）。
