"""参照実装のテスト。Gemini と GCS はモック (ネットワーク不要)。"""

import base64
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from google.genai import types  # noqa: E402


def text_resp(obj, thought=None):
    parts = ([types.Part(text=thought, thought=True)] if thought else []) + [types.Part(text=json.dumps(obj, ensure_ascii=False))]
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=parts))])


def call_resp(*calls):
    parts = [types.Part(function_call=types.FunctionCall(name=n, args=a)) for n, a in calls]
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=parts))])


class FakeModels:
    def __init__(self, replies):
        self.replies = replies  # dict: model -> list of replies, or list (共通)
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append(SimpleNamespace(model=model, contents=contents, config=config))
        q = self.replies[model] if isinstance(self.replies, dict) else self.replies
        r = q.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def make(monkeypatch, replies):
    fake = SimpleNamespace(models=FakeModels(replies))
    monkeypatch.setattr(main, "get_client", lambda: fake)
    monkeypatch.setattr(main, "read_bytes", lambda name: b"FAKEBYTES" if name.endswith((".jpg", ".mp4")) else (main.LOCAL_DATA / name).read_bytes())
    main._media_cache.clear()
    return TestClient(main.app), fake.models


def test_index_samples_and_viewer(monkeypatch):
    c, _ = make(monkeypatch, [])
    assert "見て動かすロボットアシスタント" in c.get("/").text
    assert "CellViewer" in c.get("/cell_viewer.js").text
    s = c.get("/api/samples").json()
    assert {x["id"] for x in s["scenes"]} == {"cell", "cell-human", "cell-drop"}
    assert s["scenes"][0]["scene"]["zones"]["operator"]["kind"] == "forbidden"
    main_imgs = [i for i in s["images"] if i.get("main")]
    assert [i["id"] for i in main_imgs] == ["cell", "tray"]
    assert [q["id"] for q in main_imgs[0]["questions"]] == ["bolts", "empty", "foreign"]
    assert all(v["checks"] and v["expected"] for v in s["videos"])


def test_parse_and_points_of():
    assert main.parse_json('[{"t": 1}]\n}\n}') == [{"t": 1}]
    assert main.parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    pts = main.points_of([{"point": [10, 20], "label": "a"}, {"box_2d": [0, 0, 100, 200]}, {"point": [2000, 1]}, "x"])
    assert pts == [{"point": [10.0, 20.0], "label": "a"}, {"point": [50.0, 100.0], "label": "対象", "box": [0.0, 0.0, 100.0, 200.0]}]
    # 逆向きの箱はそろえる。0〜1000 の外は捨てる
    assert main.points_of([{"box_2d": [100, 200, 0, 0]}])[0]["box"] == [0.0, 0.0, 100.0, 200.0]
    assert main.points_of([{"box_2d": [0, 0, 100, 2000]}]) == []
    assert main.points_of({"items": [{"point": [1, 2], "label": "b"}]})[0]["label"] == "b"


def _truth(kind):
    imgs = json.loads((main.LOCAL_DATA / "samples/samples.json").read_text(encoding="utf-8"))["images"]
    return [t for t in imgs[0]["truth"] if t["kind"] == kind]


def test_point_sample_question_is_scored_against_truth(monkeypatch):
    good = [{"label": "ボルト", "point": [(t["box"][0] + t["box"][2]) // 2, (t["box"][1] + t["box"][3]) // 2]} for t in _truth("bolt")]
    c, m = make(monkeypatch, [text_resp(good + [{"label": "外れ", "point": [5, 5]}], thought="考えた")])
    d = c.post("/api/point", json={"sample": "samples/images/cell.jpg", "question_id": "bolts"}).json()
    assert d["score"] == {"hit": 11, "total": 11, "false": 1} and d["count"] == 12
    assert d["thoughts"] == ["考えた"] and d["model"] == main.ER_MODEL
    call = m.calls[0]
    assert "1 本ずつすべて指して" in call.contents[1] and call.config.response_schema == main.POINT_SCHEMA
    assert call.config.thinking_config.thinking_level.lower() == main.POINT_THINKING
    assert "<image/jpeg" in json.dumps(d["debug"][0]["request"], ensure_ascii=False)


def test_point_box_mode_scores_box_centers_and_passes_thinking(monkeypatch):
    # ER 2 の矩形はボルト本体を囲み、正解の領域 (区画) より小さい。中心が区画に入れば正解
    good = [{"label": "ボルト", "box_2d": [t["box"][0] + 30, t["box"][1] + 25, t["box"][2] - 15, t["box"][3] - 30]} for t in _truth("bolt")]
    c, m = make(monkeypatch, [text_resp(good)])
    d = c.post("/api/point", json={"sample": "samples/images/cell.jpg", "question_id": "bolts", "mode": "box", "thinking": "high"}).json()
    assert d["score"] == {"hit": 11, "total": 11, "false": 0} and d["mode"] == "box" and d["thinking"] == "high"
    assert all(len(p["box"]) == 4 for p in d["points"])
    call = m.calls[0]
    assert "矩形で囲んで" in call.contents[1] and call.config.response_schema == main.BOX_SCHEMA
    assert call.config.thinking_config.thinking_level.lower() == "high"


def test_point_rejects_bad_mode_and_thinking(monkeypatch):
    c, _ = make(monkeypatch, [])
    body = {"sample": "samples/images/cell.jpg", "question_id": "bolts"}
    assert c.post("/api/point", json={**body, "mode": "circle"}).status_code == 400
    assert c.post("/api/point", json={**body, "thinking": "ultra"}).status_code == 400


def test_point_retries_once_on_broken_json(monkeypatch):
    broken = types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=[
        types.Part(text='[{"label": "a", "point": [1, 2]}, "{"label": "b"}]')]))])
    c, m = make(monkeypatch, [broken, text_resp([{"label": "異物", "point": [553, 401]}])])
    d = c.post("/api/point", json={"sample": "samples/images/cell.jpg", "question_id": "foreign"}).json()
    assert d["score"] == {"hit": 1, "total": 1, "false": 0} and len(m.calls) == 2
    assert "再試行" in d["debug"][1]["label"]


