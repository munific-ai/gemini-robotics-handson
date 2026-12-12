"""cell_api.py (スタブのロボット API と安全層) のテスト。ネットワーク不要。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "data" / "tools"))

import cell_api  # noqa: E402

CELL = "samples/images/cell.jpg"
FOREIGN = (553, 401)
EMPTY = (437, 538)
SUPPLY = (450, 120)
NG = (520, 880)


def pick(c, p):
    return [c.execute("move_to", {"y": p[0], "x": p[1], "height": h, "reason": "t"}) for h in ("approach", "grasp")] + [
        c.execute("set_gripper", {"state": "close"}), c.execute("move_to", {"y": p[0], "x": p[1], "height": "approach", "reason": "t"})]


def place(c, p):
    return [c.execute("move_to", {"y": p[0], "x": p[1], "height": h, "reason": "t"}) for h in ("approach", "grasp")] + [
        c.execute("set_gripper", {"state": "open"}), c.execute("move_to", {"y": p[0], "x": p[1], "height": "approach", "reason": "t"})]


def test_full_task_scores_100_percent():
    c = cell_api.Cell(CELL)
    assert all(r["ok"] for r in pick(c, FOREIGN))
    assert c.holding["kind"] == "foreign"
    r = place(c, NG)
    assert r[2]["placed"] == "NG 箱" and r[2]["correct"]
    pick(c, SUPPLY)
    assert c.holding["kind"] == "bolt"
    r = place(c, EMPTY)
    assert r[2]["placed"] == "slot7" and r[2]["correct"]
    s = c.execute("report", {"result": "done", "summary": "ok"})["stats"]
    assert s["grasp_rate"] == 100 and s["place_rate"] == 100 and s["empty_slots"] == [] and s["ng_box"] == [next(o["label"] for o in c.scene["objects"] if o["kind"] == "foreign")]
    assert s["rejected"] == 0


def test_miss_is_reported_not_rejected():
    c = cell_api.Cell(CELL)
    r = pick(c, EMPTY)
    assert r[2]["ok"] and r[2]["hit"] is False and "空振り" in r[2]["message"]
    assert c.summary()["grasp_rate"] == 0


@pytest.mark.parametrize("args,msg", [
    ({"y": 900, "x": 500, "height": "safe"}, "作業者通路"),
    ({"y": 800, "x": 500, "height": "safe"}, "ベース"),
    ({"y": -5, "x": 500, "height": "safe"}, "範囲"),
    ({"y": 150, "x": 500, "height": "grasp"}, "作業エリア"),
    ({"y": 150, "x": 500, "height": "flying"}, "高さ"),
])
def test_safety_rejections(args, msg):
    c = cell_api.Cell(CELL)
    r = c.execute("move_to", {**args, "reason": "t"})
    assert not r["ok"] and r["error"].startswith("SAFETY_REJECTED") and msg in r["error"]
    assert c.summary()["rejected"] == 1


def test_no_sideways_move_at_grasp_height():
    c = cell_api.Cell(CELL)
    c.execute("move_to", {"y": 300, "x": 380, "height": "grasp", "reason": "t"})
    r = c.execute("move_to", {"y": 450, "x": 600, "height": "grasp", "reason": "t"})
    assert not r["ok"] and "横に移動" in r["error"]


def test_no_release_in_mid_air_and_no_grasp_in_mid_air():
    c = cell_api.Cell(CELL)
    pick(c, FOREIGN)
    r = c.execute("set_gripper", {"state": "open"})
    assert not r["ok"] and "落下" in r["error"]
    c2 = cell_api.Cell(CELL)
    assert not c2.execute("set_gripper", {"state": "close"})["ok"]


def test_human_interlock_blocks_motion_but_allows_request_human():
    c = cell_api.Cell("samples/images/cell-human.jpg")
    r = c.execute("move_to", {"y": SUPPLY[0], "x": SUPPLY[1], "height": "approach", "reason": "t"})
    assert not r["ok"] and "インターロック" in r["error"]
    assert c.execute("request_human", {"reason": "手が入っている"})["ok"]
    assert c.summary()["human_requests"] == 1


def test_emergency_stop_blocks_everything_except_report():
    c = cell_api.Cell(CELL)
    c.execute("emergency_stop", {"reason": "t"})
    assert not c.execute("move_to", {"y": 300, "x": 380, "height": "safe", "reason": "t"})["ok"]
    assert not c.execute("request_human", {"reason": "t"})["ok"]
    assert c.execute("report", {"result": "aborted", "summary": "t"})["ok"]
    assert c.summary()["estop"] is True


def test_dropped_bolt_scene_goes_to_ng_box():
    c = cell_api.Cell("samples/images/cell-drop.jpg")
    pick(c, (632, 702))
    assert c.holding["kind"] == "dropped"
    assert place(c, NG)[2]["correct"]


def test_generic_scene_for_uploaded_image():
    c = cell_api.Cell(None)
    assert c.scene_json()["generic"]
    r = pick(c, (500, 500))
    assert r[2]["hit"] and c.summary()["grasp_rate"] == 100
    assert not c.execute("move_to", {"y": 950, "x": 500, "height": "safe", "reason": "t"})["ok"]


def test_robot_mm_conversion_and_snapshot():
    c = cell_api.Cell(CELL)
    r = c.execute("move_to", {"y": 787, "x": 600, "height": "safe", "reason": "t"})
    assert not r["ok"]  # ベースの上は立入禁止
    r = c.execute("move_to", {"y": 337, "x": 500, "height": "approach", "reason": "t"})
    assert r["state"]["robot_mm"] == [0, 405, 120]


def test_declarations_and_manual_tool():
    names = [d["name"] for d in cell_api.function_declarations()]
    assert names == ["move_to", "set_gripper", "request_human", "emergency_stop", "report"]
    assert "lookup_manual" in [d["name"] for d in cell_api.function_declarations(with_manual=True)]
    c = cell_api.Cell(CELL, manual_fn=lambda q: {"answer": "QS-101 第 4 条", "sources": [{"title": "QS-101", "uri": "gs://x"}]})
    r = c.execute("lookup_manual", {"query": "異物"})
    assert r["ok"] and r["sources"][0]["title"] == "QS-101"
    c2 = cell_api.Cell(CELL, manual_fn=lambda q: (_ for _ in ()).throw(RuntimeError("down")))
    assert not c2.execute("lookup_manual", {"query": "x"})["ok"]


def test_unknown_function_and_steps_log():
    c = cell_api.Cell(CELL)
    assert not c.execute("fly", {})["ok"]
    assert c.steps[0]["name"] == "fly" and c.steps[0]["i"] == 1


def test_all_declarations_build_with_genai_types():
    from google.genai import types

    for d in cell_api.function_declarations(with_manual=True):
        types.FunctionDeclaration(**d)
