# AGENTS.md: 見て動かすロボットアシスタント

このフォルダで作る Web アプリの規約です。REQUEST.md (何を作るか) と一緒に読み、ここに書いたことは必ず守ってください。

## 完了条件 (Definition of Done)

- サーバーを 0.0.0.0:8080 でバックグラウンド起動したまま、`python3 check.py see` (STEP 2) と `python3 check.py act` (STEP 3) の該当するほうを実行し、**✖ が 0 件**になったら完了。
- ✖ があれば、→ の行のヒントに従って直し、再起動して、もう一度 check.py を実行する。**直すのは最大 3 回まで**。それでも残る ✖ は、その旨を報告して終了する。
- ⚠ は直さなくてよい (AI の判断のゆらぎや、推奨事項)。
- **混雑 (429 / RESOURCE_EXHAUSTED) はコードの不具合ではない。直さない。** check.py が「混雑で確かめられなかった」 (終了コード 2) と言ったら、1〜2 分待ってから check.py をもう一度実行する。直す回数には数えない。
- テストは書かない。check.py も変えない。

## 作り方

- Python の FastAPI (main.py) と、ビルド不要の HTML 1 枚 (static/index.html)。依存は .venv に入れる (fastapi uvicorn google-genai google-cloud-storage)。
- 画面から API を呼ぶときは相対パス (例: `fetch("api/point")`)。Cloud Shell の Web プレビューで開くため。
- 機能を足すときは、既存の API と画面を壊さずに追記する。

## Gemini の呼び方

- google-genai を使い、必ず法人向け API を経由する: `genai.Client(vertexai=True, project=os.environ["GOOGLE_CLOUD_PROJECT"], location="global")`。API キーは使わない。API クライアントは 1 つだけ作って使い回す (並列に作ると、捨てた方が使用中に閉じられる)。
- **混雑への備え (必ず入れる):** Gemini Robotics ER 2 は現在 Preview 段階であり、リクエスト上限に限りがある。そのため
  - google-genai の `HttpRetryOptions` で、408・429・5xx を指数関数的バックオフで自動で再試行させる (6 回まで)。
  - 1 つのアプリから同時に Gemini を呼ぶのは 2 本までに制限する (`threading.BoundedSemaphore(2)` で generate_content を囲む)。
  - 再試行しても 429 / RESOURCE_EXHAUSTED のままなら、API は **HTTP 429** (detail「混み合っています。1 分ほど待ってから、もう一度実行してください。」) で返す。502 にしない。画面は 429 のとき、エラーではなく黄色の「混み合っています」を出す。
- モデルは `gemini-robotics-er-2-preview` (Gemini Robotics ER 2) だけを使う。
- **考える深さ (必ず指定する):** ER 2 の既定は high で遅い。
  - ポインティング・動画の成否・ロボット API のどれも `ThinkingConfig(thinking_level="minimal", include_thoughts=True)`。
  - 画面右上に「考える深さ」(minimal / low / medium / high) のセレクトを置き、選んだ値を各 API に `thinking` として送る。API は `thinking` を省略できる (省略時は上の minimal)。それ以外の値は 400。返す値に、使った `thinking` を入れる。
- temperature は 0.2。
- 画像・動画を先に、文章を後に渡す。
- **JSON の形:** `response_mime_type="application/json"` と、`response_schema` (プロンプトの JSON の形に合わせて dict で書く) で決める。
  - 読むときは `json.JSONDecoder().raw_decode` で先頭の JSON だけを読む。
  - それでも読めなければ、1 回だけ呼び直す。

## 座標

- ER 2 の座標は、画像の左上を 0、右下を 1000 に正規化した整数で、**[y, x] の順**。
- canvas に描くときは、`x = point[1] / 1000 * 幅`、`y = point[0] / 1000 * 高さ`。

## サンプル

- 一覧は `gs://robotics-handson-2026/samples/samples.json`。google-cloud-storage で読む。
- **GET /api/samples:** samples.json を加工せずにそのまま返す (check.py が正解をここから読む)。
- **画像と動画:** GET /api/media/{path} で GCS から中継する。
  - 動画のシークのために、Range リクエストに 206 で応答する。
  - path は `samples/` で始まるものだけを受け付ける。

## 点と矩形の聞き方 (POST /api/point)

- **入力:**
  - サンプルのとき: `{sample, question_id, mode?, thinking?}`。`images[].questions[]` から質問の `prompt` と `max` を取る。
  - 自分の写真のとき: `{image_b64, question, mode?, thinking?}`。
  - `mode` は `"point"` (点で指す。省略時) か `"box"` (矩形で囲む)。