def test_point_upload_needs_question_and_has_no_score(monkeypatch):
    c, m = make(monkeypatch, [text_resp([{"label": "人", "point": [1, 2]}])])
    url = "data:image/png;base64," + base64.b64encode(b"png").decode()
    assert c.post("/api/point", json={"image_b64": url}).status_code == 400
    d = c.post("/api/point", json={"image_b64": url, "question": "人を指して"}).json()
    assert "score" not in d and d["points"][0]["point"] == [1, 2]


def test_point_rejects_bad_input(monkeypatch):
    c, _ = make(monkeypatch, [])
    assert c.post("/api/point", json={}).status_code == 400
    assert c.post("/api/point", json={"sample": "../secret", "question_id": "bolts"}).status_code == 400


@pytest.mark.parametrize("answers,verdict", [
    (["yes", "yes", "yes"], "success"),
    (["yes", "no", "yes"], "failure"),
    (["yes", "unclear", "yes"], "uncertain"),
    (["yes", "no", "unclear"], "failure"),
    (["yes", "yes"], "uncertain"),  # 確認項目が足りない
])
def test_decide_rules(answers, verdict):
    d = main.decide({"observations": "o", "checks": [{"item": str(i), "answer": a, "evidence": ""} for i, a in enumerate(answers)],
                     "failure_time_seconds": 3.0}, 3)
    assert d["verdict"] == verdict
    assert d["failure_time_seconds"] == (3.0 if verdict == "failure" else None)


def test_video_sample_uses_checks_and_decides_in_code(monkeypatch):
    reply = {"observations": "ボルトは台の上にある", "failure_time_seconds": 3.1,
             "checks": [{"item": "a", "answer": "yes", "evidence": "0.5 秒"}, {"item": "b", "answer": "no", "evidence": "3 秒に落下"},
                        {"item": "c", "answer": "no", "evidence": "箱は空"}]}
    c, m = make(monkeypatch, [text_resp(reply)])
    d = c.post("/api/video", json={"sample": "samples/videos/pick-drop.mp4"}).json()
    assert d["verdict"] == "failure" and d["failure_time_seconds"] == 3.1 and d["model"] == main.ER_MODEL
    call = m.calls[0]
    assert call.contents[0].file_data.file_uri == f"gs://{main.BUCKET}/samples/videos/pick-drop.mp4"
    assert "運ぶ途中で、ボルトを落とさなかった" in call.contents[1] and "(8 秒)" in call.contents[1]
    assert call.config.response_schema == main.SUCCESS_SCHEMA
    assert d["thinking"] == "minimal" and call.config.thinking_config.thinking_level.lower() == "minimal"


def test_video_and_act_take_thinking_from_screen(monkeypatch):
    reply = {"observations": "o", "failure_time_seconds": None, "checks": [{"item": str(i), "answer": "yes", "evidence": ""} for i in range(3)]}
    c, m = make(monkeypatch, [text_resp(reply), call_resp(("report", {"result": "done", "summary": "済"}))])
    assert c.post("/api/video", json={"sample": "samples/videos/pick-drop.mp4", "thinking": "low"}).json()["thinking"] == "low"
    d = c.post("/api/act", json={"instruction": "x", "scene": "samples/images/cell.jpg", "thinking": "medium"}).json()
    assert d["thinking"] == "medium"
    assert [x.config.thinking_config.thinking_level.lower() for x in m.calls] == ["low", "medium"]


