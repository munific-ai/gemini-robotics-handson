#!/usr/bin/env bash
# 参加者を分散させる GCP プロジェクト (common.sh の PROJECTS) を用意する。何度実行してもよい。
# Gemini Robotics ER 2 の quota は 1 プロジェクトあたり 200 RPM の固定値なので、100 人を 5 プロジェクトに分ける。
#
#   ./deploy/setup-projects.sh
#
# 各プロジェクトで行うこと
#   1. なければ組織 ORG の下に作る (ID が取れないときはそこで止まる。別の ID にはしない)
#   2. 課金アカウント BILLING に紐づける
#   3. API を有効にする (aiplatform・cloudshell・discoveryengine・storage)
#   4. Vertex AI のサービスエージェントを作る (バケットの gs:// 動画を読ませるため。権限は GRANT_AGENTS=1 ./deploy/publish.sh)
# 参加者の IAM はここでは付けない (当日の直前に ./deploy/assign-agy-roles.sh)。
set -euo pipefail
source "$(dirname "$0")/common.sh"

ORG=${ORG:-783023288759}
BILLING=${BILLING:-01D0E6-36C902-95F47E}
APIS=(aiplatform.googleapis.com cloudshell.googleapis.com discoveryengine.googleapis.com storage.googleapis.com)

for P in "${PROJECTS[@]}"; do
  echo "== $P"
  if gcloud projects describe "$P" --account "$ACCOUNT" --format='value(projectId)' >/dev/null 2>&1; then
    echo "  既にあります"
  elif ! gcloud projects create "$P" --organization "$ORG" --account "$ACCOUNT"; then
    echo "✗ $P を作れませんでした (ID が他で使われている可能性があります)。ここで止めます。" >&2
    exit 1
  fi
  gcloud billing projects link "$P" --billing-account "$BILLING" --account "$ACCOUNT" --format=none
  gcloud services enable "${APIS[@]}" --project "$P" --account "$ACCOUNT"
  gcloud beta services identity create --service=aiplatform.googleapis.com --project "$P" --account "$ACCOUNT" --format=none
  echo "  OK (課金・API・Vertex AI サービスエージェント) "
done
