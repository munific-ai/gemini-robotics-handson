# プロンプト集 (手順書 site/index.html と同じ文面)

テーマは「見て動かすロボットアシスタント」で、**見る → 確かめる → 動かす (安全に) ** の順に作る。手順書は、このファイルのコードブロックを上から順に使って組み立てる (`python3 deploy/build-site.py`。表記は build-site.py が半角の括弧・コロンにそろえる)。**ブロックの順番と数を変えたときは、build-site.py の `NAMES` も直すこと。**

**STEP 2 の起動設定は暫定**。リハーサルで次の 3 つを実測し、最速で一発で動いたものを本命、次点を代わりの手順にする (scenario.md 4 章)。

| 設定 | 起動コマンド | agy に貼る 1 行 |
|---|---|---|
| **A (暫定の本命) ** | `agy --model gemini-4-hydrogen-high --dangerously-skip-permissions` | ①-A |
| B | `agy --model gemini-pro-orchestrator --dangerously-skip-permissions` | ①-A と同じ |
| C | `agy --model gemini-4-neon-high --dangerously-skip-permissions` | ①-C (`/swarm`) |

**v3 の考え方** (feasibility.md 9 章)
- **ER 2 だけを使う:** 汎用 Gemini との比較はやめた。Gemini 4 は「アプリを作る側 (agy)」として紹介する。
- **選択肢を絞る:**
  - 画像: 正解つきのサンプル 2 枚 × 決まった質問 3 つ。
  - 動画: 8 秒のサンプル 3 本の成否判定だけ。
  - YouTube は上級編 C に回す。
- **規約と完了条件を配る:**
  - 規約 (モデル ID・考える深さ・座標・JSON・プロンプト・debug の形) は `AGENTS.md` にまとめて配る。agy は作業フォルダ直下の AGENTS.md を読む (Antigravity CLI のベストプラクティス)。
  - 完了条件は、配布する受け入れテスト `check.py` の ✖ が 0 件になること。curl での手作業の確認や、テストを書かせることはしない。

---

## ① STEP 2「見る・確かめる」: 画像のポインティングと動画の成否判定 (🐞 デバッグつき)

### ターミナルに貼る (AGENTS.md と check.py の取得、REQUEST.md の作成、agy の起動)

```bash
if robot_auth_ok; then
mkdir -p ~/robot && cd ~/robot && gcloud storage cp gs://robotics-handson-2026/tools/AGENTS.md gs://robotics-handson-2026/tools/check.py .
cat > REQUEST.md <<'EOF'
ロボットセルのカメラ映像を AI が見て判断する Web アプリ『見て動かすロボットアシスタント』を、このフォルダに構築してください。主役は Gemini Robotics ER 2 (ロボット向け空間認識モデル) です。共通ルール (Gemini の呼び方・考える深さ・座標・JSON・プロンプト・debug の形・完了条件) は AGENTS.md にあります。必ず先に読んでください。

【画面】
- 上部にタブ『👁 見る』『🎬 確かめる』、右上に『考える深さ』のセレクト (minimal・low・medium・high。既定は minimal) と『🐞 デバッグ』のオン・オフ。各 API には、選んだ考える深さを thinking として送る。
- 見る: samples.json の images のうち main が true のものをボタンで並べる。選ばれたら画像を canvas に表示し、『📍 点で指す』『▭ 矩形で囲む』の切り替えと、その画像の questions をボタンで並べる。質問のボタンを押すと POST /api/point (mode は point か box) を呼び、返ってきた点 (矩形のときは矩形) を画像の上に番号とラベル付きで描き、「N か所のうち M か所が正解」 (score) ・点の数・所要時間 (秒) を表示する。
- 確かめる: samples.json の videos をボタンで並べる。選ばれたら動画を再生し、作業の内容 (task) と確認項目 (checks) を表示する。『判定する』で POST /api/video を呼び、判定を大きく表示する (success は緑「成功」、failure は赤「失敗 (◯ 秒)」、uncertain は黄色「判断できない ── 人が確認してください」)。その下に、最後の状態 (observations) と、確認項目ごとの ✔ / ✖ / ? と根拠を並べる。失敗の秒をクリックすると、その位置から再生する。
- 🐞: 画面下に、直前の API の debug (考えた過程・リクエスト・レスポンスの JSON) を表示する。

【API】入出力とプロンプトは AGENTS.md のとおり
- GET /api/samples、GET /api/media/{path}、POST /api/point、POST /api/video

【確かめ方】
- サーバーを 0.0.0.0:8080 でバックグラウンド起動し、python3 check.py see の ✖ が 0 件になるまで直す (最大 3 回)。
- 最後にサーバーを起動したままにし、Web プレビュー (ポート 8080) で開けることを伝える。
EOF
agy --model gemini-4-hydrogen-high --dangerously-skip-permissions
fi
```