- **プロンプト (point のとき):** 質問の文の後に、次をそのまま付ける。
  ```
  回答は JSON の配列だけで返してください: [{"point": [y, x], "label": "<日本語の短いラベル>"}, ...]
  - point は [y, x] の順で、画像の左上を 0、右下を 1000 に正規化した整数。対象の中心を指す。
  - 該当するものが 1 つもなければ、空の配列 [] を返す。最大 {max} 個。
  ```
- **プロンプト (box のとき):** 質問の文の後に、次をそのまま付ける。
  ```
  対象を点ではなく矩形で囲んで答えてください。回答は JSON の配列だけで返してください: [{"box_2d": [ymin, xmin, ymax, xmax], "label": "<日本語の短いラベル>"}, ...]
  - box_2d は対象を囲む矩形で、画像の左上を 0、右下を 1000 に正規化した整数 [ymin, xmin, ymax, xmax]。
  - 該当するものが 1 つもなければ、空の配列 [] を返す。最大 {max} 個。
  ```
- **出力:** `{model, mode, thinking, question, points:[{point:[y,x], label, box?}], count, latency_ms, score?, debug}`
  - box のときは、各要素に `box: [ymin,xmin,ymax,xmax]` (box_2d をそのまま) を入れ、`point` は矩形の中心にする。
  - score は、サンプルのときだけ付ける。`{hit, total, false}` で、`images[].truth` のうち `kind` が質問の `kind` と同じものに対して数える。point (box のときは矩形の中心) が truth の box `[ymin,xmin,ymax,xmax]` の中に入れば正解。
  - 画面には「N か所のうち M か所が正解」(外れがあれば「・外れ K 点」) と出し、box のときは矩形を番号とラベル付きで描く。

## 動画の成否の聞き方 (POST /api/video)

- **入力:** `{sample}`。`videos[]` から `task`・`checks`・`duration` を取る。
- **動画の渡し方:** `Part(file_data=FileData(file_uri="gs://robotics-handson-2026/" + sample, mime_type="video/mp4"), video_metadata=VideoMetadata(fps=4))`
- **プロンプト** (観察 → 確認項目 → 時刻の順。研究で、証拠が曖昧だと VLM は「成功」に偏ると分かっているため): 
  ```
  この映像 ({duration} 秒) は、ロボットセルで次の作業をしたところです: 「{task}」
  次の順に、映像で見えた事実だけに基づいて答えてください。
  1. observations: 映像の最後の時点で見えている状態を 1〜3 文で書く (対象物がどこにあるか、など)。
  2. checks: 次の確認項目のそれぞれについて、映像で確かめられたら "yes"、そうでなかったら "no"、映像からは判断できなければ "unclear" と答え、根拠 (何秒に何が見えたか) を書く。
     - {checks の 1 つ目}
     - …
  3. failure_time_seconds: "no" の項目があれば、その失敗が起きた時刻 (0〜{duration} 秒)。なければ null。
  推測で "yes" にしないでください。見えないこと、はっきりしないことは "unclear" にしてください。
  observations と evidence は日本語で書いてください。
  ```
- **response_schema:** observations (STRING) 、checks (ARRAY of {item, answer: enum yes/no/unclear, evidence}) 、failure_time_seconds (NUMBER, nullable)。
- **判定はコードで決める** (モデルに success / failure を言わせない): 
  - no が 1 つでもあれば `failure`
  - そうでなく、unclear があるか項目が足りなければ `uncertain` (画面では「人が確認」)
  - すべて yes なら `success`
  - failure_time_seconds は、failure のときだけ返す。
- **出力:** `{model, task, verdict, observations, checks, failure_time_seconds, latency_ms, debug}`

## 動かす (POST /api/act)

- ロボット API とのつなぎ方は、`cell_api.py` の先頭の「ER 2 とのつなぎ方」のとおりにする (メーカーの説明書)。`cell_api.py` と `cell_viewer.js` は変えない。

## debug の形 (すべての API)

- Gemini 呼び出しごとに `debug:[{label, model, latency_ms, request, response}]` を返す。
  - request: 送った contents と config。
  - response: `response.model_dump(mode="json", exclude_none=True)`。
- 画像・動画のバイト列は、`"<image/jpeg 204 KB>"` のような説明に置き換える。
- 画面右上の「🐞 デバッグ」をオンにすると、画面下に、直前の API の debug (考えた過程・リクエスト・レスポンス) を表示する。
