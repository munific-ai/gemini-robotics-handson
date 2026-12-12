#!/usr/bin/env bash
# 各プロジェクトで、そこに割り当てた参加者 (user001〜TOTAL) に権限を追加する。
# 割り当ては common.sh の project_for (userN → PROJECTS[(N-1)%5]。先着順の払い出しなので剰余で均等に分ける)。
# 手順書 STEP 1 も同じ式で、ログイン中のアカウントからプロジェクトを決める。
# プロジェクト・API・サービスエージェントは ./deploy/setup-projects.sh で先に用意しておく。
#
#   DRY_RUN=1 ./deploy/assign-agy-roles.sh   # 割り当てだけ表示
#   ./deploy/assign-agy-roles.sh             # 当日の直前に実行する
#   PRUNE=1 ./deploy/assign-agy-roles.sh     # あわせて、割り当て先以外のプロジェクトにある参加者の権限 (下の 3 つ) を外す
#                                            # (別のプロジェクトが見えると、Cloud Shell やアプリがそちらを使ってしまうため)
#
# 付与するもの
#   割り当て先のプロジェクト
#     roles/aiplatform.user                    … アプリからの Gemini (ER 2) 呼び出しと、agy の Pay As You Go (ADC)
#     roles/serviceusage.serviceUsageConsumer  … ADC で割り当て先を quota project にするため
#     roles/discoveryengine.viewer             … 上級編 B: そのプロジェクトのデータストア factory-manuals を検索するため
#                                                  (データストアは setup-search.sh で 5 つのプロジェクトそれぞれに作る)
# バケットのドメイン閲覧 (domain:) はここでは付けない (GRANT=1 ./deploy/publish.sh)。
set -euo pipefail
source "$(dirname "$0")/common.sh"

TOTAL=${TOTAL:-249}
DRY_RUN=${DRY_RUN:-0}
PRUNE=${PRUNE:-0}
ROLES=(roles/aiplatform.user roles/serviceusage.serviceUsageConsumer roles/discoveryengine.viewer)

# IAM はプロジェクトごとに 1 回の get → set でまとめて付与する (etag で競合を検出)
grant() {  # grant <project> <users (改行区切り) > <roles...>
  local p=$1 users=$2; shift 2
  local pol; pol=$(mktemp)
  gcloud projects get-iam-policy "$p" --account "$ACCOUNT" --format=json > "$pol"
  USERS="$users" ROLES="$*" PRUNE="$PRUNE" DOMAIN="$DOMAIN" python3 - "$pol" <<'PY'
import json, os, re, sys
p = json.load(open(sys.argv[1]))
want = ["user:" + u for u in os.environ["USERS"].split()]
participant = re.compile(r"^user:user\d+@" + re.escape(os.environ["DOMAIN"]) + "$")
for role in os.environ["ROLES"].split():
    b = next((b for b in p.setdefault("bindings", []) if b["role"] == role and "condition" not in b), None)
    if b is None:
        b = {"role": role, "members": []}; p["bindings"].append(b)
    before = set(b["members"])
    keep = {m for m in before if os.environ["PRUNE"] != "1" or not participant.match(m)}
    b["members"] = sorted(keep | set(want))
    gone = before - set(b["members"])
    if gone:
        print(f"  外しました: {role} から {len(gone)} 人 ({', '.join(sorted(m[5:12] for m in gone)[:5])} …)")
p["bindings"] = [b for b in p["bindings"] if b["members"]]
json.dump(p, open(sys.argv[1], "w"))
PY
  gcloud projects set-iam-policy "$p" "$pol" --account "$ACCOUNT" --format=none
  rm -f "$pol"
  echo "  付与しました: $*"
}

for P in "${PROJECTS[@]}"; do
  users=$(for i in $(seq 1 "$TOTAL"); do [ "$(project_for "$i")" = "$P" ] && printf 'user%03d@%s\n' "$i" "$DOMAIN"; done || true)
  n=$(echo "$users" | grep -c . || true)
  echo "== $P : $n 人 ($(echo "$users" | head -3 | cut -d@ -f1 | paste -sd, -) … $(echo "$users" | tail -1 | cut -d@ -f1)) "
  [ "$DRY_RUN" = 1 ] && continue
  grant "$P" "$users" "${ROLES[@]}"
done

