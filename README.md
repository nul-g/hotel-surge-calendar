# 日本全国 ホテル高騰予測カレンダー（GitHub Actions + GitHub Pages 配布キット）

このキット一式をそのまま GitHub リポジトリへアップロードし、GitHub Pages（`docs/` フォルダ）を有効にするだけで、15分に1回自動更新される全国ホテル高騰予測アプリを公開できます。

## 含まれるファイル
- `docs/index.html` : メインWebアプリ（国土地理院地図・2ヶ月カレンダー・長押しスライド連日指定・大学受験／要人警備イベント対応）
- `docs/events.json` / `docs/api/*.json` : 自動生成される全国／地方別イベントJSON
- `data/annual_master.json` : 全国マスターイベントデータ（大学入試・要人警備・音楽・スポーツ・社寺・祭り等）
- `scripts/collect_events.py` : 無料公開API（東京都オープンデータAPI・川崎市イベントAPI・connpass API v2等）＋マスター統合スクリプト
- `.github/workflows/update_events.yml` : **15分に1回（`*/15 * * * *`・24時間）** 自動実行ワークフロー

## GitHub へのアップロード手順
1. GitHub で新しいリポジトリを作成し、このZIPの中身をすべてアップロード（または `git push`）します。
2. リポジトリの **Settings → Pages** を開き、Source を `Deploy from a branch`、Branch を `main`、Folder を `/docs` に設定して保存します。
3. **Settings → Actions → General** で「Workflow permissions」を `Read and write permissions` に設定します。
4. （任意）connpass API v2 のイベントも自動取得したい場合は、**Settings → Secrets and variables → Actions** に `CONNPASS_API_KEY` を登録します（東京都・川崎市のオープンデータAPIはキー不要でそのまま動作します）。

## Googleマップ API（無料枠・自動停止・翌月自動復活）の設定方法
1. [Google Cloud Console](https://console.cloud.google.com/) で **Maps JavaScript API** を有効化し、APIキーを発行します。
2. **不正利用と課金を防ぐため**、以下の2つを必ず設定してください：
   - **アプリケーションの制限**: 「HTTPリファラー（ウェブサイト）」を選び、ご自身の公開URL（例: `https://<ユーザー名>.github.io/<リポジトリ名>/*`）のみ許可。
   - **割り当て（クォータ）制限**: Maps JavaScript API の月間読み込み上限を **10,000回以下**（例: `9,500` 回や日次 `300` 回）に設定。上限に達するとAPI側で自動停止し、翌月に無料枠で自動復活します。
3. `docs/index.html` 内の `DEFAULT_GOOGLE_MAPS_API_KEY` にキーを記入して公開してください（画面上にはAPI設定を出さず、裏で自動制御しマップ下に残り使用回数のみ表示します）。