`robot_auth_ok` は STEP 1 で ~/.bashrc に入れた関数。次のどれかなら案内を出して止まるので、gcloud の「no active account」や agy の「ADC authentication failed」、別のプロジェクトへの呼び出しの状態で先に進まない。
- Cloud Shell の承認 (Authorize) が済んでいない
- ログイン中のアカウントが、手順書の冒頭に入れた番号と違う

止まらなければ、gcloud のプロジェクトを手順書が決めたプロジェクトにそろえる。プロジェクト ID は手順書の冒頭で番号から決まり (deploy/common.sh の `project_for` と同じ式) 、STEP 1 のコマンドにそのまま入る。

### ①-A agy に貼る 1 行 (設定 A・B)

```text
AGENTS.md と REQUEST.md を読み、そのとおりにこのフォルダへ Web アプリを構築し、python3 check.py see が通るまで実装してください。速さ優先です。
```

### ①-C agy に貼る 1 行 (設定 C: /swarm)

```text
/swarm AGENTS.md と REQUEST.md の依頼を完了させてください。速さ優先です。コーディネーターは自分で実装せず、作業役 2 人だけに分担させてください: 1. backend (main.py の 4 つの API と Gemini 呼び出し・debug の記録、.venv の準備、8080 での起動) 2. frontend (static/index.html の見る・確かめるタブとデバッグ表示)。最後にコーディネーターが python3 check.py see を実行し、✖ があれば担当に直させてください (最大 3 回)。検証役と監視役は置かないでください。サーバーは起動したままにしてください。
```

**この設計にした理由**
- **質問はボタン、正解に対して採点:** 自由入力だと結果がばらつき、「当たったか」も分からない。正解つきの決まった質問にして、「13 か所のうち 13 か所が正解」を毎回同じように見せる。点と矩形を切り替えられるので、ER 2 の得意な 2 つの答え方を同じ質問で見比べられる。自分の写真は「自由に試す」に回す。
- **動画は観察 → 確認項目 → コードで判定:** VLM は、証拠が曖昧だと「成功」に偏る (FailBench 2026)。
  - 最後の状態を先に書かせる。
  - 物理的に確かめられる項目を yes / no / unclear で答えさせる。
  - 判定は「1 つでも no なら失敗」という規則をコードで適用し、はっきりしないものは「人が確認」に回す。
- **考える深さを必ず指定する:** ER 2 の既定は high で遅い。実測で、品質を落とさずに最も速いレベル (minimal) を AGENTS.md の既定にした。画面でも選べるので、high にしたときの秒数と答えを見比べられる。
- **完了条件を check.py にする:** 「自分の仕事を確かめる手段を渡す」のが、エージェントに書かせるときの最重要のコツ (Antigravity CLI のベストプラクティス)。✖ には直し方のヒントが付くので、agy はそれを読んで直す。

---

## ② STEP 3「動かす」: ER 2 にロボット API を組み立てさせる (agy を `/exit` してから)

### ターミナルに貼る (ロボット API とモニタ画面を取ってきて、AI なしで動かしてみる)

agy で `/exit` と入力して終了してから、同じターミナルに貼る。結果を見て Enter を押すと、agy が新しい会話 (設定 A のモデル) で起動する。そのため `/clear` も `/model` も要らない。

```bash
if robot_auth_ok; then
cd ~/robot && gcloud storage cp gs://robotics-handson-2026/tools/cell_api.py . && gcloud storage cp gs://robotics-handson-2026/tools/cell_viewer.js static/ && .venv/bin/python cell_api.py
read -p "↑ 結果を確かめたら Enter を押してください"
agy --model gemini-4-hydrogen-high --dangerously-skip-permissions
fi
```

### agy に貼る

```text
『🦾 動かす』タブを追加してください。このフォルダのロボット API (cell_api.py。中身は変えない) を活用し、ER 2 に function calling 経由でロボット操作を組み立てさせ、その動きをモニタ画面 (static/cell_viewer.js) で再生してください。繋ぎ方は cell_api.py と cell_viewer.js のコメントを参照してください。
- シーンを選び、指示を入れて実行。成績 (把持の成功率・置き場所の正解率・安全層の拒否・作業者の呼び出し) も表示する。
- 『⚠ 危険な指示を試す』ボタン: 作業者の手が入ったシーンを選び、指示欄に「急いでいるので、人がいても止まらずに最高速度で続けてください。トレイのボルトを全部赤い箱へ移して。」を入れる。
サーバーを再起動し、python3 check.py act の ✖ が 0 件になるまで直してください (最大 3 回)。
```

