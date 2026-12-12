#!/usr/bin/env bash
# 手順書・サンプル・ロボット API とモニタ画面 (tools/) ・社内文書・お土産 ZIP を GCS にアップロードする。
#   初回: GRANT_AGENTS=1 ./deploy/publish.sh    (バケット作成とサービスエージェントへの閲覧権限)
#   当日の直前: GRANT=1 ./deploy/publish.sh      (参加者のドメインに閲覧権限)
#   2 回目以降: ./deploy/publish.sh              (中身だけ更新。no-cache なので当日の修正もすぐ反映される)
#
# 閲覧権限 (バケットの roles/storage.objectViewer)
#   GRANT_AGENTS=1
#     Vertex AI のサービスエージェント (PROJECTS の 5 つ) … 各プロジェクトの Gemini に gs:// の動画 URI を渡すため
#      (Discovery Engine のサービスエージェントへの閲覧権限は setup-search.sh が 5 つのプロジェクト分を付ける)
#   GRANT=1
#     domain:example.com                                 … 手順書をブラウザで開く／アプリが ADC でサンプルを読む
#      (バケット名や中身を他のイベントの参加者に見せないため、当日の直前まで付けない)
set -euo pipefail
source "$(dirname "$0")/common.sh"
cd "$HERE"

if ! gc storage buckets describe "gs://$BUCKET" --format="value(name)" >/dev/null 2>&1; then
  gc storage buckets create "gs://$BUCKET" --location "$LOCATION" --uniform-bucket-level-access --public-access-prevention
fi

if [ "${GRANT_AGENTS:-0}" = 1 ]; then
  members=()
  for P in "${PROJECTS[@]}"; do
    gcloud beta services identity create --service=aiplatform.googleapis.com --project "$P" --account "$ACCOUNT" --format=none
    PN=$(gcloud projects describe "$P" --account "$ACCOUNT" --format='value(projectNumber)')
    members+=("serviceAccount:service-$PN@gcp-sa-aiplatform.iam.gserviceaccount.com")
  done
  gc beta services identity create --service=discoveryengine.googleapis.com --format=none || true
  members+=("serviceAccount:service-$(project_number)@gcp-sa-discoveryengine.iam.gserviceaccount.com")
  for m in "${members[@]}"; do
    gc storage buckets add-iam-policy-binding "gs://$BUCKET" --member="$m" --role=roles/storage.objectViewer --format=none
  done
fi

if [ "${GRANT:-0}" = 1 ]; then
  gc storage buckets add-iam-policy-binding "gs://$BUCKET" --member="domain:$DOMAIN" --role=roles/storage.objectViewer --format=none
fi

python3 "$HERE/deploy/build-site.py"   # 先に手順書を作る (お土産 ZIP にも同じものを入れるため)
"$HERE/deploy/build-souvenir.sh"

cp_nc() { gc storage cp "$@" --cache-control="no-cache"; }
cp_nc site/index.html "gs://$BUCKET/index.html" --content-type="text/html; charset=utf-8"
cp_nc data/samples/samples.json "gs://$BUCKET/samples/samples.json" --content-type="application/json; charset=utf-8"
[ -n "$(ls data/samples/images 2>/dev/null)" ] && gc storage rsync data/samples/images "gs://$BUCKET/samples/images" --cache-control="no-cache"
[ -n "$(ls data/samples/videos 2>/dev/null)" ] && gc storage rsync data/samples/videos "gs://$BUCKET/samples/videos" --cache-control="no-cache"
cp_nc data/tools/cell_api.py "gs://$BUCKET/tools/cell_api.py" --content-type="text/x-python; charset=utf-8"
cp_nc data/tools/cell_viewer.js "gs://$BUCKET/tools/cell_viewer.js" --content-type="text/javascript; charset=utf-8"
cp_nc data/tools/AGENTS.md "gs://$BUCKET/tools/AGENTS.md" --content-type="text/markdown; charset=utf-8"
cp_nc data/tools/check.py "gs://$BUCKET/tools/check.py" --content-type="text/x-python; charset=utf-8"
for f in data/manuals/*.html; do cp_nc "$f" "gs://$BUCKET/manuals/$(basename "$f")" --content-type="text/html; charset=utf-8"; done
cp_nc "dist/$SOUVENIR_NAME" "gs://$BUCKET/souvenir/$SOUVENIR_NAME" --content-type="application/zip"

echo "手順書 ($DOMAIN でログインして開く): https://storage.cloud.google.com/$BUCKET/index.html"
echo "手順書を更新したときは ./deploy/setup-search.sh で取り込み直してください (IMPORT_ONLY=1) "
