#!/usr/bin/env bash
# イベント後の停止・削除。段階ごとに実行する。既定は DRY_RUN (何を消すかを表示するだけ)。
#
#   ./deploy/teardown.sh close          # 1. 受付を締め切る (お土産の配布は続ける)
#   ./deploy/teardown.sh pii            # 2. 払い出し記録 (メールアドレス) を削除する (先に claims.csv を保存)
#   ./deploy/teardown.sh access         # 3. 参加者の権限を外す (5 プロジェクトの IAM・バケットのドメイン閲覧)
#   ./deploy/teardown.sh issuer         # 4. 受付アプリを削除する (お土産の配布期間が終わったら)
#   ./deploy/teardown.sh all-data       # 5. データストア・バケット・Firestore を削除する (すべて片付けるとき)
#   CONFIRM=1 ./deploy/teardown.sh <段階>   # 実際に実行する
#
# 元に戻せない操作 (2・4・5) は、実行前に対象を表示する。プロジェクトそのものの削除はスクリプトでは行わない (scenario.md 6 章)。
# 当日だけ緩めた組織ポリシーを戻す手順も scenario.md 4 章にある。
set -euo pipefail
source "$(dirname "$0")/common.sh"
STAGE=${1:-}
CONFIRM=${CONFIRM:-0}
SERVICE=${SERVICE:-handson-issuer}
TOTAL=${TOTAL:-249}
ROLES=(roles/aiplatform.user roles/serviceusage.serviceUsageConsumer roles/discoveryengine.viewer)

TOKEN=""
run() {
  local shown="$*"
  [ -n "$TOKEN" ] && shown=${shown//$TOKEN/***}  # アクセストークンは表示しない
  if [ "$CONFIRM" = 1 ]; then echo "+ $shown"; "$@"; else echo "[DRY_RUN] $shown"; fi
}
irreversible() {
  echo "⚠ 次の操作は元に戻せません: $1"
  [ "$CONFIRM" = 1 ] || echo "   (CONFIRM=1 を付けると実行します) "
}

case "$STAGE" in
  close)
    run gcloud run services update "$SERVICE" --region "$LOCATION" --project "$PROJECT" --account "$ACCOUNT" --update-env-vars CLAIM_OPEN=false
    ;;
  pii)
    irreversible "Firestore の払い出し記録 (claims) と採番 (meta/counter) の削除"
    echo "  先に https:// (受付アプリ) /admin/claims.csv?token= (ADMIN_TOKEN) を保存してください。"
    [ "$CONFIRM" = 1 ] && CONFIRM=1 "$HERE/deploy/purge-issuer.sh" || "$HERE/deploy/purge-issuer.sh"
    ;;
  access)
    echo "${PROJECTS[*]} のそれぞれで user001〜user$(printf %03d "$TOTAL")@$DOMAIN から ${ROLES[*]} を外し、バケットの domain:$DOMAIN を外します。"
    pol=$(mktemp); trap 'rm -f "$pol"' EXIT
    for P in "${PROJECTS[@]}"; do
      echo "== $P"
      gcloud projects get-iam-policy "$P" --account "$ACCOUNT" --format=json > "$pol"
      USERS="$(for i in $(seq 1 "$TOTAL"); do printf 'user:user%03d@%s\n' "$i" "$DOMAIN"; done)" ROLES="${ROLES[*]}" python3 - "$pol" <<'PY'
import json, os, sys
p = json.load(open(sys.argv[1])); drop = set(os.environ["USERS"].split()); n = 0
for b in p.get("bindings", []):
    if b["role"] in os.environ["ROLES"].split() and "condition" not in b:
        before = len(b["members"]); b["members"] = [m for m in b["members"] if m not in drop]; n += before - len(b["members"])
p["bindings"] = [b for b in p.get("bindings", []) if b["members"]]
json.dump(p, open(sys.argv[1], "w")); print(f"  外す権限: {n} 件")
PY
      run gcloud projects set-iam-policy "$P" "$pol" --account "$ACCOUNT" --format=none
    done
    run gcloud storage buckets remove-iam-policy-binding "gs://$BUCKET" --member="domain:$DOMAIN" --role=roles/storage.objectViewer --project "$PROJECT" --account "$ACCOUNT"
    echo "  アカウント自体 (パスワード変更・無効化) は Google 管理コンソールで行ってください。"
    ;;
  issuer)
    irreversible "Cloud Run サービス $SERVICE、サービスアカウント issuer@、ソースからのビルドで作られたイメージ"
    run gcloud run services delete "$SERVICE" --region "$LOCATION" --project "$PROJECT" --account "$ACCOUNT" --quiet
    run gcloud iam service-accounts delete "issuer@$PROJECT.iam.gserviceaccount.com" --project "$PROJECT" --account "$ACCOUNT" --quiet
    run gcloud artifacts repositories delete cloud-run-source-deploy --location "$LOCATION" --project "$PROJECT" --account "$ACCOUNT" --quiet
    ;;
  all-data)
    irreversible "Agent Search のデータストア $DATASTORE_ID、バケット gs://$BUCKET (中身ごと) 、Firestore の (default) データベース"
    TOKEN=$(gcloud auth print-access-token --account "$ACCOUNT")
    DS="https://discoveryengine.googleapis.com/v1/projects/$PROJECT/locations/global/collections/default_collection/dataStores/$DATASTORE_ID"
    run curl -sS -X DELETE -H "Authorization: Bearer $TOKEN" -H "x-goog-user-project: $PROJECT" "$DS"
    run gcloud storage rm -r "gs://$BUCKET" --project "$PROJECT" --account "$ACCOUNT"
    run gcloud firestore databases delete --database='(default)' --project "$PROJECT" --account "$ACCOUNT" --quiet
    echo "  API を止める場合: gcloud services disable aiplatform.googleapis.com discoveryengine.googleapis.com run.googleapis.com --project $PROJECT"
    ;;
  *)
    sed -n '2,13p' "$0"; exit 1;;
esac
