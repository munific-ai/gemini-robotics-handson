#!/usr/bin/env bash
# お土産 ZIP を dist/ に作る。自分のプロジェクトでハンズオンを再現するのに必要な最小限だけを入れる。
#   handout.html  … 手順書 (site/index.html をそのまま。プロンプトもすべてここに入っている)
#   manuals/      … 社内の手順書・規則 (架空。Agent Search に取り込む)
#   samples/      … samples.json と、そこから参照している画像・動画だけ
#   reference-app/… 完成版アプリ (main.py・requirements.txt・static/index.html・cell_api.py・static/cell_viewer.js)
#                   と、agy に渡す規約 AGENTS.md・受け入れテスト check.py
#   *.pdf         … 講演資料 (souvenir/ に PDF を置いた場合だけ。Git には入れない)
set -euo pipefail
source "$(dirname "$0")/common.sh"
cd "$HERE"
out="$HERE/dist/$SOUVENIR_NAME"
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
root="$tmp/robotics-handson"
mkdir -p "$root/manuals" "$root/samples" "$root/reference-app/static" "$HERE/dist"

cp souvenir/README.md "$root/README.md"
cp site/index.html "$root/handout.html"
cp data/manuals/*.html "$root/manuals/"
for f in souvenir/*.pdf; do [ -e "$f" ] && cp "$f" "$root/"; done

cp data/samples/samples.json "$root/samples/"
python3 - "$root" <<'EOF'
import json, shutil, sys
from pathlib import Path
root = Path(sys.argv[1])
d = json.loads(Path("data/samples/samples.json").read_text(encoding="utf-8"))
files = sorted({x["file"] for k in ("images", "videos", "scenes") for x in d.get(k, []) if x.get("file")})
for f in files:
    dst = root / f
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(Path("data") / f, dst)
EOF

cp reference/app/main.py reference/app/requirements.txt "$root/reference-app/"
cp reference/app/static/index.html "$root/reference-app/static/"
cp data/tools/cell_api.py "$root/reference-app/"
cp data/tools/cell_viewer.js "$root/reference-app/static/"
cp data/tools/AGENTS.md data/tools/check.py "$root/reference-app/"

rm -f "$out"
# 日本語のファイル名が Windows で化けないよう、UTF-8 の印をつけて固める (macOS の zip はつけない)
python3 - "$tmp" "$out" <<'EOF'
import sys, zipfile
from pathlib import Path
tmp, out = Path(sys.argv[1]), sys.argv[2]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for p in sorted((tmp / "robotics-handson").rglob("*")):
        z.write(p, p.relative_to(tmp).as_posix())
EOF
echo "作成しました: $out ($(du -h "$out" | cut -f1)) "
