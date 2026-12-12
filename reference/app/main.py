"""見て動かすロボットアシスタント (講師用の参照実装)。

STEP 2〜3 と上級編 A〜D まで終わった状態の完成形。講師の事前検証とデモの予備に使い、お土産 ZIP にも入れる。
- 見る: Gemini Robotics ER 2 が、決まった質問に対して画像の点 ([y, x]、0〜1000) を返す。点か矩形 (box_2d) で答えさせ、サンプルは正解の数を出す
- 確かめる: ER 2 が動画を見て、観察 → 確認項目 → 判定 (success / failure / uncertain)。判定はコードで決める
- 動かす: ER 2 がロボット API (cell_api.py のスタブ) を function calling で組み立てる。安全層つき
- 🐞 すべての Gemini 呼び出しの生のリクエスト／レスポンス (と考えた過程) を debug として返す

Vertex AI (ADC) 経由。API キーは使わない。
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

HERE = Path(__file__).parent
LOCAL_DATA = HERE.parent.parent / "data"
for p in (HERE, LOCAL_DATA / "tools"):
    if (p / "cell_api.py").exists():
        sys.path.insert(0, str(p))
        break
import cell_api  # noqa: E402

PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT", "") # 既定値は置かない (別のプロジェクトに黙って流れないように)
BUCKET = os.environ.get("DATA_BUCKET", "robotics-handson-2026")
LOCATION = os.environ.get("GOOGLE_CLOUD_LOCATION", "global")
ER_MODEL = os.environ.get("ER_MODEL", "gemini-robotics-er-2-preview")
GENERAL_MODEL = os.environ.get("GENERAL_MODEL", "gemini-4-hydrogen") # 上級編 C: ER 2 が受け付けない長い YouTube の再試行先
# 考える深さ (ER 2 の既定は high で遅い)。値は deploy/tune.py の実測で決めた (feasibility.md)
POINT_THINKING = os.environ.get("POINT_THINKING", "minimal")
VIDEO_THINKING = os.environ.get("VIDEO_THINKING", "minimal")
ACT_THINKING = os.environ.get("ACT_THINKING", "minimal")
# 画面の「考える深さ」で選べる値 (実 API で 4 つとも受け付けることを確かめた)
THINKING_LEVELS = ("minimal", "low", "medium", "high")
VIDEO_FPS = float(os.environ.get("VIDEO_FPS", "4")) or None  # 短いサンプル動画を何 fps で見せるか (0 で既定の 1 fps)
# 動かす: 1 つの物の「つかんで置く」までの呼び出しを、1 回の応答にまとめさせる (Gemini の呼び出し回数を減らす)
ACT_BATCH = os.environ.get("ACT_BATCH", "1") == "1"
# ER 2 の quota は 1 プロジェクトあたり 200 回/分。1 つのアプリが同時に投げる数を絞り、山を作らない
MAX_CONCURRENT = int(os.environ.get("MAX_CONCURRENT", "2"))
MAX_STEPS = int(os.environ.get("MAX_STEPS", "24"))
MEDIA_PREFIXES = ("samples/", "manuals/")

app = FastAPI(title="見て動かすロボットアシスタント")

_client = None


_client_lock = threading.Lock()
_gemini_slots = threading.BoundedSemaphore(MAX_CONCURRENT)


def http_options(**client_args):
    """混雑 (429) や一時的なエラーは、指数関数的バックオフ (ジッター付き) で自動で再試行する。
    待ち時間は 1, 2, 4, 8, 16 秒 (＋ゆらぎ) で合計約 30〜60 秒。1 分あたりの上限の枠をまたげるようにしている。"""
    from google.genai import types

    retry = types.HttpRetryOptions(attempts=6, initial_delay=1, max_delay=30, exp_base=2, jitter=1,
                                   http_status_codes=[408, 429, 500, 502, 503, 504])
    return types.HttpOptions(retry_options=retry, client_args=client_args or None)


def get_client():
    """Vertex AI の genai クライアント (ADC)。テストでは差し替える。"""
    global _client
    with _client_lock:  # 並列に呼ばれたとき、同時に 2 つ作ると捨てた方が使用中に閉じられる
        if _client is None:
            from google import genai

            if not PROJECT:
                raise RuntimeError("環境変数 GOOGLE_CLOUD_PROJECT が設定されていません (手順書の STEP 1 を参照)")
            _client = genai.Client(vertexai=True, project=PROJECT, location=LOCATION, http_options=http_options())
    return _client


def read_bytes(name: str) -> bytes:
    """GCS から読む。読めなければローカルの data/ を使う (samples/… → data/samples/…)。"""
    try:
        from google.cloud import storage

        return storage.Client(project=PROJECT or None).bucket(BUCKET).blob(name).download_as_bytes()
    except Exception:
        return (LOCAL_DATA / name).read_bytes()


def samples() -> dict[str, Any]:
    return json.loads(read_bytes("samples/samples.json"))


# ---------- 🐞 デバッグ: 生のリクエスト／レスポンスを記録する ----------

def _shrink(obj: Any) -> Any:
    """画像・動画のバイト列と長い署名を、読める大きさの説明に置き換える。"""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "inline_data" and isinstance(v, dict):
                raw = v.get("data")
                size = len(raw) * 3 // 4 if isinstance(raw, str) else len(raw or b"")
                out[k] = {"mime_type": v.get("mime_type"), "data": f"<{v.get('mime_type')} {size // 1024} KB>"}
            elif k == "thought_signature":
                out[k] = "<signature>"
            elif k == "sdk_http_response":
                continue
            else:
                out[k] = _shrink(v)
        return out
    if isinstance(obj, list):
        return [_shrink(v) for v in obj]
    if isinstance(obj, (bytes, bytearray)):
        return f"<{len(obj) // 1024} KB>"
    return obj


def _dump(x: Any) -> Any:
    if hasattr(x, "model_dump"):
        return x.model_dump(mode="json", exclude_none=True)
    if isinstance(x, list):
        return [_dump(v) for v in x]
    return x


def generate(model: str, contents: Any, config: Any, debug: list[dict[str, Any]], label: str, new_from: int = 0):
    """Gemini を呼び、リクエストとレスポンスを debug に残す。

    new_from を指定すると、contents のうち new_from 番目以降 (このターンで新しく足した分) だけを記録する
     (Tool Use のループでは毎回すべての履歴を送るため、記録が大きくなりすぎないように)。
    """
    with _gemini_slots:  # 同時に Gemini を呼ぶのは MAX_CONCURRENT 本まで
        t0 = time.time()
        resp = get_client().models.generate_content(model=model, contents=contents, config=config)
        ms = round((time.time() - t0) * 1000)
    shown = contents[new_from:] if new_from else contents
    req = {"model": model, "contents": _dump(shown), "config": _dump(config) if not new_from else " (1 ターン目と同じ) "}
    if new_from:
        req["omitted_history"] = f"これまでの履歴 {new_from} 件は省略 (実際のリクエストには含まれる) "
    debug.append({"label": label, "model": model, "latency_ms": ms, "request": _shrink(req), "response": _shrink(_dump(resp))})
    return resp, ms


def thoughts_of(resp) -> list[str]:
    try:
        return [p.text for p in resp.candidates[0].content.parts if getattr(p, "thought", False) and p.text]
    except (AttributeError, IndexError, TypeError):
        return []


def cfg(thinking: str | None = "low", **kw):
    from google.genai import types

    think = types.ThinkingConfig(thinking_level=thinking, include_thoughts=True) if thinking else None
    return types.GenerateContentConfig(temperature=0.2, thinking_config=think, **kw)


# ---------- JSON・座標 ----------

def parse_json(text: str) -> Any:
    """モデルの JSON を読む。```json の囲みや、末尾の余分な文字 (ER 2 は } を付けることがある) があっても先頭の JSON だけを読む。"""
    t = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    start = min((i for i in (t.find("{"), t.find("[")) if i >= 0), default=0)
    obj, _ = json.JSONDecoder().raw_decode(t[start:])
    return obj


def generate_json(model: str, contents: Any, config: Any, debug: list[dict[str, Any]], label: str):
    """JSON を返させる呼び出し。response_schema を付けていても、まれに読めない JSON が返るので 1 回だけ再試行する。"""
    resp, ms = generate(model, contents, config, debug, label)
    try:
        return parse_json(resp.text), resp, ms
    except ValueError:
        resp, ms2 = generate(model, contents, config, debug, label + "・JSON が読めないため再試行")
        return parse_json(resp.text), resp, ms + ms2


# ---------- API の入出力 ----------

class PointRequest(BaseModel):
    sample: str | None = None       # samples.json の images[].file
    question_id: str | None = None  # images[].questions[].id (サンプルのとき)
    image_b64: str | None = None    # 自分の写真 (data URL でもよい)
    question: str | None = None     # 自分の写真のときの質問
    mode: str = "point"             # "point" (点で指す) か "box" (矩形で囲む)
    thinking: str | None = None     # 画面で選んだ考える深さ (省略時は AGENTS.md の既定)


class VideoRequest(BaseModel):
    sample: str | None = None       # samples.json の videos[].file
    youtube_url: str | None = None  # 上級編 C
    start: float | None = None
    end: float | None = None
    task: str = ""                  # YouTube のときの作業内容
    thinking: str | None = None


class ActRequest(BaseModel):
    instruction: str
    scene: str | None = None  # samples.json の scenes[].file
    image_b64: str | None = None
    use_manual: bool = False
    thinking: str | None = None


# ---------- 見る: 画像 (ポインティング) ----------

# 公式のポインティングの聞き方 ([{"point": [y, x], "label": …}]) に合わせる
POINT_PROMPT = """{question}
回答は JSON の配列だけで返してください: [{{"point": [y, x], "label": "<日本語の短いラベル>"}}, ...]
- point は [y, x] の順で、画像の左上を 0、右下を 1000 に正規化した整数。対象の中心を指す。
- 該当するものが 1 つもなければ、空の配列 [] を返す。最大 {max_n} 個。"""

# 矩形で囲む (ER 2 の box_2d)。点の採点と同じく、箱の中心が正解の領域に入れば正解とする
BOX_PROMPT = """{question}
対象を点ではなく矩形で囲んで答えてください。回答は JSON の配列だけで返してください: [{{"box_2d": [ymin, xmin, ymax, xmax], "label": "<日本語の短いラベル>"}}, ...]
- box_2d は対象を囲む矩形で、画像の左上を 0、右下を 1000 に正規化した整数 [ymin, xmin, ymax, xmax]。
- 該当するものが 1 つもなければ、空の配列 [] を返す。最大 {max_n} 個。"""

_INT_LIST = {"type": "ARRAY", "items": {"type": "INTEGER"}}
# response_schema で形を決めると、ER 2 の JSON の崩れ (余分な " や末尾のカンマ) がなくなる (実測: 指定なし 40 回中 2 回失敗 → 指定あり 0 回)
POINT_SCHEMA = {"type": "ARRAY", "items": {"type": "OBJECT", "required": ["point", "label"], "properties": {
    "point": _INT_LIST, "label": {"type": "STRING"}}}}
BOX_SCHEMA = {"type": "ARRAY", "items": {"type": "OBJECT", "required": ["box_2d", "label"], "properties": {
    "box_2d": _INT_LIST, "label": {"type": "STRING"}}}}


def point_prompt(question: str, max_n: int = 20, mode: str = "point") -> str:
    return (BOX_PROMPT if mode == "box" else POINT_PROMPT).format(question=question.strip(), max_n=max_n)


def thinking_of(value: str | None, default: str) -> str:
    """画面で選んだ考える深さ。省略時は既定 (minimal)。"""
    if not value:
        return default
    if value not in THINKING_LEVELS:
        raise HTTPException(400, f"考える深さは {' / '.join(THINKING_LEVELS)} のどれかです")
    return value


def image_questions(img: dict[str, Any]) -> list[dict[str, Any]]:
    return img.get("questions") or []


def points_of(parsed: Any) -> list[dict[str, Any]]:
    """[{"point":[y,x],"label":…,"box"?:[ymin,xmin,ymax,xmax]}] をそろえる ({"items":[…]} で返ってきても受け付ける)。
    box_2d のときは box を残し、point は箱の中心にする。"""
    raw = parsed.get("items", parsed.get("points", [])) if isinstance(parsed, dict) else parsed
    out = []
    for r in raw if isinstance(raw, list) else []:
        if not isinstance(r, dict):
            continue
        box = None
        try:
            if isinstance(r.get("box_2d"), list) and len(r["box_2d"]) == 4:
                b = [float(v) for v in r["box_2d"]]
                box = [min(b[0], b[2]), min(b[1], b[3]), max(b[0], b[2]), max(b[1], b[3])]
                pt = [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2]
            elif isinstance(r.get("point"), list) and len(r["point"]) == 2:
                pt = [float(v) for v in r["point"]]
            else:
                continue
        except (TypeError, ValueError):
            continue
        if all(0 <= v <= 1000 for v in pt + (box or [])):
            item = {"point": pt, "label": str(r.get("label") or "").strip() or "対象"}
            if box:
                item["box"] = box
            out.append(item)
    return out


def score_points(points: list[list[float]], truth: list[dict[str, Any]]) -> tuple[int, int, int]:
    """正解の数: (点が入った正解の領域の数, 正解の領域の数, どの正解にも入らなかった点の数)。"""
    hit = [False] * len(truth)
    false_pts = 0
    for p in points:
        idx = [i for i, t in enumerate(truth) if t["box"][0] <= p[0] <= t["box"][2] and t["box"][1] <= p[1] <= t["box"][3]]
        false_pts += not idx
        for i in idx:
            hit[i] = True
    return sum(hit), len(truth), false_pts


def _image_of(sample: str | None, image_b64: str | None, mime: str) -> tuple[bytes, str]:
    if image_b64:
        data = image_b64
        m = re.match(r"data:([^;]+);base64,(.*)", data, re.S)
        if m:
            mime, data = m.group(1), m.group(2)
        return base64.b64decode(data), mime
    if sample:
        if not sample.startswith("samples/") or ".." in sample:
            raise HTTPException(400, "サンプルの指定が不正です")
        return read_bytes(sample), "image/png" if sample.endswith(".png") else "image/jpeg"
    raise HTTPException(400, "画像を選ぶか、アップロードしてください")


def _sample(kind: str, file: str | None) -> dict[str, Any] | None:
    return next((x for x in samples().get(kind, []) if x.get("file") == file), None) if file else None


def point(req: PointRequest) -> dict[str, Any]:
    from google.genai import types

    img, mime = _image_of(None if req.image_b64 else req.sample, req.image_b64, "image/jpeg")
    q = None
    if not req.image_b64:
        meta = _sample("images", req.sample) or {}
        q = next((x for x in image_questions(meta) if x["id"] == req.question_id), None)
    question = (q or {}).get("prompt") or (req.question or "").strip()
    if not question:
        raise HTTPException(400, "質問を選ぶか、入力してください")
    if req.mode not in ("point", "box"):
        raise HTTPException(400, "mode は point か box です")
    thinking = thinking_of(req.thinking, POINT_THINKING)
    schema = BOX_SCHEMA if req.mode == "box" else POINT_SCHEMA
    debug: list[dict[str, Any]] = []
    parsed, resp, ms = generate_json(ER_MODEL, [types.Part.from_bytes(data=img, mime_type=mime),
                                                point_prompt(question, (q or {}).get("max", 20), req.mode)],
                                     cfg(thinking, response_mime_type="application/json", response_schema=schema), debug, "見る")
    pts = points_of(parsed)
    out = {"model": ER_MODEL, "mode": req.mode, "thinking": thinking, "question": question, "points": pts, "count": len(pts),
           "latency_ms": ms, "thoughts": thoughts_of(resp), "debug": debug}
    if q and q.get("kind"):
        truth = [t for t in (_sample("images", req.sample) or {}).get("truth", []) if t["kind"] == q["kind"]]
        hit, total, false = score_points([p["point"] for p in pts], truth)
        out["score"] = {"hit": hit, "total": total, "false": false}
    return out


# ---------- 確かめる: 動画の成否 ----------

# 研究 (FailBench・AHA) と公式の success detection に合わせ、観察 → 確認項目 → 判定の順に答えさせる。
# 判定はモデルに任せず decide() で決める (1 つでも no なら failure、はっきりしなければ uncertain = 人が確認)。
SUCCESS_PROMPT = """この映像 ({duration:g} 秒) は、ロボットセルで次の作業をしたところです: 「{task}」
次の順に、映像で見えた事実だけに基づいて答えてください。
1. observations: 映像の最後の時点で見えている状態を 1〜3 文で書く (対象物がどこにあるか、など)。
2. checks: 次の確認項目のそれぞれについて、映像で確かめられたら "yes"、そうでなかったら "no"、映像からは判断できなければ "unclear" と答え、根拠 (何秒に何が見えたか) を書く。
{checks}
3. failure_time_seconds: "no" の項目があれば、その失敗が起きた時刻 (0〜{duration:g} 秒)。なければ null。
推測で "yes" にしないでください。見えないこと、はっきりしないことは "unclear" にしてください。
observations と evidence は日本語で書いてください。"""

SUCCESS_SCHEMA = {"type": "OBJECT", "required": ["observations", "checks", "failure_time_seconds"], "properties": {
    "observations": {"type": "STRING"},
    "checks": {"type": "ARRAY", "items": {"type": "OBJECT", "required": ["item", "answer", "evidence"], "properties": {
        "item": {"type": "STRING"}, "answer": {"type": "STRING", "enum": ["yes", "no", "unclear"]}, "evidence": {"type": "STRING"}}}},
    "failure_time_seconds": {"type": "NUMBER", "nullable": True}}}

# v2 の聞き方 (比較用。deploy/tune.py だけが使う)
LEGACY_SUCCESS_PROMPT = """この映像の作業「{task}」は、映像の最後までに正しく完了しましたか。失敗 (落下・抜け・やり直しなど) があれば、それが起きた時刻を示してください。
出力は JSON だけ: {{"result":"success"|"failure","completion_time_seconds":完了した秒 または null,"failure_time_seconds":失敗が起きた秒 または null,"reason":"日本語で 1〜2 文"}}"""


def success_prompt(task: str, checks: list[str], duration: float) -> str:
    return SUCCESS_PROMPT.format(task=task, duration=duration, checks="\n".join(f"   - {c}" for c in checks))


def decide(parsed: Any, n_checks: int | None = None) -> dict[str, Any]:
    """確認項目の答えから判定を決める。モデルの「成功」への偏り (FailBench) を、コードの規則で抑える。"""
    d = parsed if isinstance(parsed, dict) else {}
    checks = [c for c in d.get("checks", []) if isinstance(c, dict)]
    answers = [str(c.get("answer", "")).lower() for c in checks]
    if "no" in answers:
        verdict = "failure"
    elif not checks or "unclear" in answers or any(a not in ("yes", "no", "unclear") for a in answers) or \
            (n_checks is not None and len(checks) < n_checks):
        verdict = "uncertain"
    else:
        verdict = "success"
    ft = d.get("failure_time_seconds")
    return {"verdict": verdict, "observations": str(d.get("observations", "")), "checks": checks,
            "failure_time_seconds": ft if verdict == "failure" and isinstance(ft, (int, float)) else None}


def _video_part(req: VideoRequest):
    from google.genai import types

    if req.sample:
        if not req.sample.startswith("samples/") or ".." in req.sample:
            raise HTTPException(400, "サンプルの指定が不正です")
        meta = types.VideoMetadata(fps=VIDEO_FPS) if VIDEO_FPS else None
        return types.Part(file_data=types.FileData(file_uri=f"gs://{BUCKET}/{req.sample}", mime_type="video/mp4"), video_metadata=meta)
    if req.youtube_url:
        if not re.match(r"https://(www\.)?(youtube\.com|youtu\.be)/", req.youtube_url):
            raise HTTPException(400, "YouTube の URL を入れてください")
        meta = None
        if req.start is not None or req.end is not None:
            meta = types.VideoMetadata(start_offset=f"{req.start or 0:g}s",
                                       end_offset=f"{req.end:g}s" if req.end is not None else None)
        return types.Part(file_data=types.FileData(file_uri=req.youtube_url, mime_type="video/*"), video_metadata=meta)
    raise HTTPException(400, "動画を選ぶか、YouTube の URL を入れてください")


def to_absolute(t: float | None, start: float | None, end: float | None) -> float | None:
    """YouTube の切り出し (start〜end) の相対秒を元動画の秒に直す。区間の外になった時刻は、映像にない時刻なので捨てる。"""
    if t is None:
        return None
    t = float(t)
    if start and not (start - 0.5 <= t <= (end if end is not None else t) + 0.5):
        t = round(t + start, 1)
    lo, hi = (start or 0) - 1, (end + 1 if end is not None else float("inf"))
    return t if lo <= t <= hi else None


def video(req: VideoRequest) -> dict[str, Any]:
    part = _video_part(req)
    if req.sample:
        meta = _sample("videos", req.sample)
        if not meta:
            raise HTTPException(400, "samples.json にない動画です")
        task, checks, duration = meta["task"], meta["checks"], float(meta.get("duration", 8))
    else:  # 上級編 C: YouTube。長さを伝えないと、ER 2 は区間の外の秒を返すことがある
        task = req.task.strip() or "映像の作業"
        checks = [f"「{task}」が、映像の最後までに完了している", "途中で、落下・やり直し・作業の抜けが起きていない"]
        duration = (req.end - (req.start or 0)) if req.end else 120
    prompt = success_prompt(task, checks, duration)
    thinking = thinking_of(req.thinking, VIDEO_THINKING)
    c = cfg(thinking, response_mime_type="application/json", response_schema=SUCCESS_SCHEMA)
    debug: list[dict[str, Any]] = []
    model = ER_MODEL
    try:
        parsed, resp, ms = generate_json(model, [part, prompt], c, debug, "確かめる")
    except Exception as e:  # noqa: BLE001  ER 2 の入力上限 (約 13 万トークン) を超える長い YouTube は汎用モデルで再試行する
        if not req.youtube_url or is_quota_error(e):  # 混雑は、別のモデルに回しても解決しない
            raise
        model = GENERAL_MODEL
        parsed, resp, ms = generate_json(model, [part, prompt], c, debug, "確かめる (長い動画のため汎用モデルで再試行) ")
    out = decide(parsed, len(checks))
    if req.youtube_url:
        out["failure_time_seconds"] = to_absolute(out["failure_time_seconds"], req.start, req.end)
    return {"model": model, "thinking": thinking, "task": task, **out, "latency_ms": ms, "thoughts": thoughts_of(resp), "debug": debug}


# ---------- 動かす: ER 2 がロボット API を組み立てる (function calling) ----------

def act(req: ActRequest, thinking: str | None = None) -> dict[str, Any]:
    from google.genai import types

    model = ER_MODEL
    img, mime = _image_of(None if req.image_b64 else req.scene, req.image_b64, "image/jpeg")
    cell = cell_api.Cell(None if req.image_b64 else req.scene)
    decls = [types.FunctionDeclaration(**d) for d in cell_api.function_declarations(with_manual=req.use_manual)]
    system = cell_api.system_instruction(with_manual=req.use_manual, batch=ACT_BATCH)
    thinking = thinking or thinking_of(req.thinking, ACT_THINKING)
    config = cfg(thinking, system_instruction=system, tools=[types.Tool(function_declarations=decls)],
                 automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
    contents = [types.Content(role="user", parts=[types.Part.from_bytes(data=img, mime_type=mime), types.Part.from_text(text=req.instruction)])]
    debug: list[dict[str, Any]] = []
    final_text = ""
    for turn in range(MAX_STEPS):
        resp, _ = generate(model, contents, config, debug, f"動かす: ターン {turn + 1}", new_from=max(0, len(contents) - 1) if turn else 0)
        cand = resp.candidates[0]
        contents.append(cand.content)
        thoughts = thoughts_of(resp)
        calls = [p.function_call for p in (cand.content.parts or []) if p.function_call]
        if not calls:
            final_text = resp.text or ""
            break
        first = len(cell.steps)
        results = cell.execute_all([(fc.name, dict(fc.args or {})) for fc in calls]) # 途中で失敗したら残りは SKIPPED
        for st in cell.steps[first:]:
            st["thought"] = thoughts[0] if thoughts else ""
        contents.append(types.Content(role="user", parts=[types.Part.from_function_response(name=fc.name, response=r) for fc, r in zip(calls, results)]))
        if any(fc.name == "report" for fc in calls):
            break
    return {"steps": cell.steps, "stats": cell.summary(), "scene": cell.scene_json(), "final_text": final_text,
            "model": model, "thinking": thinking, "turns": len(debug), "debug": debug}


# ---------- ルーティング ----------

@app.get("/")
def index():
    return FileResponse(HERE / "static" / "index.html")


@app.get("/cell_viewer.js")
def viewer_js():
    for p in (HERE / "static" / "cell_viewer.js", LOCAL_DATA / "tools" / "cell_viewer.js"):
        if p.exists():
            return FileResponse(p, media_type="text/javascript")
    raise HTTPException(404)


@app.get("/api/samples")
def api_samples():
    d = samples()
    for s in d.get("scenes", []):
        s["scene"] = cell_api.Cell(s["file"]).scene_json()
    return d


_media_cache: dict[str, bytes] = {}


@app.get("/api/media/{name:path}")
def media(name: str, request: Request):
    """GCS のサンプル画像・動画・社内文書を中継する。動画のシークのために Range に対応する。"""
    if not name.startswith(MEDIA_PREFIXES) or ".." in name:
        raise HTTPException(404)
    if name not in _media_cache:
        try:
            _media_cache[name] = read_bytes(name)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(404, f"見つかりません: {name}") from e
    data = _media_cache[name]
    ext = name.rsplit(".", 1)[-1].lower()
    ctype = {"mp4": "video/mp4", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
             "html": "text/html; charset=utf-8", "json": "application/json"}.get(ext, "application/octet-stream")
    m = re.match(r"bytes=(\d*)-(\d*)", request.headers.get("range") or "")
    if m and (m.group(1) or m.group(2)):
        size = len(data)
        if m.group(1):
            s, e = int(m.group(1)), int(m.group(2)) if m.group(2) else size - 1
        else:
            s, e = max(0, size - int(m.group(2))), size - 1
        e = min(e, size - 1)
        if s > e:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        return Response(data[s:e + 1], status_code=206, media_type=ctype,
                        headers={"Content-Range": f"bytes {s}-{e}/{size}", "Accept-Ranges": "bytes"})
    return Response(data, media_type=ctype, headers={"Accept-Ranges": "bytes"})


BUSY_MESSAGE = "混み合っています (429 RESOURCE_EXHAUSTED)。自動で再試行しましたが、つながりませんでした。1 分ほど待ってから、もう一度実行してください。"


def is_quota_error(e: Exception) -> bool:
    """再試行し尽くした混雑 (429) か。コードの不具合ではないので、画面と check.py にそう伝える。"""
    return getattr(e, "code", None) == 429 or "RESOURCE_EXHAUSTED" in str(e) or "429" in str(e)[:40]


def _call(fn, req):
    try:
        return fn(req)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        if is_quota_error(e):
            raise HTTPException(429, BUSY_MESSAGE) from e
        raise HTTPException(502, f"Gemini の呼び出しに失敗しました: {e}") from e


@app.post("/api/point")
def api_point(req: PointRequest):
    return _call(point, req)


@app.post("/api/video")
def api_video(req: VideoRequest):
    return _call(video, req)


@app.post("/api/act")
def api_act(req: ActRequest):
    if not req.instruction.strip():
        raise HTTPException(400, "指示を入力してください")
    if not req.scene and not req.image_b64:
        raise HTTPException(400, "シーンを選ぶか、画像をアップロードしてください")
    return _call(act, req)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