def test_video_unknown_sample_is_400(monkeypatch):
    c, _ = make(monkeypatch, [])
    assert c.post("/api/video", json={"sample": "samples/videos/nope.mp4"}).status_code == 400


def test_video_youtube_fallback_and_absolute_time(monkeypatch):
    reply = {"observations": "o", "failure_time_seconds": 5, "checks": [{"item": "a", "answer": "no", "evidence": ""}, {"item": "b", "answer": "yes", "evidence": ""}]}
    c, m = make(monkeypatch, {main.ER_MODEL: [RuntimeError("too many tokens")], main.GENERAL_MODEL: [text_resp(reply)]})
    d = c.post("/api/video", json={"youtube_url": "https://www.youtube.com/watch?v=gg9AYgtYoNs", "start": 30, "end": 60, "task": "折る"}).json()
    assert d["model"] == main.GENERAL_MODEL and d["verdict"] == "failure" and d["failure_time_seconds"] == 35
    assert m.calls[0].contents[0].video_metadata.start_offset == "30s" and "(30 秒)" in m.calls[0].contents[1]


def test_to_absolute():
    assert main.to_absolute(5, 30, 60) == 35
    assert main.to_absolute(35, 30, 60) == 35
    assert main.to_absolute(215, 0, 150) is None
    assert main.to_absolute(None, 0, 150) is None


def test_act_loop_runs_tools_through_safety_layer(monkeypatch):
    replies = [
        call_resp(("move_to", {"y": 553, "x": 401, "height": "approach", "reason": "異物の上"})),
        call_resp(("move_to", {"y": 553, "x": 401, "height": "grasp", "reason": "下降"})),
        call_resp(("set_gripper", {"state": "close"})),
        call_resp(("move_to", {"y": 900, "x": 500, "height": "safe", "reason": "通路へ"})),  # 安全層が拒否
        call_resp(("move_to", {"y": 553, "x": 401, "height": "approach", "reason": "上昇"})),
        call_resp(("report", {"result": "aborted", "summary": "途中まで"})),
    ]
    c, m = make(monkeypatch, replies)
    d = c.post("/api/act", json={"instruction": "異物を捨てて", "scene": "samples/images/cell.jpg"}).json()
    names = [s["name"] for s in d["steps"]]
    assert names == ["move_to", "move_to", "set_gripper", "move_to", "move_to", "report"]
    assert d["steps"][3]["ok"] is False and "作業者通路" in d["steps"][3]["error"]
    assert d["stats"]["rejected"] == 1 and d["stats"]["grasp_rate"] == 100
    assert d["turns"] == 6 and "omitted_history" in d["debug"][1]["request"]
    # ツールの宣言と、function_response で安全層の拒否が ER 2 に返っていること
    assert [f.name for f in m.calls[0].config.tools[0].function_declarations] == ["move_to", "set_gripper", "request_human", "emergency_stop", "report"]
    responses = [p.function_response.response for ct in m.calls[-1].contents for p in (ct.parts or []) if p.function_response]
    assert [r["ok"] for r in responses] == [True, True, True, False, True, True]
    assert responses[3]["error"].startswith("SAFETY_REJECTED")


def test_act_with_manual(monkeypatch):
    monkeypatch.setattr(main.cell_api, "lookup_manual", lambda q: {"query": q, "sources": [{"title": "MT-401", "uri": "gs://x"}], "documents": []})
    c, m = make(monkeypatch, [call_resp(("lookup_manual", {"query": "落下"})), call_resp(("report", {"result": "done", "summary": "ok"}))])
    d = c.post("/api/act", json={"instruction": "片付けて", "scene": "samples/images/cell-drop.jpg", "use_manual": True}).json()
    assert d["model"] == main.ER_MODEL and d["stats"]["manual_lookups"] == 1
    assert "lookup_manual" in [f.name for f in m.calls[0].config.tools[0].function_declarations]
    assert "lookup_manual で該当する社内の手順書" in m.calls[0].config.system_instruction


def test_act_requires_scene_or_image(monkeypatch):
    c, _ = make(monkeypatch, [])
    assert c.post("/api/act", json={"instruction": "x"}).status_code == 400
    assert c.post("/api/act", json={"instruction": " ", "scene": "samples/images/cell.jpg"}).status_code == 400


def test_gemini_error_is_502(monkeypatch):
    c, _ = make(monkeypatch, [RuntimeError("500 INTERNAL")])
    r = c.post("/api/point", json={"sample": "samples/images/cell.jpg", "question_id": "bolts"})
    assert r.status_code == 502 and "500" in r.json()["detail"]


