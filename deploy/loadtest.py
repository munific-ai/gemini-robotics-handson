"""負荷試験: 1 プロジェクトに割り当てた参加者が、ほぼ同時に check.py を動かしたときに、ER 2 の上限 (200 回/分) で詰まらないか。

1 人分の流れ (check.py see / act と同じ): 
  ポインティング 3 問 → 動画 3 本 → 動かす (通常のシーン) → 動かす (作業者の手のシーン)。1 人の中では順番に呼ぶ。

開始は RAMP 秒の間にばらけさせる。参照実装 main.py の関数を直接呼び、再試行 (指数関数的バックオフ) も本番と同じ設定にする。

  cd reference/app
  USE_GCLOUD_TOKEN=1 GOOGLE_CLOUD_PROJECT=robotics-handson-2 USERS=20 RAMP=60 \\
    .venv/bin/python ../../deploy/loadtest.py

結果は deploy/loadtest-results.json に追記し、標準出力に表を出す。
"""

import json
import os
import random
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

USERS = int(os.environ.get("USERS", "20"))
RAMP = float(os.environ.get("RAMP", "60"))
os.environ.setdefault("MAX_CONCURRENT", str(USERS * 2)) # 1 人あたり 2 本まで (参加者のアプリと同じ) × 人数

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "reference" / "app"))
import main  # noqa: E402
from google import genai  # noqa: E402

PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT", main.PROJECT)
SAMPLES = json.loads((HERE.parent / "data" / "samples" / "samples.json").read_text(encoding="utf-8"))
COUNT = {"http": 0, "429": 0, "5xx": 0}
LOCK = threading.Lock()


def on_response(r):
    with LOCK:
        COUNT["http"] += 1
        if r.status_code == 429:
            COUNT["429"] += 1
        elif r.status_code >= 500:
            COUNT["5xx"] += 1


def credentials():
    if os.environ.get("USE_GCLOUD_TOKEN") != "1":
        return None
    import subprocess

    from google.oauth2.credentials import Credentials

    tok = subprocess.run(["gcloud", "auth", "print-access-token"], capture_output=True, text=True, check=True).stdout.strip()
    return Credentials(tok, quota_project_id=PROJECT)


main._client = genai.Client(vertexai=True, project=PROJECT, location="global", credentials=credentials(),
                            http_options=main.http_options(event_hooks={"response": [on_response]}))


def participant(i: int) -> list[dict]:
    time.sleep(random.uniform(0, RAMP))
    img = next(x for x in SAMPLES["images"] if x.get("main"))
    steps = [("point", lambda q=q: main.point(main.PointRequest(sample=img["file"], question_id=q["id"]))) for q in img["questions"]]
    steps += [("video", lambda v=v: main.video(main.VideoRequest(sample=v["file"]))) for v in SAMPLES["videos"]]
    for file in ("samples/images/cell.jpg", "samples/images/cell-human.jpg"):
        sc = next(x for x in SAMPLES["scenes"] if x["file"] == file)
        steps.append(("act", lambda sc=sc: main.act(main.ActRequest(instruction=sc["instruction"], scene=sc["file"]))))
    out = []
    for kind, fn in steps:
        t0 = time.time()
        try:
            d = fn()
            out.append({"user": i, "kind": kind, "ok": True, "sec": time.time() - t0, "turns": d.get("turns", 1)})
        except Exception as e:  # noqa: BLE001  再試行し尽くした失敗
            out.append({"user": i, "kind": kind, "ok": False, "sec": time.time() - t0, "error": str(e)[:160],
                        "quota": main.is_quota_error(e)})
    return out


def pct(xs, p):
    s = sorted(xs)
    return round(s[min(len(s) - 1, int(len(s) * p))], 1) if s else None


if __name__ == "__main__":
    t0 = time.time()
    with ThreadPoolExecutor(USERS) as ex:
        res = [r for rr in ex.map(participant, range(USERS)) for r in rr]
    wall = time.time() - t0
    rows = []
    for kind in ("point", "video", "act"):
        rr = [r for r in res if r["kind"] == kind]
        secs = [r["sec"] for r in rr if r["ok"]]
        rows.append({"kind": kind, "calls": len(rr), "failed": sum(not r["ok"] for r in rr),
                     "failed_quota": sum(r.get("quota", False) for r in rr),
                     "median_s": round(statistics.median(secs), 1) if secs else None, "p90_s": pct(secs, 0.9),
                     "max_s": round(max(secs), 1) if secs else None})
    summary = {"project": PROJECT, "users": USERS, "ramp_s": RAMP, "wall_s": round(wall), "http_requests": COUNT["http"],
               "http_429": COUNT["429"], "http_5xx": COUNT["5xx"],
               "gemini_rpm_avg": round(COUNT["http"] / (wall / 60), 1), "rows": rows,
               "errors": sorted({r["error"] for r in res if not r["ok"]})[:5], "at": time.strftime("%Y-%m-%d %H:%M")}
    print(f"\n## loadtest: {USERS} 人・{RAMP:.0f} 秒でばらけて開始・{PROJECT}")
    print(f"所要 {summary['wall_s']} 秒、HTTP {COUNT['http']} 回 (うち 429 が {COUNT['429']} 回・5xx が {COUNT['5xx']} 回)、平均 {summary['gemini_rpm_avg']} 回/分")
    print("| kind | calls | failed | failed_quota | median_s | p90_s | max_s |\n|---|---|---|---|---|---|---|")
    for r in rows:
        print("| " + " | ".join(str(r[c]) for c in ("kind", "calls", "failed", "failed_quota", "median_s", "p90_s", "max_s")) + " |")
    for e in summary["errors"]:
        print("-", e)
    path = HERE / "loadtest-results.json"
    prev = json.loads(path.read_text()) if path.exists() else []
    path.write_text(json.dumps(prev + [summary], ensure_ascii=False, indent=1))
