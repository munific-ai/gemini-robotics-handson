# Gemini / AI 勉強会 ハンズオン お土産セット

Gemini Robotics ER 2 と Google Antigravity で作る「見て動かすロボットアシスタント」 (見る → 動かす (安全に) → 確かめて立て直す) のハンズオン資料一式です。

| ファイル | 内容 |
|---|---|
| `handout.html` | 当日の手順書。ブラウザで開けます。Antigravity に渡したプロンプト (依頼書 REQUEST.md、機能追加、上級編、トラブル時のプロンプト) もすべて入っています |
| `*.pdf` | 当日の講演資料 (Gemini Robotics ER 2・Gemini 4・Antigravity・Gemma 4 など) |
| `manuals/` | Agent Search に入れた社内の手順書・規則 (架空) 4 本 |
| `samples/` | サンプル画像・動画 (AI で生成した架空の現場) と一覧 `samples.json` |
| `reference-app/` | 講師が用意した完成版のアプリ (FastAPI＋HTML 1 枚。見る・確かめる・動かす・🐞 デバッグ)。ロボットセルの API のスタブ `cell_api.py` (安全層つき) と、動きを写真の上に描くモニタ画面 `cell_viewer.js` も入っています |
| `reference-app/AGENTS.md`・`check.py` | Antigravity に渡した規約 (モデル・考える深さ・座標・AI への聞き方・完了条件) と、受け入れテスト。アプリを起動した状態で `python3 check.py see` (見る・確かめる) と `python3 check.py act` (動かす) を実行すると、正しく答えるかを確かめられます |

## 自分の Google Cloud で動かす

1. **API を有効にする:** Vertex AI API と Discovery Engine API を有効にします。
2. **サンプルと社内文書をアップロードする:** 自分の GCS バケットを作り、次の配置でアップロードします。

   ```bash
   gcloud storage cp -r samples gs:// (バケット) /
   gcloud storage cp -r manuals gs:// (バケット) /
   ```

   - `samples/` → `gs:// (バケット) /samples/`
   - `manuals/` → `gs:// (バケット) /manuals/`
3. **手順書を検索できるようにする:** Agent Search (Agent Search) で非構造化データのデータストアを作り、`gs:// (バケット) /manuals/*.html` を取り込みます。
4. **完成版アプリを起動する:**

   ```bash
   cd reference-app
   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   gcloud auth application-default login
   GOOGLE_CLOUD_PROJECT= (プロジェクト ID) DATA_BUCKET= (バケット) DATASTORE_ID= (データストア ID) \
   .venv/bin/python main.py
   ```

5. **画面を開く:** ブラウザで http://localhost:8080 を開きます。
6. **確かめる:** 別のターミナルで `python3 check.py see` と `python3 check.py act` を実行し、✖ が出ないことを確かめます。

## 自社のデータに置き換えるには

- **自社の手順書を使う:** `manuals/` を自社の作業標準書・点検基準・取扱説明書 (PDF / HTML / DOCX) に差し替えて、データストアに取り込み直します。
- **自社の現場で試す:** `samples/` を自社の現場写真・動画に差し替えます。社外秘のデータを扱うときは、社内の規程に従ってください。
- **自社のロボットにつなぐ:** `reference-app/cell_api.py` の各関数 (`move_to` など) の中身を、自社のロボット・PLC の API 呼び出しに置き換えます。安全層 (立入禁止区域・インターロック) は残し、実機では必ず安全コントローラなどの物理的な安全対策と併用してください。
- **モデルや考え方を変える:** モデルは環境変数 `ER_MODEL` で、考える深さは `POINT_THINKING`・`VIDEO_THINKING`・`ACT_THINKING` (minimal / low / medium / high) で、動画を見せる細かさは `VIDEO_FPS` で変えられます (既定は実測で決めた minimal・4 fps)。`ACT_BATCH=0` にすると、ロボット API を 1 回に 1 つずつ呼ばせます (既定は 1 つの物の操作をまとめて呼ばせ、Gemini の呼び出しを約 1/10 にします)。`GENERAL_MODEL` は、上級編 C で ER 2 が受け付けない長い YouTube 動画の再試行先です。
- **自社の作業の成否を判定する:** `samples.json` の `videos[]` に、作業内容 `task` と、映像で確かめられる確認項目 `checks` (「最後にボルトが箱の中にある」など、目で見て yes / no が言えるもの) を書きます。判定は AI に言わせず、アプリのコードが「no が 1 つでもあれば失敗、はっきりしないものがあれば人が確認」と決めます。
- **AGENTS.md を自社向けに書き換える:** バケット名 (`robotics-handson-2026`) を自分のものに置き換えれば、Antigravity で同じアプリを一から作り直すときの規約として使えます。

## 大勢で使うとき

- ER 2 の上限は、1 プロジェクトあたり 200 回/分 (2026 年 12 月時点のプレビュー版)。アプリは混雑 (429) を指数関数的バックオフで自動で再試行し、1 つのアプリから同時に呼ぶのは 2 本まで (`MAX_CONCURRENT`) にしています。
- 20 人を超えて同時に使うときは、プロジェクトを分けるか、上限の引き上げを申請してください。

## 注意

- サンプルの画像・動画は AI で生成した架空の現場 (人物は全員が保護具を着用) 、社内の手順書とロボット API はハンズオン用の架空のものです。アラームコードを含め、実在の企業・製品とは関係ありません。
- Gemini Robotics ER 2 は 2026 年 12 月時点でプレビュー版です。仕様は変わることがあります。
- 動画の成否判定は、AI が「成功」と言いがちな傾向 (研究でも報告されています) を、確認項目とコードの規則で抑えていますが、完全ではありません。「人が確認」と出たものや、品質に関わる判定は、必ず人が映像を見て確かめてください。
- Gemini Robotics ER 2 は安全上重要な用途での利用を想定していません。実機に適用するときは、非常停止・安全柵・速度と力の制限などの物理的な安全対策を必ず併用してください。