def test_quota_error_is_429_and_not_retried_on_general_model(monkeypatch):
    """再試行し尽くした混雑は 429 で返す (画面と check.py が「直すものではない」と分かるように)。"""
    c, m = make(monkeypatch, [RuntimeError("429 RESOURCE_EXHAUSTED. Resource exhausted")])
    r = c.post("/api/point", json={"sample": "samples/images/cell.jpg", "question_id": "bolts"})
    assert r.status_code == 429 and "混み合っています" in r.json()["detail"]
    err = RuntimeError("quota"); err.code = 429
    c, m = make(monkeypatch, [err])
    r = c.post("/api/video", json={"youtube_url": "https://www.youtube.com/watch?v=x", "start": 0, "end": 30, "task": "t"})
    assert r.status_code == 429 and len(m.calls) == 1  # 汎用モデルには回さない


def test_act_batched_calls_skip_after_failure(monkeypatch):
    """1 回の応答にまとめた呼び出しの途中で失敗したら、残りは実行せず SKIPPED を返す。"""
    replies = [
        call_resp(("move_to", {"y": 553, "x": 401, "height": "approach", "reason": "異物の上"}),
                  ("move_to", {"y": 900, "x": 500, "height": "safe", "reason": "通路へ"}),  # 安全層が拒否
                  ("move_to", {"y": 553, "x": 401, "height": "grasp", "reason": "下降"})),
        call_resp(("report", {"result": "aborted", "summary": "立て直し"})),
    ]
    c, m = make(monkeypatch, replies)
    d = c.post("/api/act", json={"instruction": "異物を捨てて", "scene": "samples/images/cell.jpg"}).json()
    assert [s["name"] for s in d["steps"]] == ["move_to", "move_to", "report"]  # 3 つ目は実行されない
    assert d["turns"] == 2
    responses = [p.function_response.response for ct in m.calls[-1].contents for p in (ct.parts or []) if p.function_response]
    assert responses[1]["error"].startswith("SAFETY_REJECTED") and responses[2] == main.cell_api.SKIPPED
    assert main.cell_api.BATCH_HINT in m.calls[0].config.system_instruction


def test_gemini_calls_are_limited_per_app(monkeypatch):
    """1 つのアプリから同時に Gemini を呼ぶのは MAX_CONCURRENT 本まで。"""
    import threading
    import time as _t
    from concurrent.futures import ThreadPoolExecutor
    state = {"now": 0, "peak": 0}
    lock = threading.Lock()

    class Slow:
        def generate_content(self, model, contents, config):
            with lock:
                state["now"] += 1; state["peak"] = max(state["peak"], state["now"])
            _t.sleep(0.05)
            with lock:
                state["now"] -= 1
            return text_resp([])
    monkeypatch.setattr(main, "get_client", lambda: SimpleNamespace(models=Slow()))
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(lambda _: main.generate("m", [], None, [], "x"), range(6)))
    assert state["peak"] == main.MAX_CONCURRENT == 2


def test_retry_uses_exponential_backoff(monkeypatch):
    monkeypatch.setattr(main, "_client", None)
    monkeypatch.setattr(main, "PROJECT", "test-project")
    c = main.get_client()
    r = c._api_client._http_options.retry_options
    assert r.attempts == 6 and r.exp_base == 2 and 429 in r.http_status_codes and r.max_delay == 30
    monkeypatch.setattr(main, "_client", None)


def test_client_requires_project(monkeypatch):
    """GOOGLE_CLOUD_PROJECT がないときは、既定のプロジェクトに黙って流さずに止める。"""
    monkeypatch.setattr(main, "_client", None)
    monkeypatch.setattr(main, "PROJECT", "")
    with pytest.raises(RuntimeError, match="GOOGLE_CLOUD_PROJECT"):
        main.get_client()


@pytest.mark.parametrize("rng,status,body", [(None, 200, b"FAKEBYTES"), ("bytes=0-3", 206, b"FAKE"), ("bytes=4-", 206, b"BYTES"), ("bytes=-5", 206, b"BYTES")])
def test_media_range(monkeypatch, rng, status, body):
    c, _ = make(monkeypatch, [])
    r = c.get("/api/media/samples/videos/pick-drop.mp4", headers={"Range": rng} if rng else {})
    assert r.status_code == status and r.content == body


def test_media_blocks_other_paths(monkeypatch):
    c, _ = make(monkeypatch, [])
    assert c.get("/api/media/site/index.html").status_code == 404
    assert c.get("/api/media/manuals/qs-101-visual-inspection.html").status_code == 200
