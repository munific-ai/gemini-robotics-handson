#!/usr/bin/env bash
# アカウント払い出しアプリを Cloud Run にデプロイする (Firestore も初回に作成)。
#   PASSCODE=合言葉 ADMIN_TOKEN=$(openssl rand -hex 16) ./deploy/deploy-issuer.sh
#
# ドメイン制約なしで公開するため --no-invoker-iam-check を使う (allUsers を IAM に追加しない)。
# 組織ポリシーで拒否された場合は、当日だけ管理者が次のどちらかを行う (scenario.md 4 章): 
#   - constraints/run.managed.requireInvokerIam をこのプロジェクトで無効にする
#   - constraints/iam.allowedPolicyMemberDomains を緩め、allUsers に roles/run.invoker を付ける
set -euo pipefail
source "$(dirname "$0")/common.sh"
: "${PASSCODE:?PASSCODE (合言葉) を指定してください}"
: "${ADMIN_TOKEN:?ADMIN_TOKEN を指定してください}"
SERVICE=${SERVICE:-handson-issuer}
SA="issuer@$PROJECT.iam.gserviceaccount.com"

gc services enable run.googleapis.com firestore.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com

if ! gc firestore databases describe --database='(default)' >/dev/null 2>&1; then
  gc firestore databases create --database='(default)' --location="$LOCATION" --type=firestore-native
fi
gc iam service-accounts describe "$SA" >/dev/null 2>&1 || gc iam service-accounts create issuer --display-name="Handson issuer"
# 作成直後のサービスアカウントは反映に少し時間がかかるので、再試行する
for i in 1 2 3 4 5 6; do
  gc projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$SA" --role=roles/datastore.user --condition=None --format=none && break
  echo "  サービスアカウントの反映を待っています ($i) "; sleep 10
done
gc storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$SA" --role=roles/storage.objectViewer --format=none
# ソースからのビルドは既定の Compute Engine サービスアカウントで動く。新しいプロジェクトでは権限がないことがあるので付与する
gc projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$(project_number)-compute@developer.gserviceaccount.com" \
  --role=roles/cloudbuild.builds.builder --condition=None --format=none

envf=$(mktemp); trap 'rm -f "$envf"' EXIT
python3 - "$envf" <<PY
import json, os, sys
env = {
  "PASSCODE": os.environ["PASSCODE"],
  "ADMIN_TOKEN": os.environ["ADMIN_TOKEN"],
  "POOL_START": os.environ.get("POOL_START", "1"),
  "POOL_END": os.environ.get("POOL_END", "245"),
  "RESERVED": os.environ.get("RESERVED", ""),
  "DOMAIN": "$DOMAIN",
  "HANDOUT_URL": "https://storage.cloud.google.com/$BUCKET/index.html",
  "SOUVENIR_URI": "gs://$BUCKET/souvenir/$SOUVENIR_NAME",
  "CLAIM_OPEN": os.environ.get("CLAIM_OPEN", "true"),
  "EVENT_TITLE": os.environ.get("EVENT_TITLE", "Gemini / AI 勉強会 ハンズオン"),
  "GOOGLE_CLOUD_PROJECT": "$PROJECT",
}
with open(sys.argv[1], "w") as f:
    for k, v in env.items():
        f.write(f"{k}: {json.dumps(v, ensure_ascii=False)}\n")
PY

gc run deploy "$SERVICE" --source "$HERE/issuer" --region "$LOCATION" --service-account "$SA" \
  --env-vars-file "$envf" --quiet --no-invoker-iam-check --max-instances 3 --concurrency 80 --cpu 1 --memory 512Mi
url=$(gc run services describe "$SERVICE" --region "$LOCATION" --format='value(status.url)')
echo "払い出しアプリ: $url"
echo "管理用 CSV  : $url/admin/claims.csv?token= (ADMIN_TOKEN) "
echo "受付の締め切り: CLAIM_OPEN=false で再デプロイ、または gcloud run services update $SERVICE --update-env-vars CLAIM_OPEN=false"
