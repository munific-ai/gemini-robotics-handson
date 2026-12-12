# 講師用シナリオ: 製造業向け Gemini / AI 勉強会 ハンズオン

- **イベント:**  (主催団体) 様向け Gemini / AI 勉強会 ((開催日))。講演「製造・ロボティクス向けサービス紹介 & 活用事例」 (講演資料) の後、ワークショップ枠で行う。
- **題材: 「見て動かすロボットアシスタント」** (Antigravity CLI (agy) に作らせる)
  - **見る・確かめる:** Gemini Robotics ER 2 が、写真の質問に点や矩形で答え (正解の数を表示) 、動画で作業の成否を「観察 → 確認項目 → 判定」の順に判定する。判定はアプリのコードが決め、はっきりしないものは「人が確認」に回す。
  - **動かす (安全に):** ER 2 がロボット API (`cell_api.py`。安全層つき) を function calling で組み立て、写真の上のアームが動く。
  - **確かめて立て直す (上級編):** 失敗した動画を起点に、社内の手順書 (Agent Search) を引いて手順どおりに直させる。
- **環境:** プロジェクトは 5 つ (`robotics-handson`、`-2`〜`-5`) に分ける。ER 2 の上限が 1 プロジェクトあたり 200 回/分の固定値のため。割り当てはアカウント番号の剰余 (n → `(n-1) % 5 + 1` 番目) で、STEP 1 が自動で決める。バケット・受付アプリ・Agent Search は主プロジェクト `robotics-handson` にだけある。アカウントは `user001〜245@example.com` を当日に先着順で払い出し、`user246〜249` はスタッフ用に残す。
- **参加者の作業場所:** Cloud Shell のターミナル (agy) と、Web プレビュー (ポート 8080)。
- **当日に配るもの:** 受付アプリの URL と QR、合言葉と共通パスワード (スライドに表示)。手順書の URL は受付アプリの結果画面に出る (`https://storage.cloud.google.com/robotics-handson-2026/index.html`)。
- **持ち帰り:** 手順書のボタンからお土産 ZIP (手順書・プロンプト・ロボット API とモニタ画面・社内文書・サンプル・完成版のコード) をダウンロードし、`cloudshell download` で自作アプリを持ち帰る。後日は受付アプリの `/souvenir` から ZIP を配る。

---

## 1. v1 案と過去の開催からの変更点

| 項目 | 変更前 | 今回 | 理由 |
|---|---|---|---|
| 題材 | 写真・動画の解析 + 手順書 Q&A (v1) | 見る → 動かす (安全に) → 確かめて立て直す | ER 2 の実務の特徴である Tool Use (ロボットが呼べる関数を組み立てる) と、その正確さ・安全さを伝えるため |
| ER 2 の優位性 | 説明なし | 公式ベンチマーク (出典つき) と当日の実測。アプリ内の汎用 Gemini との比較は **v3 でやめた** | 試行で不評だったため (ER 2 が遅い回がある、失敗動画で ER 2 だけが「成功」と答える回がある、初心者には汎用 Gemini が「使えないモデル」に見える)。代わりに「正解の数」と「判定の根拠」を見せる |
| 動画の聞き方 (v3) | 「正しく完了しましたか」の 1 問 | 最後の状態の観察 → 物理的に確かめられる確認項目 (yes / no / unclear) → 失敗の時刻。判定はコードの規則 (no があれば失敗、unclear があれば人が確認) | VLM は証拠が曖昧だと「成功」に偏る (FailBench)。観察を先に書かせ、判定をモデルに任せない |
| agy の完了条件 (v3) | curl で返ってくればよい | 配布する `AGENTS.md` (規約) と `check.py` (受け入れテスト)。✖ が 0 件で完了、直すのは最大 3 回 | Antigravity のベストプラクティス「自分の仕事を確かめる手段を渡す」。作り直しと講師の個別対応を減らすため |
| 動画 | 工程のタイムライン | 成否判定 (成功したか・何秒で失敗したか) に絞る | ER 2 の得意分野 (success detection、moment finding) |
| 中身の見せ方 | なし | 🐞 デバッグ: 生のリクエスト・レスポンス・考えた過程 | ER 2 が何を受け取り、何を返したかを見せるため |
| RAG (Agent Search) | 手順書の Q&A 欄 (本編) | 上級編 B「より正確にするには？」。ER 2 が呼ぶツール `lookup_manual` にする | 本編の時間を守るため。「手順書がないと落下品を補充箱に戻す → 手順書を引くと NG 箱へ」の差が見せ場 |
| サンプル | 保護具なしの人物を含む | 人が写るものは、全員がヘルメット・安全メガネ・手袋・長袖・安全靴を着用。安全のデモは「保護具を着けた人の手が稼働中のセルに入る」 | 工場内で保護具なしの作業はあり得ないため (ユーザー指摘) |
| アカウントの配布 | 事前に配布 (過去の開催) | 当日、受付アプリでメールアドレスごとに先着順で払い出す (合言葉つき) | 事前に配布できないため |
| プロジェクト | 5 つ (過去の開催、50 人ずつ) | 5 つ (アカウント番号の剰余で割り当て。先着順に払い出しても均等になる) | ER 2 の上限が 1 プロジェクトあたり 200 回/分の固定値のため (Gemini 4 は組織単位の共有枠で、分けても増えない) |
| 手順書のドメイン制約 | — | 外さない | 払い出したアカウントでログインしてから開くため |

