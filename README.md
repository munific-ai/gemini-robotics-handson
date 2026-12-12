# Gemini Robotics ER2 ハンズオン

Gemini Robotics ER 2 と Antigravity CLI (agy) で「見て動かすロボットアシスタント」を作る、75 分のハンズオン資材一式です。
参加者は Cloud Shell だけで、次の 3 つを体験できます。

- **見る・確かめる:** 写真に点や矩形で答え、動画で作業の成否を判定する。
- **動かす (安全に):** function calling でロボット API を組み立て、写真の上のアームを動かす。
- **確かめて立て直す (上級編):** Agent Search に保存した社内手順書を引いて、手順どおりに直させる。

サンプルの画像・動画・社内文書・ロボット API はすべて架空のものです。

## 最初に読むもの

| ファイル | 内容 |
|---|---|
| [scenario.md](scenario.md) | 講師用シナリオ。タイムテーブル、準備のコマンド、当日の運用、後片付け、実測の記録 |
| [slides-notes.md](slides-notes.md) | 投影スライドの構成案と補足事項 |
| [feasibility.md](feasibility.md) | 実現性の検証結果と、つまずいた点・その対策 |
| [prompts.md](prompts.md) | 参加者が agy に渡すプロンプト (手順書に埋め込まれる) |

## フォルダ構成

| パス | 内容 |
|---|---|
| `site/` | 参加者用の手順書。`index.template.html` と `prompts.md` から `deploy/build-site.py` が `index.html` を作る |
| `data/tools/` | 参加者に配るもの: agy の規約 `AGENTS.md`、受け入れテスト `check.py`、ロボット API `cell_api.py`、モニタ画面 `cell_viewer.js` |
| `data/samples/` | サンプルの画像・動画と一覧 `samples.json` (`deploy/gen-samples.py` で生成) |
| `data/manuals/` | Agent Search に入れる架空の社内手順書 |
| `reference/app/` | 講師が用意した完成版のアプリとテスト |
| `issuer/` | 当日にアカウントを先着順で払い出す受付アプリ |
| `deploy/` | 準備・公開・権限付与・後片付けのスクリプト。共通の設定は `deploy/common.sh` |
| `slides-assets/` | スライド用の構成図と `slides.pptx` (`deploy/make-slide-assets.py` で生成) |
| `souvenir/` | 参加者が持ち帰るお土産 ZIP の README。講演資料の PDF を置くと ZIP に入る (Git には入れない) |

## 開催ごとに変える値

1. **`deploy/common.sh`**
   - `PROJECT`・`PROJECTS`: 主プロジェクトと、参加者を分散させるプロジェクト (既定は `robotics-handson`)
   - `BUCKET`: 手順書・サンプル・配布物を置くバケット (既定は `robotics-handson-2026`)
   - `DOMAIN`: 参加者アカウントのドメイン (既定は `example.com`。アカウントは `user001@DOMAIN` 〜)
   - `ACCOUNT`: 準備に使う管理者のアカウント (既定は gcloud の現在のアカウント)
   - `SOUVENIR_NAME`: お土産 ZIP のファイル名
2. **バケット名を直書きしている教材**: `BUCKET` を変えたら、次のファイルの `robotics-handson-2026` も置き換える。
   - `prompts.md`、`data/tools/AGENTS.md`、`reference/app/main.py`、`deploy/gen-samples.py`・`bench.py`・`make-slide-assets.py`、`souvenir/README.md`、`scenario.md`
   - 置き換えた後、`python3 deploy/build-site.py` と `python3 deploy/make-slide-assets.py` で手順書と図を作り直す。
3. **受付アプリ**: `EVENT_TITLE` (画面の題名) 、`RESERVED` (スタッフ用に残す番号) 、`PASSCODE` (合言葉) 、`ADMIN_TOKEN`。
   - `PASSCODE` と `ADMIN_TOKEN` は `.secrets/issuer.env` に置く (`.gitignore` 済み)。
   - 参加者アカウントの共通パスワードは、どのファイルにも書かず、投影スライドだけに載せる。

## よく使うコマンド

```bash
python3 deploy/build-site.py          # 手順書 site/index.html を作り直す
./deploy/publish.sh                   # 手順書・サンプル・配布物・お土産 ZIP を GCS に上げる
./deploy/assign-agy-roles.sh          # 参加者の権限を付ける (DRY_RUN=1 で割り当てだけ表示)
./deploy/teardown.sh <段階>           # 後片付け (既定は表示だけ。CONFIRM=1 で実行)
```

テスト: 

```bash
cd reference/app && python3 -m pytest -q
cd issuer && python3 -m pytest -q
```