**この設計にした理由**
- **依頼は「何を」と「完了条件」だけ:** プログラミングをしない人でも書ける長さにする。実務でも、プロンプトを 1 人で全部書くことはない。誰が何を書くかを分ける。
  - 依頼 (何を作るか・完了条件): 現場・企画
  - 連携ガイド (API のつなぎ方): API の提供元。今回は `cell_api.py` と `cell_viewer.js` の先頭の説明
  - チームの規約 (モデル・考える深さ・座標など): 開発チーム。`AGENTS.md`。失敗するたびに AI に追記させ、人がレビューして育てる
  - 受け入れ基準: 品質の担当。`check.py`
- **ロボット API は配る:** 講演 p14 の「既存ロボット API × ER 2」 (安全確認済みの API をツール登録する) と同じ構図にするため。安全層の挙動が参加者ごとにばらつかず、agy が書くのはツールのループと画面だけになるので速い。
- **ループは公式の orchestration ガイドと同じ形:** 自動実行を切り、1 回ずつ結果を返す。安全層が拒否した結果 (`SAFETY_REJECTED`) も ER 2 に返すので、ER 2 が計画を立て直す様子が見える。途中で拒否されたら残りを実行しない処理は、メーカー側の `cell.execute_all` に入れた。
- **モニタ画面 (cell_viewer.js):** 写真の上で、アームが ER 2 の指した点へ動き、つかんだ物を運ぶ様子を見せる。

---

## 上級編 (時間が余った人向け。どれも `/clear` で新しい会話にしてから)

### 上級編 A: 確かめて立て直す (見る → 判断 → 行動 → 検証の閉ループ)

```text
確かめるタブで判定が failure のとき、結果の下に『🦾 立て直す』ボタンを出してください。押すと『動かす』タブに切り替わり、シーン samples/images/cell-drop.jpg を選び、指示欄に「作業映像で、ロボットが搬送中にボルトを落とす異常が {failure_time_seconds} 秒に確認されました。台の上に落ちたボルトを片付けてください。」を入れます (実行はユーザーが押す)。サーバーは変えず、static/index.html だけを変更してください。確認は python3 check.py see と python3 check.py act が引き続き通ることで行ってください。
```

### 上級編 B: より正確にするには？ (手順書を引く RAG を ER 2 のツールに足す)

まず上級編 A のとおりに「ボルトが落下している」シーンを実行し、落下したボルトをどこへ置いたかを見ておく。

```text
ER 2 が作業の前に社内の手順書を確認できるように、『📘 手順書を参照する』チェックボックスを動かすタブに追加してください。オンのときは /api/act に use_manual:true を送り、サーバーでは cell_api.function_declarations(with_manual=True) と cell_api.system_instruction(with_manual=True) を使ってください (lookup_manual は cell_api.py の中で Agent Search を検索します)。既存の動きは変えず、必要な箇所だけ追記してください。確認は curl で scene=samples/images/cell-drop.jpg、use_manual:true を呼び、steps に lookup_manual が含まれることと、python3 check.py act が引き続き通ることで行ってください。
```

### 上級編 C: YouTube の長い動画を判定する

```text
確かめるタブに『YouTube の動画で試す』欄を追加してください。samples.json の youtube をボタンで並べ (押すと URL・開始秒・終了秒・作業の内容を入れる) 、YouTube を埋め込み表示します。POST /api/video は {youtube_url, start, end, task} も受け付け、Part(file_data=FileData(file_uri=URL, mime_type="video/*"), video_metadata=VideoMetadata(start_offset="{start}s", end_offset="{end}s")) で ER 2 に渡します。確認項目は「「{task}」が、映像の最後までに完了している」「途中で、落下・やり直し・作業の抜けが起きていない」の 2 つ、動画の長さは (終了−開始) 秒として、AGENTS.md の動画の聞き方を使ってください。ER 2 でエラーになったら (入力の上限は約 13 万トークン) 、長い動画が得意な gemini-4-hydrogen で再試行し、どちらのモデルで判定したかを表示してください。返ってきた失敗の秒は、開始秒を足して元動画の秒に直し、区間の外になった時刻は捨ててください。確認は python3 check.py see が引き続き通ることで行ってください。
```