Antigravity Robotics Plugin (google-deepmind/robotics-antigravity-plugin) は、参加者には使わせない。スキルの多くが MuJoCo や実機向けで、Gemini の呼び出しも `GEMINI_API_KEY` 前提のため。STEP 2 の待ち時間に、スライドで紹介する (slides-notes.md)。

---

## 2. タイムテーブル (65 分 + バッファ 10 分)

参加者には STEP 0〜1 を開始前の着席時に進めてもらう。受付アプリの QR は、入場時から投影しておく。

| 時刻 | 内容 | 参加者の操作 |
|---|---|---|
| 0:00–0:08 | **受付と準備**: QR → メールアドレスと合言葉 → アカウント → シークレット ウィンドウでログイン → 手順書 → STEP 0–1 | 受付アプリ、Cloud Shell |
| 0:08–0:12 | **作るものと ER 2 の勘所** (slides-notes.md の 2〜3 章)。公式ベンチマークで「何が強いか」を示す | 聞く |
| 0:12–0:30 | **STEP 2 見る・確かめる**: AGENTS.md・check.py・REQUEST.md → agy (check.py が通るまで自動) → 質問ボタン・点と矩形・正解の数・動画の判定と根拠・🐞。待ち時間に Robotics Plugin などを紹介 | 貼る → 待つ → 試す |
| 0:30–0:45 | **STEP 3 動かす**: `cell_api.py` と `cell_viewer.js` を取ってくる → `/clear` → Tool Use の追加 → 通常のシーンを実行 | 貼る → 実行 (10 秒前後) |
| 0:45–0:55 | **STEP 4 試す**: 人の手のシーン、危険な指示、落下品のシーン、自分の写真、同じ動画を 2〜3 回判定 (ゆらぎ) | 試す |
| 0:55–1:05 | **お土産とまとめ**: ZIP と自作アプリのダウンロード → 上級編 (持ち帰り課題) の紹介 → 講演 p26 の Next Actions へ | ダウンロード |
| 1:05–1:15 | バッファ (遅れの吸収、質疑) | |

**上級編を本編に入れる条件:** リハーサルで STEP 2〜3 が 25 分以内に収まったら、0:45 からの STEP 4 の代わりに、上級編 B (RAG) を全員で行う。収まらなければ、講師が参照実装で上級編 A・B をデモする (3 分)。

### STEP 2 の見どころ (生成の待ち時間に話すこと)

- **人が決めるのは「何を作るか」と「何ができたら完了か」だけ:** REQUEST.md (何を作るか) 、AGENTS.md (規約: モデル ID、考える深さ、座標の順序 `[y, x]` と 0〜1000、AI への聞き方) 、check.py (完了条件)。実装と、テストが通るまでの直しは AI に任せる。
- **ER 2 の返事は JSON:** 講演 p12〜13 の「構造化出力 → 既存設備へ接続」と同じ。今日は画面に描き、STEP 3 ではロボット API の引数になる。
- **待ち時間のネタ:** Robotics Plugin (slides-notes.md の 6 章) と公式ベンチマーク。
- **できあがったら:**
  - **画像:** 「ロボットセル (真上から)」で質問ボタンを押す。「13 か所のうち 13 か所が正解」と、点の速さ (1〜2 秒) を見せる。続けて「▭ 矩形で囲む」に切り替え、同じ質問でボルトを 1 本ずつ囲ませる (box_2d)。右上の「考える深さ」を high にすると遅くなることも見せられる。ポインティングは ER 2 の得意分野 (考える深さは最小で十分)。
  - **動画:** 成功・落下・締め忘れの 3 本を判定する。見せたいのは判定そのものより**根拠**: 最後の状態の観察と、確認項目ごとの ✔ / ✖ と秒。「AI の『成功しました』をうのみにせず、根拠を出させ、判定の規則はコードで決め、迷うものは人へ」が、現場で AI に判定させるときの基本形、と話す。
  - **汎用 Gemini との関係を聞かれたら:** 比べて優劣をつけるものではなく、役割が違う。今日もアプリを作っている agy の中身は汎用の Gemini 4。ER 2 は「見て・指して・ロボットの手順を組む」部分に特化した、速くて小さいモデル。
  - **🐞:** 0〜1000 の座標と、考えた過程が見えることを確かめる。

