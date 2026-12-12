#!/usr/bin/env bash
# 終了後の後片付け: 払い出し記録 (メールアドレス) を Firestore から削除する。
#   ./deploy/purge-issuer.sh            # 件数だけ表示
#   CONFIRM=1 ./deploy/purge-issuer.sh  # 削除する (先に /admin/claims.csv を保存しておくこと)
set -euo pipefail
source "$(dirname "$0")/common.sh"
cd "$HERE/issuer"
[ -x .venv/bin/python ] || { uv venv -q .venv && uv pip install -q -p .venv -r requirements.txt; }
GOOGLE_CLOUD_PROJECT=$PROJECT CONFIRM=${CONFIRM:-0} .venv/bin/python - <<'PY'
import os
from google.cloud import firestore
db = firestore.Client(project=os.environ["GOOGLE_CLOUD_PROJECT"])
docs = list(db.collection("claims").stream())
print(f"claims: {len(docs)} 件")
if os.environ["CONFIRM"] == "1":
    for d in docs:
        d.reference.delete()
    db.collection("meta").document("counter").delete()
    print("削除しました")
PY
