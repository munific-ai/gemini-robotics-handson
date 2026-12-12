"""手順書 site/index.html を、テンプレートと prompts.md (プロンプトの正本) から組み立てる。

  python3 deploy/build-site.py

prompts.md のコードブロックを上から順に使う (NAMES の順): 
  STEP 2 のターミナル、①-A、①-C (/swarm) 、STEP 3 のターミナル、STEP 3 の依頼、Adv-A〜D
手順書と prompts.md の文面が食い違わないように、手順書を直接書き換えず、prompts.md を直してからこれを実行する。
"""

import base64
import json
import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALT_MODEL = "gemini-pro-orchestrator"  # 代わりの手順 (prompts.md の表の次点)
# バケット名などの開催ごとの値は deploy/common.sh を正本にする
_COMMON = (ROOT / "deploy" / "common.sh").read_text(encoding="utf-8")
def conf(name):
    return re.search(rf"^{name}=\$\{{{name}:-([^}}]+)\}}", _COMMON, re.M).group(1)
BUCKET = conf("BUCKET")
SOUVENIR_NAME = conf("SOUVENIR_NAME")

md = (ROOT / "prompts.md").read_text(encoding="utf-8")
blocks = re.findall(r"^```(?:bash|text)\n(.*?)^```", md, re.S | re.M)
NAMES = ["P1_SHELL", "P1_A", "P1_C", "P3_SHELL", "P3", "ADVA", "ADVB", "ADVC", "ADVD"]
assert len(blocks) >= len(NAMES), f"prompts.md のコードブロックが足りません: {len(blocks)}"
vals = {n: html.escape(b.rstrip("\n"), quote=False) for n, b in zip(NAMES, blocks)}


def shot(name: str, alt: str) -> str:
    """site/ の画像を手順書に埋め込む (手順書は 1 ファイルで配るため)。"""
    data = base64.b64encode((ROOT / "site" / name).read_bytes()).decode()
    mime = "image/png" if name.endswith(".png") else "image/jpeg"
    return f'<img class="shot" src="data:{mime};base64,{data}" alt="{alt}" loading="lazy">'


vals["EXPLORER_IMG"] = shot("explorer.jpg", "エクスプローラーの開き方")
vals["WEBPREVIEW_IMG"] = shot("webpreview.png", "Cloud Shell 右上の「ウェブでプレビュー」ボタン")
vals["TERMINAL_IMG"] = shot("terminal.png", "ターミナルの + で新しいタブを開く")
vals.update(ALT_MODEL=ALT_MODEL, BUCKET=BUCKET, SOUVENIR_NAME=SOUVENIR_NAME)

# 参加者のプロジェクト割り当ては deploy/common.sh を正本にする (IAM の付与と手順書の表示を食い違わせない)
common = (ROOT / "deploy" / "common.sh").read_text(encoding="utf-8")
projects = re.search(r"^PROJECTS=\(\$\{PROJECTS:-([^}]+)\})", common, re.M).group(1).split()
domain = re.search(r"^DOMAIN=\$\{DOMAIN:-([^}]+)\}", common, re.M).group(1)
total = re.search(r"^TOTAL=\$\{TOTAL:-(\d+)\}", (ROOT / "deploy" / "assign-agy-roles.sh").read_text(encoding="utf-8"), re.M).group(1)
vals.update(PROJECTS_JS=json.dumps(projects), DOMAIN=domain, TOTAL=total)

# 救済プロンプト: prompts.md の表のうち、agy に貼る文 (`…`) がある行だけを手順書の表に入れる
rows = []
for line in md.split("## 救済用のプロンプト", 1)[1].splitlines():
    m = re.match(r"^\| (.+?) \| `(.+)`(([^|]*))? \|$", line)
    if m:
        sym = re.sub(r"`([^`]+)`", r"<code>\1</code>", html.escape(m.group(1), quote=False))
        tail = html.escape(m.group(3) or "", quote=False)
        rows.append(f"    <tr><td>{sym}</td><td>agy に貼る: <br><code>{html.escape(m.group(2), quote=False)}</code>{tail}</td></tr>")
vals["RESCUE_ROWS"] = "\n".join(rows)

out = (ROOT / "site" / "index.template.html").read_text(encoding="utf-8")
for k, v in vals.items():
    out = out.replace("{{" + k + "}}", v)


def house_style(text: str) -> str:
    """手順書の表記をそろえる (全角の括弧・コロン → 半角＋空白、＋ → +)。テキストだけで、コードの記号は全角を含まないので影響しない。"""
    text = text.replace("<b>＋</b>", "<b>+</b>")
    text = re.sub(r"\s* (", " (", text)
    text = re.sub(r") (?=[。」』])", ")", text)
    text = text.replace(") ", ") ").replace(": ", ": ")
    return re.sub(r"(?<=\S) {2,}", " ", text)


out = house_style(out)
left = re.findall(r"\{\{[A-Z0-9_]+\}\}", out)
assert not left, f"埋まっていないプレースホルダー: {left}"
(ROOT / "site" / "index.html").write_text(out, encoding="utf-8")
print("site/index.html を更新しました", len(out), "bytes")