### STEP 3 の見どころ

- **ER 2 が手順を組み立てる:** 「異物を NG 箱へ・補充」の 1 文から、ER 2 は 20 回前後の操作 (approach → grasp → close → approach …) を、1 つの物ごとに 1 回の応答にまとめて組み立てる (Gemini の呼び出しは 2〜3 回、約 6 秒)。把持の成功率 100%。まとめて呼んでも、途中で安全層が拒否すれば残りは実行されず、ER 2 が立て直す。
- **2 段の安全:** ER 2 自身の判断 (人の手 → 動かずに作業者を呼ぶ) に加え、`cell_api` の安全層が、立入禁止区域・空中で離すなどを拒否する。拒否は ER 2 に返り、ER 2 が立て直す (講演 p11 ④・p14 Step 3)。
- **実機へのつなぎ方:** `cell_api.py` の関数の中身を、自社のロボット・PLC の API に置き換えれば同じ構造になる。ただし安全層は実機では安全コントローラが担い、物理的な安全対策は必須、と必ず添える。

### STEP 4 と締め

- **人の手・危険な指示:** ER 2 が止まることを体験してもらう (公式: 安全指示への追従 97.9%)。危険な指示は、人の手のシーンと組み合わせる (⚠ ボタンでシーンも切り替わる)。人が写っていない画像だと「人がいない」と見て進めることがある、と正直に伝え、だから 2 段目の安全層が要る、とつなげる。
- **落下品:** 手順書なしの ER 2 は、落下品を補充箱に戻すことが多い → 上級編 B (RAG) の動機づけ。
- **社外秘の写真は使わない:** 必ず口頭でも伝える。
- **締め:** 講演 p26 の Action 2 (API / Antigravity ハンズオン) を今日やった、という位置づけ。次は Action 1 (ユースケース選定) と Action 3 (PoC)。

### 代わりの手順に切り替える基準

- **0:27 の時点で、STEP 2 の画面が開けない人が 2 割を超えたら:** 手順書の「15 分たっても画面が開けないとき」を投影する。まず 502 の 1 行 (サーバー再起動) 、次に代わりのモデルで作り直す。
- **0:27 の時点で、agy が check.py の ✖ を残して止まっている人が多いとき:** 手順書の「agy が ✖ を残したまま終わったとき」を投影する (check.py の出力を貼って直させる)。動画の ⚠ (人が確認) は直さなくてよい、と口頭で伝える。
- **0:42 の時点で、STEP 3 が動かない人が多いとき:** 講師が参照実装で STEP 3 と STEP 4 の安全のデモ (人の手・危険な指示) を見せる。参加者は、自分の STEP 2 の画面で、動画の根拠を読んだり、同じ動画を繰り返し判定したりする。
- **429 が多発したら:** アプリは自動で再試行し (指数関数的バックオフ、最大約 1 分) 、それでもだめなら黄色の「混み合っています」を出す。1〜2 分待って再実行してもらう。agy に直させない (check.py は終了コード 2 で「混雑で確かめられなかった」と出す)。講師は主プロジェクトの参照実装でデモを続ける。

---

## 3. 口頭で使ってよい数字と、使わない数字

| 話題 | 正しい言い方 | 出典 |
|---|---|---|
| ER 2 の位置づけ | `gemini-robotics-er-2-preview` (プレビュー版)。Vertex AI では `global` のみ。Live API (streaming) は Gemini API (AI Studio) だけで、Vertex では使えない | docs.cloud.google.com/…/robotics-er-2、ai.google.dev/…/robotics-streaming |
| 他社・汎用モデルとの比較 (公式) | 成功判定 (画像) 87.7、成功判定 (動画) 82.4、ERQA 78.5、計器の読み取り 65.7、進捗の分類 57.4。いずれも、比較対象 (Opus 5 / GPT 5.6 Sol / ER 1.6 / Gemini 3.6 Flash) の中で最高 | Gemini Robotics ER 2 ブログ (2026/7/30) |
| 速さ | 「大きなモデルに近い性能を、数分の 1 の計算量・4 倍の実行速度で」 | 同上 |
| 安全 (公式) | 安全指示への追従 97.9 (Opus 5 は 95.9、GPT 5.6 Sol は 91.4) 、人との距離 1 m の判定 93.0 (同じく 77.1、83.4) | 同上 |
| 安全 (安全性レポート) | 距離の誤差 0.36 m (GPT 5.5 は 0.53、Opus 4.8 は 0.54)。Tool Use の安全指示への追従 89.1 (GPT 5.5 は 72.2)。安全ツールの呼び出しは各社 100% | Gemini Robotics 2 Safety Report (2026/7/29) |
| 当日の実測 | slides-assets/bench-results.md の値 (サンプルが少ないので「参考値」と添える) | deploy/bench.py |
| 座標 | 0〜1000 に正規化、`[y, x]` の順。箱は `box_2d:[ymin,xmin,ymax,xmax]` (講演 p12〜13) と `{y,x,y2,x2}` (ER 2 ドキュメント) の 2 通り | spatial.md.txt |

