# 各スクリプト共通の設定。環境変数で上書きできる。
PROJECT=${PROJECT:-robotics-handson}   # 主プロジェクト (バケット・受付アプリ・Agent Search)
# 参加者を分散させるプロジェクト (ER 2 の quota は 1 プロジェクトあたり 200 RPM 固定)。先頭は主プロジェクト。
PROJECTS=(${PROJECTS:-robotics-handson robotics-handson-2 robotics-handson-3 robotics-handson-4 robotics-handson-5})
ACCOUNT=${ACCOUNT:-$(gcloud config get-value account 2>/dev/null)}   # 管理者のアカウント (既定は gcloud の現在のアカウント)
DOMAIN=${DOMAIN:-example.com}
BUCKET=${BUCKET:-robotics-handson-2026}
LOCATION=${LOCATION:-asia-northeast1}        # バケット・Cloud Run・Firestore
DATASTORE_ID=${DATASTORE_ID:-factory-manuals}
SOUVENIR_NAME=${SOUVENIR_NAME:-robotics-handson-souvenir.zip}
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
gc() { gcloud --project "$PROJECT" --account "$ACCOUNT" "$@"; }
project_number() { gc projects describe "$PROJECT" --format='value(projectNumber)'; }
# 参加者 userN の割り当て先。先着順に払い出すので剰余で均等に分ける (手順書 STEP 1 と同じ式)。
project_for() { echo "${PROJECTS[$(((10#$1 - 1) % ${#PROJECTS[@]} ))]}"; }
