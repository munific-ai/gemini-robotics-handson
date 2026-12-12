"""data/tools/check.py (受け入れテスト) のテスト。API の応答はモック。"""

import importlib
import json
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[3] / "data" / "tools"
sys.path.insert(0, str(TOOLS))
check = importlib.import_module("check")
SAMPLES = json.loads((TOOLS.parent / "samples" / "samples.json").read_text(encoding="utf-8"))
IMG = SAMPLES["images"][0]
BOLTS = IMG["questions"][0]


@pytest.fixture(autouse=True)
def fresh():
    check.results.clear()
    yield


def reply_with(d, code=200):
    return lambda path, body=None, timeout=180: (code, d, 1.0)


def boxes(shrink=20, flip=False):
    out = []
    for t in IMG["truth"]:
        if t["kind"] != "bolt":
            continue
        b = [t["box"][0] + shrink, t["box"][1] + shrink, t["box"][2] - shrink, t["box"][3] - shrink]
        if flip:
            b = [b[1], b[0], b[3], b[2]]
        out.append({"point": [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], "label": "ボルト", "box": b})
    return out


def marks():
    return [r[0] for r in check.results]


def test_box_ok(monkeypatch):
    monkeypatch.setattr(check, "call", reply_with({"points": boxes(), "debug": [{"request": {}, "response": {}}]}))
    check.check_box(IMG, BOLTS)
    assert marks() == [check.OK] and "11 か所のうち 11 か所が正解" in check.results[0][1]


def test_box_missing_is_ng(monkeypatch):
    pts = [{"point": p["point"], "label": "ボルト"} for p in boxes()]
    monkeypatch.setattr(check, "call", reply_with({"points": pts, "debug": []}))
    check.check_box(IMG, BOLTS)
    assert marks() == [check.NG] and "box がありません" in check.results[0][1]


def test_box_flipped_is_ng_with_hint(monkeypatch):
    monkeypatch.setattr(check, "call", reply_with({"points": boxes(flip=True), "debug": [{"request": {}, "response": {}}]}))
    check.check_box(IMG, BOLTS)
    assert check.NG in marks() and "x と y が逆" in check.results[0][2]


def test_point_uses_seikai_wording_and_warns_without_thinking(monkeypatch):
    pts = [{"point": b["point"], "label": "ボルト"} for b in boxes()]
    monkeypatch.setattr(check, "call", reply_with({"points": pts, "score": {}, "debug": [{"request": {}, "response": {}}]}))
    check.check_point(IMG, BOLTS)
    assert marks() == [check.OK, check.WARN]
    assert "が正解" in check.results[0][1] and "命中" not in check.results[0][1]
    assert "thinking" in check.results[1][1]