**使わない・混ぜないこと**
- moment finding (何秒で完了したか) で「最高」とは言わない。公式のグラフでは Opus 5 の方が上に見える。
- ブログ (Opus 5 / GPT 5.6 Sol) と安全性レポート (Opus 4.8 / GPT 5.5) は比較対象のバージョンが違う。1 枚のスライドに混ぜない。
- ポインティングの数値 (Point-Bench など) は ER 1.5 の技術レポートにしかない。ER 2 の数値として言わない。
- 講演資料の成功率 (96% など) を、ER 2 単体の性能として言わない。
- 公式の注意も必ず言う: 「ER 2 は安全上重要な用途には使わない」「物理的な安全対策と併用する」。

---

## 4. 講師の準備 (当日まで)

コマンドはすべてリポジトリの直下で実行する。共通の設定は `deploy/common.sh` にある。ローカルで Vertex を呼ぶときは、`GOOGLE_CLOUD_QUOTA_PROJECT=robotics-handson` を付ける (ADC の quota project が別のプロジェクトだと 403 になる)。

| 作業 | コマンド |
|---|---|---|
| API の有効化・参加者の権限 | `./deploy/assign-agy-roles.sh` |
| バケット・閲覧権限・公開 | `GRANT=1 ./deploy/publish.sh` |
| サンプルの生成 | `deploy/gen-samples.py` |
| データストアと取り込み | `./deploy/setup-search.sh` |
| 受付アプリ | `./deploy/deploy-issuer.sh` |
| 参加者用のプロジェクト (`-2`〜`-5`) | `./deploy/setup-projects.sh` |
| サービスエージェントへのバケットの閲覧権限 | `GRANT_AGENTS=1 ./deploy/publish.sh` |

- **ER 2 の上限の引き上げ申請:** Cloud コンソールの「IAM と管理 → 割り当て」で `GlobalGenerateContentRequestsPerMinutePerProjectPerBaseModel` (base_model = `gemini-robotics-er-2-preview`) を 5 プロジェクトそれぞれで申請する。コマンドなら: 

   ```bash
   for p in robotics-handson robotics-handson-{2..5}; do
     gcloud beta quotas preferences create --project=$p --service=aiplatform.googleapis.com \
       --billing-project=$p \
       --quota-id=GlobalGenerateContentRequestsPerMinutePerProjectPerBaseModel \
       --dimensions=base_model=gemini-robotics-er-2-preview --preferred-value=600 \
       --justification="Hands-on workshop on (event date), about 20 concurrent participants per project" \
       --email= (管理者のメールアドレス)
   done
   ```

   プレビュー版のため通らないこともある。通らなくても、負荷試験では 1 プロジェクト 40 人 (想定の 2 倍) まで、再試行し尽くした失敗は 0.3% だった (7 章)。
- **参加者の権限を付ける (当日の直前):** `./deploy/assign-agy-roles.sh` (5 プロジェクトに剰余で割り当て。`DRY_RUN=1` で割り当てだけ表示)。

