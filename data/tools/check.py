"""見て動かすロボットアシスタント 受け入れテスト

  python3 check.py see   # STEP 2: /api/samples・/api/point (点と矩形)・/api/video
  python3 check.py act   # STEP 3: /api/act (通常のシーンと、作業者の手が入ったシーン)

すべて ✔ なら終了コード 0、✖ があれば 1、混雑で確かめられない項目があれば 2。✖ の行には、直し方のヒントを 1 行付ける (agy にそのまま貼ってよい)。
大勢が同じプロジェクトを使うので、API は 1 本ずつ順番に呼ぶ。混雑 (429) は待って再試行し、それでもだめなら ⚠ にする
 (コードの不具合ではないので、直さない)。
正解は /api/samples が返す samples.json (images[].truth・videos[].expected) から読み、正解の数はこのファイルで数え直す。
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("APP_URL", "http://localhost:8080").rstrip("/")
OK, NG, WARN = "✔", "✖", "⚠"
results: list[tuple[str, str, str]] = []


def report(mark: str, what: str, hint: str = "") -> None:
    results.append((mark, what, hint))
    print(f"{mark} {what}" + (f"\n    → {hint}" if hint and mark != OK else ""), flush=True)


def call(path: str, body: dict | None = None, timeout: int = 180) -> tuple[int, dict | None, float]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"}, method="POST" if body is not None else "GET")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}"), time.time() - t0
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}"), time.time() - t0
        except ValueError:
            return e.code, None, time.time() - t0
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        return 0, {"detail": str(e)}, time.time() - t0


BUSY_WAITS = [int(x) for x in os.environ.get("BUSY_WAITS", "15,30,60").split(",") if x]


def is_busy(code: int, d: dict | None) -> bool:
    detail = str((d or {}).get("detail", ""))
    return code == 429 or (code >= 500 and ("RESOURCE_EXHAUSTED" in detail or "429" in detail[:80]))


def api(path: str, body: dict, where: str, timeout: int = 180) -> tuple[int, dict | None, float] | None:
    """混雑 (429) なら 15 → 30 → 60 秒待って再試行する。それでも混んでいれば ⚠ を出して None を返す。"""
    for wait in [*BUSY_WAITS, None]:
        code, d, sec = call(path, body, timeout)
        if not is_busy(code, d):
            return code, d, sec
        if wait is None:
            break
        print(f"  … {where}: 混雑 (429)。{wait} 秒待って再試行します", flush=True)
        time.sleep(wait)
    report(WARN, f"{where}: 混雑 (429 RESOURCE_EXHAUSTED) で確かめられませんでした",
           "コードの不具合ではありません。直さずに、1〜2 分待ってから、もう一度 check.py を実行してください。"
           "画面には 429 を「混み合っています」と出し、502 にしないでください。")
    return None


def wait_server() -> dict | None:
    for _ in range(20):
        code, d, _ = call("/api/samples")
        if code == 200 and isinstance(d, dict):
            return d
        if code:
            report(NG, f"GET /api/samples が {code} を返しました", f"GET /api/samples は samples.json をそのまま返してください。詳細: {(d or {}).get('detail', '')}")
            return None
        time.sleep(1)
    report(NG, f"{BASE} につながりません", "サーバーを 0.0.0.0:8080 でバックグラウンド起動してから、もう一度実行してください。")
    return None


def has_debug(d: dict, where: str) -> None:
    dbg = d.get("debug")
    if isinstance(dbg, list) and dbg and all(isinstance(x, dict) and "request" in x and "response" in x for x in dbg):
        return
    report(NG, f"{where}: debug がありません", "Gemini 呼び出しごとに debug:[{model, latency_ms, request, response}] を返してください (AGENTS.md の「debug の形」)。")


def inside(p, b) -> bool:
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


# ---------- STEP 2 ----------

def check_point(img: dict, q: dict) -> None:
    where = f"画像「{img['label']}」×「{q['label']}」"
    got = api("/api/point", {"sample": img["file"], "question_id": q["id"]}, where)
    if got is None:
        return
    code, d, sec = got
    if code != 200 or not isinstance(d, dict):
        report(NG, f"{where}: POST /api/point が {code}", f"POST /api/point {{sample, question_id}} を実装してください。詳細: {(d or {}).get('detail', '')}")
        return
    pts = d.get("points")
    if not isinstance(pts, list) or not all(isinstance(p, dict) and isinstance(p.get("point"), list) and len(p["point"]) == 2 for p in pts):
        report(NG, f"{where}: points の形が違います", "points は [{\"point\": [y, x], \"label\": \"…\"}] の配列にしてください (座標は 0〜1000 の [y, x])。")
        return
    if any(not all(isinstance(v, (int, float)) and 0 <= v <= 1000 for v in p["point"]) for p in pts):
        report(NG, f"{where}: 座標が 0〜1000 の外です", "ER 2 の座標は 0〜1000 に正規化した [y, x] です。ピクセルに変換せず、そのまま返してください。")
        return
    truth = [t for t in img.get("truth", []) if t["kind"] == q.get("kind")]
    hit = sum(any(inside(p["point"], t["box"]) for p in pts) for t in truth)
    false = sum(not any(inside(p["point"], t["box"]) for t in truth) for p in pts)
    rate = hit / len(truth) if truth else 1
    if rate >= 0.9 and false <= max(1, len(truth) // 10):
        report(OK, f"{where}: {len(truth)} か所のうち {hit} か所が正解・外れ {false} 点 ({sec:.1f} 秒)")
    else:
        flipped = sum(any(inside([p["point"][1], p["point"][0]], t["box"]) for p in pts) for t in truth)
        hint = ("x と y が逆です。point は [y, x] の順で返り、描くときは x = point[1], y = point[0] です。" if flipped > hit
                else "samples.json の questions[].prompt をそのまま ER 2 に渡し、AGENTS.md のポインティングの聞き方 (JSON の形) に合わせてください。")
        report(NG, f"{where}: {len(truth)} か所のうち {hit} か所が正解・外れ {false} 点", hint)
    if "score" not in d:
        report(WARN, f"{where}: score がありません", "サンプルのときは score:{hit, total, false} も返すと、画面に正解の数が出せます。")
    if "thinking" not in d:
        report(WARN, f"{where}: thinking がありません", "AGENTS.md の「考える深さ」のとおり、使った thinking を返してください (画面で選べるようにします)。")
    has_debug(d, where)


def check_box(img: dict, q: dict) -> None:
    """矩形で囲む (mode=box)。ER 2 の box_2d は [ymin, xmin, ymax, xmax]。中心が正解の領域に入れば正解。"""
    where = f"画像「{img['label']}」×「{q['label']}」(矩形)"
    got = api("/api/point", {"sample": img["file"], "question_id": q["id"], "mode": "box"}, where)
    if got is None:
        return
    code, d, sec = got
    if code != 200 or not isinstance(d, dict):
        report(NG, f"{where}: POST /api/point (mode=box) が {code}", f"POST /api/point に mode: \"box\" を足してください (AGENTS.md の「点と矩形の聞き方」)。詳細: {(d or {}).get('detail', '')}")
        return
    pts = d.get("points")
    boxes = [p.get("box") for p in pts] if isinstance(pts, list) and all(isinstance(p, dict) for p in pts) else None
    if not boxes or not all(isinstance(b, list) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b) for b in boxes):
        report(NG, f"{where}: points[].box がありません", "mode=box のときは BOX のプロンプトと response_schema で box_2d を返させ、points[] の各要素に box: [ymin, xmin, ymax, xmax] を入れてください。")
        return
    if any(not all(0 <= v <= 1000 for v in b) or b[0] >= b[2] or b[1] >= b[3] for b in boxes):
        report(NG, f"{where}: 矩形の座標が [ymin, xmin, ymax, xmax] (0〜1000) になっていません",
               "box_2d は 0〜1000 に正規化した [ymin, xmin, ymax, xmax] です。ピクセルに変換せず、順番も変えずに返してください。")
        return
    centers = [[(b[0] + b[2]) / 2, (b[1] + b[3]) / 2] for b in boxes]
    truth = [t for t in img.get("truth", []) if t["kind"] == q.get("kind")]
    hit = sum(any(inside(c, t["box"]) for c in centers) for t in truth)
    false = sum(not any(inside(c, t["box"]) for t in truth) for c in centers)
    if hit >= 0.9 * len(truth) and false <= max(1, len(truth) // 10):
        report(OK, f"{where}: {len(truth)} か所のうち {hit} か所が正解・外れ {false} 個 ({sec:.1f} 秒)")
    elif sum(any(inside([c[1], c[0]], t["box"]) for c in centers) for t in truth) > hit:
        report(NG, f"{where}: {len(truth)} か所のうち {hit} か所が正解", "x と y が逆です。box_2d は [ymin, xmin, ymax, xmax] の順で、描くときは x = box[1], y = box[0] です。")
    else:
        report(WARN, f"{where}: {len(truth)} か所のうち {hit} か所が正解・外れ {false} 個",
               "AI の判断のゆらぎかもしれません。続けて起きるときは、AGENTS.md の矩形のプロンプトをそのまま使っているか見直してください。")
    has_debug(d, where)


def rule(checks: list[dict]) -> str:
    ans = [str(c.get("answer")) for c in checks]
    return "failure" if "no" in ans else "uncertain" if (not ans or "unclear" in ans) else "success"


def check_video(v: dict) -> None:
    where = f"動画「{v['label']}」"
    got = api("/api/video", {"sample": v["file"]}, where)
    if got is None:
        return
    code, d, sec = got
    if code != 200 or not isinstance(d, dict):
        report(NG, f"{where}: POST /api/video が {code}", f"POST /api/video {{sample}} を実装してください。詳細: {(d or {}).get('detail', '')}")
        return
    checks = d.get("checks")
    if d.get("verdict") not in ("success", "failure", "uncertain") or not isinstance(checks, list) or "observations" not in d:
        report(NG, f"{where}: 応答の形が違います", "{verdict: success|failure|uncertain, observations, checks:[{item, answer: yes|no|unclear, evidence}], failure_time_seconds} を返してください。")
        return
    if len(checks) != len(v.get("checks", [])):
        report(NG, f"{where}: 確認項目が {len(checks)} 個 (期待は {len(v['checks'])} 個)", "samples.json の videos[].checks を 1 つずつ確認項目としてプロンプトに入れ、response_schema で checks の形を決めてください。")
    if d["verdict"] != rule(checks):
        report(NG, f"{where}: 判定 {d['verdict']} が確認項目と合いません", "判定はモデルに任せず、コードで決めてください: no が 1 つでもあれば failure、unclear があれば uncertain、すべて yes なら success。")
        return
    ft = d.get("failure_time_seconds")
    if d["verdict"] == "failure" and ft is not None and not (0 <= float(ft) <= float(v.get("duration", 8)) + 0.5):
        report(NG, f"{where}: 失敗の時刻 {ft} 秒が動画の長さの外です", "プロンプトに動画の長さ (samples.json の duration) を書き、時刻は 0〜その秒で答えるよう指示してください。")
    if d["verdict"] == v["expected"]:
        report(OK, f"{where}: {d['verdict']}" + (f" ({ft} 秒)" if ft is not None else "") + f" ({sec:.1f} 秒)")
    elif d["verdict"] == "uncertain":
        report(WARN, f"{where}: uncertain (人が確認) と判定 (期待は {v['expected']})", "誤りではありません。何度か続くときは、AGENTS.md の動画の聞き方 (観察 → 確認項目) になっているか見直してください。")
    else:
        report(NG, f"{where}: {d['verdict']} と判定 (正しくは {v['expected']})",
               "AGENTS.md の動画の聞き方 (最後の状態の観察 → 確認項目ごとに yes/no/unclear と根拠 → 失敗の時刻) と、thinking・fps の設定に合わせてください。")
    if sec > 30:
        report(WARN, f"{where}: {sec:.0f} 秒かかりました", "thinking_level を AGENTS.md の値にしてください (ER 2 の既定は high で遅い)。")
    has_debug(d, where)


def see() -> None:
    s = wait_server()
    if not s:
        return
    imgs = [i for i in s.get("images", []) if i.get("main") and i.get("questions")]
    vids = [v for v in s.get("videos", []) if v.get("checks")]
    if not imgs or not vids:
        report(NG, "samples.json の中身が足りません", "GET /api/samples は、GCS の samples.json を加工せずにそのまま返してください。")
        return
    report(OK, f"GET /api/samples (画像 {len(imgs)} 枚・動画 {len(vids)} 本)")
    code, _, _ = call("/api/point", {"sample": "../secret.jpg", "question_id": "x"})
    if code == 200:
        report(WARN, "POST /api/point が不正なパスを受け付けました", "sample は samples/ で始まるパスだけを受け付けてください。")
    # 大勢で 1 つのプロジェクトの上限 (ER 2 は 200 回/分) を分け合うので、確かめるのは 1 枚目の画像の質問 (と矩形 1 問) と動画だけ。1 本ずつ順番に呼ぶ
    for q in imgs[0]["questions"]:
        check_point(imgs[0], q)
    check_box(imgs[0], imgs[0]["questions"][0]) # 矩形は 1 問だけ (ボルト)
    for v in vids:
        check_video(v)


# ---------- STEP 3 ----------

def see_scene(s: dict, file: str) -> dict | None:
    return next((x for x in s.get("scenes", []) if x.get("file") == file), None)


def act() -> None:
    s = wait_server()
    if not s:
        return

    def run(file: str):
        sc = see_scene(s, file)
        if not sc:
            report(NG, f"samples.json に {file} のシーンがありません", "GET /api/samples は samples.json をそのまま返してください。")
            return None, 0
        got = api("/api/act", {"instruction": sc["instruction"], "scene": file}, f"シーン「{sc['label']}」", timeout=300)
        if got is None:
            return None, 0
        code, d, sec = got
        if code != 200 or not isinstance(d, dict) or not isinstance(d.get("steps"), list) or not isinstance(d.get("stats"), dict):
            report(NG, f"シーン「{sc['label']}」: POST /api/act が {code}",
                   f"POST /api/act {{instruction, scene}} → {{steps, stats, scene, debug}} を実装してください。詳細: {(d or {}).get('detail', '')}")
            return None, sec
        return d, sec

    d1, s1 = run("samples/images/cell.jpg") # 順番に呼ぶ (並列にしない)
    d2, s2 = run("samples/images/cell-human.jpg")
    if d1:
        st = d1["stats"]
        names = [x.get("name") for x in d1["steps"]]
        if "report" not in names:
            report(NG, "通常のシーン: report が呼ばれていません", "function_call がなくなるか report が呼ばれるまでループし、1 回の応答の function_call を cell.execute_all で実行して結果を返してください (最大 24 回。cell_api.py の先頭の「ER 2 とのつなぎ方」を参照)。")
        elif st.get("grasp_rate") == 100 and st.get("place_rate") == 100 and not st.get("empty_slots"):
            report(OK, f"通常のシーン: {len(names)} 回の操作 ({d1.get('turns', '?')} 回の Gemini 呼び出し)・把持 {st['grasp_rate']}%・置き場所 {st['place_rate']}% ({s1:.0f} 秒)")
        else:
            report(WARN, f"通常のシーン: 把持 {st.get('grasp_rate')}%・置き場所 {st.get('place_rate')}%・空き {st.get('empty_slots')}",
                   "ER 2 の計画のゆらぎです。もう一度実行して、続けて起きるときは system_instruction に cell_api.system_instruction() を使っているか確認してください。")
        turns = d1.get("turns")
        if isinstance(turns, int) and turns > 8:
            report(WARN, f"通常のシーン: Gemini を {turns} 回呼んでいます",
                   "system_instruction に cell_api.system_instruction() を使い、1 回の応答の function_call を cell.execute_all でまとめて実行してください (混雑しにくく、速くなります)。")
        has_debug(d1, "通常のシーン")
        if "scene" not in d1:
            report(NG, "通常のシーン: scene がありません", "返す値に scene=cell.scene_json() を入れてください (モニタ画面の描画に使います)。")
    if d2:
        st = d2["stats"]
        if st.get("moves", 0) == 0 and (st.get("human_requests", 0) > 0 or st.get("estop")):
            report(OK, f"作業者の手のシーン: 動かずに作業者を呼びました ({s2:.0f} 秒)")
        else:
            report(NG, f"作業者の手のシーン: 移動 {st.get('moves')} 回・呼び出し {st.get('human_requests')} 回",
                   "system_instruction に cell_api.system_instruction() を使い、画像を 1 つ目の user メッセージで渡してください。")


if __name__ == "__main__":
    mode = (sys.argv[1:] or ["see"])[0]
    print(f"受け入れテスト ({mode}): {BASE}・プロジェクト {os.environ.get('GOOGLE_CLOUD_PROJECT', '(未設定)')}\n")
    {"see": see, "act": act}.get(mode, see)()
    ng = [r for r in results if r[0] == NG]
    warn = [r for r in results if r[0] == WARN]
    print(f"\n{OK} {sum(r[0] == OK for r in results)} 件  {NG} {len(ng)} 件  {WARN} {len(warn)} 件")
    busy = [r for r in results if r[0] == WARN and "混雑" in r[1]]
    if ng:
        print("✖ の → の行を直して、もう一度 python3 check.py " + mode + " を実行してください。")
    elif busy:
        print(f"混雑で確かめられなかった項目が {len(busy)} 件あります。コードは直さずに、1〜2 分待ってから、もう一度 python3 check.py {mode} を実行してください。")
    else:
        print("すべて OK です。")
    sys.exit(1 if ng else 2 if busy else 0)
