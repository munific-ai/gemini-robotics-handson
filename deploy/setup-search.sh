#!/usr/bin/env bash
# Agent Search (Agent Search) のデータストアを、参加者のプロジェクト (PROJECTS の 5 つ) それぞれに作り、
# GCS の手順書 (manuals/*.html) を取り込む。
# 参加者のアプリは自分のプロジェクト (GOOGLE_CLOUD_PROJECT) のデータストアを検索する。プロジェクトをまたぐと
# 権限と quota project の組み合わせで 403 になりやすいので、各プロジェクトに同じデータストアを置く。
#   ./deploy/setup-search.sh                                   # 5 つすべて: 作成 → 取り込み
#   IMPORT_ONLY=1 ./deploy/setup-search.sh                     # 取り込みだけやり直す
#   SEARCH_PROJECTS=robotics-handson-3 ./deploy/setup-search.sh  # 1 つだけ
# 事前に publish.sh で manuals/ をアップロードしておくこと。参加者の検索権限は assign-agy-roles.sh で付ける。
set -euo pipefail
source "$(dirname "$0")/common.sh"

API=https://discoveryengine.googleapis.com/v1
TOKEN=$(gcloud auth print-access-token --account "$ACCOUNT")
call() { curl -sS -H "Authorization: Bearer $TOKEN" -H "x-goog-user-project: $PROJECT" -H "Content-Type: application/json" "$@"; }

# 長時間の操作 (LRO) の完了を待つ。JSON を解析して判定する。
# 作成の操作は 404 を返すことがあるため、その場合はリソース ($2) ができたかどうかで判定する。
wait_op() {
  local name=$1 resource=${2:-}
  for _ in $(seq 1 90); do
    local r; r=$(call "$API/$name")
    local st; st=$(echo "$r" | python3 -c 'import json,sys
d=json.load(sys.stdin)
if d.get("error", {}).get("code") == 404: print("notfound")
elif d.get("done"): print("error" if "error" in d else "done")
else: print("running")')
    case "$st" in
      done) echo "$r" | python3 -c 'import json,sys; m=json.load(sys.stdin).get("metadata",{}); print("  完了", {k:m[k] for k in m if k.endswith("Count")})'; return 0;;
      error) echo "$r"; return 1;;
      notfound)
        if [ -n "$resource" ] && call "$API/$resource" | grep -q '"name"'; then echo "  完了 ($resource) "; return 0; fi;;
    esac
    sleep 10
  done
  echo "  タイムアウト: $name"; return 1
}

for PROJECT in ${SEARCH_PROJECTS:-${PROJECTS[@]}}; do
  echo "== $PROJECT"
  PARENT="projects/$PROJECT/locations/global/collections/default_collection"
  DS="$PARENT/dataStores/$DATASTORE_ID"
  gc services enable discoveryengine.googleapis.com
  # 取り込み時に Discovery Engine のサービスエージェントが中間バケットを作れるようにする (自動で付かないことがある)
  PN=$(project_number)
  AGENT="serviceAccount:service-$PN@gcp-sa-discoveryengine.iam.gserviceaccount.com"
  gc beta services identity create --service=discoveryengine.googleapis.com --format=none || true
  gc projects add-iam-policy-binding "$PROJECT" --member="$AGENT" --role=roles/discoveryengine.serviceAgent --condition=None --format=none
  # 手順書のバケット (主プロジェクト) を、このプロジェクトのサービスエージェントが読めるようにする
  gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --account "$ACCOUNT" --member="$AGENT" --role=roles/storage.objectViewer --format=none

  if [ "${IMPORT_ONLY:-0}" != 1 ]; then
    if call "$API/$DS" | grep -q '"name"'; then
      echo "データストアは作成済みです: $DS"
    else
      echo "データストアを作成します: $DS"
      r=$(call -X POST "$API/$PARENT/dataStores?dataStoreId=$DATASTORE_ID" -d '{
        "displayName": "工場の手順書 (ハンズオン用・架空) ",
        "industryVertical": "GENERIC",
        "solutionTypes": ["SOLUTION_TYPE_SEARCH"],
        "contentConfig": "CONTENT_REQUIRED"
      }')
      echo "$r" | grep -q '"name"' || { echo "$r"; exit 1; }
      op=$(echo "$r" | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])')
      case "$op" in */operations/*) wait_op "$op" "$DS";; esac
    fi
  fi

  echo "gs://$BUCKET/manuals/*.html を取り込みます"
  r=$(call -X POST "$API/$DS/branches/default_branch/documents:import" -d "{
    \"gcsSource\": {\"inputUris\": [\"gs://$BUCKET/manuals/*.html\"], \"dataSchema\": \"content\"},
    \"reconciliationMode\": \"FULL\"
  }")
  op=$(echo "$r" | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])') || { echo "$r"; exit 1; }
  wait_op "$op"
  echo "DATASTORE=projects/$(project_number)/locations/global/collections/default_collection/dataStores/$DATASTORE_ID (grounding ではプロジェクト番号で指定する) "
done