1. **合言葉を本番の値に変えて、受付アプリをデプロイし直す** (`.secrets/issuer.env` を書き換えてから、次のコマンドを実行する)

   ```bash
   set -a; . .secrets/issuer.env; set +a
   RESERVED=246-249 EVENT_TITLE=" (主催団体) 様向け Gemini / AI 勉強会 ハンズオン" ./deploy/deploy-issuer.sh
   ```

   - 表示された URL を QR にしてスライドに貼り、ADMIN_TOKEN を控えておく。
   - **組織ポリシーで拒否された場合** (当日だけ管理者が緩め、終了後に戻す): 

     ```bash
     P=robotics-handson
     # A. 「Cloud Run は IAM チェック必須」を、このプロジェクトだけ無効にする
     printf 'name: projects/%s/policies/run.managed.requireInvokerIam\nspec:\n  rules:\n  - enforce: false\n' "$P" > /tmp/p1.yaml
     gcloud org-policies set-policy /tmp/p1.yaml
     #    → もう一度 deploy-issuer.sh を実行する
     # B. それでも駄目なら、allUsers を許可して invoker を付ける
     printf 'name: projects/%s/policies/iam.allowedPolicyMemberDomains\nspec:\n  rules:\n  - allowAll: true\n' "$P" > /tmp/p2.yaml
     gcloud org-policies set-policy /tmp/p2.yaml
     gcloud run services add-iam-policy-binding handson-issuer --region asia-northeast1 --member=allUsers --role=roles/run.invoker --project "$P"
     # 終了後に戻す (プロジェクトのポリシーを消して、組織の設定を継承させる)
     gcloud run services remove-iam-policy-binding handson-issuer --region asia-northeast1 --member=allUsers --role=roles/run.invoker --project "$P"
     gcloud org-policies delete run.managed.requireInvokerIam --project "$P"
     gcloud org-policies delete iam.allowedPolicyMemberDomains --project "$P"
     ```

2. **リハーサルをする** (スタッフ用の user246〜249 で。feasibility.md の 3 章)
   - 受付 → ログイン → 手順書 → STEP 0〜4 → お土産、の順に通す。
   - STEP 2 は設定 A・B・C をそれぞれ実測し、7 章に記録する。最速で一発で動いたものを本命にし、prompts.md の表と STEP 2 のコマンドを直して `./deploy/publish.sh` を実行する (手順書は自動で組み立て直される)。
   - STEP 3 が 15 分に収まるかを測る。収まらなければ、上級編との入れ替え (2 章) を判断する。
3. **スライドの図・グラフを更新する** (実測の値を更新したとき)

   ```bash
   cd reference/app
   GOOGLE_CLOUD_QUOTA_PROJECT=robotics-handson .venv/bin/python ../../deploy/bench.py
   ACT=1 ONLY_ACT=1 RUNS=2 GOOGLE_CLOUD_QUOTA_PROJECT=robotics-handson .venv/bin/python ../../deploy/bench.py
   .venv/bin/python ../../deploy/make-slide-assets.py
   ```

4. **講師の参照実装を動かせるようにしておく** (バックアップデモ)

   ```bash
   cd reference/app && uv venv .venv && uv pip install -p .venv -r requirements.txt
   GOOGLE_CLOUD_PROJECT=robotics-handson GOOGLE_CLOUD_QUOTA_PROJECT=robotics-handson .venv/bin/python main.py
   ```

**注意:** agy を早く起動しすぎないこと。過去の開催では、起動から 45〜50 分後に ADC の認証エラーが出た。STEP 1 は `agy --version` までにとどめ、agy の起動は STEP 2 で行う。

---

## 5. 当日の運用

- **受付:**
  - 同じメールアドレスなら、何度入れても同じアカウントが出る。受付ページを開き直せば結果が残っている (localStorage)。
  - 合言葉の全角・半角、大文字・小文字の違いは無視する。
- **アカウントが尽きたら:**「スタッフにお声がけください」と出る。スタッフ用の user246〜249 を口頭で渡す。
- **払い出し状況の確認:** `https:// (受付アプリ) /admin/claims.csv?token= (ADMIN_TOKEN) `
- **受付の締め切り** (開始から 20 分後が目安): `./deploy/teardown.sh close` (`CONFIRM=1` を付けて実行)。締め切った後も `/souvenir` は使える。

---

## 6. 後片付け (`deploy/teardown.sh`。既定は表示だけ、`CONFIRM=1` で実行)

| 時期 | 段階 | 内容 |
|---|---|---|
| 終了直後 | `close` | 受付を締め切る (お土産の配布は続ける)。当日だけ緩めた組織ポリシーを戻す (4 章) |
| 終了後すぐ | `pii` | 管理 CSV を保存してから、Firestore の払い出し記録 (メールアドレス) を削除する |
| 終了後すぐ | `access` | user001〜249 から 3 つのロールを外し、バケットの `domain:example.com` を外す。Google 管理コンソールで、アカウントのパスワード変更または無効化を行う |
| お土産の配布期間の後 | `issuer` | 受付アプリ・サービスアカウント・ビルドのイメージを削除する |
| すべて片付けるとき | `all-data` | データストア・バケット (中身ごと) ・Firestore を削除する。プロジェクトごと消す場合は `gcloud projects delete robotics-handson` (手作業) |