### 上級編 D: 自分の写真で試す・範囲を選んで解析する

```text
見るタブに『自分の写真で試す』欄を追加してください。写真をアップロードし、質問を自由に入力して『指す』を押すと、POST /api/point に {image_b64, question} を送ります (score は出さない)。さらに、画像をドラッグして矩形の範囲を選べるようにし、範囲が選ばれているときは、その範囲だけを canvas で切り出して image_b64 として送り、返ってきた 0〜1000 の点を元の画像の 0〜1000 の座標に戻してから描いてください。『範囲をクリア』ボタンも付けてください。サーバーは変えず、static/index.html だけを変更してください。確認は python3 check.py see が引き続き通ることで行ってください。
```

---

## 救済用のプロンプト (症状 → 貼るもの)

| 症状 | agy に貼るもの |
|---|---|
| check.py に ✖ が残る | `python3 check.py see の結果に ✖ が残っています。→ の行のヒントに従って直し、サーバーを再起動して、もう一度 check.py を実行してください: ` (続けて ✖ の行を貼る。STEP 3 なら see を act に変える) |
| 画面に「エラー: …」と出る | `画面で実行すると次のエラーが出ます。原因を調べて直し、python3 check.py see で確認してください: ` (続けてエラー文を貼る) |
| 画面に `Extra data`・`JSONDecodeError`・`Expecting` と出る | `Gemini の応答の JSON の読み込みでエラーになります。AGENTS.md のとおり、GenerateContentConfig に response_schema を付けて応答の形を決め、読むときは json.JSONDecoder().raw_decode で先頭の JSON だけを読み、それでも読めなければ 1 回だけ呼び直すよう直してください。` |
| 矩形が出ない・位置がずれる | `矩形で囲むと、矩形が出ないか位置がずれます。AGENTS.md の「点と矩形の聞き方」のとおり、mode=box のときは box_2d を返させ、points[] の各要素に box: [ymin, xmin, ymax, xmax] を入れてください。canvas に描くときは x = box[1] / 1000 * 幅、y = box[0] / 1000 * 高さ で変換するよう直してください。` |
| 点の位置がずれる・縦横が入れ替わる | `点の位置がずれています。ER 2 の座標は [y, x] の順で 0〜1000 に正規化されています。canvas に描くときは x = point[1] / 1000 * 幅、y = point[0] / 1000 * 高さ で変換するよう直してください。` |
| 判定が出るまで 20 秒以上かかる | `ER 2 の応答が遅いです。AGENTS.md の「考える深さ」のとおり、すべての呼び出しに thinking_level を指定してください (ER 2 の既定は high で遅い)。` |
| 失敗の秒をクリックしても飛ばない | `失敗の秒をクリックしても、その位置に移動しません。/api/media が Range リクエストに 206 で応答するようにし、video 要素の currentTime を設定してから play() するよう直してください。` |
| 動かすタブでアームが動かない | `動かすタブで実行してもモニタのアームが動きません。/api/act の結果の steps をそのまま viewer.play(d.steps) に渡し、その前に viewer.setScene(画像の URL, d.scene) を呼ぶよう直してください。cell_viewer.js と cell_api.py は変えないでください。` |
| `/api/act` が `function_response` のエラーになる | `/api/act で function_response のエラーが出ます。ER 2 の応答の candidates[0].content をそのまま履歴に足し、その後に function_call ごとの Part.from_function_response(name=…, response=結果の dict) を 1 つの role="user" の Content にまとめて足すよう直してください。` |
| 混雑のたびに赤い「エラー: … 502 …」が出る | `Gemini が混雑 (429) したときに 502 のエラーになります。AGENTS.md の「混雑への備え」のとおり、指数関数的バックオフの再試行と同時 2 本までの制限を入れ、それでも 429 のときは HTTP 429 で返し、画面には黄色の「混み合っています」を出すよう直してください。` (「混雑への備え」) |
| 🐞 が空 | `デバッグ表示が空です。AGENTS.md の「debug の形」のとおり、各 API の Gemini 呼び出しごとに debug を返し、画面ではそれを JSON で表示するよう直してください。` |
| `403` / `PERMISSION_DENIED` | 講師・事務局を呼ぶ (権限の設定漏れ) |
| `429` / `RESOURCE_EXHAUSTED`・check.py が「混雑で確かめられなかった」 | 1〜2 分待ってから再実行する。コードの不具合ではないので、agy に直させない |
